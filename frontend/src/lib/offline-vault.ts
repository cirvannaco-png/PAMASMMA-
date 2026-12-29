/**
 * Encrypted browser-side queue for offline project mutations.
 *
 * AES-GCM protects queued payloads at rest in IndexedDB. The non-extractable
 * key is stored by the browser's structured-clone implementation. This is
 * defence against casual storage inspection, not protection from same-origin
 * XSS or a compromised browser profile.
 */
export interface OfflineMutationDraft {
  idempotency_key: string;
  entity_type: "project_record";
  entity_id: string;
  operation: "create" | "update" | "delete";
  base_version: number;
  payload: Record<string, unknown>;
}

interface CipherRecord {
  id: string;
  userId: string;
  iv: ArrayBuffer;
  ciphertext: ArrayBuffer;
  createdAt: number;
}

const DB_NAME = "pamasmma-offline-vault";
const DB_VERSION = 1;
const KEY_STORE = "keys";
const MUTATION_STORE = "mutations";

function openVault(): Promise<IDBDatabase> {
  if (typeof indexedDB === "undefined") {
    return Promise.reject(new Error("Encrypted offline storage is unavailable in this browser."));
  }
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DB_NAME, DB_VERSION);
    request.onupgradeneeded = () => {
      const db = request.result;
      if (!db.objectStoreNames.contains(KEY_STORE)) db.createObjectStore(KEY_STORE, { keyPath: "id" });
      if (!db.objectStoreNames.contains(MUTATION_STORE)) {
        const store = db.createObjectStore(MUTATION_STORE, { keyPath: "id" });
        store.createIndex("userId", "userId", { unique: false });
      }
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error ?? new Error("Could not open offline vault."));
  });
}

function requestValue<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error ?? new Error("Offline storage request failed."));
  });
}

async function getUserKey(db: IDBDatabase, userId: string): Promise<CryptoKey> {
  const id = `aes-gcm:${userId}`;
  const readTx = db.transaction(KEY_STORE, "readonly");
  const stored = await requestValue<{ id: string; key: CryptoKey } | undefined>(
    readTx.objectStore(KEY_STORE).get(id),
  );
  if (stored?.key) return stored.key;

  const key = await crypto.subtle.generateKey(
    { name: "AES-GCM", length: 256 },
    false,
    ["encrypt", "decrypt"],
  );
  const writeTx = db.transaction(KEY_STORE, "readwrite");
  writeTx.objectStore(KEY_STORE).put({ id, key });
  await new Promise<void>((resolve, reject) => {
    writeTx.oncomplete = () => resolve();
    writeTx.onerror = () => reject(writeTx.error ?? new Error("Could not persist offline encryption key."));
    writeTx.onabort = () => reject(writeTx.error ?? new Error("Offline key storage was aborted."));
  });
  return key;
}

export async function queueEncryptedMutation(
  userId: string,
  mutation: Omit<OfflineMutationDraft, "idempotency_key"> & { idempotency_key?: string },
): Promise<string> {
  const db = await openVault();
  try {
    const key = await getUserKey(db, userId);
    const id = mutation.idempotency_key ?? crypto.randomUUID();
    const iv = crypto.getRandomValues(new Uint8Array(12));
    const plaintext = new TextEncoder().encode(JSON.stringify({ ...mutation, idempotency_key: id }));
    const ciphertext = await crypto.subtle.encrypt({ name: "AES-GCM", iv }, key, plaintext);
    const tx = db.transaction(MUTATION_STORE, "readwrite");
    tx.objectStore(MUTATION_STORE).put({
      id, userId, iv: iv.buffer, ciphertext, createdAt: Date.now(),
    } satisfies CipherRecord);
    await new Promise<void>((resolve, reject) => {
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error ?? new Error("Could not queue offline action."));
      tx.onabort = () => reject(tx.error ?? new Error("Offline queue write was aborted."));
    });
    return id;
  } finally {
    db.close();
  }
}

export async function readEncryptedMutations(userId: string): Promise<OfflineMutationDraft[]> {
  const db = await openVault();
  try {
    const key = await getUserKey(db, userId);
    const tx = db.transaction(MUTATION_STORE, "readonly");
    const records = await requestValue<CipherRecord[]>(
      tx.objectStore(MUTATION_STORE).index("userId").getAll(userId),
    );
    const decoded: OfflineMutationDraft[] = [];
    for (const record of records.sort((a, b) => a.createdAt - b.createdAt)) {
      const plaintext = await crypto.subtle.decrypt(
        { name: "AES-GCM", iv: new Uint8Array(record.iv) },
        key,
        record.ciphertext,
      );
      decoded.push(JSON.parse(new TextDecoder().decode(plaintext)) as OfflineMutationDraft);
    }
    return decoded;
  } finally {
    db.close();
  }
}

export async function acknowledgeEncryptedMutations(userId: string, ids: string[]): Promise<void> {
  if (!ids.length) return;
  const db = await openVault();
  try {
    const tx = db.transaction(MUTATION_STORE, "readwrite");
    const store = tx.objectStore(MUTATION_STORE);
    for (const id of ids) {
      const record = await requestValue<CipherRecord | undefined>(store.get(id));
      if (record?.userId === userId) store.delete(id);
    }
    await new Promise<void>((resolve, reject) => {
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error ?? new Error("Could not acknowledge offline actions."));
      tx.onabort = () => reject(tx.error ?? new Error("Offline queue acknowledgement was aborted."));
    });
  } finally {
    db.close();
  }
}
