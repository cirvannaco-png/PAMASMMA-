/**
 * Encrypted local queue for explicitly queued offline mutations.
 * Private server responses and conversation histories are never cached here. The device key is
 * scoped to this browser profile; queued operations also carry an encrypted owner identity.
 */
import type { PrimeSyncOperationResult } from "@/lib/api";

export type OfflineOperationKind = "contact_create" | "project_task_status";

export interface OfflineOperation {
  operation_id: string;
  owner_user_id: string;
  kind: OfflineOperationKind;
  payload: Record<string, unknown>;
}

interface StoredOperation {
  id: string;
  iv: ArrayBuffer;
  ciphertext: ArrayBuffer;
  created_at: string;
  state: "pending" | "conflict" | "rejected";
}

interface StoredCache {
  id: string;
  owner_user_id: string;
  iv: ArrayBuffer;
  ciphertext: ArrayBuffer;
  updated_at: string;
}

const DATABASE_NAME = "pamasmma-offline-v1";
const DATABASE_VERSION = 2;
const QUEUE_STORE = "operations";
const KEY_STORE = "keys";
const CACHE_STORE = "cache";

function openDatabase(): Promise<IDBDatabase> {
  if (typeof indexedDB === "undefined") {
    return Promise.reject(new Error("Offline storage is unavailable in this browser."));
  }
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DATABASE_NAME, DATABASE_VERSION);
    request.onupgradeneeded = () => {
      const database = request.result;
      if (!database.objectStoreNames.contains(QUEUE_STORE)) {
        database.createObjectStore(QUEUE_STORE, { keyPath: "id" });
      }
      if (!database.objectStoreNames.contains(KEY_STORE)) {
        database.createObjectStore(KEY_STORE);
      }
      if (!database.objectStoreNames.contains(CACHE_STORE)) {
        database.createObjectStore(CACHE_STORE, { keyPath: "id" });
      }
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error ?? new Error("Could not open offline storage."));
  });
}

function requestResult<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error ?? new Error("Offline storage request failed."));
  });
}

function transactionDone(transaction: IDBTransaction): Promise<void> {
  return new Promise((resolve, reject) => {
    transaction.oncomplete = () => resolve();
    transaction.onerror = () => reject(transaction.error ?? new Error("Offline storage transaction failed."));
    transaction.onabort = () => reject(transaction.error ?? new Error("Offline storage transaction was aborted."));
  });
}

async function getDeviceKey(database: IDBDatabase): Promise<CryptoKey> {
  const read = database.transaction(KEY_STORE, "readonly");
  const stored = await requestResult(read.objectStore(KEY_STORE).get("device-key")) as CryptoKey | undefined;
  if (stored) return stored;

  const key = await crypto.subtle.generateKey(
    { name: "AES-GCM", length: 256 },
    false,
    ["encrypt", "decrypt"],
  );
  const write = database.transaction(KEY_STORE, "readwrite");
  const done = transactionDone(write);
  write.objectStore(KEY_STORE).put(key, "device-key");
  await done;
  return key;
}

export async function queueOfflineOperation(
  kind: OfflineOperationKind,
  payload: Record<string, unknown>,
  ownerUserId: string,
): Promise<string> {
  if (!ownerUserId) throw new Error("A signed-in account is required to queue offline changes.");
  const database = await openDatabase();
  try {
    const key = await getDeviceKey(database);
    const operationId = crypto.randomUUID();
    const operation: OfflineOperation = { operation_id: operationId, owner_user_id: ownerUserId, kind, payload };
    const iv = crypto.getRandomValues(new Uint8Array(12));
    const plaintext = new TextEncoder().encode(JSON.stringify(operation));
    const ciphertext = await crypto.subtle.encrypt({ name: "AES-GCM", iv }, key, plaintext);
    const record: StoredOperation = {
      id: operationId,
      iv: iv.slice().buffer as ArrayBuffer,
      ciphertext,
      created_at: new Date().toISOString(),
      state: "pending",
    };
    const transaction = database.transaction(QUEUE_STORE, "readwrite");
    const done = transactionDone(transaction);
    transaction.objectStore(QUEUE_STORE).put(record);
    await done;
    return operationId;
  } finally {
    database.close();
  }
}

async function readStoredOperations(): Promise<Array<{ record: StoredOperation; operation: OfflineOperation }>> {
  const database = await openDatabase();
  try {
    const key = await getDeviceKey(database);
    const transaction = database.transaction(QUEUE_STORE, "readonly");
    const records = await requestResult(transaction.objectStore(QUEUE_STORE).getAll()) as StoredOperation[];
    const decoded = await Promise.all(records.map(async (record) => {
      const plaintext = await crypto.subtle.decrypt(
        { name: "AES-GCM", iv: new Uint8Array(record.iv) },
        key,
        record.ciphertext,
      );
      const operation = JSON.parse(new TextDecoder().decode(plaintext)) as OfflineOperation;
      return { record, operation };
    }));
    return decoded.sort((a, b) => a.record.created_at.localeCompare(b.record.created_at));
  } finally {
    database.close();
  }
}

async function updateState(id: string, state: StoredOperation["state"]): Promise<void> {
  const database = await openDatabase();
  try {
    const transaction = database.transaction(QUEUE_STORE, "readwrite");
    const done = transactionDone(transaction);
    const store = transaction.objectStore(QUEUE_STORE);
    const request = store.get(id);
    request.onsuccess = () => {
      const record = request.result as StoredOperation | undefined;
      if (record) store.put({ ...record, state });
    };
    await done;
  } finally {
    database.close();
  }
}

async function removeOperation(id: string): Promise<void> {
  const database = await openDatabase();
  try {
    const transaction = database.transaction(QUEUE_STORE, "readwrite");
    const done = transactionDone(transaction);
    transaction.objectStore(QUEUE_STORE).delete(id);
    await done;
  } finally {
    database.close();
  }
}

export async function flushOfflineQueue(
  apply: (operation: OfflineOperation) => Promise<PrimeSyncOperationResult>,
  currentUserId: string,
): Promise<{ applied: number; conflicts: number; remaining: number }> {
  if (typeof navigator !== "undefined" && !navigator.onLine) {
    return { applied: 0, conflicts: 0, remaining: (await readStoredOperations()).length };
  }
  const operations = await readStoredOperations();
  let applied = 0;
  let conflicts = 0;
  for (const item of operations) {
    if (item.operation.owner_user_id !== currentUserId) continue;
    if (item.record.state !== "pending") {
      if (item.record.state === "conflict") conflicts += 1;
      continue;
    }
    const result = await apply({
      operation_id: item.operation.operation_id,
      kind: item.operation.kind,
      payload: item.operation.payload,
    });
    if (result.status === "applied" || (result.duplicate && result.status === "applied")) {
      await removeOperation(item.record.id);
      applied += 1;
    } else if (result.status === "conflict") {
      await updateState(item.record.id, "conflict");
      conflicts += 1;
    } else if (result.status === "rejected") {
      await updateState(item.record.id, "rejected");
    }
  }
  const remaining = (await readStoredOperations()).length;
  return { applied, conflicts, remaining };
}

export async function countOfflineOperations(): Promise<number> {
  return (await readStoredOperations()).length;
}

export async function getQueuedOfflineOperations(currentUserId: string): Promise<OfflineOperation[]> {
  const queued = await readStoredOperations();
  return queued
    .filter((item) => item.operation.owner_user_id === currentUserId)
    .map((item) => item.operation);
}

export async function saveOfflineCache(
  cacheId: string,
  value: unknown,
  ownerUserId: string,
): Promise<void> {
  if (!ownerUserId) return;
  const database = await openDatabase();
  try {
    const key = await getDeviceKey(database);
    const iv = crypto.getRandomValues(new Uint8Array(12));
    const plaintext = new TextEncoder().encode(JSON.stringify(value));
    const ciphertext = await crypto.subtle.encrypt({ name: "AES-GCM", iv }, key, plaintext);
    const record: StoredCache = {
      id: cacheId,
      owner_user_id: ownerUserId,
      iv: iv.slice().buffer as ArrayBuffer,
      ciphertext,
      updated_at: new Date().toISOString(),
    };
    const transaction = database.transaction(CACHE_STORE, "readwrite");
    const done = transactionDone(transaction);
    transaction.objectStore(CACHE_STORE).put(record);
    await done;
  } finally {
    database.close();
  }
}

export async function readOfflineCache<T>(
  cacheId: string,
  ownerUserId: string,
): Promise<T | null> {
  if (!ownerUserId) return null;
  const database = await openDatabase();
  try {
    const key = await getDeviceKey(database);
    const transaction = database.transaction(CACHE_STORE, "readonly");
    const record = await requestResult(transaction.objectStore(CACHE_STORE).get(cacheId)) as StoredCache | undefined;
    if (!record || record.owner_user_id !== ownerUserId) return null;
    const plaintext = await crypto.subtle.decrypt(
      { name: "AES-GCM", iv: new Uint8Array(record.iv) },
      key,
      record.ciphertext,
    );
    return JSON.parse(new TextDecoder().decode(plaintext)) as T;
  } finally {
    database.close();
  }
}
