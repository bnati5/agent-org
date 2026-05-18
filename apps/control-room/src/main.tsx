import React, { useEffect, useMemo, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Activity,
  Bot,
  Check,
  ClipboardList,
  Eye,
  MessageSquareText,
  Play,
  Plus,
  RefreshCcw,
  Search,
  Send,
  ShieldCheck,
  Wrench,
  X,
} from "lucide-react";
import "./styles.css";

const DEFAULT_API_BASE = "/api";
const API_BASE = resolveApiBase(import.meta.env.VITE_API_BASE);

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
type ActionRisk = "low" | "medium" | "high";
type ActionType = "browser_read" | "browser_write" | "account_create" | "message_send";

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
  risk: ActionRisk;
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

type ChatMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  request_id?: string;
  workers?: WorkerResult[];
};

type ActionExecuteResponse = {
  action: ActionRecord;
  output: Record<string, unknown> | null;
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

type ActionFormState = {
  action_type: ActionType;
  target: string;
  description: string;
  risk: ActionRisk;
};

const emptySystem: SystemState = {
  health: "unknown",
  models: "unknown",
  healthText: "Not checked",
  modelsText: "Not checked",
  modelIds: [],
};

const actionPresets: Array<ActionFormState & { label: string }> = [
  {
    label: "Read local page",
    action_type: "browser_read",
    target: "agent-org://local-test-page",
    description: "Read the local test page.",
    risk: "low",
  },
  {
    label: "Read website",
    action_type: "browser_read",
    target: "https://example.com",
    description: "Read this public page and summarize what matters.",
    risk: "medium",
  },
  {
    label: "Create account draft",
    action_type: "account_create",
    target: "service://example",
    description: "Prepare an account creation action for human review.",
    risk: "medium",
  },
  {
    label: "Send message draft",
    action_type: "message_send",
    target: "contact://review-required",
    description: "Draft a message send action for approval.",
    risk: "high",
  },
];

function resolveApiBase(rawValue: string | undefined) {
  const value = (rawValue || DEFAULT_API_BASE).trim() || DEFAULT_API_BASE;
  if (value.startsWith("/")) {
    return value;
  }

  try {
    const url = new URL(value);
    const hostname = url.hostname.toLowerCase();
    const isLoopback = hostname === "localhost" || hostname === "127.0.0.1" || hostname === "[::1]" || hostname === "::1";
    const isHttp = url.protocol === "http:" || url.protocol === "https:";
    if (isLoopback && isHttp) {
      return url.toString().replace(/\/$/, "");
    }
  } catch {
    return DEFAULT_API_BASE;
  }

  return DEFAULT_API_BASE;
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

function statusText(status: ActionStatus) {
  return status.charAt(0).toUpperCase() + status.slice(1);
}

function safeActionDetails(action: ActionRecord) {
  return {
    action_id: action.action_id,
    request_id: action.request_id,
    created_at: action.created_at,
    updated_at: action.updated_at,
    status: action.status,
    proposer: action.proposer,
    department: action.department,
    action_type: action.action_type,
    target: action.target,
    description: action.description,
    risk: action.risk,
    decision: action.decision,
    payload_keys: Object.keys(action.payload),
    has_result: action.result !== null,
  };
}

async function apiFetch<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const headers = new Headers(options.headers || {});
  headers.set("Accept", "application/json");
  if (options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const response = await fetch(`${API_BASE}${path}`, { ...options, headers });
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
  const hasError = system.health === "error" || system.models === "error";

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

      <div className={`repair-card ${hasError ? "attention" : ""}`}>
        <div className="repair-title">
          <Wrench size={16} />
          <strong>{hasError ? "Repair hints" : "Recovery ready"}</strong>
        </div>
        <p>
          {hasError
            ? "Run these from the repo root, then refresh status."
            : "If status breaks after a restart, use these checks first."}
        </p>
        <code>docker compose ps</code>
        <code>docker compose up -d --build</code>
        <code>powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify.ps1</code>
      </div>
    </section>
  );
}

function TrustedAccessPanel() {
  return (
    <section className="panel trust-panel">
      <div className="panel-header">
        <div>
          <p className="section-label">Access</p>
          <h2>Trusted local mode</h2>
        </div>
        <ShieldCheck size={19} />
      </div>
      <div className="trust-card">
        <strong>No token entry needed</strong>
        <p>The local Control Room proxy adds the required headers inside Docker. Use this page like a normal chat and monitoring app.</p>
      </div>
    </section>
  );
}

function AgentGuidePanel() {
  const guideItems = [
    {
      icon: <ShieldCheck size={16} />,
      name: "org-control",
      detail: "The policy gate. Every UI, Telegram command, and future surface talks here first.",
    },
    {
      icon: <Bot size={16} />,
      name: "executive_manager",
      detail: "Coordinates each request and chooses which worker should respond.",
    },
    {
      icon: <Search size={16} />,
      name: "research_worker",
      detail: "Finds constraints, facts, and missing information for the request.",
    },
    {
      icon: <ClipboardList size={16} />,
      name: "planning_worker",
      detail: "Turns the request into ordered next steps and operator guidance.",
    },
    {
      icon: <MessageSquareText size={16} />,
      name: "Telegram",
      detail: "Quick phone commands. Use Control Room when you need context before approving.",
    },
  ];

  return (
    <section className="panel guide-panel">
      <div className="panel-header">
        <div>
          <p className="section-label">Guide</p>
          <h2>How the agent works</h2>
        </div>
        <Bot size={19} />
      </div>
      <div className="guide-list">
        {guideItems.map((item) => (
          <div className="guide-row" key={item.name}>
            <span>{item.icon}</span>
            <div>
              <strong>{item.name}</strong>
              <p>{item.detail}</p>
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}

function ChatPanel({
  messages,
  onSubmit,
  busy,
}: {
  messages: ChatMessage[];
  onSubmit: (message: string) => void;
  busy: boolean;
}) {
  const [message, setMessage] = useState("Run a simple smoke test and tell me what happened.");

  return (
    <section className="panel chat-panel">
      <div className="panel-header">
        <div>
          <p className="section-label">Chat</p>
          <h2>Talk to the org</h2>
        </div>
        <Send size={19} />
      </div>

      <div className="chat-thread" aria-live="polite">
        {messages.map((item) => (
          <article className={`chat-message ${item.role}`} key={item.id}>
            <div className="chat-bubble">
              <p>{item.content}</p>
              {item.request_id && <span className="chat-request">request {shortId(item.request_id)}</span>}
            </div>
            {item.workers && (
              <div className="chat-workers">
                {item.workers.map((worker) => (
                  <div key={`${item.id}-${worker.agent}`}>
                    <strong>{worker.agent}</strong>
                    <span>{worker.content}</span>
                  </div>
                ))}
              </div>
            )}
          </article>
        ))}
      </div>

      <label>
        Message
        <textarea
          value={message}
          onChange={(event) => setMessage(event.target.value)}
          placeholder="Ask the org what to do next"
          rows={4}
        />
      </label>
      <button className="button primary" type="button" onClick={() => onSubmit(message)} disabled={busy || !message.trim()}>
        <Send size={16} />
        Send message
      </button>
    </section>
  );
}

function CreateActionPanel({
  onSubmit,
  busy,
}: {
  onSubmit: (form: ActionFormState) => void;
  busy: boolean;
}) {
  const [form, setForm] = useState<ActionFormState>(actionPresets[0]);

  return (
    <section className="panel create-panel">
      <div className="panel-header">
        <div>
          <p className="section-label">Create</p>
          <h2>Propose an action</h2>
        </div>
        <Plus size={19} />
      </div>

      <div className="preset-row">
        {actionPresets.map((preset) => (
          <button className="button small" type="button" key={preset.label} onClick={() => setForm(preset)}>
            {preset.label}
          </button>
        ))}
      </div>

      <div className="form-grid">
        <label>
          Action type
          <select
            value={form.action_type}
            onChange={(event) => setForm({ ...form, action_type: event.target.value as ActionType })}
          >
            <option value="browser_read">browser_read</option>
            <option value="browser_write">browser_write</option>
            <option value="account_create">account_create</option>
            <option value="message_send">message_send</option>
          </select>
        </label>
        <label>
          Risk
          <select value={form.risk} onChange={(event) => setForm({ ...form, risk: event.target.value as ActionRisk })}>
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
        <textarea
          value={form.description}
          onChange={(event) => setForm({ ...form, description: event.target.value })}
          rows={3}
        />
      </label>

      <button
        className="button primary"
        type="button"
        onClick={() => onSubmit(form)}
        disabled={busy || !form.target.trim() || !form.description.trim()}
      >
        <Plus size={16} />
        Add to queue
      </button>
    </section>
  );
}

function WorkOverviewPanel({
  actions,
  onSelect,
}: {
  actions: ActionRecord[];
  onSelect: (action: ActionRecord) => void;
}) {
  const counts = useMemo(() => {
    const next: Record<ActionStatus, number> = {
      proposed: 0,
      approved: 0,
      rejected: 0,
      executed: 0,
      blocked: 0,
    };
    for (const action of actions) {
      next[action.status] += 1;
    }
    return next;
  }, [actions]);

  const latest = useMemo(
    () => actions.slice().sort((a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime()).slice(0, 5),
    [actions],
  );

  return (
    <section className="panel work-panel">
      <div className="panel-header">
        <div>
          <p className="section-label">Work</p>
          <h2>What the bot is working on</h2>
        </div>
        <Activity size={19} />
      </div>

      <div className="count-grid">
        {(Object.keys(counts) as ActionStatus[]).map((status) => (
          <div key={status}>
            <strong>{counts[status]}</strong>
            <span>{statusText(status)}</span>
          </div>
        ))}
      </div>

      {latest.length === 0 ? (
        <div className="empty-state">No action work has been recorded yet.</div>
      ) : (
        <div className="compact-list">
          {latest.map((action) => (
            <button className="compact-row" type="button" key={action.action_id} onClick={() => onSelect(action)}>
              <span className={`status-pill ${action.status}`}>{action.status}</span>
              <strong>{action.action_type}</strong>
              <span>{shortId(action.action_id)}</span>
            </button>
          ))}
        </div>
      )}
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
        <div className="empty-state">No pending actions. Use Create to add a test item or send a request from Telegram.</div>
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

function DetailsPanel({
  action,
  onExecute,
  busyActionId,
}: {
  action: ActionRecord | null;
  onExecute: (action: ActionRecord) => void;
  busyActionId: string;
}) {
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
        <div className="empty-state">Use Details on a pending or recent action to inspect the policy decision and request id.</div>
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
          {action.status === "approved" && (
            <button className="button primary" type="button" onClick={() => onExecute(action)} disabled={busyActionId === action.action_id}>
              <Play size={16} />
              Execute approved action
            </button>
          )}
          {action.result && (
            <div className="result-box">
              <strong>Execution result</strong>
              <pre>{JSON.stringify(action.result, null, 2)}</pre>
            </div>
          )}
          <pre>{JSON.stringify(safeActionDetails(action), null, 2)}</pre>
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
  const [system, setSystem] = useState<SystemState>(emptySystem);
  const [actions, setActions] = useState<ActionRecord[]>([]);
  const [selectedAction, setSelectedAction] = useState<ActionRecord | null>(null);
  const [chatMessages, setChatMessages] = useState<ChatMessage[]>([
    {
      id: "welcome",
      role: "assistant",
      content: "I am connected to org-control. Send a message and I will route it through the manager and workers.",
    },
  ]);
  const [auditRequestId, setAuditRequestId] = useState("");
  const [auditRecords, setAuditRecords] = useState<AuditRecord[]>([]);
  const [auditJson, setAuditJson] = useState("");
  const [notice, setNotice] = useState("");
  const [busyStatus, setBusyStatus] = useState(false);
  const [busyActionId, setBusyActionId] = useState("");
  const [busyRequest, setBusyRequest] = useState(false);
  const [busyCreate, setBusyCreate] = useState(false);

  function handleApiError(error: unknown) {
    const apiError = error as ApiError;
    if (apiError.status === 401) {
      setNotice("Trusted proxy rejected the request. Run token setup and rebuild the stack.");
      return;
    }
    setNotice(apiError.message || "Request failed.");
  }

  function selectAction(action: ActionRecord) {
    setSelectedAction(action);
    setAuditRequestId(action.request_id);
    void loadAuditFor(action.request_id, false);
  }

  async function refreshSystem() {
    setBusyStatus(true);

    const next: SystemState = { ...emptySystem };
    try {
      const health = await apiFetch<HealthResponse>("/health");
      next.health = health.status === "ok" ? "ok" : "error";
      next.healthText = `${health.service}: ${health.status}`;
    } catch (error) {
      next.health = "error";
      next.healthText = (error as ApiError).message || "Health check failed";
    }

    try {
      const models = await apiFetch<ModelInfo[]>("/v1/models");
      next.models = "ok";
      next.modelIds = models.map((model) => model.id);
      next.modelsText = `${models.length} aliases loaded`;
    } catch (error) {
      next.models = "error";
      next.modelsText = (error as ApiError).status === 401 ? "Trusted proxy token missing" : "Model check failed";
      handleApiError(error);
    }

    setSystem(next);
    setBusyStatus(false);
  }

  async function refreshActions() {
    try {
      const data = await apiFetch<{ actions: ActionRecord[] }>("/v1/actions");
      setActions(data.actions);
      setSelectedAction((current) => {
        if (!current) {
          return null;
        }
        return data.actions.find((action) => action.action_id === current.action_id) || null;
      });
    } catch (error) {
      handleApiError(error);
    }
  }

  async function submitOrgRequest(message: string) {
    setBusyRequest(true);
    const userMessage = message.trim();
    const userId = crypto.randomUUID();
    setChatMessages((current) => [
      ...current,
      {
        id: userId,
        role: "user",
        content: userMessage,
      },
    ]);
    try {
      const response = await apiFetch<OrgResponse>("/v1/org/request", {
        method: "POST",
        body: JSON.stringify({
          message: userMessage,
          department: "general",
          requester: "user",
          source: "control_room",
        }),
      });
      setChatMessages((current) => [
        ...current,
        {
          id: response.request_id,
          role: "assistant",
          content: response.final_response,
          request_id: response.request_id,
          workers: response.workers,
        },
      ]);
      setAuditRequestId(response.request_id);
      setNotice(`Request ${shortId(response.request_id)} completed.`);
      await refreshActions();
      await loadAuditFor(response.request_id, false);
    } catch (error) {
      handleApiError(error);
    } finally {
      setBusyRequest(false);
    }
  }

  async function proposeAction(form: ActionFormState) {
    setBusyCreate(true);
    try {
      const action = await apiFetch<ActionRecord>("/v1/actions/propose", {
        method: "POST",
        body: JSON.stringify({
          proposer: "control_room",
          department: "phase0",
          action_type: form.action_type,
          target: form.target.trim(),
          description: form.description.trim(),
          risk: form.risk,
        }),
      });
      setSelectedAction(action);
      setAuditRequestId(action.request_id);
      setNotice(`${statusText(action.status)} ${shortId(action.action_id)}.`);
      await refreshActions();
      await loadAuditFor(action.request_id, false);
    } catch (error) {
      handleApiError(error);
    } finally {
      setBusyCreate(false);
    }
  }

  async function approveAction(action: ActionRecord) {
    setBusyActionId(action.action_id);
    try {
      const approved = await apiFetch<ActionRecord>(
        `/v1/actions/${action.action_id}/approve`,
        {
          method: "POST",
          body: JSON.stringify({ actor: "human", reason: "approved in Control Room" }),
        },
      );
      setSelectedAction(approved);
      setAuditRequestId(approved.request_id);
      setNotice(`Approved ${shortId(approved.action_id)}.`);
      await refreshActions();
      await loadAuditFor(approved.request_id, false);
    } catch (error) {
      handleApiError(error);
    } finally {
      setBusyActionId("");
    }
  }

  async function rejectAction(action: ActionRecord) {
    setBusyActionId(action.action_id);
    try {
      const rejected = await apiFetch<ActionRecord>(
        `/v1/actions/${action.action_id}/reject`,
        {
          method: "POST",
          body: JSON.stringify({ actor: "human", reason: "denied in Control Room" }),
        },
      );
      setSelectedAction(rejected);
      setAuditRequestId(rejected.request_id);
      setNotice(`Denied ${shortId(rejected.action_id)}.`);
      await refreshActions();
      await loadAuditFor(rejected.request_id, false);
    } catch (error) {
      handleApiError(error);
    } finally {
      setBusyActionId("");
    }
  }

  async function executeAction(action: ActionRecord) {
    setBusyActionId(action.action_id);
    try {
      const executed = await apiFetch<ActionExecuteResponse>(
        `/v1/actions/${action.action_id}/execute`,
        {
          method: "POST",
          body: JSON.stringify({ actor: "control_room" }),
        },
      );
      setSelectedAction(executed.action);
      setAuditRequestId(executed.action.request_id);
      setNotice(
        executed.output
          ? `Executed ${shortId(executed.action.action_id)}.`
          : `Execution blocked for ${shortId(executed.action.action_id)}.`,
      );
      await refreshActions();
      await loadAuditFor(executed.action.request_id, false);
    } catch (error) {
      handleApiError(error);
    } finally {
      setBusyActionId("");
    }
  }

  async function loadAudit() {
    await loadAuditFor(auditRequestId.trim());
  }

  async function loadAuditFor(requestId: string, showNotice = true) {
    try {
      const data = await apiFetch<{ request_id: string; records: AuditRecord[] }>(`/v1/audit/${requestId}`);
      setAuditRecords(data.records);
      setAuditJson(JSON.stringify(data, null, 2));
      if (showNotice) {
        setNotice(`Loaded ${data.records.length} audit records.`);
      }
    } catch (error) {
      setAuditRecords([]);
      setAuditJson("");
      handleApiError(error);
    }
  }

  useEffect(() => {
    localStorage.removeItem("agent-org.gatewayToken");
    localStorage.removeItem("agent-org.humanToken");
    refreshSystem();
    refreshActions();
  }, []);

  return (
    <main className="app-shell">
      <header className="topbar">
        <div>
          <h1>Agent Org Control Room</h1>
          <p>Operator surface for local status, agent requests, approvals, work tracking, and audit review.</p>
        </div>
        <button className="button" type="button" onClick={() => void Promise.all([refreshSystem(), refreshActions()])}>
          <RefreshCcw size={16} />
          Refresh all
        </button>
      </header>

      {notice && (
        <div className="notice">
          <span>{notice}</span>
          <button type="button" onClick={() => setNotice("")}>Dismiss</button>
        </div>
      )}

      <section className="grid">
        <div className="left-column">
          <TrustedAccessPanel />
          <StatusPanel system={system} onRefresh={refreshSystem} busy={busyStatus} />
          <AgentGuidePanel />
        </div>
        <div className="middle-column">
          <ChatPanel messages={chatMessages} onSubmit={(message) => void submitOrgRequest(message)} busy={busyRequest} />
          <CreateActionPanel onSubmit={(form) => void proposeAction(form)} busy={busyCreate} />
          <ActionsPanel
            actions={actions}
            selectedActionId={selectedAction?.action_id || ""}
            onRefresh={refreshActions}
            onSelect={selectAction}
            onApprove={approveAction}
            onReject={rejectAction}
            busyActionId={busyActionId}
          />
        </div>
        <div className="right-column">
          <WorkOverviewPanel actions={actions} onSelect={selectAction} />
          <DetailsPanel action={selectedAction} onExecute={executeAction} busyActionId={busyActionId} />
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
