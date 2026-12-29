// Reads a cue's evidence into the shapes the Cues tab draws: a name, a metric, a ranking, and
// whether the cue names something the cloud itself reports as wrong.

import type { CueOut, ResourceKind } from "@/lib/types/generated";

export type Row = Record<string, unknown>;
export type { Concern } from "@/lib/types/generated";

export const KINDS: ResourceKind[] = ["server", "volume", "network"];

/** The short name of each cue template. */
export const NAMES: Record<string, string> = {
  "server.state": "State",
  "server.cpu": "CPU",
  "server.memory": "Memory",
  "server.error_logs": "Error logs",
  "server.alerts": "Alerts",
  "server.placement": "Host",
  "server.fault": "Fault",
  "server.power": "Last power change",
  "server.console": "Console",
  "server.firewall": "Firewall",
  "volume.state": "State",
  "volume.read_latency": "Read latency",
  "volume.write_latency": "Write latency",
  "volume.iops_quota": "IOPS of quota",
  "volume.alerts": "Alerts",
  "network.dropped_packets": "Dropped packets",
  "network.alerts": "Alerts",
  "network.ports": "Ports",
  "overview.alerts": "Alerts",
  "overview.servers_not_running": "Stopped servers",
  "overview.error_logs": "Error logs",
  "overview.iops_quota": "Nearest IOPS quota",
  "overview.cpu": "Highest CPU",
  "overview.memory": "Highest memory",
  "overview.disk": "Fullest root disk",
  "overview.read_latency": "Slowest reads",
  "overview.dropped_packets": "Most dropped packets",
  "context.account": "Account",
  "context.health": "Cloud health",
  "context.changes": "Recent changes",
  "context.request": "Request",
  "context.history": "Earlier tickets",
  "context.access": "Access",
  "context.quota": "Quota",
  "context.security": "Refused requests",
};

export function nameOf(cue: CueOut): string {
  return NAMES[cue.template] ?? cue.template;
}

export function rows(evidence: Row, key: string): Row[] {
  const value = evidence[key];
  return Array.isArray(value) ? value.filter((r): r is Row => typeof r === "object" && r !== null) : [];
}

export function num(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

export function text(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

export const ratio = (n: number) => `${Math.round(n * 100)}%`;
export const millis = (n: number) => `${Math.round(n * 1000)} ms`;
export const rate = (n: number) => `${n.toFixed(1)}/s`;

export function clock(iso: unknown): string {
  const at = text(iso);
  return at ? new Date(at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "?";
}

/** A cue about one resource that shows a peak and a latest value. */
export type Metric = { peak: string; now: string; show: (n: number) => string; bar: boolean };

export const METRICS: Record<string, Metric> = {
  "server.cpu": { peak: "peak", now: "latest", show: ratio, bar: true },
  "server.memory": { peak: "peak", now: "latest", show: ratio, bar: true },
  "volume.iops_quota": { peak: "peak_ratio", now: "latest_ratio", show: ratio, bar: true },
  "volume.read_latency": { peak: "peak", now: "latest", show: millis, bar: false },
  "volume.write_latency": { peak: "peak", now: "latest", show: millis, bar: false },
  "network.dropped_packets": { peak: "peak", now: "latest", show: rate, bar: false },
};

/** An overview cue that ranks the requester's resources by one value. */
export type Ranking = { list: string; value: string; show: (n: number) => string; bar: boolean };

export const RANKINGS: Record<string, Ranking> = {
  "overview.cpu": { list: "servers", value: "peak", show: ratio, bar: true },
  "overview.memory": { list: "servers", value: "peak", show: ratio, bar: true },
  "overview.disk": { list: "servers", value: "peak", show: ratio, bar: true },
  "overview.iops_quota": { list: "volumes", value: "peak_ratio", show: ratio, bar: true },
  "overview.read_latency": { list: "volumes", value: "peak", show: millis, bar: false },
  "overview.dropped_packets": { list: "servers", value: "peak", show: rate, bar: false },
};

/** The templates read once per run, about the ticket rather than a resource. */
export const TICKET_WIDE = new Set([
  "context.account",
  "context.health",
  "context.request",
  "context.access",
  "context.security",
]);

/** Whether a cue could not be read in full. */
export function unread(cue: CueOut): boolean {
  return cue.status === "unavailable" || cue.status === "refused" || cue.status === "cut";
}

/** The service a cue could not reach, or null when it was read. */
export function unreachedBy(cue: CueOut): string | null {
  return cue.status === "unavailable" ? (text(cue.evidence.backend) ?? "a service") : null;
}

/** Names joined as "a, b and c". */
export function listed(names: string[]): string {
  return names.length < 2 ? (names[0] ?? "") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
}
