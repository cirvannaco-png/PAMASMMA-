/**
 * PAMASMMA v4 — Dashboard Components
 * ActionLog: invocation history with latency.
 * OverrideQueue: S7 behavioral override submission + history.
 */
"use client";
import { useCallback, useEffect, useState } from "react";
import { cognitive } from "@/lib/api";
import { SYSTEM_MAP } from "@/lib/constants";
import { Card, Badge, SectionLabel, Button } from "@/components/ui";
import type { ActionLogEntry, SystemId } from "@/types";
import toast from "react-hot-toast";

// ── Action Log ────────────────────────────────────────────────────────────────

interface ActionLogProps {
  systemId?: SystemId;
}

export function ActionLog({ systemId }: ActionLogProps) {
  const [entries, setEntries] = useState<ActionLogEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const sys = systemId ? SYSTEM_MAP[systemId] : null;

  useEffect(() => {
    let active = true;
    cognitive.getActionLog(systemId, 100)
      .then((d) => {
        if (active) setEntries(d.entries);
      })
      .catch(() => {
        if (active) toast.error("Failed to load action log");
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [systemId]);

  return (
    <div style={{ flex: 1, overflowY: "auto", padding: 24 }}>
      <SectionLabel>
        Action Log{systemId ? ` — ${systemId}` : " — All Systems"} · {entries.length} entries
      </SectionLabel>

      {loading && (
        <div style={{ color: "#3A3A6A", fontSize: 12, fontFamily: "monospace" }}>Loading…</div>
      )}

      {!loading && entries.length === 0 && (
        <div style={{ color: "#2A2A5A", fontSize: 12 }}>No invocations logged yet.</div>
      )}

      {entries.map(e => {
        const entryColor = SYSTEM_MAP[e.system_id as SystemId]?.color ?? "#6B3FFB";
        return (
          <Card key={e.id} accent={entryColor} style={{ marginBottom: 8 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
              <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                <Badge color={entryColor}>{e.system_id}</Badge>
                <span style={{ fontSize: 11, color: "#6060A0" }}>{e.system_name}</span>
              </div>
              <div style={{ display: "flex", gap: 12, fontSize: 9, color: "#3A3A6A", fontFamily: "monospace" }}>
                <span>{e.latency_ms.toFixed(0)}ms</span>
                <span>{new Date(e.created_at).toLocaleString("en-KE", { timeZone: "Africa/Nairobi" })}</span>
              </div>
            </div>
            <div style={{ fontSize: 12, color: "#8080C0", lineHeight: 1.5 }}>{e.query_preview}</div>
          </Card>
        );
      })}
    </div>
  );
}

// ── Override Queue ────────────────────────────────────────────────────────────

interface OverrideQueueProps {
  systemId: SystemId;
}

export function OverrideQueue({ systemId }: OverrideQueueProps) {
  const [directive, setDirective] = useState("");
  const [reason, setReason] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [entries, setEntries] = useState<Array<{
    id: string;
    system_id: string;
    directive: string;
    reason: string | null;
    status: "pending" | "approved" | "rejected";
    created_at?: string;
    applied_at?: string | null;
  }>>([]);
  const [loadingEntries, setLoadingEntries] = useState(true);
  const [approvingId, setApprovingId] = useState<string | null>(null);
  const sys = SYSTEM_MAP[systemId];

  const loadEntries = useCallback(async () => {
    try {
      const result = await cognitive.listOverrides("pending");
      setEntries(result.entries);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Failed to load founder corrections");
    } finally {
      setLoadingEntries(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    cognitive.listOverrides("pending")
      .then((result) => {
        if (active) setEntries(result.entries);
      })
      .catch((e) => {
        if (active) {
          toast.error(e instanceof Error ? e.message : "Failed to load founder corrections");
        }
      })
      .finally(() => {
        if (active) setLoadingEntries(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const handleApprove = async (id: string) => {
    setApprovingId(id);
    try {
      await cognitive.approveOverride(id);
      toast.success("Correction approved for future cognitive runs");
      await loadEntries();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Approval failed");
    } finally {
      setApprovingId(null);
    }
  };

  const handleSubmit = async () => {
    if (!directive.trim() || !reason.trim()) {
      toast.error("Both directive and reason are required");
      return;
    }
    setSubmitting(true);
    try {
      await cognitive.queueOverride(systemId, directive.trim(), reason.trim());
      toast.success(`Override queued for ${systemId}`);
      setDirective("");
      setReason("");
      await loadEntries();
    } catch (e: any) {
      toast.error(e.message ?? "Failed to queue override");
    } finally {
      setSubmitting(false);
    }
  };

  const textareaStyle: React.CSSProperties = {
    width: "100%",
    background: "#0C0C22",
    border: "1px solid #1E1E40",
    borderRadius: 10,
    padding: "12px 14px",
    color: "#DDE0F0",
    fontSize: 12,
    fontFamily: "inherit",
    outline: "none",
    resize: "vertical",
    lineHeight: 1.6,
    marginBottom: 12,
  };

  return (
    <div style={{ flex: 1, overflowY: "auto", padding: 24, maxWidth: 640 }}>
      <SectionLabel>Override Queue — {systemId}</SectionLabel>
      <div style={{ fontSize: 11, color: "#3A3A6A", lineHeight: 1.6, marginBottom: 20 }}>
        Submit a founder correction for the {sys.name} system.
        Corrections stay pending until you approve them, then guide future cognitive responses for the selected system.
      </div>

      <Card accent={sys.color} style={{ marginBottom: 20 }}>
        <div style={{ fontSize: 10, color: "#3A3A6A", marginBottom: 6, fontFamily: "monospace", letterSpacing: 1 }}>DIRECTIVE</div>
        <textarea
          rows={4}
          value={directive}
          onChange={e => setDirective(e.target.value)}
          placeholder="Enter the behavioral override directive…"
          style={textareaStyle}
        />

        <div style={{ fontSize: 10, color: "#3A3A6A", marginBottom: 6, fontFamily: "monospace", letterSpacing: 1 }}>REASON</div>
        <textarea
          rows={2}
          value={reason}
          onChange={e => setReason(e.target.value)}
          placeholder="Explain the reason for this override…"
          style={textareaStyle}
        />

        <Button
          onClick={handleSubmit}
          loading={submitting}
          disabled={!directive.trim() || !reason.trim()}
          style={{ background: sys.color }}
        >
          Queue Override →
        </Button>
      </Card>

      <SectionLabel>Pending founder approvals · {entries.length}</SectionLabel>
      {loadingEntries && (
        <div style={{ color: "#6060A0", fontSize: 11 }}>Loading pending corrections…</div>
      )}
      {!loadingEntries && entries.length === 0 && (
        <div style={{ color: "#3A3A6A", fontSize: 11, marginBottom: 16 }}>
          No pending founder corrections.
        </div>
      )}
      {entries.map((entry) => (
        <Card key={entry.id} accent={SYSTEM_MAP[entry.system_id as SystemId]?.color ?? "#6B3FFB"} style={{ marginBottom: 8 }}>
          <div style={{ display: "flex", justifyContent: "space-between", gap: 12, marginBottom: 8 }}>
            <Badge color={SYSTEM_MAP[entry.system_id as SystemId]?.color ?? "#6B3FFB"}>{entry.system_id}</Badge>
            <span style={{ color: "#6060A0", fontSize: 9, fontFamily: "monospace" }}>
              {entry.created_at ? new Date(entry.created_at).toLocaleString("en-KE", { timeZone: "Africa/Nairobi" }) : "PENDING"}
            </span>
          </div>
          <div style={{ color: "#C0C0E0", fontSize: 12, lineHeight: 1.5 }}>{entry.directive}</div>
          {entry.reason && (
            <div style={{ color: "#7070A0", fontSize: 11, marginTop: 8 }}>Reason: {entry.reason}</div>
          )}
          <Button
            onClick={() => void handleApprove(entry.id)}
            loading={approvingId === entry.id}
            disabled={approvingId !== null}
            style={{ marginTop: 12 }}
          >
            Approve correction
          </Button>
        </Card>
      ))}

      <div style={{ fontSize: 9, color: "#2A2A5A", fontFamily: "monospace", lineHeight: 1.8, marginTop: 12 }}>
        Corrections are pending until approved by the founder. Approved corrections influence future prompts only and cannot override security, privacy, safety, authorization or evidence rules.
      </div>
    </div>
  );
}
