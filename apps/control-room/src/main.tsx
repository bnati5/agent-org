import React, {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { createRoot } from "react-dom/client";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  Bot,
  Check,
  CheckCircle2,
  ChevronDown,
  ClipboardList,
  Clock3,
  Cpu,
  Eye,
  FileText,
  Hexagon,
  ListChecks,
  MessageSquareText,
  Play,
  Plus,
  Radio,
  RefreshCcw,
  Search,
  Send,
  Settings,
  ShieldCheck,
  Sparkles,
  Wrench,
  X,
  Zap,
} from "lucide-react";
import "./styles.css";

const DEFAULT_API_BASE = "/api";
const API_BASE = resolveApiBase(import.meta.env.VITE_API_BASE);
const ACTIONS_REFRESH_MS = 8000;

type HealthResponse = { status: string; service: string };
type ModelInfo = { id: string };

type PolicyDecision = {
  allowed: boolean;
  reason: string;
  required_approval_level: string | null;
};

type ActionStatus = "proposed" | "approved" | "rejected" | "executed" | "blocked";
type ActionRisk = "low" | "medium" | "high";
type ActionType =
  | "browser_read"
  | "browser_write"
  | "account_create"
  | "message_send";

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

type WorkerResult = { agent: string; content: string; model_used: string };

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
  isError?: boolean;
};

type ActionExecuteResponse = {
  action: ActionRecord;
  output: Record<string, unknown> | null;
};

type ApiError = { status: number; message: string };

type ConnState = "unknown" | "ok" | "error";

type SystemState = {
  health: ConnState;
  models: ConnState;
  healthText: string;
  modelsText: string;
  modelIds: string[];
  lastCheckedAt: string;
};

type ActionFormState = {
  action_type: ActionType;
  target: string;
  description: string;
  risk: ActionRisk;
};

type WorkItemStatus = "running" | "complete" | "error";

type WorkItem = {
  id: string;
  request_id?: string;
  prompt: string;
  status: WorkItemStatus;
  created_at: string;
  final_response?: string;
  manager?: string;
  workers: WorkerResult[];
  auditRecords: AuditRecord[];
  error?: string;
};

type StageState = "waiting" | "active" | "complete" | "blocked";

type Stage = { key: string; label: string; state: StageState; detail: string };

type OutcomeRecord = {
  id: string;
  kind: "request" | "action";
  title: string;
  summary: string;
  status: string;
  timestamp: string;
  request_id?: string;
  detail: string;
  workItem?: WorkItem;
  action?: ActionRecord;
};

type MissionStarter = {
  id: string;
  label: string;
  hint: string;
  prompt: string;
  icon: React.ReactNode;
};

type AgentNode = {
  key: string;
  name: string;
  label: string;
  role: "gate" | "manager" | "research" | "planning" | "audit";
  x: number;
  y: number;
  icon: React.ReactNode;
  detail: string;
};

const AGENT_NODES: AgentNode[] = [
  {
    key: "gate",
    name: "org-control",
    label: "Gate",
    role: "gate",
    x: 18,
    y: 50,
    icon: <ShieldCheck size={12} />,
    detail: "Policy, audit, and execution gateway. Every interface lands here.",
  },
  {
    key: "manager",
    name: "executive_manager",
    label: "Manager",
    role: "manager",
    x: 50,
    y: 28,
    icon: <Bot size={12} />,
    detail: "Routes prompts to workers and returns a final answer.",
  },
  {
    key: "research",
    name: "research_worker",
    label: "Research",
    role: "research",
    x: 82,
    y: 18,
    icon: <Search size={12} />,
    detail: "Checks facts, surfaces constraints and references.",
  },
  {
    key: "planning",
    name: "planning_worker",
    label: "Planning",
    role: "planning",
    x: 82,
    y: 78,
    icon: <ClipboardList size={12} />,
    detail: "Breaks output into ordered next steps and flags risk.",
  },
  {
    key: "audit",
    name: "audit_log",
    label: "Audit",
    role: "audit",
    x: 50,
    y: 78,
    icon: <FileText size={12} />,
    detail: "Records evidence for every request and decision.",
  },
];

const AGENT_LINKS: Array<{ from: string; to: string; delay: number }> = [
  { from: "gate", to: "manager", delay: 0 },
  { from: "manager", to: "research", delay: 1 },
  { from: "manager", to: "planning", delay: 2 },
  { from: "manager", to: "audit", delay: 3 },
  { from: "research", to: "audit", delay: 2 },
  { from: "planning", to: "audit", delay: 3 },
];

const MISSIONS: MissionStarter[] = [
  {
    id: "health",
    label: "System readiness",
    hint: "Fast health and model scan",
    prompt:
      "Check system readiness, explain any problem in plain language, and propose the safest next step.",
    icon: <Activity size={14} />,
  },
  {
    id: "approvals",
    label: "Triage approvals",
    hint: "What needs me, prioritised",
    prompt:
      "Review the current approval queue and tell me what needs my attention first.",
    icon: <ListChecks size={14} />,
  },
  {
    id: "live",
    label: "Now running",
    hint: "Live work summary",
    prompt:
      "Summarize what the bot is working on, what finished recently, and what is blocked.",
    icon: <Radio size={14} />,
  },
  {
    id: "demo",
    label: "Demo action flow",
    hint: "Safe local approval demo",
    prompt:
      "Create a safe local browser read test action so I can approve it from the queue.",
    icon: <Sparkles size={14} />,
  },
  {
    id: "audit",
    label: "Read the audit",
    hint: "Evidence walkthrough",
    prompt:
      "Explain how I should inspect the latest request audit trail and what evidence matters.",
    icon: <FileText size={14} />,
  },
];

const MODIFIERS = [
  "Local only",
  "Draft first",
  "Show evidence",
  "Keep it short",
  "Explain like I am new",
];

const QUICK_PROMPTS = [
  "What is happening right now?",
  "Summarize recent outcomes",
  "What should I look at next?",
  "Run a smoke test",
];

const ACTION_PRESETS: Array<ActionFormState & { label: string; hint: string }> = [
  {
    label: "Read local page",
    hint: "Safe local test",
    action_type: "browser_read",
    target: "agent-org://local-test-page",
    description: "Read the local test page.",
    risk: "low",
  },
  {
    label: "Read website",
    hint: "Needs review",
    action_type: "browser_read",
    target: "https://example.com",
    description: "Read this public page and summarize what matters.",
    risk: "medium",
  },
  {
    label: "Account draft",
    hint: "Draft only",
    action_type: "account_create",
    target: "service://example",
    description: "Prepare an account creation action for human review.",
    risk: "medium",
  },
  {
    label: "Message draft",
    hint: "High risk",
    action_type: "message_send",
    target: "contact://review-required",
    description: "Draft a message send action for approval.",
    risk: "high",
  },
];

const EMPTY_SYSTEM: SystemState = {
  health: "unknown",
  models: "unknown",
  healthText: "Not checked yet",
  modelsText: "Not checked yet",
  modelIds: [],
  lastCheckedAt: "",
};

const itemMotion = {
  hidden: { opacity: 0, y: 10, scale: 0.99 },
  visible: { opacity: 1, y: 0, scale: 1 },
  exit: { opacity: 0, y: -6, scale: 0.99 },
};

/* ----------------------------- helpers ----------------------------- */

function resolveApiBase(rawValue: string | undefined) {
  const value = (rawValue || DEFAULT_API_BASE).trim() || DEFAULT_API_BASE;
  if (value.startsWith("/")) return value;
  try {
    const url = new URL(value);
    const host = url.hostname.toLowerCase();
    const isLoopback =
      host === "localhost" || host === "127.0.0.1" || host === "[::1]" || host === "::1";
    const isHttp = url.protocol === "http:" || url.protocol === "https:";
    if (isLoopback && isHttp) return url.toString().replace(/\/$/, "");
  } catch {
    return DEFAULT_API_BASE;
  }
  return DEFAULT_API_BASE;
}

function shortId(value: string) {
  return value.slice(0, 8);
}

function formatTime(value: string) {
  return new Intl.DateTimeFormat(undefined, {
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(value));
}

function formatDate(value: string) {
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(value));
}

function relativeTime(value: string) {
  const target = new Date(value).getTime();
  const now = Date.now();
  const diff = Math.round((target - now) / 1000);
  const abs = Math.abs(diff);
  if (abs < 60) return diff < 0 ? `${abs}s ago` : `in ${abs}s`;
  if (abs < 3600)
    return diff < 0 ? `${Math.round(abs / 60)}m ago` : `in ${Math.round(abs / 60)}m`;
  if (abs < 86400)
    return diff < 0
      ? `${Math.round(abs / 3600)}h ago`
      : `in ${Math.round(abs / 3600)}h`;
  return formatDate(value);
}

function statusText(status: ActionStatus) {
  return status.charAt(0).toUpperCase() + status.slice(1);
}

function summarizeText(value: string, maxLength = 180) {
  const clean = value.replace(/\s+/g, " ").trim();
  if (clean.length <= maxLength) return clean;
  return `${clean.slice(0, maxLength - 1)}…`;
}

function formatActionResult(result: Record<string, unknown> | null) {
  if (!result) return "";
  const title = typeof result.title === "string" ? result.title : "";
  const text = typeof result.text === "string" ? result.text : "";
  const url = typeof result.url === "string" ? result.url : "";
  const parts = [title, text, url].filter(Boolean);
  if (parts.length > 0) return parts.join("\n");
  return JSON.stringify(result, null, 2);
}

function queueLabel(status: ActionStatus) {
  if (status === "proposed") return "Needs you";
  if (status === "approved") return "Ready";
  if (status === "executed") return "Executed";
  if (status === "rejected") return "Denied";
  if (status === "blocked") return "Blocked";
  return statusText(status);
}

function actionVerb(actionType: string) {
  const labels: Record<string, string> = {
    browser_read: "Read",
    browser_write: "Write",
    account_create: "Create account",
    message_send: "Send message",
  };
  return labels[actionType] || actionType;
}

async function apiFetch<T>(path: string, options: RequestInit = {}): Promise<T> {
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

function countActions(actions: ActionRecord[]): Record<ActionStatus, number> {
  const next: Record<ActionStatus, number> = {
    proposed: 0,
    approved: 0,
    rejected: 0,
    executed: 0,
    blocked: 0,
  };
  for (const action of actions) next[action.status] += 1;
  return next;
}

function deriveRequestStages(item: WorkItem): Stage[] {
  const hasManager =
    Boolean(item.final_response) ||
    Boolean(item.manager) ||
    item.auditRecords.some((r) => r.from_agent.includes("manager"));
  const hasResearch = item.workers.some(
    (w) => w.agent === "research_worker"
  );
  const hasPlanning = item.workers.some(
    (w) => w.agent === "planning_worker"
  );
  const hasAudit = item.auditRecords.length > 0;
  const isError = item.status === "error";

  const stages: Stage[] = [
    {
      key: "intake",
      label: "Intake",
      state: "complete",
      detail: "Request accepted by Control Room.",
    },
    {
      key: "manager",
      label: "Manager",
      state: hasManager
        ? "complete"
        : item.status === "running"
        ? "active"
        : "waiting",
      detail: item.manager || "executive_manager is coordinating.",
    },
    {
      key: "research",
      label: "Research",
      state: hasResearch
        ? "complete"
        : hasManager && item.status === "running"
        ? "active"
        : "waiting",
      detail: hasResearch
        ? "research_worker returned a summary."
        : "Waiting for research_worker.",
    },
    {
      key: "planning",
      label: "Planning",
      state: hasPlanning
        ? "complete"
        : hasResearch && item.status === "running"
        ? "active"
        : "waiting",
      detail: hasPlanning
        ? "planning_worker returned next steps."
        : "Waiting for planning_worker.",
    },
    {
      key: "audit",
      label: "Audit",
      state: hasAudit
        ? "complete"
        : item.status === "complete"
        ? "active"
        : "waiting",
      detail: hasAudit
        ? `${item.auditRecords.length} audit records loaded.`
        : "Audit will load after completion.",
    },
  ];

  if (isError) {
    return stages.map((stage) =>
      stage.state === "active" || stage.state === "waiting"
        ? { ...stage, state: "blocked" }
        : stage
    );
  }
  return stages;
}

function deriveActionStages(action: ActionRecord): Stage[] {
  const proposed = Boolean(action.created_at);
  const approved =
    action.status === "approved" || action.status === "executed";
  const executed = action.status === "executed";
  const blocked = action.status === "blocked" || action.status === "rejected";
  return [
    {
      key: "proposed",
      label: "Proposed",
      state: proposed ? "complete" : "waiting",
      detail: `${action.proposer} proposed this action.`,
    },
    {
      key: "policy",
      label: "Policy",
      state: action.decision.allowed
        ? "complete"
        : blocked
        ? "blocked"
        : "active",
      detail: action.decision.reason,
    },
    {
      key: "approval",
      label: "Approval",
      state: approved
        ? "complete"
        : action.status === "proposed"
        ? "active"
        : blocked
        ? "blocked"
        : "waiting",
      detail:
        action.status === "proposed"
          ? "Waiting for your decision."
          : `Status is ${action.status}.`,
    },
    {
      key: "execution",
      label: "Execution",
      state: executed
        ? "complete"
        : action.status === "approved"
        ? "active"
        : blocked
        ? "blocked"
        : "waiting",
      detail: executed
        ? "Execution result is available."
        : "Runs only after approval.",
    },
    {
      key: "audit",
      label: "Audit",
      state: executed || blocked ? "complete" : "waiting",
      detail: "Audit logs every state change for review.",
    },
  ];
}

function deriveOutcomes(
  workItems: WorkItem[],
  actions: ActionRecord[]
): OutcomeRecord[] {
  const requestOutcomes = workItems
    .filter((item) => item.status !== "running")
    .map((item) => ({
      id: item.id,
      kind: "request" as const,
      title: item.prompt,
      summary: summarizeText(
        item.final_response || item.error || "No final response yet."
      ),
      status: item.status,
      timestamp: item.created_at,
      request_id: item.request_id,
      detail:
        item.final_response ||
        item.error ||
        "This request has not produced a final result.",
      workItem: item,
    }));

  const actionOutcomes = actions
    .filter((action) =>
      ["executed", "approved", "rejected", "blocked"].includes(action.status)
    )
    .map((action) => {
      const resultText = formatActionResult(action.result);
      const detail = resultText || action.decision.reason;
      return {
        id: action.action_id,
        kind: "action" as const,
        title: `${actionVerb(action.action_type)} ${shortId(
          action.action_id
        )}`,
        summary: summarizeText(detail),
        status: action.status,
        timestamp: action.updated_at,
        request_id: action.request_id,
        detail,
        action,
      };
    });

  return [...requestOutcomes, ...actionOutcomes]
    .sort(
      (a, b) =>
        new Date(b.timestamp).getTime() - new Date(a.timestamp).getTime()
    )
    .slice(0, 16);
}

function stageProgress(stages: Stage[]): number {
  if (stages.length === 0) return 0;
  const completed = stages.filter((s) => s.state === "complete").length;
  const active = stages.filter((s) => s.state === "active").length;
  return Math.min(1, (completed + active * 0.5) / stages.length);
}

/* ----------------------------- atoms ----------------------------- */

function StatusDot({ state }: { state: ConnState | "warn" }) {
  return <span className={`dot ${state}`} aria-label={state} />;
}

function Pill({
  tone = "default",
  children,
  live,
}: {
  tone?: "default" | "ok" | "warn" | "err" | "accent" | "attention";
  children: React.ReactNode;
  live?: boolean;
}) {
  return (
    <span className={`pill ${tone === "default" ? "" : tone} ${live ? "live" : ""}`}>
      {!live && tone !== "default" && <span className="dot" />}
      {children}
    </span>
  );
}

function StageIcon({ state }: { state: StageState }) {
  if (state === "complete") return <CheckCircle2 size={14} />;
  if (state === "blocked") return <AlertTriangle size={14} />;
  if (state === "active") return <Radio size={14} />;
  return <Clock3 size={14} />;
}

function StageTrack({ stages }: { stages: Stage[] }) {
  return (
    <div className="stage-track">
      {stages.map((stage) => (
        <div
          key={stage.key}
          className={`stage-cell ${stage.state}`}
          title={`${stage.label}: ${stage.detail}`}
        >
          <span className="stage-icon">
            <StageIcon state={stage.state} />
          </span>
          <span>{stage.label}</span>
        </div>
      ))}
    </div>
  );
}

/* ------------------------- top-level panels ------------------------- */

function Brand({ active }: { active: boolean }) {
  return (
    <div className="brand">
      <div className="brand-mark" aria-hidden="true">
        <Hexagon size={20} strokeWidth={1.6} />
      </div>
      <div className="brand-text">
        <span className="brand-title">Hermes Control</span>
        <span className="brand-subtitle">
          Agent Org · {active ? "active" : "standby"}
        </span>
      </div>
    </div>
  );
}

function TopBar({
  system,
  actionCounts,
  activeWorkCount,
  busy,
  attention,
  onRefresh,
  onToggleTools,
  onFocusComposer,
}: {
  system: SystemState;
  actionCounts: Record<ActionStatus, number>;
  activeWorkCount: number;
  busy: boolean;
  attention: boolean;
  onRefresh: () => void;
  onToggleTools: () => void;
  onFocusComposer: () => void;
}) {
  const systemOk = system.health === "ok" && system.models === "ok";
  const tone = systemOk ? "ok" : system.health === "error" ? "err" : "warn";
  const toneLabel = systemOk ? "Operational" : system.health === "error" ? "Offline" : "Checking";

  return (
    <header className="topbar">
      <Brand active={busy || attention} />
      <div className="topbar-status">
        <Pill tone={tone}>
          <ShieldCheck size={12} />
          {toneLabel}
        </Pill>
        <Pill tone={system.models === "ok" ? "accent" : "warn"}>
          <Cpu size={12} />
          {system.modelIds.length} models
        </Pill>
        <Pill tone={actionCounts.proposed > 0 ? "attention" : "default"}>
          <ListChecks size={12} />
          {actionCounts.proposed} needs you
        </Pill>
        <Pill tone={activeWorkCount > 0 ? "accent" : "default"} live={activeWorkCount > 0}>
          <Activity size={12} />
          {activeWorkCount} running
        </Pill>
      </div>
      <div className="topbar-actions">
        <button className="button ghost" type="button" onClick={onFocusComposer} title="Focus composer">
          <MessageSquareText size={14} />
          Ask <span className="kbd">⌘K</span>
        </button>
        <button
          className="button ghost"
          type="button"
          onClick={onRefresh}
          disabled={busy}
          title="Refresh telemetry"
        >
          <RefreshCcw size={14} />
          Refresh
        </button>
        <button className="button" type="button" onClick={onToggleTools}>
          <Settings size={14} />
          Tools
        </button>
      </div>
    </header>
  );
}

function SystemTelemetry({
  system,
  actionCounts,
  activeWorkCount,
  busy,
}: {
  system: SystemState;
  actionCounts: Record<ActionStatus, number>;
  activeWorkCount: number;
  busy: boolean;
}) {
  const systemOk = system.health === "ok" && system.models === "ok";
  const tiles = [
    {
      tone: systemOk ? "ok" : system.health === "error" ? "err" : "warn",
      icon: <Activity size={16} />,
      label: systemOk ? "System ready" : "Needs attention",
      detail: system.healthText,
      spark: true,
    },
    {
      tone: system.models === "ok" ? "accent" : "warn",
      icon: <Cpu size={16} />,
      label: `${system.modelIds.length || 0} model${system.modelIds.length === 1 ? "" : "s"}`,
      detail: system.modelsText,
      spark: true,
    },
    {
      tone: actionCounts.proposed > 0 ? "warn" : "ok",
      icon: <ListChecks size={16} />,
      label: `${actionCounts.proposed} awaiting decision`,
      detail: `${actionCounts.approved} ready · ${actionCounts.executed} executed`,
      spark: false,
    },
    {
      tone: activeWorkCount > 0 ? "accent" : "ok",
      icon: <Radio size={16} />,
      label: `${activeWorkCount} live request${activeWorkCount === 1 ? "" : "s"}`,
      detail: system.lastCheckedAt
        ? `Checked ${relativeTime(system.lastCheckedAt)}`
        : "Not yet checked",
      spark: false,
    },
  ];

  return (
    <section className="panel">
      <div className="panel-header">
        <div>
          <span className="eyebrow">Telemetry</span>
          <h2>Local stack health</h2>
        </div>
        <Activity size={16} />
      </div>
      <div className="telemetry-stack">
        {tiles.map((tile, idx) => (
          <div key={idx} className={`telemetry-tile ${tile.tone}`}>
            <span className="telemetry-icon">{tile.icon}</span>
            <div className="telemetry-body">
              <strong>{tile.label}</strong>
              <p>{tile.detail}</p>
            </div>
            {tile.spark && (
              <span className="telemetry-spark" aria-hidden="true">
                <span />
                <span />
                <span />
                <span />
                <span />
                <span />
              </span>
            )}
          </div>
        ))}
      </div>
    </section>
  );
}

function AgentMap({
  busy,
  selectedAgent,
  onSelect,
}: {
  busy: boolean;
  selectedAgent: string;
  onSelect: (key: string) => void;
}) {
  const selected =
    AGENT_NODES.find((n) => n.key === selectedAgent) || AGENT_NODES[0];

  return (
    <section className="panel agent-map-panel">
      <div className="panel-header">
        <div>
          <span className="eyebrow">Topology</span>
          <h2>Agent routing</h2>
        </div>
        <Bot size={16} />
      </div>

      <div className="agent-canvas" role="img" aria-label="Agent routing map">
        <svg viewBox="0 0 100 100" preserveAspectRatio="none">
          <defs>
            <linearGradient id="agent-flow" x1="0" x2="1" y1="0" y2="0">
              <stop offset="0%" stopColor="#38e1ff" />
              <stop offset="50%" stopColor="#2cf0c4" />
              <stop offset="100%" stopColor="#b58bff" />
            </linearGradient>
          </defs>
          {AGENT_LINKS.map((link, idx) => {
            const a = AGENT_NODES.find((n) => n.key === link.from);
            const b = AGENT_NODES.find((n) => n.key === link.to);
            if (!a || !b) return null;
            return (
              <g key={`${link.from}-${link.to}-${idx}`}>
                <path
                  className="agent-link"
                  d={`M${a.x} ${a.y} Q ${(a.x + b.x) / 2} ${
                    (a.y + b.y) / 2 + (idx % 2 === 0 ? -12 : 8)
                  } ${b.x} ${b.y}`}
                />
                <path
                  className={`agent-link live delay-${link.delay % 4}`}
                  d={`M${a.x} ${a.y} Q ${(a.x + b.x) / 2} ${
                    (a.y + b.y) / 2 + (idx % 2 === 0 ? -12 : 8)
                  } ${b.x} ${b.y}`}
                />
              </g>
            );
          })}
        </svg>
        {AGENT_NODES.map((node) => (
          <button
            key={node.key}
            type="button"
            onClick={() => onSelect(node.key)}
            className={`agent-node ${node.role} ${
              selectedAgent === node.key ? "selected" : ""
            }`}
            style={{ left: `${node.x}%`, top: `${node.y}%` }}
            title={node.detail}
          >
            <span className="ring">{node.icon}</span>
            <label>{node.label}</label>
          </button>
        ))}
      </div>

      <div className="agent-spotlight">
        <span className="eyebrow">{selected.name}</span>
        <strong>{selected.label}</strong>
        <p>{selected.detail}</p>
      </div>
    </section>
  );
}

function Missions({
  onPick,
  busy,
}: {
  onPick: (prompt: string) => void;
  busy: boolean;
}) {
  return (
    <section className="panel">
      <div className="panel-header">
        <div>
          <span className="eyebrow">Quick missions</span>
          <h2>One-tap prompts</h2>
        </div>
        <Sparkles size={16} />
      </div>
      <div className="missions-grid">
        {MISSIONS.map((mission) => (
          <button
            key={mission.id}
            type="button"
            className="mission-row"
            onClick={() => onPick(mission.prompt)}
            disabled={busy}
          >
            <span className="icon">{mission.icon}</span>
            <div className="body">
              <strong>{mission.label}</strong>
              <span>{mission.hint}</span>
            </div>
            <ArrowRight className="arrow" size={14} />
          </button>
        ))}
      </div>
    </section>
  );
}

const Composer = React.forwardRef<
  HTMLTextAreaElement,
  {
    busy: boolean;
    onSubmit: (text: string) => void;
    modifiers: string[];
    onToggleModifier: (mod: string) => void;
  }
>(function Composer({ busy, onSubmit, modifiers, onToggleModifier }, ref) {
  const [text, setText] = useState(
    "Run a simple smoke test and tell me what happened."
  );
  const [focused, setFocused] = useState(false);

  function composed(value = text) {
    const base = value.trim();
    const mods =
      modifiers.length > 0
        ? ` Operator preferences: ${modifiers.join(", ")}.`
        : "";
    return `${base}${mods}`;
  }

  function send(value = text) {
    const next = composed(value);
    if (!next || busy) return;
    onSubmit(next);
    setText("");
  }

  return (
    <section className={`composer-panel ${busy ? "busy" : ""}`}>
      <div className="composer-glow" aria-hidden="true" />
      <div className="composer-head">
        <div className="composer-title">
          <span className="eyebrow">Operator console</span>
          <h2>Talk to Hermes</h2>
          <p>
            Type a mission. Hermes routes through the gateway, runs the manager and
            workers, and only stops you when a decision actually needs human input.
          </p>
        </div>
        <Pill tone={busy ? "accent" : "default"} live={busy}>
          {busy ? "Working" : "Standby"}
        </Pill>
      </div>

      <div className="composer-body">
        <div className={`composer-input ${focused ? "focused" : ""}`}>
          <textarea
            ref={ref}
            value={text}
            onChange={(event) => setText(event.target.value)}
            onFocus={() => setFocused(true)}
            onBlur={() => setFocused(false)}
            placeholder="Ask Hermes anything. Example: triage the approval queue and tell me what is risky."
            rows={3}
            onKeyDown={(event) => {
              if (
                event.key === "Enter" &&
                (event.metaKey || event.ctrlKey)
              ) {
                event.preventDefault();
                send();
              }
            }}
            aria-label="Ask Hermes"
          />
          <div className="composer-toolbar">
            <div className="composer-modifiers" aria-label="Preferences">
              {MODIFIERS.map((mod) => (
                <button
                  key={mod}
                  type="button"
                  className={`modifier-chip ${modifiers.includes(mod) ? "selected" : ""}`}
                  onClick={() => onToggleModifier(mod)}
                  disabled={busy}
                >
                  <Sparkles size={11} />
                  {mod}
                </button>
              ))}
            </div>
            <div className="composer-send">
              <span className="composer-hint">
                <span className="kbd">⌘</span>
                <span className="kbd">↵</span>
                to send
              </span>
              <button
                className="button primary"
                type="button"
                onClick={() => send()}
                disabled={busy || !text.trim()}
              >
                <Send size={14} />
                {busy ? "Working" : "Send"}
              </button>
            </div>
          </div>
        </div>

        <div className="quick-prompts" aria-label="Quick prompts">
          {QUICK_PROMPTS.map((prompt) => (
            <button
              key={prompt}
              type="button"
              onClick={() => send(prompt)}
              disabled={busy}
            >
              {prompt}
            </button>
          ))}
        </div>
      </div>
    </section>
  );
});

function LiveStage({
  workItem,
  busy,
}: {
  workItem: WorkItem | null;
  busy: boolean;
}) {
  if (!workItem) {
    return (
      <section className="panel live-stage-panel">
        <div className="panel-header">
          <div>
            <span className="eyebrow">Live progress</span>
            <h2>Nothing in flight</h2>
          </div>
          <Radio size={16} />
        </div>
        <div className="empty-state compact">
          Send a mission above to see the gateway, manager, workers, and audit
          steps light up in real time.
        </div>
      </section>
    );
  }

  const stages = deriveRequestStages(workItem);
  const progress = stageProgress(stages);
  const isError = workItem.status === "error";
  const isActive = workItem.status === "running" || busy;

  return (
    <section className={`panel live-stage-panel ${isActive ? "active" : ""}`}>
      <div className="live-progress-head">
        <div>
          <span className="eyebrow">Live progress</span>
          <h2>{summarizeText(workItem.prompt, 90)}</h2>
          <p>
            {workItem.request_id
              ? `Request ${shortId(workItem.request_id)}`
              : "Awaiting gateway acknowledgement"}
            {workItem.manager ? ` · routed by ${workItem.manager}` : ""}
          </p>
        </div>
        <Pill
          tone={
            isError ? "err" : workItem.status === "complete" ? "ok" : "accent"
          }
          live={isActive}
        >
          {workItem.status}
        </Pill>
      </div>
      <div className="progress-rail">
        <div
          className={`progress-fill ${isError ? "error" : ""}`}
          style={{ width: `${Math.round(progress * 100)}%` }}
        />
      </div>
      <StageTrack stages={stages} />
    </section>
  );
}

function ConversationFeed({ messages }: { messages: ChatMessage[] }) {
  const ref = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (ref.current) ref.current.scrollTop = ref.current.scrollHeight;
  }, [messages.length]);

  return (
    <section className="panel">
      <div className="panel-header">
        <div>
          <span className="eyebrow">Conversation</span>
          <h2>Manager replies</h2>
        </div>
        <MessageSquareText size={16} />
      </div>
      <div className="chat-feed" ref={ref} aria-live="polite">
        <AnimatePresence initial={false}>
          {messages.slice(-12).map((message) => (
            <motion.article
              key={message.id}
              className={`chat-message ${message.role}`}
              variants={itemMotion}
              initial="hidden"
              animate="visible"
              exit="exit"
            >
              <div className="chat-bubble">
                <p>{message.content}</p>
                {message.request_id && (
                  <span className="meta">
                    request {shortId(message.request_id)}
                  </span>
                )}
              </div>
              {message.workers && message.workers.length > 0 && (
                <div className="worker-strip">
                  {message.workers.map((worker) => (
                    <span key={`${message.id}-${worker.agent}`}>
                      <Bot size={11} />
                      {worker.agent.replace("_", " ")}
                    </span>
                  ))}
                </div>
              )}
            </motion.article>
          ))}
        </AnimatePresence>
      </div>
    </section>
  );
}

function ApprovalsPanel({
  actions,
  selectedActionId,
  busyActionId,
  filter,
  onChangeFilter,
  onRefresh,
  onSelect,
  onApprove,
  onReject,
  onExecute,
}: {
  actions: ActionRecord[];
  selectedActionId: string;
  busyActionId: string;
  filter: "needs_you" | "ready" | "all";
  onChangeFilter: (next: "needs_you" | "ready" | "all") => void;
  onRefresh: () => void;
  onSelect: (action: ActionRecord) => void;
  onApprove: (action: ActionRecord) => void;
  onReject: (action: ActionRecord) => void;
  onExecute: (action: ActionRecord) => void;
}) {
  const counts = useMemo(() => countActions(actions), [actions]);
  const filtered = useMemo(() => {
    const sorted = actions
      .slice()
      .sort(
        (a, b) =>
          new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime()
      );
    if (filter === "needs_you")
      return sorted.filter((a) => a.status === "proposed");
    if (filter === "ready") return sorted.filter((a) => a.status === "approved");
    return sorted;
  }, [actions, filter]);

  return (
    <section
      className={`panel approvals-panel ${counts.proposed > 0 ? "attention" : ""}`}
    >
      <div className="panel-header">
        <div>
          <span className="eyebrow">Approvals</span>
          <h2>Decisions waiting on you</h2>
        </div>
        <button
          className="icon-button"
          type="button"
          onClick={onRefresh}
          aria-label="Refresh actions"
        >
          <RefreshCcw size={14} />
        </button>
      </div>

      <div className="approvals-counts">
        <div className={counts.proposed > 0 ? "attention" : ""}>
          <strong>{counts.proposed}</strong>
          <span>Proposed</span>
        </div>
        <div>
          <strong>{counts.approved}</strong>
          <span>Approved</span>
        </div>
        <div>
          <strong>{counts.executed}</strong>
          <span>Executed</span>
        </div>
      </div>

      <div className="segmented">
        <button
          className={filter === "needs_you" ? "active" : ""}
          type="button"
          onClick={() => onChangeFilter("needs_you")}
        >
          Needs you<span>{counts.proposed}</span>
        </button>
        <button
          className={filter === "ready" ? "active" : ""}
          type="button"
          onClick={() => onChangeFilter("ready")}
        >
          Ready<span>{counts.approved}</span>
        </button>
        <button
          className={filter === "all" ? "active" : ""}
          type="button"
          onClick={() => onChangeFilter("all")}
        >
          All<span>{actions.length}</span>
        </button>
      </div>

      {filtered.length === 0 ? (
        <div className="empty-state compact">
          {filter === "needs_you"
            ? "Nothing is waiting on your decision."
            : filter === "ready"
            ? "No actions are queued to execute."
            : "No actions yet. Use the action composer in Tools to add one."}
        </div>
      ) : (
        <div className="approvals-list" style={{ display: "grid", gap: 8 }}>
          <AnimatePresence initial={false}>
            {filtered.map((action) => {
              const isBusy = busyActionId === action.action_id;
              const toneClass =
                action.risk === "high"
                  ? "high"
                  : action.status === "proposed"
                  ? "attention"
                  : "";
              return (
                <motion.article
                  key={action.action_id}
                  className={`approval-card ${toneClass} ${
                    selectedActionId === action.action_id ? "selected" : ""
                  }`}
                  variants={itemMotion}
                  initial="hidden"
                  animate="visible"
                  exit="exit"
                  layout
                >
                  <div className="approval-head">
                    <button
                      type="button"
                      className="title"
                      onClick={() => onSelect(action)}
                      style={{
                        border: 0,
                        background: "transparent",
                        padding: 0,
                        textAlign: "left",
                        color: "inherit",
                        cursor: "pointer",
                      }}
                    >
                      <strong>{actionVerb(action.action_type)}</strong>
                      <span className="approval-target">{action.target}</span>
                    </button>
                    <div style={{ display: "grid", gap: 4, justifyItems: "end" }}>
                      <span className={`status-pill ${action.status}`}>
                        {queueLabel(action.status)}
                      </span>
                      <span className={`risk-badge ${action.risk}`}>
                        {action.risk}
                      </span>
                    </div>
                  </div>
                  <p className="approval-description">{action.description}</p>
                  <div className="approval-meta">
                    <span>{action.proposer}</span>
                    <span className="sep" />
                    <span>
                      {action.decision.required_approval_level || "standard approval"}
                    </span>
                    <span className="sep" />
                    <span className="mono">{shortId(action.action_id)}</span>
                    <span className="sep" />
                    <span>{relativeTime(action.updated_at)}</span>
                  </div>
                  <span className="approval-reason">{action.decision.reason}</span>
                  <div className="approval-actions">
                    {action.status === "proposed" && (
                      <>
                        <button
                          type="button"
                          className="button small primary"
                          onClick={() => onApprove(action)}
                          disabled={isBusy}
                        >
                          <Check size={13} />
                          Approve
                        </button>
                        <button
                          type="button"
                          className="button small danger"
                          onClick={() => onReject(action)}
                          disabled={isBusy}
                        >
                          <X size={13} />
                          Deny
                        </button>
                      </>
                    )}
                    {action.status === "approved" && (
                      <button
                        type="button"
                        className="button small ok"
                        onClick={() => onExecute(action)}
                        disabled={isBusy}
                      >
                        <Play size={13} />
                        Execute
                      </button>
                    )}
                    <button
                      type="button"
                      className="button small ghost"
                      onClick={() => onSelect(action)}
                    >
                      <Eye size={13} />
                      Details
                    </button>
                  </div>
                </motion.article>
              );
            })}
          </AnimatePresence>
        </div>
      )}
    </section>
  );
}

function OutcomesPanel({
  outcomes,
  selectedOutcomeId,
  onSelect,
}: {
  outcomes: OutcomeRecord[];
  selectedOutcomeId: string;
  onSelect: (outcome: OutcomeRecord) => void;
}) {
  return (
    <section className="panel outcomes-panel">
      <div className="panel-header">
        <div>
          <span className="eyebrow">Outcomes</span>
          <h2>What finished</h2>
        </div>
        <ClipboardList size={16} />
      </div>
      {outcomes.length === 0 ? (
        <div className="empty-state compact">
          Completed requests and resolved actions will show up here.
        </div>
      ) : (
        <AnimatePresence initial={false}>
          {outcomes.map((outcome) => (
            <motion.button
              key={outcome.id}
              type="button"
              className={`outcome-row ${outcome.status} ${
                selectedOutcomeId === outcome.id ? "selected" : ""
              }`}
              onClick={() => onSelect(outcome)}
              variants={itemMotion}
              initial="hidden"
              animate="visible"
              exit="exit"
              layout
            >
              <span className="icon">
                {outcome.kind === "request" ? (
                  <MessageSquareText size={13} />
                ) : (
                  <Wrench size={13} />
                )}
              </span>
              <div className="body">
                <strong>{summarizeText(outcome.title, 64)}</strong>
                <p>{outcome.summary}</p>
              </div>
              <time>{formatTime(outcome.timestamp)}</time>
            </motion.button>
          ))}
        </AnimatePresence>
      )}
    </section>
  );
}

function AuditDrawer({
  open,
  onToggle,
  auditRequestId,
  setAuditRequestId,
  auditRecords,
  auditJson,
  onLoad,
  selectedAuditIndex,
  setSelectedAuditIndex,
}: {
  open: boolean;
  onToggle: () => void;
  auditRequestId: string;
  setAuditRequestId: (value: string) => void;
  auditRecords: AuditRecord[];
  auditJson: string;
  onLoad: () => void;
  selectedAuditIndex: number;
  setSelectedAuditIndex: (idx: number) => void;
}) {
  const selectedAudit =
    auditRecords[selectedAuditIndex] || auditRecords[0] || null;

  return (
    <div className={`drawer ${open ? "open" : ""}`}>
      <button
        className="drawer-head"
        type="button"
        onClick={onToggle}
        style={{ width: "100%", border: 0 }}
      >
        <span className="lead">
          <Search size={14} />
          Audit timeline
        </span>
        <div>
          <h3>Inspect request evidence</h3>
          <p>
            Load a request id to see every audited handoff, policy decision, and
            model use.
          </p>
        </div>
        <ChevronDown
          size={16}
          style={{
            color: "var(--ink-2)",
            transform: open ? "rotate(180deg)" : "none",
            transition: "transform 200ms var(--ease)",
          }}
        />
      </button>
      <div className="drawer-body">
        <div className="audit-grid">
          <div style={{ display: "grid", gap: 10 }}>
            <span className="eyebrow">Lookup</span>
            <div className="audit-search">
              <input
                value={auditRequestId}
                onChange={(event) => setAuditRequestId(event.target.value)}
                placeholder="Paste request_id"
                aria-label="Audit request id"
              />
              <button
                type="button"
                className="button primary"
                onClick={onLoad}
                disabled={!auditRequestId.trim()}
              >
                Load
              </button>
            </div>
            {selectedAudit ? (
              <div className="evidence-card">
                <span className="eyebrow">Evidence</span>
                <strong>{selectedAudit.event_type}</strong>
                <p>
                  {selectedAudit.message_summary || selectedAudit.reason}
                </p>
                <div className="evidence-grid">
                  <span>from {selectedAudit.from_agent}</span>
                  <span>to {selectedAudit.to_agent}</span>
                  <span>{selectedAudit.allowed ? "allowed" : "blocked"}</span>
                  <span>{formatTime(selectedAudit.timestamp)}</span>
                  {selectedAudit.model_used && (
                    <span>model {selectedAudit.model_used}</span>
                  )}
                </div>
              </div>
            ) : (
              <div className="empty-state compact">
                No audit loaded. Paste a request id above.
              </div>
            )}
          </div>

          <div style={{ display: "grid", gap: 10 }}>
            <span className="eyebrow">Timeline</span>
            {auditRecords.length === 0 ? (
              <div className="empty-state compact">
                Audit records will list here once a request id is loaded.
              </div>
            ) : (
              <div className="timeline">
                {auditRecords.map((record, index) => (
                  <button
                    key={`${record.timestamp}-${index}`}
                    type="button"
                    className={`timeline-row ${
                      selectedAuditIndex === index ? "selected" : ""
                    }`}
                    onClick={() => setSelectedAuditIndex(index)}
                  >
                    <StatusDot state={record.allowed ? "ok" : "error"} />
                    <div className="body">
                      <strong>{record.event_type}</strong>
                      <span>
                        {record.from_agent} → {record.to_agent}
                      </span>
                      <p>{record.message_summary || record.reason}</p>
                    </div>
                    <time>{formatTime(record.timestamp)}</time>
                  </button>
                ))}
              </div>
            )}
          </div>

          <div style={{ display: "grid", gap: 10 }}>
            <span className="eyebrow">Raw response</span>
            <pre className="audit-json">{auditJson || "No audit loaded."}</pre>
          </div>
        </div>
      </div>
    </div>
  );
}

function ActionDrawer({
  open,
  onToggle,
  selectedAction,
  busyActionId,
  busyCreate,
  onExecute,
  onProposeAction,
}: {
  open: boolean;
  onToggle: () => void;
  selectedAction: ActionRecord | null;
  busyActionId: string;
  busyCreate: boolean;
  onExecute: (action: ActionRecord) => void;
  onProposeAction: (form: ActionFormState) => void;
}) {
  const [form, setForm] = useState<ActionFormState>(ACTION_PRESETS[0]);

  return (
    <div className={`drawer ${open ? "open" : ""}`}>
      <button
        className="drawer-head"
        type="button"
        onClick={onToggle}
        style={{ width: "100%", border: 0 }}
      >
        <span className="lead">
          <Plus size={14} />
          Action composer
        </span>
        <div>
          <h3>Add an action to the queue</h3>
          <p>
            Drafts land as proposals. Policy decides the risk and human approval
            still gates execution.
          </p>
        </div>
        <ChevronDown
          size={16}
          style={{
            color: "var(--ink-2)",
            transform: open ? "rotate(180deg)" : "none",
            transition: "transform 200ms var(--ease)",
          }}
        />
      </button>
      <div className="drawer-body">
        <div className="audit-grid">
          <div className="compose-action">
            <span className="eyebrow">Presets</span>
            <div className="preset-grid">
              {ACTION_PRESETS.map((preset) => (
                <button
                  key={preset.label}
                  type="button"
                  className="preset-card"
                  onClick={() => setForm(preset)}
                >
                  <strong>{preset.label}</strong>
                  <span>{preset.hint}</span>
                </button>
              ))}
            </div>
            <div className="form-grid">
              <label>
                Action
                <select
                  value={form.action_type}
                  onChange={(event) =>
                    setForm({
                      ...form,
                      action_type: event.target.value as ActionType,
                    })
                  }
                >
                  <option value="browser_read">browser_read</option>
                  <option value="browser_write">browser_write</option>
                  <option value="account_create">account_create</option>
                  <option value="message_send">message_send</option>
                </select>
              </label>
              <label>
                Risk
                <select
                  value={form.risk}
                  onChange={(event) =>
                    setForm({ ...form, risk: event.target.value as ActionRisk })
                  }
                >
                  <option value="low">low</option>
                  <option value="medium">medium</option>
                  <option value="high">high</option>
                </select>
              </label>
            </div>
            <label>
              Target
              <input
                value={form.target}
                onChange={(event) =>
                  setForm({ ...form, target: event.target.value })
                }
              />
            </label>
            <label>
              Description
              <textarea
                value={form.description}
                onChange={(event) =>
                  setForm({ ...form, description: event.target.value })
                }
                rows={3}
              />
            </label>
            <button
              type="button"
              className="button primary"
              onClick={() => onProposeAction(form)}
              disabled={
                busyCreate || !form.target.trim() || !form.description.trim()
              }
            >
              <Plus size={14} />
              Add to queue
            </button>
          </div>

          <div style={{ display: "grid", gap: 10 }}>
            <span className="eyebrow">Selected action</span>
            {selectedAction ? (
              <div className="panel" style={{ background: "var(--bg-2)" }}>
                <div className="panel-header">
                  <div>
                    <span className="eyebrow">
                      {actionVerb(selectedAction.action_type)}
                    </span>
                    <h2 className="mono" style={{ fontSize: 14 }}>
                      {shortId(selectedAction.action_id)}
                    </h2>
                  </div>
                  <span className={`risk-badge ${selectedAction.risk}`}>
                    risk {selectedAction.risk}
                  </span>
                </div>
                <StageTrack stages={deriveActionStages(selectedAction)} />
                <div
                  style={{
                    display: "grid",
                    gridTemplateColumns: "1fr 1fr",
                    gap: 10,
                    marginTop: 12,
                  }}
                >
                  <div>
                    <span className="eyebrow">Status</span>
                    <strong style={{ color: "var(--ink-0)" }}>
                      {selectedAction.status}
                    </strong>
                  </div>
                  <div>
                    <span className="eyebrow">Updated</span>
                    <strong style={{ color: "var(--ink-0)" }}>
                      {formatDate(selectedAction.updated_at)}
                    </strong>
                  </div>
                  <div style={{ gridColumn: "1 / -1" }}>
                    <span className="eyebrow">Reason</span>
                    <p style={{ color: "var(--ink-2)", margin: "4px 0 0" }}>
                      {selectedAction.decision.reason}
                    </p>
                  </div>
                </div>
                {selectedAction.status === "approved" && (
                  <button
                    type="button"
                    className="button primary"
                    style={{ marginTop: 12 }}
                    onClick={() => onExecute(selectedAction)}
                    disabled={busyActionId === selectedAction.action_id}
                  >
                    <Play size={14} />
                    Execute approved action
                  </button>
                )}
                {selectedAction.result && (
                  <pre className="audit-json" style={{ marginTop: 12 }}>
                    {JSON.stringify(selectedAction.result, null, 2)}
                  </pre>
                )}
              </div>
            ) : (
              <div className="empty-state compact">
                Select an action from the approvals queue to see its policy
                decision and execution result.
              </div>
            )}
          </div>

          <div style={{ display: "grid", gap: 10 }}>
            <span className="eyebrow">Phase rules</span>
            <div className="evidence-card">
              <strong>Approval policy</strong>
              <p>
                Phase 0 keeps anything risky behind explicit human approval. The
                gateway and policy reasoner decide allow vs block, and the audit
                log records every state change. Money actions, public posts,
                and irreversible deletes stay behind approval until the workflow
                is promoted.
              </p>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

/* ----------------------------- app ----------------------------- */

function App() {
  const [system, setSystem] = useState<SystemState>(EMPTY_SYSTEM);
  const [actions, setActions] = useState<ActionRecord[]>([]);
  const [selectedAction, setSelectedAction] = useState<ActionRecord | null>(null);
  const [selectedWorkId, setSelectedWorkId] = useState("");
  const [selectedOutcomeId, setSelectedOutcomeId] = useState("");
  const [workItems, setWorkItems] = useState<WorkItem[]>([]);
  const [chatMessages, setChatMessages] = useState<ChatMessage[]>([
    {
      id: "welcome",
      role: "assistant",
      content:
        "I am Hermes — the local operator console for agent-org. Send me a mission and I will route it through the gateway, run the manager and workers, and only break for a human decision when policy needs one.",
    },
  ]);
  const [modifiers, setModifiers] = useState<string[]>([
    "Local only",
    "Show evidence",
  ]);
  const [filter, setFilter] = useState<"needs_you" | "ready" | "all">("needs_you");
  const [auditRequestId, setAuditRequestId] = useState("");
  const [auditRecords, setAuditRecords] = useState<AuditRecord[]>([]);
  const [auditJson, setAuditJson] = useState("");
  const [selectedAuditIndex, setSelectedAuditIndex] = useState(0);
  const [auditDrawerOpen, setAuditDrawerOpen] = useState(false);
  const [actionDrawerOpen, setActionDrawerOpen] = useState(false);
  const [notice, setNotice] = useState("");
  const [busyStatus, setBusyStatus] = useState(false);
  const [busyActionId, setBusyActionId] = useState("");
  const [busyRequest, setBusyRequest] = useState(false);
  const [busyCreate, setBusyCreate] = useState(false);
  const [selectedAgentKey, setSelectedAgentKey] = useState("manager");
  const composerRef = useRef<HTMLTextAreaElement | null>(null);

  const actionCounts = useMemo(() => countActions(actions), [actions]);
  const selectedWorkItem = useMemo(
    () => workItems.find((item) => item.id === selectedWorkId) || null,
    [selectedWorkId, workItems]
  );
  const outcomes = useMemo(
    () => deriveOutcomes(workItems, actions),
    [workItems, actions]
  );
  const activeWorkCount = workItems.filter(
    (item) => item.status === "running"
  ).length;
  const hasSystemError = system.health === "error" || system.models === "error";
  const hasPendingApproval = actionCounts.proposed > 0;
  const busy =
    busyRequest ||
    busyStatus ||
    busyCreate ||
    Boolean(busyActionId) ||
    activeWorkCount > 0;
  const attention = hasPendingApproval || hasSystemError;
  const liveWorkItem =
    workItems.find((item) => item.status === "running") ||
    workItems.find((item) => item.id === selectedWorkId) ||
    workItems[0] ||
    null;

  const handleApiError = useCallback((error: unknown) => {
    const apiError = error as ApiError;
    if (apiError.status === 401) {
      setNotice(
        "Trusted proxy rejected the request. Run token setup and rebuild the stack."
      );
      return;
    }
    setNotice(apiError.message || "Request failed.");
  }, []);

  const loadAuditFor = useCallback(
    async (requestId: string, showNotice = true): Promise<AuditRecord[]> => {
      try {
        const data = await apiFetch<{
          request_id: string;
          records: AuditRecord[];
        }>(`/audit/${requestId}`);
        setAuditRecords(data.records);
        setAuditJson(JSON.stringify(data, null, 2));
        setSelectedAuditIndex(0);
        setWorkItems((current) =>
          current.map((item) =>
            item.request_id === requestId
              ? { ...item, auditRecords: data.records }
              : item
          )
        );
        if (showNotice)
          setNotice(`Loaded ${data.records.length} audit records.`);
        return data.records;
      } catch (error) {
        setAuditRecords([]);
        setAuditJson("");
        handleApiError(error);
        return [];
      }
    },
    [handleApiError]
  );

  const refreshActions = useCallback(async () => {
    try {
      const data = await apiFetch<{ actions: ActionRecord[] }>("/actions");
      setActions(data.actions);
      setSelectedAction((current) => {
        if (!current) return null;
        return (
          data.actions.find((a) => a.action_id === current.action_id) || null
        );
      });
    } catch (error) {
      handleApiError(error);
    }
  }, [handleApiError]);

  const refreshSystem = useCallback(async () => {
    setBusyStatus(true);
    const next: SystemState = {
      ...EMPTY_SYSTEM,
      lastCheckedAt: new Date().toISOString(),
    };
    try {
      const health = await apiFetch<HealthResponse>("/health");
      next.health = health.status === "ok" ? "ok" : "error";
      next.healthText = `${health.service}: ${health.status}`;
    } catch (error) {
      next.health = "error";
      next.healthText = (error as ApiError).message || "Health check failed";
    }
    try {
      const models = await apiFetch<ModelInfo[]>("/models");
      next.models = "ok";
      next.modelIds = models.map((m) => m.id);
      next.modelsText = `${models.length} alias${models.length === 1 ? "" : "es"} loaded`;
    } catch (error) {
      next.models = "error";
      next.modelsText =
        (error as ApiError).status === 401
          ? "Trusted proxy token missing"
          : "Model check failed";
      handleApiError(error);
    }
    setSystem(next);
    setBusyStatus(false);
  }, [handleApiError]);

  const refreshAll = useCallback(async () => {
    await Promise.all([refreshSystem(), refreshActions()]);
  }, [refreshSystem, refreshActions]);

  function selectAction(action: ActionRecord) {
    setSelectedAction(action);
    setSelectedWorkId("");
    setAuditRequestId(action.request_id);
    void loadAuditFor(action.request_id, false);
    setAuditDrawerOpen(true);
    setActionDrawerOpen(true);
  }

  function selectWork(item: WorkItem) {
    setSelectedWorkId(item.id);
    setSelectedAction(null);
    if (item.request_id) {
      setAuditRequestId(item.request_id);
      if (item.auditRecords.length === 0) {
        void loadAuditFor(item.request_id, false);
      } else {
        setAuditRecords(item.auditRecords);
        setAuditJson(
          JSON.stringify(
            { request_id: item.request_id, records: item.auditRecords },
            null,
            2
          )
        );
        setSelectedAuditIndex(0);
      }
    }
  }

  function toggleModifier(modifier: string) {
    setModifiers((current) =>
      current.includes(modifier)
        ? current.filter((m) => m !== modifier)
        : [...current, modifier]
    );
  }

  async function submitOrgRequest(message: string) {
    setBusyRequest(true);
    const userMessage = message.trim();
    const localId = crypto.randomUUID();
    const startedAt = new Date().toISOString();

    const runningItem: WorkItem = {
      id: localId,
      prompt: userMessage,
      status: "running",
      created_at: startedAt,
      workers: [],
      auditRecords: [],
    };
    setWorkItems((current) => [runningItem, ...current].slice(0, 12));
    setSelectedWorkId(localId);
    setSelectedAction(null);
    setChatMessages((current) => [
      ...current,
      { id: crypto.randomUUID(), role: "user", content: userMessage },
    ]);

    try {
      const response = await apiFetch<OrgResponse>("/org/request", {
        method: "POST",
        body: JSON.stringify({
          message: userMessage,
          department: "general",
          requester: "user",
          source: "control_room",
        }),
      });
      const records = await loadAuditFor(response.request_id, false);
      setWorkItems((current) =>
        current.map((item) =>
          item.id === localId
            ? {
                ...item,
                request_id: response.request_id,
                status: "complete",
                final_response: response.final_response,
                manager: response.manager,
                workers: response.workers,
                auditRecords: records,
              }
            : item
        )
      );
      setSelectedOutcomeId(localId);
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
    } catch (error) {
      const message = (error as ApiError).message || "Request failed";
      setWorkItems((current) =>
        current.map((item) =>
          item.id === localId ? { ...item, status: "error", error: message } : item
        )
      );
      setChatMessages((current) => [
        ...current,
        {
          id: crypto.randomUUID(),
          role: "assistant",
          content: `Request blocked: ${message}`,
          isError: true,
        },
      ]);
      handleApiError(error);
    } finally {
      setBusyRequest(false);
    }
  }

  async function proposeAction(form: ActionFormState) {
    setBusyCreate(true);
    try {
      const action = await apiFetch<ActionRecord>("/actions/propose", {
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
      setSelectedWorkId("");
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
        `/actions/${action.action_id}/approve`,
        {
          method: "POST",
          body: JSON.stringify({
            actor: "human",
            reason: "approved in Control Room",
          }),
        }
      );
      setSelectedAction(approved);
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
        `/actions/${action.action_id}/reject`,
        {
          method: "POST",
          body: JSON.stringify({
            actor: "human",
            reason: "denied in Control Room",
          }),
        }
      );
      setSelectedAction(rejected);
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
        `/actions/${action.action_id}/execute`,
        {
          method: "POST",
          body: JSON.stringify({ actor: "control_room" }),
        }
      );
      setSelectedAction(executed.action);
      setNotice(
        executed.output
          ? `Executed ${shortId(executed.action.action_id)}.`
          : `Execution blocked for ${shortId(executed.action.action_id)}.`
      );
      await refreshActions();
      await loadAuditFor(executed.action.request_id, false);
    } catch (error) {
      handleApiError(error);
    } finally {
      setBusyActionId("");
    }
  }

  function focusComposer() {
    composerRef.current?.focus();
    composerRef.current?.select();
  }

  function toggleTools() {
    const next = !(auditDrawerOpen || actionDrawerOpen);
    setAuditDrawerOpen(next);
    setActionDrawerOpen(next);
  }

  // Initial load + token cleanup
  useEffect(() => {
    localStorage.removeItem("agent-org.gatewayToken");
    localStorage.removeItem("agent-org.humanToken");
    void refreshAll();
  }, [refreshAll]);

  // Auto-refresh actions while visible and system OK. Activity-tied per AGENTS.md.
  useEffect(() => {
    if (system.health !== "ok") return;
    let cancelled = false;
    const interval = window.setInterval(() => {
      if (document.hidden) return;
      if (cancelled) return;
      void refreshActions();
    }, ACTIONS_REFRESH_MS);
    return () => {
      cancelled = true;
      window.clearInterval(interval);
    };
  }, [system.health, refreshActions]);

  // Keyboard shortcuts: Cmd/Ctrl+K focuses composer, Cmd/Ctrl+/ toggles tools.
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      const mod = event.metaKey || event.ctrlKey;
      if (!mod) return;
      if (event.key === "k" || event.key === "K") {
        event.preventDefault();
        focusComposer();
      } else if (event.key === "/") {
        event.preventDefault();
        toggleTools();
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [auditDrawerOpen, actionDrawerOpen]);

  return (
    <main
      className={`app-shell ${busy ? "is-working" : ""} ${
        attention ? "needs-attention" : ""
      }`}
    >
      <div className="ambient-layer" aria-hidden="true">
        <div className="ambient-grid" />
        {(busy || attention) && <div className="ambient-sweep" />}
      </div>

      <TopBar
        system={system}
        actionCounts={actionCounts}
        activeWorkCount={activeWorkCount}
        busy={busy}
        attention={attention}
        onRefresh={() => void refreshAll()}
        onToggleTools={toggleTools}
        onFocusComposer={focusComposer}
      />

      <AnimatePresence>
        {notice && (
          <motion.div
            className="notice"
            initial={{ opacity: 0, y: -8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
          >
            <span>{notice}</span>
            <button type="button" onClick={() => setNotice("")}>
              Dismiss
            </button>
          </motion.div>
        )}
      </AnimatePresence>

      <section className="main-grid">
        <div className="rail left-rail">
          <SystemTelemetry
            system={system}
            actionCounts={actionCounts}
            activeWorkCount={activeWorkCount}
            busy={busy}
          />
          <AgentMap
            busy={busy}
            selectedAgent={selectedAgentKey}
            onSelect={setSelectedAgentKey}
          />
          <Missions onPick={(prompt) => void submitOrgRequest(prompt)} busy={busy} />
        </div>

        <div className="center-stage">
          <Composer
            ref={composerRef}
            busy={busy}
            onSubmit={(text) => void submitOrgRequest(text)}
            modifiers={modifiers}
            onToggleModifier={toggleModifier}
          />
          <LiveStage workItem={liveWorkItem} busy={busy} />
          <ConversationFeed messages={chatMessages} />
        </div>

        <div className="rail right-rail">
          <ApprovalsPanel
            actions={actions}
            selectedActionId={selectedAction?.action_id || ""}
            busyActionId={busyActionId}
            filter={filter}
            onChangeFilter={setFilter}
            onRefresh={() => void refreshActions()}
            onSelect={selectAction}
            onApprove={approveAction}
            onReject={rejectAction}
            onExecute={executeAction}
          />
          <OutcomesPanel
            outcomes={outcomes}
            selectedOutcomeId={selectedOutcomeId}
            onSelect={(outcome) => {
              setSelectedOutcomeId(outcome.id);
              if (outcome.workItem) selectWork(outcome.workItem);
              if (outcome.action) selectAction(outcome.action);
            }}
          />
        </div>
      </section>

      <section className="drawer-rail">
        <AuditDrawer
          open={auditDrawerOpen}
          onToggle={() => setAuditDrawerOpen((v) => !v)}
          auditRequestId={auditRequestId}
          setAuditRequestId={setAuditRequestId}
          auditRecords={auditRecords}
          auditJson={auditJson}
          onLoad={() => void loadAuditFor(auditRequestId.trim())}
          selectedAuditIndex={selectedAuditIndex}
          setSelectedAuditIndex={setSelectedAuditIndex}
        />
      </section>

      <section className="drawer-rail">
        <ActionDrawer
          open={actionDrawerOpen}
          onToggle={() => setActionDrawerOpen((v) => !v)}
          selectedAction={selectedAction}
          busyActionId={busyActionId}
          busyCreate={busyCreate}
          onExecute={executeAction}
          onProposeAction={proposeAction}
        />
      </section>
    </main>
  );
}

createRoot(document.getElementById("root")!).render(<App />);
