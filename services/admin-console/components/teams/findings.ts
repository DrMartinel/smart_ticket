// What a team's findings say.

import type { TeamFindingOut } from "@/lib/types/generated";

const tickets = (n: number) => `${n} ${n === 1 ? "ticket" : "tickets"}`;
const are = (n: number) => (n === 1 ? "is" : "are");

export function findingText(f: TeamFindingOut, days: number): string {
  switch (f.code) {
    case "nobody_available":
      return `Nobody is available, and ${tickets(f.count)} ${are(f.count)} waiting.`;
    case "late":
      return `${f.count} of ${tickets(f.of)} ${are(f.count)} already late.`;
    case "unowned":
      return `${tickets(f.count)} ${f.count === 1 ? "has" : "have"} no owner.`;
    case "away_holding":
      return `${tickets(f.count)} ${are(f.count)} stuck with ${f.of === 1 ? "someone" : `${f.of} people`} away.`;
    case "short_staffed":
      return `Only ${f.count} of ${f.of} people ${are(f.count)} available.`;
    case "overloaded":
      return `${f.user} has ${tickets(f.count)}. The others have about ${f.of} each.`;
    case "backlog_growing":
      return `The queue is growing: ${f.count} opened but only ${f.of} finished in ${days} days.`;
    case "backlog_shrinking":
      return `The queue is shrinking: ${f.count} finished and ${f.of} opened in ${days} days.`;
  }
}
