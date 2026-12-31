const labels = {
  proposed: "Needs you",
  awaiting_human: "Awaiting human",
  approved: "Ready",
  executed: "Done",
  failed: "Failed",
  rejected: "Closed",
  blocked: "Closed",
  unknown: "Unknown",
};

type StatusKey = keyof typeof labels;
export type QueueFilter = "needs_you" | "ready" | "all";

export function statusKey(status: string): StatusKey {
  return typeof status === "string" && Object.hasOwn(labels, status) ? status as StatusKey : "unknown";
}

export function queueLabel(status: string) {
  return labels[statusKey(status)];
}

export function statusText(status: string) {
  if (statusKey(status) === "unknown") return status ? `Unknown (${String(status)})` : "Unknown";
  return status.charAt(0).toUpperCase() + status.slice(1).replaceAll("_", " ");
}

export function matchesQueue(status: string, filter: QueueFilter) {
  if (filter === "all") return true;
  if (filter === "ready") return status === "approved";
  return status === "proposed" || status === "awaiting_human";
}

export function countActions(actions: readonly { status: string }[]) {
  const counts: Record<StatusKey, number> = {
    proposed: 0,
    awaiting_human: 0,
    approved: 0,
    executed: 0,
    failed: 0,
    rejected: 0,
    blocked: 0,
    unknown: 0,
  };
  let needsYou = 0;
  for (const { status } of actions) {
    counts[statusKey(status)]++;
    if (matchesQueue(status, "needs_you")) needsYou++;
  }
  return { ...counts, needsYou };
}
