import React, { useEffect, useMemo, useState } from "react";
import { createRoot } from "react-dom/client";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import {
  Activity,
  AlertTriangle,
  Bot,
  Check,
  CheckCircle2,
  ClipboardList,
  Clock3,
  Compass,
  Cpu,
  Eye,
  FileText,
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
  TrendingUp,
  Wrench,
  X,
  Zap,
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

type ActionStatus = "proposed" | "approved" | "rejected" | "executed" | "blocked" | "failed";
type ActionRisk = "low" | "medium" | "high";
type ActionType =
  | "browser_read"
  | "browser_write"
  | "browser_workflow"
  | "web_search"
  | "web_scrape"
  | "opportunity_scan"
  | "daily_assist"
  | "maintenance_report"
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

type OpportunityLead = {
  title: string;
  url: string;
  snippet: string;
  triage: string;
  score: number | null;
};

type OpportunityStage = {
  worker: string;
  model_used: string;
};

type OpportunityCandidate = {
  title: string;
  summary: string;
  score: number;
  time_to_test: string;
  cost: string;
  legality: string;
  risk: string;
  evidence: string[];
  source_urls: string[];
  next_actions: string[];
};

type OpportunityScanResult = {
  request_id: string;
  action_id: string;
  topic: string;
  report: string;
  candidates: OpportunityCandidate[];
  leads: OpportunityLead[];
  sources: string[];
  stages: OpportunityStage[];
  model_used: string;
  engine_used: string;
  truncated: boolean;
};

type ResearchField = {
  field: string;
  value: string;
  support: string;
  quote: string;
  source_url: string;
  source_date: string;
};

type ResearchRecord = {
  title: string;
  primary_url: string;
  verdict: string;
  rank_score: number;
  support_score: number;
  freshness: string;
  flags: string[];
  fields: ResearchField[];
  verification_notes: string[];
};

type ResearchRunResult = {
  request_id: string;
  action_id: string;
  objective: string;
  entity: string;
  verified: ResearchRecord[];
  could_not_verify: ResearchRecord[];
  provenance: string[];
  coverage_notes: string[];
  next_search_plan: string[];
  questions_for_user: string[];
  requirements: string[];
  rounds_run: number;
  telemetry: Record<string, unknown>;
};

type ResearchProgress = {
  found: boolean;
  run_id: string;
  topic: string;
  status: string;
  stage: string;
  detail: Record<string, string | number>;
  started_at: string;
  updated_at: string;
  elapsed_seconds: number;
  counters: Record<string, number>;
  events: { stage: string; elapsed_seconds: number; detail: Record<string, string | number> }[];
};

type PendingTask = {
  action_id: string;
  action_type: string;
  department: string;
  status: string;
  target: string;
  needs: string;
  awaiting: string;
  updated_at: string;
};

type DailyAssistResult = {
  request_id: string;
  action_id: string;
  task: string;
  summary: string;
  draft_reply: string;
  key_points: string[];
  open_questions: string[];
  next_actions: string[];
  sources: string[];
  stages: OpportunityStage[];
  model_used: string;
  truncated: boolean;
};

type MaintenanceCheckStatus = "passed" | "failed" | "warning" | "skipped" | "unknown";
type MaintenanceStatus = "passed" | "failed" | "degraded" | "unknown";

type MaintenanceCheck = {
  name: string;
  status: MaintenanceCheckStatus;
  summary: string;
  duration_ms: number | null;
};

type MaintenanceFinding = {
  severity: "info" | "low" | "medium" | "high";
  title: string;
  summary: string;
  recommended_action: string;
};

type MaintenanceActionSummary = {
  action_id: string;
  request_id: string;
  action_type: string;
  status: string;
  summary: string;
  updated_at: string | null;
};

type MaintenanceReport = {
  report_id: string;
  request_id: string;
  action_id: string;
  created_at: string;
  status: MaintenanceStatus;
  summary: string;
  checks: MaintenanceCheck[];
  findings: MaintenanceFinding[];
  failed_actions: MaintenanceActionSummary[];
  stale_actions: MaintenanceActionSummary[];
  skill_proposals: string[];
  recommended_next_actions: string[];
  github_issue_url: string;
  github_pr_url: string;
  truncated: boolean;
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
  workflow_steps?: BrowserWorkflowStepForm[];
  include_screenshot?: boolean;
};

type BrowserWorkflowStepAction = "click" | "type" | "select" | "submit";

type BrowserWorkflowStepForm = {
  id: string;
  action: BrowserWorkflowStepAction;
  selector: string;
  text: string;
  value: string;
  note: string;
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

type Stage = {
  key: string;
  label: string;
  state: StageState;
  detail: string;
};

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
  kicker: string;
  prompt: string;
  outcome: string;
  route: string[];
};

type AgentInfo = {
  icon: React.ReactNode;
  name: string;
  label: string;
  nodeClass: string;
  detail: string;
  current: string;
  next: string;
  state: "unknown" | "ok" | "error";
};

const emptySystem: SystemState = {
  health: "unknown",
  models: "unknown",
  healthText: "Not checked",
  modelsText: "Not checked",
  modelIds: [],
};

const missionStarters: MissionStarter[] = [
  {
    id: "health",
    label: "Check the system",
    kicker: "Fast readiness scan",
    prompt: "Check system readiness, explain any problem in plain language, and propose the safest next step.",
    outcome: "You get a short health readout and a recovery path if something is off.",
    route: ["Control gate", "Manager", "Planner", "Audit trail"],
  },
  {
    id: "approvals",
    label: "Review approvals",
    kicker: "What needs me",
    prompt: "Review the current approval queue and tell me what needs my attention first.",
    outcome: "You get the important queued actions in priority order.",
    route: ["Control gate", "Manager", "Research", "Audit trail"],
  },
  {
    id: "working",
    label: "What is running",
    kicker: "Live work summary",
    prompt: "Summarize what the bot is working on, what finished recently, and what is blocked.",
    outcome: "You get a readable status report instead of raw logs.",
    route: ["Control gate", "Manager", "Research", "Planner"],
  },
  {
    id: "local-read",
    label: "Create safe test",
    kicker: "Approval flow demo",
    prompt: "Create a safe local browser read test action so I can approve it from the queue.",
    outcome: "A harmless local action appears in the approval queue.",
    route: ["Control gate", "Manager", "Planner", "Audit trail"],
  },
  {
    id: "audit",
    label: "Explain evidence",
    kicker: "Audit trail help",
    prompt: "Explain how I should inspect the latest request audit trail and what evidence matters.",
    outcome: "You get a plain-language guide for checking what happened.",
    route: ["Control gate", "Manager", "Research", "Audit trail"],
  },
];

const missionModifiers = [
  "Local only",
  "Draft first",
  "Show evidence",
  "Keep it short",
  "Explain like I am new",
];

const actionPresets: Array<ActionFormState & { label: string; hint: string }> = [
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
    hint: "Auto public read",
    action_type: "browser_read",
    target: "https://www.iana.org/",
    description: "Read this public page now and capture the useful visible content.",
    risk: "low",
  },
  {
    label: "Search web",
    hint: "Auto discovery",
    action_type: "web_search",
    target: "local AI agent tools GitHub",
    description: "Search the public web and return useful sources.",
    risk: "low",
  },
  {
    label: "Extract page",
    hint: "Clean markdown",
    action_type: "web_scrape",
    target: "https://www.iana.org/",
    description: "Extract this rendered public page into clean markdown.",
    risk: "low",
  },
  {
    label: "Browser workflow",
    hint: "Approve first",
    action_type: "browser_workflow",
    target: "https://example.com/form",
    description: "Run a supervised browser workflow after approval.",
    risk: "medium",
    workflow_steps: [
      {
        id: "workflow-preset-1",
        action: "click",
        selector: "a",
        text: "",
        value: "",
        note: "Click the first useful link.",
      },
    ],
    include_screenshot: false,
  },
  {
    label: "Create account draft",
    hint: "Draft only",
    action_type: "account_create",
    target: "service://example",
    description: "Prepare an account creation action for human review.",
    risk: "medium",
  },
  {
    label: "Send message draft",
    hint: "High risk",
    action_type: "message_send",
    target: "contact://review-required",
    description: "Draft a message send action for approval.",
    risk: "high",
  },
];

const panelMotion = {
  hidden: { opacity: 0, y: 18, scale: 0.985 },
  visible: { opacity: 1, y: 0, scale: 1 },
};

const itemMotion = {
  hidden: { opacity: 0, y: 10, scale: 0.98 },
  visible: { opacity: 1, y: 0, scale: 1 },
  exit: { opacity: 0, y: -8, scale: 0.98 },
};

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

function formatTime(value: string) {
  return new Intl.DateTimeFormat(undefined, {
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(value));
}

function statusText(status: ActionStatus) {
  return status.charAt(0).toUpperCase() + status.slice(1);
}

function summarizeText(value: string, maxLength = 190) {
  const clean = value.replace(/\s+/g, " ").trim();
  if (clean.length <= maxLength) {
    return clean;
  }
  return `${clean.slice(0, maxLength - 3)}...`;
}

function createWorkflowStep(partial: Partial<BrowserWorkflowStepForm> = {}): BrowserWorkflowStepForm {
  const id =
    typeof globalThis.crypto?.randomUUID === "function"
      ? globalThis.crypto.randomUUID()
      : `workflow-step-${Date.now()}-${Math.random().toString(16).slice(2)}`;
  return {
    id,
    action: "click",
    selector: "",
    text: "",
    value: "",
    note: "",
    ...partial,
  };
}

function cloneActionForm(form: ActionFormState): ActionFormState {
  return {
    ...form,
    workflow_steps: form.workflow_steps?.map((step) => createWorkflowStep(step)),
  };
}

function workflowStepsFromForm(form: ActionFormState) {
  return (form.workflow_steps || [])
    .map((step) => {
      const next: Record<string, string> = {
        action: step.action,
        selector: step.selector.trim(),
      };
      const text = step.text.trim();
      const value = step.value.trim();
      const note = step.note.trim();
      if (text) {
        next.text = text;
      }
      if (value) {
        next.value = value;
      }
      if (note) {
        next.note = note;
      }
      return next;
    })
    .filter((step) => step.selector);
}

function canSubmitActionForm(form: ActionFormState) {
  if (!form.target.trim() || !form.description.trim()) {
    return false;
  }
  if (form.action_type !== "browser_workflow") {
    return true;
  }
  return workflowStepsFromForm(form).length > 0;
}

function workflowStepsFromActionPayload(action: ActionRecord): Record<string, unknown>[] {
  const steps = action.payload?.steps;
  return Array.isArray(steps) ? steps.filter((step): step is Record<string, unknown> => Boolean(step) && typeof step === "object") : [];
}

function workflowStepsFromActionResult(action: ActionRecord): Record<string, unknown>[] {
  const steps = action.result?.steps;
  return Array.isArray(steps) ? steps.filter((step): step is Record<string, unknown> => Boolean(step) && typeof step === "object") : [];
}

function formatWorkflowStep(step: Record<string, unknown>, index: number) {
  const action = typeof step.action === "string" ? step.action : "step";
  const selector = typeof step.selector === "string" ? step.selector : "";
  const status = typeof step.status === "string" ? step.status : "";
  const note = typeof step.note === "string" ? step.note : "";
  return [String(index + 1), action, selector, status, note].filter(Boolean).join(" ");
}

function looksLikeDailyAssistRequest(value: string) {
  return /\b(summarize|summary|draft|reply|respond|key points|todo|to-do|next actions)\b/i.test(value);
}

function formatActionResult(result: Record<string, unknown> | null) {
  if (!result) {
    return "";
  }

  const title = typeof result.title === "string" ? result.title : "";
  const text = typeof result.text === "string" ? result.text : "";
  const markdown = typeof result.markdown === "string" ? result.markdown : "";
  const finalUrl = typeof result.final_url === "string" ? result.final_url : "";
  const url = typeof result.url === "string" ? result.url : finalUrl;
  const statusCode = typeof result.status_code === "number" ? `status ${result.status_code}` : "";
  const truncated = result.truncated === true ? "truncated output" : "";
  const error = typeof result.error === "string" ? result.error : "";
  const modelUsed = typeof result.model_used === "string" && result.model_used !== "none" ? `model: ${result.model_used}` : "";
  const rawLinks = Array.isArray(result.links) ? result.links : [];
  const linkLines = rawLinks
    .slice(0, 5)
    .map((item) => {
      if (!item || typeof item !== "object") {
        return "";
      }
      const link = item as Record<string, unknown>;
      const linkText = typeof link.text === "string" ? link.text : "Link";
      const linkUrl = typeof link.url === "string" ? link.url : "";
      return linkUrl ? `- ${linkText}: ${linkUrl}` : "";
    })
    .filter(Boolean)
    .join("\n");
  const query = typeof result.query === "string" ? `search: ${result.query}` : "";
  const summary = typeof result.summary === "string" ? result.summary : "";
  const draftReply = typeof result.draft_reply === "string" ? result.draft_reply : "";
  const keyPoints = Array.isArray(result.key_points) ? result.key_points.filter((item) => typeof item === "string") : [];
  const openQuestions = Array.isArray(result.open_questions) ? result.open_questions.filter((item) => typeof item === "string") : [];
  const nextActions = Array.isArray(result.next_actions) ? result.next_actions.filter((item) => typeof item === "string") : [];
  const recommendedNextActions = Array.isArray(result.recommended_next_actions)
    ? result.recommended_next_actions.filter((item) => typeof item === "string")
    : [];
  const sources = Array.isArray(result.sources) ? result.sources.filter((item) => typeof item === "string") : [];
  const workflowSteps = Array.isArray(result.steps)
    ? result.steps.filter((item): item is Record<string, unknown> => Boolean(item) && typeof item === "object")
    : [];
  if (workflowSteps.length) {
    const stepLines = workflowSteps.slice(0, 8).map((step, index) => `- ${formatWorkflowStep(step, index)}`);
    return [
      title ? `title: ${title}` : "",
      statusCode,
      finalUrl ? `final_url: ${finalUrl}` : "",
      stepLines.length ? `steps:\n${stepLines.join("\n")}` : "",
      text ? `text:\n${text}` : "",
      error,
    ]
      .filter(Boolean)
      .join("\n\n");
  }
  const rawChecks = Array.isArray(result.checks) ? result.checks : [];
  const checkLines = rawChecks
    .slice(0, 8)
    .map((item) => {
      if (!item || typeof item !== "object") {
        return "";
      }
      const check = item as Record<string, unknown>;
      return `- ${String(check.status || "unknown")}: ${String(check.name || "check")} ${String(check.summary || "")}`.trim();
    })
    .filter(Boolean);
  if (checkLines.length || recommendedNextActions.length) {
    return [
      summary ? `summary:\n${summary}` : "",
      checkLines.length ? `checks:\n${checkLines.join("\n")}` : "",
      recommendedNextActions.length ? `next actions:\n${recommendedNextActions.map((item) => `- ${item}`).join("\n")}` : "",
      error,
    ]
      .filter(Boolean)
      .join("\n\n");
  }
  if (summary || draftReply || keyPoints.length || nextActions.length) {
    return [
      summary ? `summary:\n${summary}` : "",
      draftReply ? `draft:\n${draftReply}` : "",
      keyPoints.length ? `key points:\n${keyPoints.map((item) => `- ${item}`).join("\n")}` : "",
      openQuestions.length ? `open questions:\n${openQuestions.map((item) => `- ${item}`).join("\n")}` : "",
      nextActions.length ? `next actions:\n${nextActions.map((item) => `- ${item}`).join("\n")}` : "",
      sources.length ? `sources:\n${sources.map((item) => `- ${item}`).join("\n")}` : "",
      error,
    ]
      .filter(Boolean)
      .join("\n\n");
  }
  const rawResults = Array.isArray(result.results) ? result.results : [];
  const searchResults = rawResults
    .slice(0, 5)
    .map((item, index) => {
      if (!item || typeof item !== "object") {
        return "";
      }
      const resultItem = item as Record<string, unknown>;
      const resultTitle = typeof resultItem.title === "string" ? resultItem.title : "Untitled";
      const resultUrl = typeof resultItem.url === "string" ? resultItem.url : "";
      const resultContent = typeof resultItem.content === "string" ? resultItem.content : "";
      return [`${index + 1}. ${resultTitle}`, resultUrl, resultContent].filter(Boolean).join("\n");
    })
    .filter(Boolean)
    .join("\n\n");
  if (query || searchResults) {
    return [query, searchResults, error].filter(Boolean).join("\n\n");
  }
  if (markdown) {
    return [title, statusCode, truncated, url, modelUsed, markdown, linkLines ? `links:\n${linkLines}` : "", error].filter(Boolean).join("\n\n");
  }
  const parts = [title, statusCode, truncated, url, text, error].filter(Boolean);
  if (parts.length > 0) {
    return parts.join("\n");
  }

  return JSON.stringify(result, null, 2);
}

function queueLabel(status: ActionStatus) {
  if (status === "proposed") {
    return "Needs you";
  }
  if (status === "approved") {
    return "Ready";
  }
  if (status === "executed") {
    return "Done";
  }
  if (status === "failed") {
    return "Failed";
  }
  return "Closed";
}

function actionVerb(actionType: string) {
  const labels: Record<string, string> = {
    browser_read: "Read",
    browser_write: "Write",
    browser_workflow: "Workflow",
    web_search: "Search",
    web_scrape: "Extract",
    opportunity_scan: "Scan opportunities",
    daily_assist: "Daily assist",
    maintenance_report: "Maintenance report",
    account_create: "Create account",
    message_send: "Send message",
  };
  return labels[actionType] || actionType;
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

function Dot({ state }: { state: "unknown" | "ok" | "error" }) {
  return <span className={`dot ${state}`} aria-label={state} />;
}

function MotionPanel({
  className,
  children,
  delay = 0,
}: {
  className: string;
  children: React.ReactNode;
  delay?: number;
}) {
  const reduceMotion = useReducedMotion();
  return (
    <motion.section
      className={className}
      variants={panelMotion}
      initial={reduceMotion ? false : "hidden"}
      animate="visible"
      transition={{ duration: 0.42, delay, ease: [0.22, 1, 0.36, 1] }}
    >
      {children}
    </motion.section>
  );
}

function TelemetryBars({ active = false }: { active?: boolean }) {
  const bars = Array.from({ length: 12 }, (_, index) => index);
  return (
    <div className={`telemetry-bars ${active ? "active" : ""}`} aria-hidden="true">
      {bars.map((index) => (
        <span key={index} />
      ))}
    </div>
  );
}

function CommandVisual({ busy }: { busy: boolean }) {
  return (
    <div className={`command-visual ${busy ? "busy" : ""}`} aria-hidden="true">
      <div className="circuit-grid" />
      <div className="scan-line" />
      <div className="route route-a" />
      <div className="route route-b" />
      <div className="route route-c" />
      <TelemetryBars active={busy} />
    </div>
  );
}

function StageDot({ state }: { state: StageState }) {
  if (state === "complete") {
    return <CheckCircle2 size={16} />;
  }
  if (state === "blocked") {
    return <AlertTriangle size={16} />;
  }
  if (state === "active") {
    return <Radio size={16} />;
  }
  return <Clock3 size={16} />;
}

function deriveRequestStages(item: WorkItem): Stage[] {
  const hasManager = Boolean(item.final_response || item.manager || item.auditRecords.some((record) => record.from_agent.includes("manager")));
  const hasResearch = item.workers.some((worker) => worker.agent === "research_worker");
  const hasPlanning = item.workers.some((worker) => worker.agent === "planning_worker");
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
      state: hasManager ? "complete" : item.status === "running" ? "active" : "waiting",
      detail: item.manager || "executive_manager is coordinating.",
    },
    {
      key: "research",
      label: "Research",
      state: hasResearch ? "complete" : hasManager && item.status === "running" ? "active" : "waiting",
      detail: hasResearch ? "research_worker returned a summary." : "Waiting for research_worker.",
    },
    {
      key: "planning",
      label: "Planning",
      state: hasPlanning ? "complete" : hasResearch && item.status === "running" ? "active" : "waiting",
      detail: hasPlanning ? "planning_worker returned next steps." : "Waiting for planning_worker.",
    },
    {
      key: "audit",
      label: "Audit",
      state: hasAudit ? "complete" : item.status === "complete" ? "active" : "waiting",
      detail: hasAudit ? `${item.auditRecords.length} audit records loaded.` : "Audit will load after completion.",
    },
  ];

  if (isError) {
    return stages.map((stage) => (stage.state === "active" || stage.state === "waiting" ? { ...stage, state: "blocked" } : stage));
  }

  return stages;
}

function deriveActionStages(action: ActionRecord): Stage[] {
  const proposed = Boolean(action.created_at);
  const approved = action.status === "approved" || action.status === "executed" || action.status === "failed";
  const executed = action.status === "executed";
  const failed = action.status === "failed";
  const blocked = action.status === "blocked" || action.status === "rejected" || failed;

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
      state: action.decision.allowed ? "complete" : blocked ? "blocked" : "active",
      detail: action.decision.reason,
    },
    {
      key: "approval",
      label: "Approval",
      state: approved ? "complete" : action.status === "proposed" ? "active" : blocked ? "blocked" : "waiting",
      detail: action.status === "proposed" ? "Waiting for your decision." : `Status is ${action.status}.`,
    },
    {
      key: "execution",
      label: "Execution",
      state: executed ? "complete" : action.status === "approved" ? "active" : blocked ? "blocked" : "waiting",
      detail: executed ? "Execution result is available." : failed ? "Execution failed. See the result and audit." : "Runs only after approval.",
    },
  ];
}

function SystemStrip({
  system,
  actionCounts,
  activeWorkCount,
}: {
  system: SystemState;
  actionCounts: Record<ActionStatus, number>;
  activeWorkCount: number;
}) {
  const systemOk = system.health === "ok" && system.models === "ok";
  const reduceMotion = useReducedMotion();
  const tiles = [
    {
      className: "system-tile main",
      ringClass: systemOk ? "ok" : "warn",
      icon: <Activity size={20} />,
      label: "System",
      value: systemOk ? "Ready" : "Needs attention",
      detail: system.healthText,
    },
    {
      className: "system-tile",
      ringClass: "blue",
      icon: <Cpu size={18} />,
      label: "Models",
      value: `${system.modelIds.length || 0}`,
      detail: system.modelsText,
    },
    {
      className: "system-tile",
      ringClass: "amber",
      icon: <ListChecks size={18} />,
      label: "Needs you",
      value: `${actionCounts.proposed}`,
      detail: `${actionCounts.approved} ready to run`,
    },
    {
      className: "system-tile",
      ringClass: "violet",
      icon: <Radio size={18} />,
      label: "Now",
      value: `${activeWorkCount}`,
      detail: `active request${activeWorkCount === 1 ? "" : "s"}`,
    },
  ];

  return (
    <section className="system-strip" aria-label="System overview">
      {tiles.map((tile, index) => (
        <motion.div
          className={tile.className}
          key={tile.label}
          variants={itemMotion}
          initial={reduceMotion ? false : "hidden"}
          animate="visible"
          transition={{ duration: 0.38, delay: index * 0.04, ease: [0.22, 1, 0.36, 1] }}
        >
          <span className={`system-ring ${tile.ringClass}`}>{tile.icon}</span>
          <div>
            <span className="eyebrow">{tile.label}</span>
            <strong>{tile.value}</strong>
            <p>{tile.detail}</p>
          </div>
        </motion.div>
      ))}
    </section>
  );
}

function CommandCenter({
  onSubmit,
  busy,
}: {
  onSubmit: (message: string) => void;
  busy: boolean;
}) {
  const [message, setMessage] = useState("Run a simple smoke test and tell me what happened.");
  const [selectedMissionId, setSelectedMissionId] = useState(missionStarters[0].id);
  const [selectedModifiers, setSelectedModifiers] = useState<string[]>(["Local only", "Show evidence"]);
  const selectedMission = missionStarters.find((mission) => mission.id === selectedMissionId) || missionStarters[0];

  function selectMission(mission: MissionStarter) {
    setSelectedMissionId(mission.id);
    setMessage(mission.prompt);
  }

  function toggleModifier(modifier: string) {
    setSelectedModifiers((current) => (current.includes(modifier) ? current.filter((item) => item !== modifier) : [...current, modifier]));
  }

  function composedPrompt(value = message) {
    const base = value.trim();
    const modifiers = selectedModifiers.length > 0 ? ` Operator preferences: ${selectedModifiers.join(", ")}.` : "";
    return `${base}${modifiers}`;
  }

  function submit(value = message) {
    const next = composedPrompt(value);
    if (!next || busy) {
      return;
    }
    onSubmit(next);
    setMessage("");
  }

  return (
    <MotionPanel className="command-center" delay={0.04}>
      <CommandVisual busy={busy} />
      <div className="command-copy">
        <span className="eyebrow">Command</span>
        <h2>Pick a mission, adjust the chips, then start.</h2>
      </div>
      <div className="mission-starter-grid" aria-label="Mission starters">
        {missionStarters.map((mission) => (
          <motion.button
            className={`mission-card ${selectedMissionId === mission.id ? "selected" : ""}`}
            type="button"
            key={mission.id}
            onClick={() => selectMission(mission)}
            whileHover={{ y: -3 }}
            whileTap={{ scale: 0.985 }}
          >
            <span>{mission.kicker}</span>
            <strong>{mission.label}</strong>
          </motion.button>
        ))}
      </div>
      <div className="prompt-box">
        <textarea
          value={message}
          onChange={(event) => setMessage(event.target.value)}
          placeholder="Tell the agent what you want done"
          rows={3}
          onKeyDown={(event) => {
            if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
              submit();
            }
          }}
        />
        <button className="button primary send-button" type="button" onClick={() => submit()} disabled={busy || !message.trim()}>
          <Send size={17} />
          {busy ? "Working" : "Send"}
        </button>
      </div>
      <div className="modifier-row" aria-label="Mission modifiers">
        {missionModifiers.map((modifier) => (
          <button
            className={`modifier-chip ${selectedModifiers.includes(modifier) ? "selected" : ""}`}
            type="button"
            key={modifier}
            onClick={() => toggleModifier(modifier)}
            disabled={busy}
          >
            <Sparkles size={14} />
            {modifier}
          </button>
        ))}
      </div>
      <div className="preflight-card">
        <div>
          <span className="eyebrow">Preflight</span>
          <strong>{selectedMission.outcome}</strong>
          <p>
            Route: {selectedMission.route.join(" to ")}. Anything risky still lands in the approval queue before execution.
          </p>
        </div>
        <button className="button" type="button" onClick={() => submit()} disabled={busy || !message.trim()}>
          <Play size={16} />
          Start mission
        </button>
      </div>
    </MotionPanel>
  );
}

function WorkstreamPanel({
  workItems,
  actions,
  selectedWorkId,
  onSelectWork,
  onSelectAction,
}: {
  workItems: WorkItem[];
  actions: ActionRecord[];
  selectedWorkId: string;
  onSelectWork: (workItem: WorkItem) => void;
  onSelectAction: (action: ActionRecord) => void;
}) {
  const recentActions = useMemo(
    () => actions.slice().sort((a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime()).slice(0, 4),
    [actions],
  );
  const items = workItems.slice().sort((a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime());

  return (
    <MotionPanel className="panel workstream-panel" delay={0.08}>
      <div className="panel-header">
        <div>
          <span className="eyebrow">Live work</span>
          <h2>Current running items and stages</h2>
        </div>
        <Radio size={19} />
      </div>

      {items.length === 0 ? (
        <div className="empty-state compact">
          Send a prompt to start a visible work item. Requests created from this browser appear here with real worker output and audit-backed stages.
        </div>
      ) : (
        <div className="work-list">
          <AnimatePresence initial={false}>
            {items.map((item) => (
            <motion.button
              className={`work-card ${item.status} ${selectedWorkId === item.id ? "selected" : ""}`}
              type="button"
              key={item.id}
              onClick={() => onSelectWork(item)}
              variants={itemMotion}
              initial="hidden"
              animate="visible"
              exit="exit"
              layout
            >
              <div className="work-card-head">
                <span className={`status-pill ${item.status}`}>{item.status}</span>
                <span>{formatTime(item.created_at)}</span>
              </div>
              <strong>{item.prompt}</strong>
              <StageTrack stages={deriveRequestStages(item)} />
              {item.request_id && <span className="mono-link">request {shortId(item.request_id)}</span>}
            </motion.button>
          ))}
          </AnimatePresence>
        </div>
      )}

      {recentActions.length > 0 && (
        <div className="related-actions">
          <div className="mini-heading">
            <ClipboardList size={15} />
            <span>Recent action items</span>
          </div>
          {recentActions.map((action) => (
            <motion.button className="mini-action" type="button" key={action.action_id} onClick={() => onSelectAction(action)} whileHover={{ x: 4 }}>
              <span className={`status-pill ${action.status}`}>{queueLabel(action.status)}</span>
              <strong>{actionVerb(action.action_type)}</strong>
              <span>{shortId(action.action_id)}</span>
            </motion.button>
          ))}
        </div>
      )}
    </MotionPanel>
  );
}

function StageTrack({ stages }: { stages: Stage[] }) {
  const reduceMotion = useReducedMotion();
  return (
    <div className="stage-track">
      {stages.map((stage) => (
        <motion.div
          className={`stage-dot ${stage.state}`}
          key={stage.key}
          title={`${stage.label}: ${stage.detail}`}
          layout
          whileHover={reduceMotion ? undefined : { y: -2 }}
          transition={{ duration: 0.24 }}
        >
          <StageDot state={stage.state} />
          <span>{stage.label}</span>
        </motion.div>
      ))}
    </div>
  );
}

function ChatPanel({ messages }: { messages: ChatMessage[] }) {
  return (
    <MotionPanel className="panel chat-panel" delay={0.12}>
      <div className="panel-header">
        <div>
          <span className="eyebrow">Conversation</span>
          <h2>Manager replies</h2>
        </div>
        <MessageSquareText size={19} />
      </div>
      <div className="chat-thread" aria-live="polite">
        <AnimatePresence initial={false}>
        {messages.map((item) => (
          <motion.article className={`chat-message ${item.role}`} key={item.id} variants={itemMotion} initial="hidden" animate="visible" exit="exit">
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
          </motion.article>
        ))}
        </AnimatePresence>
      </div>
    </MotionPanel>
  );
}

function ActionComposer({
  onSubmit,
  busy,
}: {
  onSubmit: (form: ActionFormState) => void;
  busy: boolean;
}) {
  const [form, setForm] = useState<ActionFormState>(() => cloneActionForm(actionPresets[0]));
  const isWorkflow = form.action_type === "browser_workflow";

  function updateActionType(actionType: ActionType) {
    setForm((current) => {
      const next = {
        ...current,
        action_type: actionType,
        risk: actionType === "browser_workflow" ? "medium" : current.risk,
      };
      if (actionType === "browser_workflow" && !next.workflow_steps?.length) {
        next.workflow_steps = [createWorkflowStep()];
      }
      return next;
    });
  }

  function updateWorkflowStep(id: string, patch: Partial<BrowserWorkflowStepForm>) {
    setForm((current) => ({
      ...current,
      workflow_steps: (current.workflow_steps || [createWorkflowStep()]).map((step) => (step.id === id ? { ...step, ...patch } : step)),
    }));
  }

  function addWorkflowStep() {
    setForm((current) => ({
      ...current,
      workflow_steps: [...(current.workflow_steps || []), createWorkflowStep()],
    }));
  }

  function removeWorkflowStep(id: string) {
    setForm((current) => {
      const remaining = (current.workflow_steps || []).filter((step) => step.id !== id);
      return {
        ...current,
        workflow_steps: remaining.length ? remaining : [createWorkflowStep()],
      };
    });
  }

  return (
    <MotionPanel className="panel action-composer" delay={0.16}>
      <div className="panel-header">
        <div>
          <span className="eyebrow">Create</span>
          <h2>Add an action to the queue</h2>
        </div>
        <Plus size={19} />
      </div>

      <div className="preset-grid">
        {actionPresets.map((preset) => (
          <motion.button className="preset-card" type="button" key={preset.label} onClick={() => setForm(cloneActionForm(preset))} whileHover={{ y: -2 }}>
            <strong>{preset.label}</strong>
            <span>{preset.hint}</span>
          </motion.button>
        ))}
      </div>

      <div className="form-grid">
        <label>
          Action
          <select value={form.action_type} onChange={(event) => updateActionType(event.target.value as ActionType)}>
            <option value="browser_read">browser_read</option>
            <option value="browser_write">browser_write</option>
            <option value="browser_workflow">browser_workflow</option>
            <option value="web_search">web_search</option>
            <option value="web_scrape">web_scrape</option>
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
        <textarea value={form.description} onChange={(event) => setForm({ ...form, description: event.target.value })} rows={3} />
      </label>
      {isWorkflow && (
        <div className="workflow-builder">
          <div className="workflow-builder-head">
            <div>
              <strong>Workflow steps</strong>
              <span>Runs only after you approve and then execute it.</span>
            </div>
            <label className="check-row">
              <input
                type="checkbox"
                checked={Boolean(form.include_screenshot)}
                onChange={(event) => setForm({ ...form, include_screenshot: event.target.checked })}
              />
              Screenshot
            </label>
          </div>
          {(form.workflow_steps || [createWorkflowStep()]).map((step, index) => (
            <div className="workflow-step-row" key={step.id}>
              <span className="workflow-step-index">{index + 1}</span>
              <label>
                Do
                <select value={step.action} onChange={(event) => updateWorkflowStep(step.id, { action: event.target.value as BrowserWorkflowStepAction })}>
                  <option value="click">click</option>
                  <option value="type">type</option>
                  <option value="select">select</option>
                  <option value="submit">submit</option>
                </select>
              </label>
              <label className="workflow-selector">
                Selector
                <input value={step.selector} onChange={(event) => updateWorkflowStep(step.id, { selector: event.target.value })} placeholder="#email" />
              </label>
              <label>
                Text
                <input value={step.text} onChange={(event) => updateWorkflowStep(step.id, { text: event.target.value })} placeholder="For type" />
              </label>
              <label>
                Value
                <input value={step.value} onChange={(event) => updateWorkflowStep(step.id, { value: event.target.value })} placeholder="For select" />
              </label>
              <label className="workflow-note">
                Note
                <input value={step.note} onChange={(event) => updateWorkflowStep(step.id, { note: event.target.value })} placeholder="Why this step matters" />
              </label>
              <button className="icon-button" type="button" onClick={() => removeWorkflowStep(step.id)} aria-label={`Remove workflow step ${index + 1}`}>
                <X size={15} />
              </button>
            </div>
          ))}
          <button className="button small" type="button" onClick={addWorkflowStep} disabled={(form.workflow_steps || []).length >= 8}>
            <Plus size={15} />
            Add step
          </button>
        </div>
      )}
      <button
        className="button primary"
        type="button"
        onClick={() => onSubmit(form)}
        disabled={busy || !canSubmitActionForm(form)}
      >
        <Plus size={16} />
        Add to queue
      </button>
    </MotionPanel>
  );
}

function WorkflowStepList({
  title,
  steps,
  compact = false,
}: {
  title: string;
  steps: Record<string, unknown>[];
  compact?: boolean;
}) {
  if (!steps.length) {
    return null;
  }
  return (
    <div className={`workflow-step-list ${compact ? "compact" : ""}`}>
      <strong>{title}</strong>
      {steps.slice(0, 8).map((step, index) => {
        const action = typeof step.action === "string" ? step.action : "step";
        const selector = typeof step.selector === "string" ? step.selector : "";
        const status = typeof step.status === "string" ? step.status : "";
        const note = typeof step.note === "string" ? step.note : "";
        const hasText = typeof step.text === "string" && step.text.length > 0;
        const hasValue = typeof step.value === "string" && step.value.length > 0;
        return (
          <div className="workflow-step-item" key={`${title}-${index}-${action}-${selector}`}>
            <span>{index + 1}</span>
            <div>
              <strong>
                {action}
                {status ? `, ${status}` : ""}
              </strong>
              <p>{selector || "selector not shown"}</p>
              {(note || hasText || hasValue) && (
                <small>
                  {[note, hasText ? "text configured" : "", hasValue ? "value configured" : ""].filter(Boolean).join(" | ")}
                </small>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}

function ActionQueue({
  actions,
  selectedActionId,
  onRefresh,
  onSelect,
  onApprove,
  onReject,
  onExecute,
  busyActionId,
}: {
  actions: ActionRecord[];
  selectedActionId: string;
  onRefresh: () => void;
  onSelect: (action: ActionRecord) => void;
  onApprove: (action: ActionRecord) => void;
  onReject: (action: ActionRecord) => void;
  onExecute: (action: ActionRecord) => void;
  busyActionId: string;
}) {
  const [filter, setFilter] = useState<"needs_you" | "ready" | "all">("needs_you");
  const filtered = useMemo(() => {
    const sorted = actions.slice().sort((a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime());
    if (filter === "needs_you") {
      return sorted.filter((action) => action.status === "proposed");
    }
    if (filter === "ready") {
      return sorted.filter((action) => action.status === "approved");
    }
    return sorted;
  }, [actions, filter]);

  const counts = useMemo(() => countActions(actions), [actions]);

  return (
    <MotionPanel className="panel action-queue" delay={0.1}>
      <div className="panel-header">
        <div>
          <span className="eyebrow">Approvals</span>
          <h2>Action queue</h2>
        </div>
        <button className="icon-button" type="button" onClick={onRefresh} aria-label="Refresh actions">
          <RefreshCcw size={17} />
        </button>
      </div>

      <div className="segmented">
        <button className={filter === "needs_you" ? "active" : ""} type="button" onClick={() => setFilter("needs_you")}>
          Needs you <span>{counts.proposed}</span>
        </button>
        <button className={filter === "ready" ? "active" : ""} type="button" onClick={() => setFilter("ready")}>
          Ready <span>{counts.approved}</span>
        </button>
        <button className={filter === "all" ? "active" : ""} type="button" onClick={() => setFilter("all")}>
          All <span>{actions.length}</span>
        </button>
      </div>

      {filtered.length === 0 ? (
        <div className="empty-state compact">No matching actions right now.</div>
      ) : (
        <div className="queue-list">
          <AnimatePresence initial={false}>
          {filtered.map((action) => (
            <motion.article
              className={`queue-card ${selectedActionId === action.action_id ? "selected" : ""}`}
              key={action.action_id}
              variants={itemMotion}
              initial="hidden"
              animate="visible"
              exit="exit"
              layout
            >
              <button className="queue-main" type="button" onClick={() => onSelect(action)}>
                <div>
                  <span className={`status-pill ${action.status}`}>{queueLabel(action.status)}</span>
                  <strong>{actionVerb(action.action_type)}</strong>
                </div>
                <span className="mono-link">{shortId(action.action_id)}</span>
              </button>
              <p>{action.description}</p>
              <span className="target-line">{action.target}</span>
              {action.action_type === "browser_workflow" && (
                <WorkflowStepList title="Planned steps" steps={workflowStepsFromActionPayload(action)} compact />
              )}
              <div className="queue-meta">
                <span className={`status-pill ${action.risk}`}>risk {action.risk}</span>
                <span>{action.decision.required_approval_level || (action.status === "approved" ? "auto-approved" : "no approval needed")}</span>
              </div>
              <div className="reason-box compact">{action.decision.reason}</div>
              <div className="queue-buttons">
                {action.status === "proposed" && (
                  <>
                    <button className="button small primary" type="button" onClick={() => onApprove(action)} disabled={busyActionId === action.action_id}>
                      <Check size={15} />
                      Approve
                    </button>
                    <button className="button small danger" type="button" onClick={() => onReject(action)} disabled={busyActionId === action.action_id}>
                      <X size={15} />
                      Deny
                    </button>
                  </>
                )}
                {action.status === "approved" && (
                  <button className="button small primary" type="button" onClick={() => onExecute(action)} disabled={busyActionId === action.action_id}>
                    <Play size={15} />
                    Execute
                  </button>
                )}
                <button className="button small" type="button" onClick={() => onSelect(action)}>
                  <Eye size={15} />
                  Details
                </button>
              </div>
            </motion.article>
          ))}
          </AnimatePresence>
        </div>
      )}
    </MotionPanel>
  );
}

function DetailsPanel({
  action,
  workItem,
  onExecute,
  busyActionId,
}: {
  action: ActionRecord | null;
  workItem: WorkItem | null;
  onExecute: (action: ActionRecord) => void;
  busyActionId: string;
}) {
  if (action) {
    const stages = deriveActionStages(action);
    return (
      <MotionPanel className="panel details-panel" delay={0.14}>
        <div className="panel-header">
          <div>
            <span className="eyebrow">Selected</span>
            <h2>{`${actionVerb(action.action_type)} ${shortId(action.action_id)}`}</h2>
          </div>
          <ClipboardList size={19} />
        </div>
        <StageTrack stages={stages} />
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
        {action.action_type === "browser_workflow" && (
          <>
            <WorkflowStepList title="Planned steps" steps={workflowStepsFromActionPayload(action)} />
            <WorkflowStepList title="Executed steps" steps={workflowStepsFromActionResult(action)} />
          </>
        )}
        {action.result && (
          <div className="result-box">
            <strong>Execution result</strong>
            <pre>{JSON.stringify(action.result, null, 2)}</pre>
          </div>
        )}
        <pre>{JSON.stringify(safeActionDetails(action), null, 2)}</pre>
      </MotionPanel>
    );
  }

  if (workItem) {
    return (
      <MotionPanel className="panel details-panel" delay={0.14}>
        <div className="panel-header">
          <div>
            <span className="eyebrow">Selected</span>
            <h2>{workItem.request_id ? `Request ${shortId(workItem.request_id)}` : "Running request"}</h2>
          </div>
          <FileText size={19} />
        </div>
        <StageTrack stages={deriveRequestStages(workItem)} />
        <div className="detail-grid">
          <div>
            <span>Status</span>
            <strong>{workItem.status}</strong>
          </div>
          <div>
            <span>Started</span>
            <strong>{formatDate(workItem.created_at)}</strong>
          </div>
        </div>
        <div className="reason-box">{workItem.final_response || workItem.error || "The manager is still working on this request."}</div>
        {workItem.workers.length > 0 && (
          <div className="worker-stack">
            {workItem.workers.map((worker) => (
              <div key={`${workItem.id}-${worker.agent}`}>
                <strong>{worker.agent}</strong>
                <p>{worker.content}</p>
              </div>
            ))}
          </div>
        )}
      </MotionPanel>
    );
  }

  return (
    <MotionPanel className="panel details-panel" delay={0.14}>
      <div className="panel-header">
        <div>
          <span className="eyebrow">Selected</span>
          <h2>Nothing selected</h2>
        </div>
        <Eye size={19} />
      </div>
      <div className="empty-state compact">Click a request or action to see stages, audit context, policy reason, and execution output.</div>
    </MotionPanel>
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
  const [selectedAuditIndex, setSelectedAuditIndex] = useState(0);
  const selectedAudit = auditRecords[selectedAuditIndex] || auditRecords[0] || null;

  return (
    <MotionPanel className="panel audit-panel" delay={0.18}>
      <div className="panel-header">
        <div>
          <span className="eyebrow">Audit</span>
          <h2>Request timeline</h2>
        </div>
        <Search size={19} />
      </div>
      <div className="audit-search">
        <input value={auditRequestId} onChange={(event) => setAuditRequestId(event.target.value)} placeholder="Paste request_id" aria-label="Audit request id" />
        <button className="button primary" type="button" onClick={onLoad} disabled={!auditRequestId.trim()}>
          Load
        </button>
      </div>
      {auditRecords.length > 0 && (
        <div className="timeline">
          <AnimatePresence initial={false}>
          {auditRecords.map((record, index) => (
            <motion.button
              className={`timeline-row ${selectedAuditIndex === index ? "selected" : ""}`}
              type="button"
              key={`${record.timestamp}-${index}`}
              onClick={() => setSelectedAuditIndex(index)}
              variants={itemMotion}
              initial="hidden"
              animate="visible"
              exit="exit"
              layout
            >
              <Dot state={record.allowed ? "ok" : "error"} />
              <div>
                <strong>{record.event_type}</strong>
                <span>
                  {record.from_agent} to {record.to_agent}
                </span>
                <p>{record.reason}</p>
              </div>
            </motion.button>
          ))}
          </AnimatePresence>
        </div>
      )}
      {selectedAudit && (
        <div className="evidence-card">
          <span className="eyebrow">Evidence</span>
          <strong>{selectedAudit.event_type}</strong>
          <p>{selectedAudit.message_summary || selectedAudit.reason}</p>
          <div className="evidence-grid">
            <span>from {selectedAudit.from_agent}</span>
            <span>to {selectedAudit.to_agent}</span>
            <span>{selectedAudit.allowed ? "allowed" : "blocked"}</span>
            <span>{formatTime(selectedAudit.timestamp)}</span>
          </div>
        </div>
      )}
      <pre className="audit-json">{auditJson || "No audit loaded."}</pre>
    </MotionPanel>
  );
}

function AgentFlowVisual({
  active,
  agents,
  selectedAgentName,
  onSelectAgent,
}: {
  active: boolean;
  agents: AgentInfo[];
  selectedAgentName: string;
  onSelectAgent: (agentName: string) => void;
}) {
  return (
    <div className={`agent-flow-visual ${active ? "active" : ""}`}>
      <svg viewBox="0 0 420 190" role="img" aria-label="Agent routing map">
        <defs>
          <linearGradient id="agentRouteGradient" x1="0" x2="1" y1="0" y2="0">
            <stop offset="0%" stopColor="#2563eb" />
            <stop offset="52%" stopColor="#0f766e" />
            <stop offset="100%" stopColor="#6d28d9" />
          </linearGradient>
        </defs>
        <path className="flow-path base" d="M48 96 C112 28 174 28 214 92 C246 144 306 154 374 88" />
        <path className="flow-path base secondary" d="M48 96 C116 160 184 160 214 98 C246 42 310 42 374 88" />
        <path className="flow-path energy" d="M48 96 C112 28 174 28 214 92 C246 144 306 154 374 88" />
        <path className="flow-path energy secondary" d="M48 96 C116 160 184 160 214 98 C246 42 310 42 374 88" />
      </svg>
      {agents.map((agent) => (
        <button
          className={`flow-node ${agent.nodeClass} ${selectedAgentName === agent.name ? "selected" : ""}`}
          type="button"
          key={agent.name}
          onClick={() => onSelectAgent(agent.name)}
        >
          {agent.icon}
          <span>{agent.label}</span>
        </button>
      ))}
    </div>
  );
}

function AgentMapPanel({ system, motionActive = false }: { system: SystemState; motionActive?: boolean }) {
  const [selectedAgentName, setSelectedAgentName] = useState("executive_manager");
  const agents: AgentInfo[] = [
    {
      icon: <ShieldCheck size={16} />,
      name: "org-control",
      label: "Gate",
      nodeClass: "input",
      detail: "Policy, audit, and execution gate.",
      current: system.health === "ok" ? "Accepting local requests through the trusted proxy." : "Needs a health check before you rely on it.",
      next: "Keeps every interface behind policy and audit.",
      state: system.health === "ok" ? "ok" : system.health,
    },
    {
      icon: <Bot size={16} />,
      name: "executive_manager",
      label: "Manager",
      nodeClass: "manager",
      detail: "Routes prompts to workers.",
      current: "Reads your mission and picks the next worker.",
      next: "Returns a final answer after worker summaries arrive.",
      state: "ok" as const,
    },
    {
      icon: <Search size={16} />,
      name: "research_worker",
      label: "Research",
      nodeClass: "research",
      detail: "Checks facts and constraints.",
      current: "Looks for relevant constraints and context.",
      next: "Hands findings back to the manager.",
      state: "ok" as const,
    },
    {
      icon: <ClipboardList size={16} />,
      name: "planning_worker",
      label: "Planning",
      nodeClass: "planning",
      detail: "Turns output into steps.",
      current: "Turns the request into ordered next steps.",
      next: "Flags anything that belongs in the approval queue.",
      state: "ok" as const,
    },
    {
      icon: <FileText size={16} />,
      name: "audit_log",
      label: "Audit",
      nodeClass: "audit",
      detail: "Records evidence for every request.",
      current: "Keeps request events readable from the timeline.",
      next: "Lets you verify what happened after a mission.",
      state: "ok" as const,
    },
  ];
  const selectedAgent = agents.find((agent) => agent.name === selectedAgentName) || agents[0];

  return (
    <MotionPanel className="panel agent-map" delay={0.08}>
      <div className="panel-header">
        <div>
          <span className="eyebrow">Agents</span>
          <h2>Who does what</h2>
        </div>
        <Bot size={19} />
      </div>
      <AgentFlowVisual
        active={system.health === "ok" && motionActive}
        agents={agents}
        selectedAgentName={selectedAgentName}
        onSelectAgent={setSelectedAgentName}
      />
      <div className="agent-spotlight">
        <span className={`status-pill ${selectedAgent.state}`}>{selectedAgent.label}</span>
        <strong>{selectedAgent.current}</strong>
        <p>{selectedAgent.next}</p>
      </div>
      <div className="agent-list">
        {agents.map((agent, index) => (
          <motion.button
            className={`agent-row ${selectedAgentName === agent.name ? "selected" : ""}`}
            type="button"
            key={agent.name}
            onClick={() => setSelectedAgentName(agent.name)}
            variants={itemMotion}
            initial="hidden"
            animate="visible"
            transition={{ delay: 0.08 + index * 0.04 }}
          >
            <span className="agent-icon">{agent.icon}</span>
            <div>
              <strong>{agent.name}</strong>
              <p>{agent.detail}</p>
            </div>
            <Dot state={agent.state} />
          </motion.button>
        ))}
      </div>
    </MotionPanel>
  );
}

function RepairPanel({
  hasError,
  onAsk,
}: {
  hasError: boolean;
  onAsk: (message: string) => void;
}) {
  return (
    <MotionPanel className={`panel repair-panel ${hasError ? "attention" : ""}`} delay={0.12}>
      <div className="panel-header">
        <div>
          <span className="eyebrow">Recovery</span>
          <h2>{hasError ? "Fix path ready" : "Self-check route"}</h2>
        </div>
        <Wrench size={19} />
      </div>
      <p>
        {hasError
          ? "The UI can ask the manager to diagnose the problem. Actual repair actions still go through the queue."
          : "Use this when something feels off. It creates a normal audited request."}
      </p>
      <button className="button" type="button" onClick={() => onAsk("Check system readiness and propose the safest repair path.")}>
        <Zap size={16} />
        Diagnose
      </button>
      <div className="command-stack">
        <code>docker compose ps</code>
        <code>docker compose up -d --build</code>
      </div>
    </MotionPanel>
  );
}

function deriveOutcomes(workItems: WorkItem[], actions: ActionRecord[]): OutcomeRecord[] {
  const requestOutcomes = workItems
    .filter((item) => item.status !== "running")
    .map((item) => ({
      id: item.id,
      kind: "request" as const,
      title: item.prompt,
      summary: summarizeText(item.final_response || item.error || "No final response yet."),
      status: item.status,
      timestamp: item.created_at,
      request_id: item.request_id,
      detail: item.final_response || item.error || "This request has not produced a final result.",
      workItem: item,
    }));

  const actionOutcomes = actions
    .filter(
      (action) =>
        action.status === "executed" ||
        action.status === "approved" ||
        action.status === "rejected" ||
        action.status === "blocked" ||
        action.status === "failed",
    )
    .map((action) => {
      const resultText = formatActionResult(action.result);
      const detail = resultText || action.decision.reason;
      return {
        id: action.action_id,
        kind: "action" as const,
        title: `${actionVerb(action.action_type)} ${shortId(action.action_id)}`,
        summary: summarizeText(detail),
        status: action.status,
        timestamp: action.updated_at,
        request_id: action.request_id,
        detail,
        action,
      };
    });

  return [...requestOutcomes, ...actionOutcomes]
    .sort((a, b) => new Date(b.timestamp).getTime() - new Date(a.timestamp).getTime())
    .slice(0, 16);
}

function SimpleChatPanel({
  messages,
  busy,
  onSubmit,
}: {
  messages: ChatMessage[];
  busy: boolean;
  onSubmit: (message: string) => void;
}) {
  const [message, setMessage] = useState("");
  const visibleMessages = messages.slice(-8);
  const quickPrompts = [
    "Run a simple smoke test",
    "What is happening right now?",
    "Summarize recent outcomes",
    "What should I pay attention to next?",
  ];

  function submit() {
    const next = message.trim();
    if (!next || busy) {
      return;
    }
    onSubmit(next);
    setMessage("");
  }

  return (
    <MotionPanel className="simple-chat-panel" delay={0.04}>
      <div className="simple-chat-thread" aria-live="polite">
        <AnimatePresence initial={false}>
          {visibleMessages.map((item) => (
            <motion.article className={`simple-message ${item.role}`} key={item.id} variants={itemMotion} initial="hidden" animate="visible" exit="exit">
              <div className="simple-bubble">
                <p>{item.content}</p>
                {item.request_id && <span>request {shortId(item.request_id)}</span>}
              </div>
              {item.workers && (
                <div className="simple-worker-strip">
                  {item.workers.map((worker) => (
                    <span key={`${item.id}-${worker.agent}`}>{worker.agent.replace("_", " ")}</span>
                  ))}
                </div>
              )}
            </motion.article>
          ))}
        </AnimatePresence>
      </div>
      <div className="simple-quick-prompts" aria-label="Quick prompts">
        {quickPrompts.map((prompt) => (
          <button type="button" key={prompt} onClick={() => onSubmit(prompt)} disabled={busy}>
            {prompt}
          </button>
        ))}
      </div>
      <div className="simple-input-card">
        <textarea
          value={message}
          onChange={(event) => setMessage(event.target.value)}
          placeholder="Ask anything. Example: what should I pay attention to right now?"
          rows={4}
          aria-label="Ask Agent Org"
          onKeyDown={(event) => {
            if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
              submit();
            }
          }}
        />
        <button className="button primary simple-send" type="button" onClick={submit} disabled={busy || !message.trim()}>
          <Send size={18} />
          {busy ? "Working" : "Ask"}
        </button>
      </div>
    </MotionPanel>
  );
}

function NowPanel({
  workItems,
  selectedWorkId,
  actions,
  busyActionId,
  onSelectWork,
  onSelectAction,
  onApprove,
  onReject,
  onSteer,
}: {
  workItems: WorkItem[];
  selectedWorkId: string;
  actions: ActionRecord[];
  busyActionId: string;
  onSelectWork: (workItem: WorkItem) => void;
  onSelectAction: (action: ActionRecord) => void;
  onApprove: (action: ActionRecord) => void;
  onReject: (action: ActionRecord) => void;
  onSteer: (message: string) => void;
}) {
  const [steerText, setSteerText] = useState("");
  const running = workItems.filter((item) => item.status === "running");
  const recent = workItems.slice().sort((a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime());
  const selected = recent.find((item) => item.id === selectedWorkId) || running[0] || recent[0] || null;
  const proposed = actions.filter((action) => action.status === "proposed").slice(0, 3);

  function steer() {
    const next = steerText.trim();
    if (!next) {
      return;
    }
    const context = selected?.request_id ? `Follow up on request ${selected.request_id}: ${next}` : next;
    onSteer(context);
    setSteerText("");
  }

  return (
    <MotionPanel className="simple-now-panel" delay={0.08}>
      <div className="simple-panel-head">
        <div>
          <span className="eyebrow">Happening now</span>
          <h2>{selected ? summarizeText(selected.prompt, 72) : "Nothing is running"}</h2>
        </div>
        <span className={`status-pill ${selected?.status || "complete"}`}>{selected?.status || "idle"}</span>
      </div>

      {selected ? (
        <>
          <StageTrack stages={deriveRequestStages(selected)} />
          <div className="simple-steer">
            <input
              value={steerText}
              onChange={(event) => setSteerText(event.target.value)}
              placeholder="Steer or ask a follow-up about this work"
              aria-label="Steer current work"
            />
            <button className="button" type="button" onClick={steer} disabled={!steerText.trim()}>
              Steer
            </button>
          </div>
        </>
      ) : (
        <div className="empty-state compact">Start with the chat box. I will show the work here as it happens.</div>
      )}

      {recent.length > 1 && (
        <div className="simple-work-list">
          {recent.slice(0, 4).map((item) => (
            <button className={`simple-work-row ${selected?.id === item.id ? "selected" : ""}`} type="button" key={item.id} onClick={() => onSelectWork(item)}>
              <span className={`status-pill ${item.status}`}>{item.status}</span>
              <strong>{summarizeText(item.prompt, 82)}</strong>
            </button>
          ))}
        </div>
      )}

      {proposed.length > 0 && (
        <div className="simple-approval-strip">
          <span className="eyebrow">Needs your approval</span>
          {proposed.map((action) => (
            <div className="simple-approval-card" key={action.action_id}>
              <button type="button" onClick={() => onSelectAction(action)}>
                <strong>{actionVerb(action.action_type)}</strong>
                <span>{summarizeText(action.description, 86)}</span>
              </button>
              <div>
                <button className="button small primary" type="button" onClick={() => onApprove(action)} disabled={busyActionId === action.action_id}>
                  Approve
                </button>
                <button className="button small danger" type="button" onClick={() => onReject(action)} disabled={busyActionId === action.action_id}>
                  Deny
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </MotionPanel>
  );
}

function OutcomesPanel({
  outcomes,
  selectedOutcomeId,
  onSelectOutcome,
  onAsk,
}: {
  outcomes: OutcomeRecord[];
  selectedOutcomeId: string;
  onSelectOutcome: (outcome: OutcomeRecord) => void;
  onAsk: (message: string) => void;
}) {
  const [question, setQuestion] = useState("");
  const selected = outcomes.find((outcome) => outcome.id === selectedOutcomeId) || outcomes[0] || null;

  function askAboutOutcome() {
    if (!selected || !question.trim()) {
      return;
    }
    onAsk(`Help me understand this outcome. Outcome: ${selected.title}. Summary: ${selected.summary}. My question: ${question.trim()}`);
    setQuestion("");
  }

  return (
    <MotionPanel className="simple-outcomes-panel" delay={0.12}>
      <div className="simple-panel-head">
        <div>
          <span className="eyebrow">Outcomes</span>
          <h2>What finished and what it means</h2>
        </div>
        <FileText size={19} />
      </div>

      {outcomes.length === 0 ? (
        <div className="empty-state compact">Completed work will show up here as short summaries.</div>
      ) : (
        <div className="outcome-layout">
          <div className="outcome-list">
            {outcomes.map((outcome) => (
              <button className={`outcome-row ${selected?.id === outcome.id ? "selected" : ""}`} type="button" key={outcome.id} onClick={() => onSelectOutcome(outcome)}>
                <span className={`status-pill ${outcome.status}`}>{outcome.kind}</span>
                <strong>{summarizeText(outcome.title, 76)}</strong>
                <p>{outcome.summary}</p>
              </button>
            ))}
          </div>
          {selected && (
            <div className="outcome-detail">
              <span className={`status-pill ${selected.status}`}>{selected.status}</span>
              <h3>{selected.title}</h3>
              <p>{selected.summary}</p>
              <details>
                <summary>Show details</summary>
                <pre>{selected.detail}</pre>
              </details>
              <div className="outcome-question">
                <input
                  value={question}
                  onChange={(event) => setQuestion(event.target.value)}
                  placeholder="Ask about this outcome"
                  aria-label="Ask about selected outcome"
                />
                <button className="button" type="button" onClick={askAboutOutcome} disabled={!question.trim()}>
                  Ask
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </MotionPanel>
  );
}

function DailyAssistantPanel({
  results,
  busy,
  onAssist,
  onAsk,
}: {
  results: DailyAssistResult[];
  busy: boolean;
  onAssist: (task: string, content: string, urls: string[], tone: string) => void;
  onAsk: (message: string) => void;
}) {
  const [task, setTask] = useState("");
  const [content, setContent] = useState("");
  const [urlText, setUrlText] = useState("");
  const [tone, setTone] = useState("clear");
  const [selectedId, setSelectedId] = useState("");
  const [question, setQuestion] = useState("");
  const selected = results.find((result) => result.action_id === selectedId) || results[0] || null;

  function run() {
    const cleanTask = task.trim();
    if (!cleanTask || busy) {
      return;
    }
    const urls = urlText
      .split(/[\s,]+/)
      .map((item) => item.trim())
      .filter(Boolean)
      .slice(0, 3);
    onAssist(cleanTask, content.trim(), urls, tone);
    setTask("");
    setContent("");
    setUrlText("");
  }

  function askAboutResult() {
    if (!selected || !question.trim()) {
      return;
    }
    onAsk(
      `About the daily assistant result for "${selected.task}". Summary: ${summarizeText(selected.summary, 600)}. My question: ${question.trim()}`,
    );
    setQuestion("");
  }

  return (
    <MotionPanel className="simple-daily-panel" delay={0.08}>
      <div className="simple-panel-head">
        <div>
          <span className="eyebrow">Daily assistant</span>
          <h2>Summarize and draft replies</h2>
        </div>
        <MessageSquareText size={19} />
      </div>

      <div className="daily-form">
        <input
          value={task}
          onChange={(event) => setTask(event.target.value)}
          placeholder="What do you want from this? e.g. summarize and draft a reply"
          aria-label="Daily assistant task"
        />
        <textarea
          value={content}
          onChange={(event) => setContent(event.target.value)}
          placeholder="Paste text here. The raw paste is processed transiently and not stored."
          rows={5}
          aria-label="Pasted content"
        />
        <div className="daily-controls">
          <input
            value={urlText}
            onChange={(event) => setUrlText(event.target.value)}
            placeholder="Optional public URLs, up to 3"
            aria-label="Optional public URLs"
          />
          <select value={tone} onChange={(event) => setTone(event.target.value)} aria-label="Draft tone">
            <option value="clear">Clear</option>
            <option value="friendly">Friendly</option>
            <option value="professional">Professional</option>
            <option value="concise">Concise</option>
          </select>
          <button className="button primary" type="button" onClick={run} disabled={busy || !task.trim()}>
            <FileText size={16} />
            {busy ? "Drafting" : "Handle"}
          </button>
        </div>
      </div>

      {busy && (
        <div className="daily-working" aria-live="polite">
          <Radio size={15} />
          <span>Context, reply, decision, and manager workers are preparing the result.</span>
        </div>
      )}

      {results.length > 0 && (
        <div className="daily-results">
          <div className="daily-result-list">
            {results.map((result) => (
              <button
                className={`daily-result-row ${selected?.action_id === result.action_id ? "selected" : ""}`}
                type="button"
                key={result.action_id}
                onClick={() => setSelectedId(result.action_id)}
              >
                <strong>{summarizeText(result.task, 70)}</strong>
                <span>{shortId(result.request_id)}</span>
              </button>
            ))}
          </div>
          {selected && (
            <div className="daily-result-detail">
              <span className="opportunity-engine">model: {selected.model_used}</span>
              <h3>Summary</h3>
              <p>{selected.summary}</p>
              {selected.draft_reply && (
                <>
                  <h3>Draft reply</h3>
                  <pre>{selected.draft_reply}</pre>
                </>
              )}
              {selected.key_points.length > 0 && (
                <>
                  <h3>Key points</h3>
                  <ul>
                    {selected.key_points.map((item, index) => (
                      <li key={`${selected.action_id}-point-${index}`}>{item}</li>
                    ))}
                  </ul>
                </>
              )}
              {selected.next_actions.length > 0 && (
                <>
                  <h3>Next actions</h3>
                  <ul>
                    {selected.next_actions.map((item, index) => (
                      <li key={`${selected.action_id}-next-${index}`}>{item}</li>
                    ))}
                  </ul>
                </>
              )}
              {selected.sources.length > 0 && (
                <>
                  <h3>Sources</h3>
                  <ul>
                    {selected.sources.map((source) => (
                      <li key={source}>
                        <a href={source} target="_blank" rel="noreferrer">
                          {source}
                        </a>
                      </li>
                    ))}
                  </ul>
                </>
              )}
              <div className="outcome-question">
                <input
                  value={question}
                  onChange={(event) => setQuestion(event.target.value)}
                  placeholder="Ask about this result"
                  aria-label="Ask about daily assistant result"
                />
                <button className="button" type="button" onClick={askAboutResult} disabled={!question.trim()}>
                  Ask
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </MotionPanel>
  );
}

function TaskQueuePanel({ tasks }: { tasks: PendingTask[] }) {
  return (
    <MotionPanel className="simple-opportunity-panel" delay={0.08}>
      <div className="simple-panel-head">
        <div>
          <span className="eyebrow">Waiting on you</span>
          <h2>Your task queue</h2>
        </div>
        <ListChecks size={19} />
      </div>
      {tasks.length === 0 ? (
        <div className="empty-state compact">
          Nothing is waiting on you. The agent does what it safely can on its own and only queues a
          task here when it genuinely needs you, like solving a CAPTCHA in a signup it is doing as you.
        </div>
      ) : (
        <div className="outcome-list">
          {tasks.map((task) => (
            <div className="outcome-row" key={task.action_id}>
              <span className={`status-pill ${task.needs === "resume" ? "running" : "proposed"}`}>
                {task.needs === "resume" ? "solve and resume" : "approve"}
              </span>
              <strong>{summarizeText(`${task.action_type} ${task.target}`, 80)}</strong>
              <p>
                {task.awaiting ? `${summarizeText(task.awaiting, 90)} | ` : ""}
                {task.needs === "resume"
                  ? `solve it live, then /org resume ${task.action_id.slice(0, 8)}`
                  : "approve it below or from Telegram"}
              </p>
            </div>
          ))}
        </div>
      )}
    </MotionPanel>
  );
}

function formatProgressDetail(detail: Record<string, string | number>): string {
  const parts = Object.entries(detail).map(([key, value]) => `${key} ${value}`);
  return parts.join(", ");
}

function formatElapsed(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds));
  if (total < 60) {
    return `${total}s`;
  }
  return `${Math.floor(total / 60)}m ${total % 60}s`;
}

function ResearchPanel({
  runs,
  busy,
  progress,
  onRun,
}: {
  runs: ResearchRunResult[];
  busy: boolean;
  progress: ResearchProgress | null;
  onRun: (topic: string) => void;
}) {
  const [topic, setTopic] = useState("");
  const [selectedId, setSelectedId] = useState("");
  const selected = runs.find((run) => run.action_id === selectedId) || runs[0] || null;

  function run() {
    const next = topic.trim();
    if (!next || busy) {
      return;
    }
    onRun(next);
    setTopic("");
  }

  return (
    <MotionPanel className="simple-opportunity-panel" delay={0.12}>
      <div className="simple-panel-head">
        <div>
          <span className="eyebrow">Grounded research</span>
          <h2>Verified deep research</h2>
        </div>
        <Search size={19} />
      </div>

      <div className="opportunity-launch">
        <textarea
          value={topic}
          onChange={(event) => setTopic(event.target.value)}
          placeholder="Describe what to find and every constraint, e.g. a 2 bedroom rental near St Clair West with a real gym, AC, under $2,800"
          aria-label="Research brief"
          rows={3}
        />
        <button className="button primary" type="button" onClick={run} disabled={busy || !topic.trim()}>
          <ShieldCheck size={16} />
          {busy ? "Researching" : "Research"}
        </button>
      </div>

      {busy && (
        <div className="opportunity-scanning" aria-live="polite">
          <Radio size={15} />
          {progress ? (
            <span>
              {formatElapsed(progress.elapsed_seconds)} elapsed | {progress.stage.replace(/_/g, " ")}
              {Object.keys(progress.detail).length > 0 ? ` (${formatProgressDetail(progress.detail)})` : ""}
              {typeof progress.counters.pages_fetched === "number"
                ? ` | ${progress.counters.pages_fetched} pages fetched`
                : ""}
              {typeof progress.counters.model_calls === "number"
                ? `, ${progress.counters.model_calls} model calls`
                : ""}
            </span>
          ) : (
            <span>Searching, fetching, and verifying sources. Slow on purpose: every fact must be quoted from a fetched page.</span>
          )}
        </div>
      )}

      {runs.length === 0 ? (
        <div className="empty-state compact">
          No research runs yet. Results show only facts quoted from fetched pages; anything a source does not state comes
          back as Unknown instead of a guess.
        </div>
      ) : (
        <div className="outcome-layout">
          <div className="outcome-list">
            {runs.map((item) => (
              <button
                className={`outcome-row ${selected?.action_id === item.action_id ? "selected" : ""}`}
                type="button"
                key={item.action_id}
                onClick={() => setSelectedId(item.action_id)}
              >
                <span className="status-pill executed">{item.verified.length} verified</span>
                <strong>{summarizeText(item.objective, 70)}</strong>
                <p>
                  {item.provenance.length} pages fetched, {item.could_not_verify.length} could not be verified
                </p>
              </button>
            ))}
          </div>
          {selected && (
            <div className="outcome-detail">
              <span className="status-pill executed">{selected.provenance.length} sources fetched</span>
              <h3>{summarizeText(selected.objective, 110)}</h3>
              {selected.verified.length === 0 && (
                <p>
                  No result could be fully verified this run. Nothing was invented to fill the gap; see the leads and
                  coverage notes below.
                </p>
              )}
              {selected.verified.map((record, index) => (
                <div className="opportunity-candidate" key={`${selected.action_id}-ver-${index}`}>
                  <div className="opportunity-candidate-head">
                    <span className="opportunity-score">{Math.round(record.support_score * 100)}%</span>
                    <strong>{summarizeText(record.title, 90)}</strong>
                  </div>
                  <p>
                    <a href={record.primary_url} target="_blank" rel="noreferrer">
                      {summarizeText(record.primary_url, 90)}
                    </a>{" "}
                    | freshness: {record.freshness}
                  </p>
                  <ul>
                    {record.fields.map((field) => (
                      <li key={`${selected.action_id}-ver-${index}-${field.field}`}>
                        {field.field}: {summarizeText(field.value, 90)}
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
              {selected.could_not_verify.length > 0 && (
                <details>
                  <summary>Could not verify ({selected.could_not_verify.length}), leads only</summary>
                  <ul>
                    {selected.could_not_verify.slice(0, 6).map((record, index) => (
                      <li key={`${selected.action_id}-unv-${index}`}>
                        {summarizeText(record.title, 70)}{" "}
                        <a href={record.primary_url} target="_blank" rel="noreferrer">
                          {summarizeText(record.primary_url, 70)}
                        </a>
                      </li>
                    ))}
                  </ul>
                </details>
              )}
              {selected.coverage_notes.length > 0 && (
                <div className="opportunity-candidates">
                  {selected.coverage_notes.map((note, index) => (
                    <p key={`${selected.action_id}-note-${index}`}>{summarizeText(note, 170)}</p>
                  ))}
                </div>
              )}
              {(selected.requirements || []).length > 0 && (
                <div className="opportunity-candidates">
                  <p><strong>To get further, this needs:</strong></p>
                  {(selected.requirements || []).map((item, index) => (
                    <p key={`${selected.action_id}-req-${index}`}>{summarizeText(item, 220)}</p>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </MotionPanel>
  );
}

function OpportunityPanel({
  scans,
  busy,
  onScan,
  onAsk,
}: {
  scans: OpportunityScanResult[];
  busy: boolean;
  onScan: (topic: string) => void;
  onAsk: (message: string) => void;
}) {
  const [topic, setTopic] = useState("");
  const [selectedId, setSelectedId] = useState("");
  const [question, setQuestion] = useState("");
  const presets = [
    "AI automation side hustles",
    "Print-on-demand niches",
    "Newsletter monetization",
    "Underpriced freelance skills",
  ];
  const selected = scans.find((scan) => scan.action_id === selectedId) || scans[0] || null;

  function scan(value = topic) {
    const next = value.trim();
    if (!next || busy) {
      return;
    }
    onScan(next);
    setTopic("");
  }

  function askAboutReport() {
    if (!selected || !question.trim()) {
      return;
    }
    onAsk(
      `About the opportunity scan for "${selected.topic}". Report: ${summarizeText(selected.report, 600)}. My question: ${question.trim()}`,
    );
    setQuestion("");
  }

  return (
    <MotionPanel className="simple-opportunity-panel" delay={0.1}>
      <div className="simple-panel-head">
        <div>
          <span className="eyebrow">Opportunity scout</span>
          <h2>Find ways to make money</h2>
        </div>
        <Compass size={19} />
      </div>

      <div className="opportunity-launch">
        <input
          value={topic}
          onChange={(event) => setTopic(event.target.value)}
          placeholder="Topic to scout, e.g. weekend micro-SaaS ideas"
          aria-label="Opportunity topic"
          onKeyDown={(event) => {
            if (event.key === "Enter") {
              scan();
            }
          }}
        />
        <button className="button primary" type="button" onClick={() => scan()} disabled={busy || !topic.trim()}>
          <TrendingUp size={16} />
          {busy ? "Scanning" : "Find"}
        </button>
      </div>
      <div className="opportunity-presets" aria-label="Suggested topics">
        {presets.map((preset) => (
          <button type="button" key={preset} onClick={() => scan(preset)} disabled={busy}>
            {preset}
          </button>
        ))}
      </div>

      {busy && (
        <div className="opportunity-scanning" aria-live="polite">
          <Radio size={15} />
          <span>Scout, scraper, triage, verify, and report are working in parallel...</span>
        </div>
      )}

      {scans.length === 0 ? (
        <div className="empty-state compact">
          No scans yet. Pick a topic and the discovery team returns a ranked, sourced report. Real money, posts, and account
          actions still wait for your approval.
        </div>
      ) : (
        <div className="outcome-layout">
          <div className="outcome-list">
            {scans.map((item) => (
              <button
                className={`outcome-row ${selected?.action_id === item.action_id ? "selected" : ""}`}
                type="button"
                key={item.action_id}
                onClick={() => setSelectedId(item.action_id)}
              >
                <span className="status-pill executed">{item.leads.length} leads</span>
                <strong>{summarizeText(item.topic, 70)}</strong>
                <p>{summarizeText(item.report, 96)}</p>
              </button>
            ))}
          </div>
          {selected && (
            <div className="outcome-detail">
              <span className="status-pill executed">{selected.sources.length} sources</span>
              <span className="opportunity-engine">engine: {selected.engine_used}</span>
              <h3>{selected.topic}</h3>
              <p>{summarizeText(selected.report, 280)}</p>
              <details>
                <summary>Show full report</summary>
                <pre>{selected.report}</pre>
              </details>
              {selected.candidates.length > 0 && (
                <div className="opportunity-candidates">
                  {selected.candidates.map((candidate, index) => (
                    <div className="opportunity-candidate" key={`${selected.action_id}-cand-${index}`}>
                      <div className="opportunity-candidate-head">
                        <span className="opportunity-score">{candidate.score}</span>
                        <strong>{candidate.title}</strong>
                      </div>
                      {candidate.summary && <p>{summarizeText(candidate.summary, 180)}</p>}
                      <div className="opportunity-candidate-meta">
                        {candidate.time_to_test && <span>test: {candidate.time_to_test}</span>}
                        {candidate.cost && <span>{candidate.cost}</span>}
                        <span className={`status-pill ${candidate.risk}`}>risk {candidate.risk}</span>
                      </div>
                      {candidate.next_actions.length > 0 && (
                        <ul className="opportunity-next-actions">
                          {candidate.next_actions.slice(0, 3).map((action, actionIndex) => (
                            <li key={`${selected.action_id}-cand-${index}-act-${actionIndex}`}>{action}</li>
                          ))}
                        </ul>
                      )}
                    </div>
                  ))}
                </div>
              )}
              {selected.leads.length > 0 && (
                <div className="opportunity-leads">
                  {selected.leads.map((lead, index) => (
                    <div className="opportunity-lead" key={`${selected.action_id}-${index}`}>
                      <strong>{lead.title || lead.url}</strong>
                      {lead.snippet && <p>{summarizeText(lead.snippet, 160)}</p>}
                      {lead.triage && <span className="opportunity-triage">{summarizeText(lead.triage, 160)}</span>}
                      {lead.url && (
                        <a href={lead.url} target="_blank" rel="noreferrer noopener">
                          {lead.url}
                        </a>
                      )}
                    </div>
                  ))}
                </div>
              )}
              <div className="outcome-question">
                <input
                  value={question}
                  onChange={(event) => setQuestion(event.target.value)}
                  placeholder="Ask about these opportunities"
                  aria-label="Ask about opportunities"
                />
                <button className="button" type="button" onClick={askAboutReport} disabled={!question.trim()}>
                  Ask
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </MotionPanel>
  );
}

function MaintenancePanel({
  report,
  busy,
  onRefresh,
  onReview,
  onAsk,
}: {
  report: MaintenanceReport | null;
  busy: boolean;
  onRefresh: () => void;
  onReview: () => void;
  onAsk: (message: string) => void;
}) {
  const failedChecks = report?.checks.filter((check) => check.status === "failed") || [];
  const warningChecks = report?.checks.filter((check) => check.status === "warning") || [];
  const status = report?.status || "unknown";
  const nextActions = report?.recommended_next_actions || [];

  return (
    <MotionPanel className="simple-maintenance-panel" delay={0.11}>
      <div className="simple-panel-head">
        <div>
          <span className="eyebrow">Maintenance</span>
          <h2>Health, failures, and self-improvement</h2>
        </div>
        <Wrench size={19} />
      </div>

      <div className="maintenance-summary">
        <span className={`status-pill ${status}`}>{status}</span>
        <strong>{report ? summarizeText(report.summary, 150) : "No maintenance report yet"}</strong>
        <p>
          {report
            ? `${report.checks.length} checks, ${report.findings.length} findings, ${report.skill_proposals.length} skill drafts`
            : "Run a local review to inspect the action ledger and create a report."}
        </p>
      </div>

      <div className="maintenance-actions">
        <button className="button primary" type="button" onClick={onReview} disabled={busy}>
          <ListChecks size={16} />
          {busy ? "Reviewing" : "Review now"}
        </button>
        <button className="button" type="button" onClick={onRefresh} disabled={busy}>
          <RefreshCcw size={16} />
          Latest
        </button>
      </div>

      {report && (
        <div className="maintenance-grid">
          <div className="maintenance-card">
            <span className="eyebrow">Failed checks</span>
            <strong>{failedChecks.length}</strong>
            <p>{failedChecks[0]?.summary || warningChecks[0]?.summary || "No failed checks in the latest report."}</p>
          </div>
          <div className="maintenance-card">
            <span className="eyebrow">Failed actions</span>
            <strong>{report.failed_actions.length}</strong>
            <p>{report.failed_actions[0]?.summary || "No failed or blocked actions reported."}</p>
          </div>
          <div className="maintenance-card">
            <span className="eyebrow">Stale approvals</span>
            <strong>{report.stale_actions.length}</strong>
            <p>{report.stale_actions[0]?.summary || "No stale approvals reported."}</p>
          </div>
        </div>
      )}

      {nextActions.length > 0 && (
        <div className="maintenance-list">
          <span className="eyebrow">Recommended next</span>
          {nextActions.slice(0, 4).map((item, index) => (
            <button
              type="button"
              key={`${report?.report_id || "report"}-next-${index}`}
              onClick={() => onAsk(`Help me handle this maintenance recommendation: ${item}`)}
            >
              {item}
            </button>
          ))}
        </div>
      )}

      {report?.skill_proposals.length ? (
        <details className="maintenance-details">
          <summary>Skill drafts</summary>
          <ul>
            {report.skill_proposals.slice(0, 5).map((item, index) => (
              <li key={`${report.report_id}-skill-${index}`}>{item}</li>
            ))}
          </ul>
        </details>
      ) : null}
    </MotionPanel>
  );
}

function ToolsDrawer({
  open,
  onClose,
  system,
  hasSystemError,
  actions,
  selectedAction,
  selectedWorkItem,
  busyActionId,
  busyCreate,
  motionActive,
  auditRequestId,
  auditRecords,
  auditJson,
  setAuditRequestId,
  onRefreshActions,
  onSelectAction,
  onApprove,
  onReject,
  onExecute,
  onProposeAction,
  onAsk,
  onLoadAudit,
}: {
  open: boolean;
  onClose: () => void;
  system: SystemState;
  hasSystemError: boolean;
  actions: ActionRecord[];
  selectedAction: ActionRecord | null;
  selectedWorkItem: WorkItem | null;
  busyActionId: string;
  busyCreate: boolean;
  motionActive: boolean;
  auditRequestId: string;
  auditRecords: AuditRecord[];
  auditJson: string;
  setAuditRequestId: (value: string) => void;
  onRefreshActions: () => void;
  onSelectAction: (action: ActionRecord) => void;
  onApprove: (action: ActionRecord) => void;
  onReject: (action: ActionRecord) => void;
  onExecute: (action: ActionRecord) => void;
  onProposeAction: (form: ActionFormState) => void;
  onAsk: (message: string) => void;
  onLoadAudit: () => void;
}) {
  if (!open) {
    return null;
  }

  return (
    <div className="tools-overlay" role="dialog" aria-modal="true" aria-label="Tools and details">
      <button className="tools-scrim" type="button" onClick={onClose} aria-label="Close tools overlay" />
      <aside className="tools-drawer">
        <div className="tools-head">
          <div>
            <span className="eyebrow">Behind the scenes</span>
            <h2>Tools and details</h2>
          </div>
          <button className="icon-button" type="button" onClick={onClose} aria-label="Close tools">
            <X size={17} />
          </button>
        </div>
        <div className="tools-stack">
          <ActionQueue
            actions={actions}
            selectedActionId={selectedAction?.action_id || ""}
            onRefresh={onRefreshActions}
            onSelect={onSelectAction}
            onApprove={onApprove}
            onReject={onReject}
            onExecute={onExecute}
            busyActionId={busyActionId}
          />
          <DetailsPanel action={selectedAction} workItem={selectedWorkItem} onExecute={onExecute} busyActionId={busyActionId} />
          <AuditViewer
            auditRequestId={auditRequestId}
            setAuditRequestId={setAuditRequestId}
            auditRecords={auditRecords}
            auditJson={auditJson}
            onLoad={onLoadAudit}
          />
          <AgentMapPanel system={system} motionActive={motionActive} />
          <RepairPanel hasError={hasSystemError} onAsk={onAsk} />
          <ActionComposer onSubmit={onProposeAction} busy={busyCreate} />
        </div>
      </aside>
    </div>
  );
}

function countActions(actions: ActionRecord[]): Record<ActionStatus, number> {
  const next: Record<ActionStatus, number> = {
    proposed: 0,
    approved: 0,
    rejected: 0,
    executed: 0,
    blocked: 0,
    failed: 0,
  };
  for (const action of actions) {
    next[action.status] += 1;
  }
  return next;
}

function App() {
  const [system, setSystem] = useState<SystemState>(emptySystem);
  const [actions, setActions] = useState<ActionRecord[]>([]);
  const [selectedAction, setSelectedAction] = useState<ActionRecord | null>(null);
  const [selectedWorkId, setSelectedWorkId] = useState("");
  const [selectedOutcomeId, setSelectedOutcomeId] = useState("");
  const [workItems, setWorkItems] = useState<WorkItem[]>([]);
  const [pendingTasks, setPendingTasks] = useState<PendingTask[]>([]);
  const [chatMessages, setChatMessages] = useState<ChatMessage[]>([
    {
      id: "welcome",
      role: "assistant",
      content: "Tell me what you want done. I will route the work, show what is happening, and ask only when something needs your approval.",
    },
  ]);
  const [auditRequestId, setAuditRequestId] = useState("");
  const [auditRecords, setAuditRecords] = useState<AuditRecord[]>([]);
  const [auditJson, setAuditJson] = useState("");
  const [notice, setNotice] = useState("");
  const [toolsOpen, setToolsOpen] = useState(false);
  const [busyStatus, setBusyStatus] = useState(false);
  const [busyActionId, setBusyActionId] = useState("");
  const [busyRequest, setBusyRequest] = useState(false);
  const [busyCreate, setBusyCreate] = useState(false);
  const [opportunityScans, setOpportunityScans] = useState<OpportunityScanResult[]>([]);
  const [researchRuns, setResearchRuns] = useState<ResearchRunResult[]>([]);
  const [busyResearch, setBusyResearch] = useState(false);
  const [researchProgress, setResearchProgress] = useState<ResearchProgress | null>(null);
  const [busyScan, setBusyScan] = useState(false);
  const [dailyAssistResults, setDailyAssistResults] = useState<DailyAssistResult[]>([]);
  const [busyDaily, setBusyDaily] = useState(false);
  const [maintenanceReport, setMaintenanceReport] = useState<MaintenanceReport | null>(null);
  const [busyMaintenance, setBusyMaintenance] = useState(false);

  const actionCounts = useMemo(() => countActions(actions), [actions]);
  const selectedWorkItem = useMemo(() => workItems.find((item) => item.id === selectedWorkId) || null, [selectedWorkId, workItems]);
  const outcomes = useMemo(() => deriveOutcomes(workItems, actions), [workItems, actions]);
  const activeWorkCount = workItems.filter((item) => item.status === "running").length;
  const hasSystemError = system.health === "error" || system.models === "error";
  const systemReady = system.health === "ok" && system.models === "ok";
  const hasPendingApproval = actionCounts.proposed > 0;
  const motionActive =
    busyRequest ||
    busyStatus ||
    busyCreate ||
    busyScan ||
    busyResearch ||
    busyDaily ||
    busyMaintenance ||
    Boolean(busyActionId) ||
    activeWorkCount > 0;
  const attentionActive = hasPendingApproval || hasSystemError;

  function handleApiError(error: unknown) {
    const apiError = error as ApiError;
    if (apiError.status === 401) {
      setNotice("Trusted proxy rejected the request. Run token setup and rebuild the stack.");
      return;
    }
    setNotice(apiError.message || "Request failed.");
  }

  // A research run is one long synchronous POST (live runs have measured 17+ minutes),
  // so while it is in flight, poll the bounded progress file the run trace writes and
  // show the live stage instead of a bare spinner. Polling is tied to the active run.
  useEffect(() => {
    if (!busyResearch) {
      setResearchProgress(null);
      return;
    }
    let cancelled = false;
    async function poll() {
      try {
        const progress = await apiFetch<ResearchProgress>("/research/progress");
        // latest() can briefly return the previous, already-completed run before the
        // new run writes its first event; only a running snapshot is live progress.
        if (!cancelled && progress.found && progress.status === "running") {
          setResearchProgress(progress);
        }
      } catch {
        // Progress is best-effort; the run itself reports errors on completion.
      }
    }
    void poll();
    const timer = window.setInterval(() => void poll(), 5000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [busyResearch]);

  function selectAction(action: ActionRecord) {
    setSelectedAction(action);
    setSelectedWorkId("");
    setAuditRequestId(action.request_id);
    void loadAuditFor(action.request_id, false);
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
        setAuditJson(JSON.stringify({ request_id: item.request_id, records: item.auditRecords }, null, 2));
      }
    }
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
      const models = await apiFetch<ModelInfo[]>("/models");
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
      const data = await apiFetch<{ actions: ActionRecord[] }>("/actions");
      setActions(data.actions);
      setSelectedAction((current) => {
        if (!current) {
          return null;
        }
        return data.actions.find((action) => action.action_id === current.action_id) || null;
      });
      void refreshTasks();
    } catch (error) {
      handleApiError(error);
    }
  }

  async function refreshMaintenance(showError = false) {
    try {
      const data = await apiFetch<{ report: MaintenanceReport | null }>("/maintenance/reports/latest");
      setMaintenanceReport(data.report);
    } catch (error) {
      if (showError) {
        handleApiError(error);
      }
    }
  }

  async function refreshTasks() {
    try {
      const data = await apiFetch<{ items: PendingTask[] }>("/tasks/pending");
      setPendingTasks(data.items);
    } catch (error) {
      handleApiError(error);
    }
  }

  async function refreshAll() {
    await Promise.all([refreshSystem(), refreshActions(), refreshMaintenance(false), refreshTasks()]);
  }

  async function submitOrgRequest(message: string, routeDaily = true) {
    const userMessage = message.trim();
    if (!userMessage) {
      return;
    }
    if (routeDaily && looksLikeDailyAssistRequest(userMessage)) {
      const task = userMessage.length > 500 ? "Daily assistant request from Control Room chat" : userMessage;
      const content = userMessage.length > 500 ? userMessage : "";
      await runDailyAssist(task, content, [], "clear", true);
      return;
    }

    setBusyRequest(true);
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
      {
        id: crypto.randomUUID(),
        role: "user",
        content: userMessage,
      },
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
            : item,
        ),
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
      setWorkItems((current) =>
        current.map((item) => (item.id === localId ? { ...item, status: "error", error: (error as ApiError).message || "Request failed" } : item)),
      );
      handleApiError(error);
    } finally {
      setBusyRequest(false);
    }
  }

  async function runOpportunityScan(topic: string) {
    setBusyScan(true);
    try {
      const result = await apiFetch<OpportunityScanResult>("/opportunities/scan", {
        method: "POST",
        body: JSON.stringify({ topic: topic.trim(), department: "discovery", source: "control_room" }),
      });
      setOpportunityScans((current) => [result, ...current].slice(0, 8));
      setNotice(
        `Opportunity scan for "${result.topic}" returned ${result.leads.length} ranked leads using ${result.engine_used}.`,
      );
      await refreshActions();
    } catch (error) {
      handleApiError(error);
    } finally {
      setBusyScan(false);
    }
  }

  async function runResearch(topic: string) {
    setBusyResearch(true);
    try {
      // Submit a durable background job and poll it, rather than holding one ~17 minute request.
      // The run executes server-side, so it survives a closed tab; the live stage line is driven
      // by the research-progress poll while busy.
      const submit = await apiFetch<{ job_id: string; action_id: string; request_id: string }>(
        "/research/jobs",
        {
          method: "POST",
          body: JSON.stringify({ topic: topic.trim(), department: "research", source: "control_room" }),
        },
      );
      const deadline = Date.now() + 30 * 60 * 1000;
      let status = "queued";
      let pollFailures = 0;
      while (Date.now() < deadline) {
        try {
          const job = await apiFetch<{ status: string }>(`/jobs/${submit.job_id}`);
          status = job.status;
          pollFailures = 0;
        } catch {
          // A transient status-poll error must not abort a run whose durable job keeps going.
          pollFailures += 1;
          if (pollFailures >= 5) {
            break;
          }
          await new Promise((resolve) => setTimeout(resolve, 5000));
          continue;
        }
        if (status === "done" || status === "failed" || status === "interrupted") {
          break;
        }
        await new Promise((resolve) => setTimeout(resolve, 5000));
      }
      if (status !== "done") {
        setNotice(
          status === "failed" || status === "interrupted"
            ? `Research job ${status}; nothing was invented. Try again.`
            : "Research is still running in the background and will keep going. It will appear when finished.",
        );
        await refreshActions();
        return;
      }
      const action = await apiFetch<ActionRecord>(`/actions/${submit.action_id}`);
      const data = (action.result || {}) as Record<string, unknown>;
      const result: ResearchRunResult = {
        request_id: submit.request_id,
        action_id: submit.action_id,
        objective: String(data.objective ?? topic.trim()),
        entity: String(data.entity ?? "result"),
        verified: (data.verified as ResearchRecord[]) ?? [],
        could_not_verify: (data.could_not_verify as ResearchRecord[]) ?? [],
        provenance: (data.provenance as string[]) ?? [],
        coverage_notes: (data.coverage_notes as string[]) ?? [],
        next_search_plan: (data.next_search_plan as string[]) ?? [],
        questions_for_user: (data.questions_for_user as string[]) ?? [],
        requirements: (data.requirements as string[]) ?? [],
        rounds_run: Number(data.rounds_run ?? 0),
        telemetry: (data.telemetry as Record<string, unknown>) ?? {},
      };
      setResearchRuns((current) => [result, ...current].slice(0, 6));
      setNotice(
        `Grounded research verified ${result.verified.length} result(s) from ${result.provenance.length} fetched pages; ${result.could_not_verify.length} could not be verified.`,
      );
      await refreshActions();
    } catch (error) {
      handleApiError(error);
    } finally {
      setBusyResearch(false);
    }
  }

  async function runDailyAssist(task: string, content: string, urls: string[], tone: string, fromChat = false) {
    setBusyDaily(true);
    const cleanTask = task.trim();
    if (fromChat) {
      setChatMessages((current) => [
        ...current,
        {
          id: crypto.randomUUID(),
          role: "user",
          content: content || cleanTask,
        },
      ]);
    }
    try {
      const result = await apiFetch<DailyAssistResult>("/daily/assist", {
        method: "POST",
        body: JSON.stringify({
          task: cleanTask,
          content: content.trim() || null,
          urls,
          tone,
          department: "daily_life",
          source: fromChat ? "control_room_chat" : "control_room",
        }),
      });
      setDailyAssistResults((current) => [result, ...current].slice(0, 8));
      if (fromChat) {
        setChatMessages((current) => [
          ...current,
          {
            id: result.request_id,
            role: "assistant",
            content: formatActionResult(result as unknown as Record<string, unknown>),
            request_id: result.request_id,
            workers: result.stages.map((stage) => ({
              agent: stage.worker,
              content: "daily assistant stage complete",
              model_used: stage.model_used,
            })),
          },
        ]);
      }
      setNotice(`Daily assistant finished ${shortId(result.request_id)}.`);
      await refreshActions();
    } catch (error) {
      handleApiError(error);
    } finally {
      setBusyDaily(false);
    }
  }

  async function runMaintenanceReview() {
    setBusyMaintenance(true);
    try {
      const report = await apiFetch<MaintenanceReport>("/maintenance/review", {
        method: "POST",
        body: JSON.stringify({}),
      });
      setMaintenanceReport(report);
      setSelectedOutcomeId(report.action_id);
      setNotice(`Maintenance review finished ${shortId(report.request_id)}.`);
      await refreshActions();
    } catch (error) {
      handleApiError(error);
    } finally {
      setBusyMaintenance(false);
    }
  }

  async function proposeAction(form: ActionFormState) {
    setBusyCreate(true);
    try {
      const action =
        form.action_type === "browser_workflow"
          ? await apiFetch<ActionRecord>("/browser/workflow", {
              method: "POST",
              body: JSON.stringify({
                url: form.target.trim(),
                steps: workflowStepsFromForm(form),
                department: "browser",
                source: "control_room",
                include_screenshot: Boolean(form.include_screenshot),
              }),
            })
          : await apiFetch<ActionRecord>("/actions/propose", {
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
      let nextAction = action;
      if (action.status === "approved" && (action.action_type === "browser_read" || action.action_type === "web_search" || action.action_type === "web_scrape")) {
        const executed = await apiFetch<ActionExecuteResponse>(`/actions/${action.action_id}/execute`, {
          method: "POST",
          body: JSON.stringify({ actor: "control_room" }),
        });
        nextAction = executed.action;
      }
      setSelectedAction(nextAction);
      setSelectedWorkId("");
      setAuditRequestId(nextAction.request_id);
      setNotice(`${statusText(nextAction.status)} ${shortId(nextAction.action_id)}.`);
      await refreshActions();
      await loadAuditFor(nextAction.request_id, false);
    } catch (error) {
      handleApiError(error);
    } finally {
      setBusyCreate(false);
    }
  }

  async function approveAction(action: ActionRecord) {
    setBusyActionId(action.action_id);
    try {
      const approved = await apiFetch<ActionRecord>(`/actions/${action.action_id}/approve`, {
        method: "POST",
        body: JSON.stringify({ actor: "human", reason: "approved in Control Room" }),
      });
      setSelectedAction(approved);
      setSelectedWorkId("");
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
      const rejected = await apiFetch<ActionRecord>(`/actions/${action.action_id}/reject`, {
        method: "POST",
        body: JSON.stringify({ actor: "human", reason: "denied in Control Room" }),
      });
      setSelectedAction(rejected);
      setSelectedWorkId("");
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
      const executed = await apiFetch<ActionExecuteResponse>(`/actions/${action.action_id}/execute`, {
        method: "POST",
        body: JSON.stringify({ actor: "control_room" }),
      });
      setSelectedAction(executed.action);
      setSelectedWorkId("");
      setAuditRequestId(executed.action.request_id);
      setNotice(executed.output ? `Executed ${shortId(executed.action.action_id)}.` : `Execution blocked for ${shortId(executed.action.action_id)}.`);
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

  async function loadAuditFor(requestId: string, showNotice = true): Promise<AuditRecord[]> {
    try {
      const data = await apiFetch<{ request_id: string; records: AuditRecord[] }>(`/audit/${requestId}`);
      setAuditRecords(data.records);
      setAuditJson(JSON.stringify(data, null, 2));
      setWorkItems((current) =>
        current.map((item) => (item.request_id === requestId ? { ...item, auditRecords: data.records } : item)),
      );
      if (showNotice) {
        setNotice(`Loaded ${data.records.length} audit records.`);
      }
      return data.records;
    } catch (error) {
      setAuditRecords([]);
      setAuditJson("");
      handleApiError(error);
      return [];
    }
  }

  useEffect(() => {
    localStorage.removeItem("agent-org.gatewayToken");
    localStorage.removeItem("agent-org.humanToken");
    void refreshAll();
  }, []);

  return (
    <main className={`app-shell simple-shell ${motionActive ? "is-working" : ""} ${attentionActive ? "needs-attention" : ""} ${toolsOpen ? "tools-open" : ""}`}>
      <div className="ambient-layer" aria-hidden="true">
        <div className="ambient-grid" />
        {(motionActive || attentionActive) && <div className="ambient-sweep" />}
      </div>
      <motion.header className="topbar simple-topbar" initial={{ opacity: 0, y: -10 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.36 }}>
        <div>
          <span className="eyebrow">Personal agent</span>
          <h1>What do you want handled?</h1>
          <p>Ask once. I will show the work, summarize the outcome, and only interrupt when a decision is actually needed.</p>
        </div>
        <div className="topbar-actions">
          <span className={`mode-pill ${systemReady ? "" : "warning"}`}>
            <ShieldCheck size={15} />
            {systemReady ? "Ready" : "Checking"}
          </span>
          {hasPendingApproval && <span className="mode-pill attention">{actionCounts.proposed} needs you</span>}
          <button className="button" type="button" onClick={() => void refreshAll()} disabled={busyStatus}>
            <RefreshCcw size={16} />
            Refresh
          </button>
          <button className="button" type="button" onClick={() => setToolsOpen(true)}>
            <Settings size={16} />
            Tools
          </button>
        </div>
      </motion.header>

      {notice && (
        <div className="notice">
          <span>{notice}</span>
          <button type="button" onClick={() => setNotice("")}>
            Dismiss
          </button>
        </div>
      )}

      <section className="simple-control-grid">
        <div className="simple-primary">
          <SimpleChatPanel messages={chatMessages} busy={busyRequest || busyDaily} onSubmit={(message) => void submitOrgRequest(message)} />
          <DailyAssistantPanel
            results={dailyAssistResults}
            busy={busyDaily}
            onAssist={(task, content, urls, tone) => void runDailyAssist(task, content, urls, tone)}
            onAsk={(message) => void submitOrgRequest(message, false)}
          />
          <TaskQueuePanel tasks={pendingTasks} />
          <NowPanel
            workItems={workItems}
            actions={actions}
            selectedWorkId={selectedWorkId}
            onSelectWork={selectWork}
            onSelectAction={selectAction}
            onApprove={approveAction}
            onReject={rejectAction}
            onSteer={(message) => void submitOrgRequest(message, false)}
            busyActionId={busyActionId}
          />
          <ResearchPanel
            runs={researchRuns}
            busy={busyResearch}
            progress={researchProgress}
            onRun={(topic) => void runResearch(topic)}
          />
          <OpportunityPanel
            scans={opportunityScans}
            busy={busyScan}
            onScan={(topic) => void runOpportunityScan(topic)}
            onAsk={(message) => void submitOrgRequest(message, false)}
          />
          <MaintenancePanel
            report={maintenanceReport}
            busy={busyMaintenance}
            onRefresh={() => void refreshMaintenance(true)}
            onReview={() => void runMaintenanceReview()}
            onAsk={(message) => void submitOrgRequest(message, false)}
          />
        </div>
        <OutcomesPanel
          outcomes={outcomes}
          selectedOutcomeId={selectedOutcomeId}
          onSelectOutcome={(outcome) => {
            setSelectedOutcomeId(outcome.id);
            if (outcome.workItem) {
              selectWork(outcome.workItem);
            }
            if (outcome.action) {
              selectAction(outcome.action);
            }
          }}
          onAsk={(message) => void submitOrgRequest(message, false)}
        />
      </section>
      <ToolsDrawer
        open={toolsOpen}
        onClose={() => setToolsOpen(false)}
        system={system}
        hasSystemError={hasSystemError}
        actions={actions}
        selectedAction={selectedAction}
        selectedWorkItem={selectedWorkItem}
        busyActionId={busyActionId}
        busyCreate={busyCreate}
        motionActive={motionActive || attentionActive}
        auditRequestId={auditRequestId}
        auditRecords={auditRecords}
        auditJson={auditJson}
        setAuditRequestId={setAuditRequestId}
        onRefreshActions={refreshActions}
        onSelectAction={selectAction}
        onApprove={approveAction}
        onReject={rejectAction}
        onExecute={executeAction}
        onProposeAction={proposeAction}
        onAsk={(message) => void submitOrgRequest(message, false)}
        onLoadAudit={() => void loadAudit()}
      />
    </main>
  );
}

createRoot(document.getElementById("root")!).render(<App />);
