import React, { useEffect, useMemo, useState } from "react";
import { createRoot } from "react-dom/client";
import { AnimatePresence, motion } from "framer-motion";
import {
  Activity,
  Bot,
  Check,
  ChevronRight,
  ClipboardCheck,
  Clock3,
  KeyRound,
  ListChecks,
  Play,
  RefreshCcw,
  ShieldCheck,
  TerminalSquare,
  X,
} from "lucide-react";
import "./styles.css";

const API_BASE = import.meta.env.VITE_API_BASE || "/api";

type HealthResponse = {
  status: string;
  service: string;
};

type PolicyDecision = {
  allowed: boolean;
  reason: string;
  required_approval_level: string | null;
};

type WorkerResult = {
  agent: string;
  content: string;
  model_used: string;
};

type OrgResponse = {
  request_id: string;
  final_response: string;
  manager: string;
  workers: WorkerResult[];
  policy_decisions: PolicyDecision[];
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
  message: string;
};

type ActionFormState = {
  action_type: string;
  target: string;
  description: string;
  risk: "low" | "medium" | "high";
};

const defaultActionForm: ActionFormState = {
  action_type: "browser_read",
  target: "agent-org://local-test-page",
  description: "Read the local test page.",
  risk: "low",
};

const formatDate = (value: string) =>
  new Intl.DateTimeFormat(undefined, {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  }).format(new Date(value));

const shortId = (value: string) => value.slice(0, 8);

function readStoredConnection(): ConnectionState {
  return {
    gatewayToken: localStorage.getItem("agent-org.gatewayToken") || "",
    humanToken: sessionStorage.getItem("agent-org.humanToken") || "",
  };
}

function storeConnection(connection: ConnectionState) {
  localStorage.setItem("agent-org.gatewayToken", connection.gatewayToken.trim());
  sessionStorage.setItem("agent-org.humanToken", connection.humanToken.trim());
}

type ApiFetchOptions = RequestInit & {
  includeHumanToken?: boolean;
};

async function apiFetch<T>(path: string, options: ApiFetchOptions = {}, connection?: ConnectionState): Promise<T> {
  const { includeHumanToken = false, ...fetchOptions } = options;
  const headers = new Headers(fetchOptions.headers || {});
  headers.set("Accept", "application/json");
  if (fetchOptions.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (connection?.gatewayToken) {
    headers.set("X-Agent-Org-Token", connection.gatewayToken);
  }
  if (includeHumanToken && connection?.humanToken) {
    headers.set("X-Agent-Org-Human-Token", connection.humanToken);
  }
  const response = await fetch(`${API_BASE}${path}`, { ...fetchOptions, headers });
  const text = await response.text();
  const data = text ? JSON.parse(text) : {};
  if (!response.ok) {
    throw { message: data.detail || response.statusText } satisfies ApiError;
  }
  return data as T;
}

function StatusPill({ status }: { status: string }) {
  const tone = status === "ok" || status === "ready" || status === "executed" ? "good" : status === "proposed" ? "wait" : "muted";
  return <span className={`status-pill ${tone}`}>{status}</span>;
}

function TokenPanel({
  connection,
  setConnection,
  onSave,
}: {
  connection: ConnectionState;
  setConnection: (value: ConnectionState) => void;
  onSave: () => void;
}) {
  return (
    <section className="panel token-panel">
      <div>
        <p className="section-label">Connection</p>
        <h2>Local control tokens</h2>
      </div>
      <div className="token-grid">
        <label>
          Gateway token
          <input
            type="password"
            value={connection.gatewayToken}
            onChange={(event) => setConnection({ ...connection, gatewayToken: event.target.value })}
            placeholder="X-Agent-Org-Token"
          />
        </label>
        <label>
          Human approval token
          <input
            type="password"
            value={connection.humanToken}
            onChange={(event) => setConnection({ ...connection, humanToken: event.target.value })}
            placeholder="X-Agent-Org-Human-Token"
          />
        </label>
      </div>
      <button className="button primary" type="button" onClick={onSave}>
        <KeyRound size={16} />
        Save local tokens
      </button>
    </section>
  );
}

function FlowPanel({ selectedAction }: { selectedAction: ActionRecord | null }) {
  const flow = [
    { icon: TerminalSquare, title: "Human", caption: selectedAction ? "approval surface" : "request surface" },
    { icon: ShieldCheck, title: "org-control", caption: "policy and audit" },
    { icon: Bot, title: "Supervisor", caption: "manager routing" },
    { icon: ClipboardCheck, title: "Action ledger", caption: selectedAction ? selectedAction.status : "ready" },
  ];

  return (
    <section className="panel flow-panel">
      <div className="panel-header">
        <div>
          <p className="section-label">Process</p>
          <h2>Human and system flow</h2>
        </div>
        <Activity size={19} />
      </div>
      <div className="flow-rail">
        {flow.map((item, index) => (
          <React.Fragment key={item.title}>
            <div className="flow-node">
              <span className="node-icon">
                <item.icon size={17} />
              </span>
              <strong>{item.title}</strong>
              <small>{item.caption}</small>
            </div>
            {index < flow.length - 1 && (
              <div className="flow-arrow">
                <ChevronRight size={18} />
              </div>
            )}
          </React.Fragment>
        ))}
      </div>
    </section>
  );
}

function RequestPanel({
  connection,
  onResult,
}: {
  connection: ConnectionState;
  onResult: (response: OrgResponse) => void;
}) {
  const [message, setMessage] = useState("Run a local control-room smoke test.");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit() {
    setBusy(true);
    setError("");
    try {
      const response = await apiFetch<OrgResponse>(
        "/v1/org/request",
        {
          method: "POST",
          body: JSON.stringify({
            message,
            department: "phase0",
            requester: "control_room",
            source: "control_room",
          }),
        },
        connection,
      );
      onResult(response);
    } catch (err) {
      setError((err as ApiError).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel request-panel">
      <div className="panel-header">
        <div>
          <p className="section-label">Command</p>
          <h2>Send an org request</h2>
        </div>
        <TerminalSquare size={19} />
      </div>
      <textarea value={message} onChange={(event) => setMessage(event.target.value)} rows={4} />
      {error && <p className="error-line">{error}</p>}
      <button className="button primary" type="button" onClick={submit} disabled={busy || !message.trim()}>
        <Play size={16} />
        {busy ? "Running" : "Run request"}
      </button>
    </section>
  );
}

function ActionComposer({
  connection,
  onCreated,
}: {
  connection: ConnectionState;
  onCreated: () => void;
}) {
  const [form, setForm] = useState(defaultActionForm);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function propose() {
    setBusy(true);
    setError("");
    try {
      await apiFetch<ActionRecord>(
        "/v1/actions/propose",
        {
          method: "POST",
          body: JSON.stringify({
            ...form,
            proposer: "control_room",
            department: "phase0",
          }),
        },
        connection,
      );
      onCreated();
    } catch (err) {
      setError((err as ApiError).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel composer-panel">
      <div className="panel-header">
        <div>
          <p className="section-label">Action</p>
          <h2>Propose a controlled action</h2>
        </div>
        <ListChecks size={19} />
      </div>
      <div className="form-grid">
        <label>
          Type
          <select
            value={form.action_type}
            onChange={(event) =>
              setForm({
                ...form,
                action_type: event.target.value,
                risk: event.target.value === "browser_read" ? "low" : "medium",
              })
            }
          >
            <option value="browser_read">browser_read</option>
            <option value="message_send">message_send</option>
            <option value="account_create">account_create</option>
            <option value="browser_write">browser_write</option>
          </select>
        </label>
        <label>
          Risk
          <select value={form.risk} onChange={(event) => setForm({ ...form, risk: event.target.value as ActionFormState["risk"] })}>
            <option value="low">low</option>
            <option value="medium">medium</option>
            <option value="high">high</option>
          </select>
        </label>
      </div>
      <label>
        Target
        <input value={form.target} onChange={(event) => setForm({ ...form, target: event.target.value })} />
      </label>
      <label>
        Description
        <textarea value={form.description} onChange={(event) => setForm({ ...form, description: event.target.value })} rows={3} />
      </label>
      {error && <p className="error-line">{error}</p>}
      <button className="button primary" type="button" onClick={propose} disabled={busy}>
        <ClipboardCheck size={16} />
        {busy ? "Proposing" : "Propose action"}
      </button>
    </section>
  );
}

function ActionsPanel({
  actions,
  selectedAction,
  onSelect,
  onApprove,
  onReject,
  onExecute,
  busyActionId,
}: {
  actions: ActionRecord[];
  selectedAction: ActionRecord | null;
  onSelect: (action: ActionRecord) => void;
  onApprove: (action: ActionRecord) => void;
  onReject: (action: ActionRecord) => void;
  onExecute: (action: ActionRecord) => void;
  busyActionId: string;
}) {
  const sorted = useMemo(
    () => [...actions].sort((a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime()),
    [actions],
  );

  return (
    <section className="panel actions-panel">
      <div className="panel-header">
        <div>
          <p className="section-label">Queue</p>
          <h2>Human approval actions</h2>
        </div>
        <span className="counter">{sorted.length}</span>
      </div>
      <div className="action-list">
        {sorted.length === 0 && <div className="empty-state">No actions yet.</div>}
        {sorted.map((action) => (
          <motion.article
            layout
            key={action.action_id}
            className={`action-row ${selectedAction?.action_id === action.action_id ? "selected" : ""}`}
            onClick={() => onSelect(action)}
          >
            <div className="row-top">
              <strong>{shortId(action.action_id)}</strong>
              <StatusPill status={action.status} />
            </div>
            <div className="row-title">{action.action_type}</div>
            <div className="row-target">{action.target}</div>
            <p>{action.description}</p>
            <div className="row-actions" onClick={(event) => event.stopPropagation()}>
              <button className="button small" disabled={busyActionId === action.action_id || action.status !== "proposed"} onClick={() => onApprove(action)}>
                <Check size={15} />
                Approve
              </button>
              <button
                className="button small danger"
                disabled={busyActionId === action.action_id || !["proposed", "approved"].includes(action.status)}
                onClick={() => onReject(action)}
              >
                <X size={15} />
                Deny
              </button>
              <button
                className="button small"
                disabled={busyActionId === action.action_id || action.status !== "approved"}
                onClick={() => onExecute(action)}
              >
                <Play size={15} />
                Execute
              </button>
            </div>
          </motion.article>
        ))}
      </div>
    </section>
  );
}

function DetailPanel({ action, audit }: { action: ActionRecord | null; audit: AuditRecord[] }) {
  return (
    <section className="panel detail-panel">
      <div className="panel-header">
        <div>
          <p className="section-label">Detail</p>
          <h2>{action ? `${action.action_type} ${shortId(action.action_id)}` : "Select an action"}</h2>
        </div>
        <Clock3 size={19} />
      </div>
      {!action ? (
        <div className="empty-state tall">Select an action to inspect status, policy, output, and audit records.</div>
      ) : (
        <>
          <div className="detail-grid">
            <div>
              <span>Status</span>
              <StatusPill status={action.status} />
            </div>
            <div>
              <span>Risk</span>
              <strong>{action.risk}</strong>
            </div>
            <div>
              <span>Updated</span>
              <strong>{formatDate(action.updated_at)}</strong>
            </div>
            <div>
              <span>Policy</span>
              <strong>{action.decision.allowed ? "allowed" : "blocked"}</strong>
            </div>
          </div>
          <div className="reason-box">{action.decision.reason}</div>
          {action.result && (
            <pre className="result-box">{JSON.stringify(action.result, null, 2)}</pre>
          )}
          <div className="audit-list">
            <h3>Audit trail</h3>
            {audit.length === 0 && <div className="empty-state">No audit records loaded.</div>}
            {audit.map((record, index) => (
              <div className="audit-row" key={`${record.timestamp}-${index}`}>
                <span className={`dot ${record.allowed ? "good" : "bad"}`} />
                <div>
                  <strong>{record.event_type}</strong>
                  <p>{record.from_agent} to {record.to_agent}</p>
                  <small>{formatDate(record.timestamp)} - {record.reason}</small>
                </div>
              </div>
            ))}
          </div>
        </>
      )}
    </section>
  );
}

function OrgResultPanel({ result }: { result: OrgResponse | null }) {
  return (
    <section className="panel org-result-panel">
      <div className="panel-header">
        <div>
          <p className="section-label">Supervisor</p>
          <h2>Latest org response</h2>
        </div>
        <Bot size={19} />
      </div>
      {!result ? (
        <div className="empty-state">Run a request to see manager and worker output.</div>
      ) : (
        <div className="org-result">
          <div className="request-id">{result.request_id}</div>
          <p>{result.final_response}</p>
          {result.workers.map((worker) => (
            <div className="worker-card" key={worker.agent}>
              <strong>{worker.agent}</strong>
              <span>{worker.model_used}</span>
              <p>{worker.content}</p>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

function App() {
  const [connection, setConnection] = useState<ConnectionState>(() => readStoredConnection());
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [ready, setReady] = useState<HealthResponse | null>(null);
  const [models, setModels] = useState<string[]>([]);
  const [actions, setActions] = useState<ActionRecord[]>([]);
  const [selectedAction, setSelectedAction] = useState<ActionRecord | null>(null);
  const [audit, setAudit] = useState<AuditRecord[]>([]);
  const [orgResult, setOrgResult] = useState<OrgResponse | null>(null);
  const [busyActionId, setBusyActionId] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  async function refresh() {
    setError("");
    try {
      const [healthData, readyData] = await Promise.all([
        apiFetch<HealthResponse>("/health"),
        apiFetch<HealthResponse>("/ready"),
      ]);
      setHealth(healthData);
      setReady(readyData);
      if (connection.gatewayToken) {
        const modelData = await apiFetch<Array<{ id: string }>>("/v1/models", {}, connection);
        const actionData = await apiFetch<{ actions: ActionRecord[] }>("/v1/actions", {}, connection);
        setModels(modelData.map((model) => model.id));
        setActions(actionData.actions);
        if (selectedAction) {
          const nextSelected = actionData.actions.find((action) => action.action_id === selectedAction.action_id) || null;
          setSelectedAction(nextSelected);
        }
      }
    } catch (err) {
      setError((err as ApiError).message);
    }
  }

  async function refreshAudit(action: ActionRecord | null) {
    if (!action || !connection.gatewayToken) {
      setAudit([]);
      return;
    }
    try {
      const data = await apiFetch<{ records: AuditRecord[] }>(`/v1/audit/${action.request_id}`, {}, connection);
      setAudit(data.records);
    } catch {
      setAudit([]);
    }
  }

  useEffect(() => {
    refresh();
    const timer = window.setInterval(refresh, 12000);
    return () => window.clearInterval(timer);
  }, [connection.gatewayToken]);

  useEffect(() => {
    refreshAudit(selectedAction);
  }, [selectedAction?.action_id, connection.gatewayToken]);

  function saveConnection() {
    storeConnection(connection);
    setNotice("Tokens saved locally.");
    refresh();
  }

  async function approve(action: ActionRecord) {
    setBusyActionId(action.action_id);
    setError("");
    try {
      const approved = await apiFetch<ActionRecord>(
        `/v1/actions/${action.action_id}/approve`,
        { method: "POST", body: JSON.stringify({ actor: "human", reason: "approved in control room" }), includeHumanToken: true },
        connection,
      );
      setNotice(`Approved ${shortId(approved.action_id)}.`);
      if (approved.action_type === "browser_read" && approved.target === "agent-org://local-test-page") {
        await execute(approved, false);
      } else {
        await refresh();
      }
    } catch (err) {
      setError((err as ApiError).message);
    } finally {
      setBusyActionId("");
    }
  }

  async function reject(action: ActionRecord) {
    setBusyActionId(action.action_id);
    setError("");
    try {
      await apiFetch<ActionRecord>(
        `/v1/actions/${action.action_id}/reject`,
        { method: "POST", body: JSON.stringify({ actor: "human", reason: "denied in control room" }) },
        connection,
      );
      setNotice(`Denied ${shortId(action.action_id)}.`);
      await refresh();
    } catch (err) {
      setError((err as ApiError).message);
    } finally {
      setBusyActionId("");
    }
  }

  async function execute(action: ActionRecord, manageBusy = true) {
    if (manageBusy) {
      setBusyActionId(action.action_id);
    }
    setError("");
    try {
      const response = await apiFetch<{ action: ActionRecord; output: Record<string, unknown> | null }>(
        `/v1/actions/${action.action_id}/execute`,
        { method: "POST", body: JSON.stringify({ actor: "control_room" }) },
        connection,
      );
      setNotice(response.output ? `Executed ${shortId(action.action_id)}.` : `Execution blocked for ${shortId(action.action_id)}.`);
      setSelectedAction(response.action);
      await refresh();
      await refreshAudit(response.action);
    } catch (err) {
      setError((err as ApiError).message);
    } finally {
      if (manageBusy) {
        setBusyActionId("");
      }
    }
  }

  const pendingCount = actions.filter((action) => action.status === "proposed").length;
  const executedCount = actions.filter((action) => action.status === "executed").length;

  return (
    <main className="app-shell">
      <header className="topbar">
        <div>
          <h1>Agent Org Control Room</h1>
          <p>Telegram handles quick commands. This room handles dashboards, approvals, and audit review.</p>
        </div>
        <button className="button" type="button" onClick={refresh}>
          <RefreshCcw size={16} />
          Refresh
        </button>
      </header>

      <section className="metrics">
        <div className="metric-card">
          <span>org-control</span>
          <strong>{health?.status || "unknown"}</strong>
        </div>
        <div className="metric-card">
          <span>readiness</span>
          <strong>{ready?.status || "unknown"}</strong>
        </div>
        <div className="metric-card">
          <span>pending actions</span>
          <strong>{pendingCount}</strong>
        </div>
        <div className="metric-card">
          <span>executed actions</span>
          <strong>{executedCount}</strong>
        </div>
      </section>

      <AnimatePresence>
        {notice && (
          <motion.div className="notice" initial={{ opacity: 0, y: -8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}>
            {notice}
            <button type="button" onClick={() => setNotice("")}>Dismiss</button>
          </motion.div>
        )}
        {error && (
          <motion.div className="notice error" initial={{ opacity: 0, y: -8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}>
            {error}
            <button type="button" onClick={() => setError("")}>Dismiss</button>
          </motion.div>
        )}
      </AnimatePresence>

      <section className="main-grid">
        <div className="left-stack">
          <TokenPanel connection={connection} setConnection={setConnection} onSave={saveConnection} />
          <FlowPanel selectedAction={selectedAction} />
          <RequestPanel connection={connection} onResult={setOrgResult} />
          <ActionComposer connection={connection} onCreated={refresh} />
        </div>
        <ActionsPanel
          actions={actions}
          selectedAction={selectedAction}
          onSelect={setSelectedAction}
          onApprove={approve}
          onReject={reject}
          onExecute={execute}
          busyActionId={busyActionId}
        />
        <div className="right-stack">
          <DetailPanel action={selectedAction} audit={audit} />
          <OrgResultPanel result={orgResult} />
          <section className="panel model-panel">
            <p className="section-label">Models</p>
            <h2>Gateway aliases</h2>
            <div className="model-list">
              {models.length === 0 ? <span>Connect tokens to load aliases.</span> : models.map((model) => <span key={model}>{model}</span>)}
            </div>
          </section>
        </div>
      </section>
    </main>
  );
}

createRoot(document.getElementById("root")!).render(<App />);
