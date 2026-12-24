// Plain words for the runbook catalog (F12).

import { ApiError } from "@/lib/api";

/** What a refused catalog request tells the person. */
export function catalogRefusal(err: unknown): string {
  if (!(err instanceof ApiError)) return "Couldn't save. Try again.";
  if (err.code === "group_not_allowed") return `That group can't be granted: ${err.message}`;
  return err.message.charAt(0).toUpperCase() + err.message.slice(1);
}
