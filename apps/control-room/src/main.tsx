import React, { useEffect, useMemo, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Check,
  ClipboardList,
  Eye,
  KeyRound,
  RefreshCcw,
  Search,
  ShieldAlert,
  ShieldCheck,
  Trash2,
  X,
} from "lucide-react";
import "./styles.css";

const API_BASE = import.meta.env.VITE_API_BASE || "/api";
const GATEWAY_TOKEN_KEY = "agent-org.gatewayToken";
const HUMAN_TOKEN_KEY = "agent-org.humanToken";

type HealthResponse = {
  status: string;
  service: string;
};

type ModelInfo = {
  id: string;
};

type PolicyDecision = {
  allowed: boolean;
  reason: string;
  required_approval_level: string | null;
};

type ActionStatus = "proposed" | "approved" | "rejected" | "executed" | "blocked";

type ActionRecord = {
  action_id: string;
  request_id: string;
  created_at: string;
  updated_at: string;
  status: ActionStatus;
  proposer: string;
  department: string;
  action_type: string;
  target: string;
  description: string;
  risk: "low" | "medium" | "high";
  decision: PolicyDecision;
  payload: Record<string, unknown>;
  result: Record<string, unknown> | null;
};

type AuditRecord = {
  request_id: string;
  timestamp: string;
  event_type: string;
  from_agent: string;
  to_agent: string;
  department: string;
  allowed: boolean;
  reason: string;
  message_summary: string;
  model_used: string | null;
  trace_id: string | null;
  metadata: Record<string, unknown>;
};

type ConnectionState = {
  gatewayToken: string;
  humanToken: string;
};

type ApiError = {
  status: number;
  message: string;
};

type SystemState = {
  health: "unknown" | "ok" | "error";
  models: "unknown" | "ok" | "error";
  healthText: string;
  modelsText: string;
  modelIds: string[];
};

const emptySystem: SystemState = {
  health: "unknown",
  models: "unknown",
  healthText: "Not checked",
  modelsText: "Not checked",
  modelIds: [],
};

function readConnection(): ConnectionState {
  return {
    gatewayToken: localStorage.getItem(GATEWAY_TOKEN_KEY) || "",
    humanToken: localStorage.getItem(HUMAN_TOKEN_KEY) || "",
  };
}

function maskToken(value: string) {
  const trimmed = value.trim();
  if (!trimmed) {
    return "not set";
  }
  return `saved, ending ${trimmed.slice(-4)}`;
}

function shortId(value: string) {
  return value.slice(0, 8);
}

function formatDate(value: string) {
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(value));
}

async function apiFetch<T>(
  path: string,
  connection: ConnectionState,
  options: RequestInit & { includeHumanToken?: boolean } = {},
): Promise<T> {
  const { includeHumanToken = false, ...fetchOptions } = options;
  const headers = new Headers(fetchOptions.headers || {});
  headers.set("Accept", "application/json");
  if (fetchOptions.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (connection.gatewayToken.trim()) {
    headers.set("X-Agent-Org-Token", connection.gatewayToken.trim());
  }
  if (includeHumanToken && connection.humanToken.trim()) {
    headers.set("X-Agent-Org-Human-Token", connection.humanToken.trim());
  }

  const response = await fetch(`${API_BASE}${path}`, { ...fetchOptions, headers });
  const text = await response.text();
  const data = text ? JSON.parse(text) : {};
  if (!response.ok) {
    throw {
      status: response.status,
      message: data.detail || response.statusText || "Request failed",
    } satisfies ApiError;
  }
  return data as T;
}

function Dot({ state }: { state: "unknown" | "ok" | "error" }) {
  return <span className={`dot ${state}`} aria-label={state} />;
}

function StatusPanel({
  system,
  onRefresh,
  busy,
}: {
  system: SystemState;
  onRefresh: () => void;
  busy: boolean;
}) {
  return (
    <section className="panel status-panel">
      <div className="panel-header">
        <div>
          <p className="section-label">System</p>
          <h2>org-control status</h2>
        </div>
        <button className="icon-button" type="button" onClick={onRefresh} disabled={busy} aria-label="Refresh system status">
          <RefreshCcw size={17} />
        </button>
      </div>

      <div className="status-row">
        <Dot state={system.health} />
        <div>
          <strong>/health</strong>
          <span>{system.healthText}</span>
        </div>
      </div>
      <div className="status-row">
        <Dot state={system.models} />
        <div>
          <strong>/v1/models</strong>
          <span>{system.modelsText}</span>
        </div>
      </div>

      <div className="alias-list">
        {system.modelIds.length === 0 ? (
          <span>No model aliases loaded.</span>
        ) : (
          system.modelIds.map((model) => <span key={model}>{model}</span>)
        )}
      </div>
    </section>
  );
}

function SettingsPanel({
  connection,
  draft,
  setConnection,
  onSave,
  onClear,
}: {
  connection: ConnectionState;
  draft: ConnectionState;
  setConnection: (next: ConnectionState) => void;
  onSave: () => void;
  onClear: () => void;
}) {
  return (
    <section className="panel settings-panel">
      <div className="panel-header">
        <div>
          <p className="section-label">Settings</p>
          <h2>Runtime tokens</h2>
        </div>
        <KeyRound size={19} />
      </div>

      <div className="token-summary">
        <div>
          <span>Gateway token</span>
          <strong>{maskToken(connection.gatewayToken)}</strong>
        </div>
        <div>
          <span>Human token</span>
          <strong>{maskToken(connection.humanToken)}</strong>
        </div>
      </div>

      <label>
        Gateway token
        <input
          type="password"
          value={draft.gatewayToken}
          onChange={(event) => setConnection({ ...draft, gatewayToken: event.target.value })}
          placeholder={connection.gatewayToken ? "Paste replacement gateway token" : "Paste gateway token"}
          autoComplete="off"
        />
      </label>

      <label>
        Human approval token
        <input
          type="password"
          value={draft.humanToken}
          onChange={(event) => setConnection({ ...draft, humanToken: event.target.value })}
          placeholder={connection.humanToken ? "Paste replacement human token" : "Paste human token"}
          autoComplete="off"
        />
      </label>

      <div className="button-row">
        <button className="button primary" type="button" onClick={onSave}>
          <ShieldCheck size={16} />
          Save tokens
        </button>
        <button className="button" type="button" onClick={onClear}>
          <Trash2 size={16} />
          Clear tokens
        </button>
      </div>
    </section>
  );
}

function ActionsPanel({
  actions,
  selectedActionId,
  onRefresh,
  onSelect,
  onApprove,
  onReject,
  busyActionId,
}: {
  actions: ActionRecord[];
  selectedActionId: string;
  onRefresh: () => void;
  onSelect: (action: ActionRecord) => void;
  onApprove: (action: ActionRecord) => void;
  onReject: (action: ActionRecord) => void;
  busyActionId: string;
}) {
  const pending = useMemo(
    () =>
      actions
        .filter((action) => action.status === "proposed")
        .sort((a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime()),
    [actions],
  );

  return (
    <section className="panel actions-panel">
      <div className="panel-header">
        <div>
          <p className="section-label">Queue</p>
          <h2>Pending actions</h2>
        </div>
        <button className="icon-button" type="button" onClick={onRefresh} aria-label="Refresh pending actions">
          <RefreshCcw size={17} />
        </button>
      </div>

      {pending.length === 0 ? (
        <div className="empty-state">No pending actions.</div>
      ) : (
        <div className="action-list">
          {pending.map((action) => (
            <article className={`action-row ${selectedActionId === action.action_id ? "selected" : ""}`} key={action.action_id}>
              <div className="row-main">
                <strong>{action.action_type}</strong>
                <span>{shortId(action.action_id)}</span>
              </div>
              <p>{action.description}</p>
              <div className="target-line">{action.target}</div>
              <div className="row-actions">
                <button className="button small" type="button" onClick={() => onApprove(action)} disabled={busyActionId === action.action_id}>
                  <Check size={15} />
                  Approve
                </button>
                <button className="button small danger" type="button" onClick={() => onReject(action)} disabled={busyActionId === action.action_id}>
                  <X size={15} />
                  Deny
                </button>
                <button className="button small" type="button" onClick={() => onSelect(action)}>
                  <Eye size={15} />
                  Details
                </button>
              </div>
            </article>
          ))}
        </div>
      )}
    </section>
  );
}

function DetailsPanel({ action }: { action: ActionRecord | null }) {
  return (
    <section className="panel details-panel">
      <div className="panel-header">
        <div>
          <p className="section-label">Details</p>
          <h2>{action ? `${action.action_type} ${shortId(action.action_id)}` : "Select an action"}</h2>
        </div>
        <ClipboardList size={19} />
      </div>

      {!action ? (
        <div className="empty-state">Use Details on a pending action to inspect the policy decision and request id.</div>
      ) : (
        <div className="detail-stack">
          <div className="detail-grid">
            <div>
              <span>Status</span>
              <strong>{action.status}</strong>
            </div>
            <div>
              <span>Risk</span>
              <strong>{action.risk}</strong>
            </div>
            <div>
              <span>Request id</span>
              <strong>{action.request_id}</strong>
            </div>
            <div>
              <span>Updated</span>
              <strong>{formatDate(action.updated_at)}</strong>
            </div>
          </div>
          <div className="reason-box">{action.decision.reason}</div>
          <pre>{JSON.stringify(action, null, 2)}</pre>
        </div>
      )}
    </section>
  );
}

function AuditViewer({
  auditRequestId,
  setAuditRequestId,
  auditRecords,
  auditJson,
  onLoad,
}: {
  auditRequestId: string;
  setAuditRequestId: (value: string) => void;
  auditRecords: AuditRecord[];
  auditJson: string;
  onLoad: () => void;
}) {
  return (
    <section className="panel audit-panel">
      <div className="panel-header">
        <div>
          <p className="section-label">Audit</p>
          <h2>Request audit viewer</h2>
        </div>
        <Search size={19} />
      </div>

      <div className="audit-search">
        <input
          value={auditRequestId}
          onChange={(event) => setAuditRequestId(event.target.value)}
          placeholder="Paste request_id"
          aria-label="Audit request id"
        />
        <button className="button primary" type="button" onClick={onLoad} disabled={!auditRequestId.trim()}>
          Load audit
        </button>
      </div>

      {auditRecords.length > 0 && (
        <div className="timeline">
          {auditRecords.map((record, index) => (
            <div className="timeline-row" key={`${record.timestamp}-${index}`}>
              <Dot state={record.allowed ? "ok" : "error"} />
              <div>
                <strong>{record.event_type}</strong>
                <span>
                  {record.from_agent} to {record.to_agent}
                </span>
                <p>{record.reason}</p>
              </div>
            </div>
          ))}
        </div>
      )}

      <pre className="audit-json">{auditJson || "No audit loaded."}</pre>
    </section>
  );
}

function App() {
  const [connection, setConnection] = useState<ConnectionState>(() => readConnection());
  const [tokenDraft, setTokenDraft] = useState<ConnectionState>({ gatewayToken: "", humanToken: "" });
  const [system, setSystem] = useState<SystemState>(emptySystem);
  const [actions, setActions] = useState<ActionRecord[]>([]);
  const [selectedAction, setSelectedAction] = useState<ActionRecord | null>(null);
  const [auditRequestId, setAuditRequestId] = useState("");
  const [auditRecords, setAuditRecords] = useState<AuditRecord[]>([]);
  const [auditJson, setAuditJson] = useState("");
  const [notice, setNotice] = useState("");
  const [authPrompt, setAuthPrompt] = useState(false);
  const [busyStatus, setBusyStatus] = useState(false);
  const [busyActionId, setBusyActionId] = useState("");

  function handleApiError(error: unknown) {
    const apiError = error as ApiError;
    if (apiError.status === 401) {
      setAuthPrompt(true);
      setNotice("Token rejected. Re-enter the gateway token or human token in Settings.");
      return;
    }
    setNotice(apiError.message || "Request failed.");
  }

  async function refreshSystem() {
    setBusyStatus(true);
    setAuthPrompt(false);

    const next: SystemState = { ...emptySystem };
    try {
      const health = await apiFetch<HealthResponse>("/health", connection);
      next.health = health.status === "ok" ? "ok" : "error";
      next.healthText = `${health.service}: ${health.status}`;
    } catch (error) {
      next.health = "error";
      next.healthText = (error as ApiError).message || "Health check failed";
    }

    try {
      const models = await apiFetch<ModelInfo[]>("/v1/models", connection);
      next.models = "ok";
      next.modelIds = models.map((model) => model.id);
      next.modelsText = `${models.length} aliases loaded`;
    } catch (error) {
      next.models = "error";
      next.modelsText = (error as ApiError).status === 401 ? "Token required" : "Model check failed";
      handleApiError(error);
    }

    setSystem(next);
    setBusyStatus(false);
  }

  async function refreshActions() {
    setAuthPrompt(false);
    try {
      const data = await apiFetch<{ actions: ActionRecord[] }>("/v1/actions", connection);
      setActions(data.actions);
      if (selectedAction) {
        setSelectedAction(data.actions.find((action) => action.action_id === selectedAction.action_id) || null);
      }
    } catch (error) {
      handleApiError(error);
    }
  }

  async function approveAction(action: ActionRecord) {
    setBusyActionId(action.action_id);
    setAuthPrompt(false);
    try {
      const approved = await apiFetch<ActionRecord>(
        `/v1/actions/${action.action_id}/approve`,
        connection,
        {
          method: "POST",
          body: JSON.stringify({ actor: "human", reason: "approved in Control Room" }),
          includeHumanToken: true,
        },
      );
      setSelectedAction(approved);
      setAuditRequestId(approved.request_id);
      setNotice(`Approved ${shortId(approved.action_id)}.`);
      await refreshActions();
    } catch (error) {
      handleApiError(error);
    } finally {
      setBusyActionId("");
    }
  }

  async function rejectAction(action: ActionRecord) {
    setBusyActionId(action.action_id);
    setAuthPrompt(false);
    try {
      const rejected = await apiFetch<ActionRecord>(
        `/v1/actions/${action.action_id}/reject`,
        connection,
        {
          method: "POST",
          body: JSON.stringify({ actor: "human", reason: "denied in Control Room" }),
          includeHumanToken: true,
        },
      );
      setSelectedAction(rejected);
      setAuditRequestId(rejected.request_id);
      setNotice(`Denied ${shortId(rejected.action_id)}.`);
      await refreshActions();
    } catch (error) {
      handleApiError(error);
    } finally {
      setBusyActionId("");
    }
  }

  async function loadAudit() {
    setAuthPrompt(false);
    try {
      const data = await apiFetch<{ request_id: string; records: AuditRecord[] }>(`/v1/audit/${auditRequestId.trim()}`, connection);
      setAuditRecords(data.records);
      setAuditJson(JSON.stringify(data, null, 2));
      setNotice(`Loaded ${data.records.length} audit records.`);
    } catch (error) {
      setAuditRecords([]);
      setAuditJson("");
      handleApiError(error);
    }
  }

  function saveTokens() {
    const nextConnection = {
      gatewayToken: tokenDraft.gatewayToken.trim() || connection.gatewayToken.trim(),
      humanToken: tokenDraft.humanToken.trim() || connection.humanToken.trim(),
    };
    localStorage.setItem(GATEWAY_TOKEN_KEY, nextConnection.gatewayToken);
    localStorage.setItem(HUMAN_TOKEN_KEY, nextConnection.humanToken);
    setConnection(nextConnection);
    setTokenDraft({ gatewayToken: "", humanToken: "" });
    setAuthPrompt(false);
    setNotice("Tokens saved in this browser.");
  }

  function clearTokens() {
    localStorage.removeItem(GATEWAY_TOKEN_KEY);
    localStorage.removeItem(HUMAN_TOKEN_KEY);
    setConnection({ gatewayToken: "", humanToken: "" });
    setTokenDraft({ gatewayToken: "", humanToken: "" });
    setSystem(emptySystem);
    setActions([]);
    setSelectedAction(null);
    setAuditRecords([]);
    setAuditJson("");
    setAuthPrompt(true);
    setNotice("Tokens cleared from this browser.");
  }

  useEffect(() => {
    refreshSystem();
    refreshActions();
  }, []);

  return (
    <main className="app-shell">
      <header className="topbar">
        <div>
          <h1>Agent Org Control Room</h1>
          <p>Functional operator surface for local status, approvals, and audit review.</p>
        </div>
        <button className="button" type="button" onClick={() => void Promise.all([refreshSystem(), refreshActions()])}>
          <RefreshCcw size={16} />
          Refresh all
        </button>
      </header>

      {notice && (
        <div className={`notice ${authPrompt ? "warning" : ""}`}>
          <span>{notice}</span>
          <button type="button" onClick={() => setNotice("")}>Dismiss</button>
        </div>
      )}

      {authPrompt && (
        <div className="notice auth">
          <ShieldAlert size={17} />
          <span>Authentication needs attention. Re-enter tokens in Settings, then save and refresh.</span>
        </div>
      )}

      <section className="grid">
        <div className="left-column">
          <SettingsPanel
            connection={connection}
            draft={tokenDraft}
            setConnection={setTokenDraft}
            onSave={saveTokens}
            onClear={clearTokens}
          />
          <StatusPanel system={system} onRefresh={refreshSystem} busy={busyStatus} />
        </div>
        <ActionsPanel
          actions={actions}
          selectedActionId={selectedAction?.action_id || ""}
          onRefresh={refreshActions}
          onSelect={(action) => {
            setSelectedAction(action);
            setAuditRequestId(action.request_id);
          }}
          onApprove={approveAction}
          onReject={rejectAction}
          busyActionId={busyActionId}
        />
        <div className="right-column">
          <DetailsPanel action={selectedAction} />
          <AuditViewer
            auditRequestId={auditRequestId}
            setAuditRequestId={setAuditRequestId}
            auditRecords={auditRecords}
            auditJson={auditJson}
            onLoad={loadAudit}
          />
        </div>
      </section>
    </main>
  );
}

createRoot(document.getElementById("root")!).render(<App />);
