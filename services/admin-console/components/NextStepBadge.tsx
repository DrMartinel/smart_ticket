// What a ticket needs next, as a badge.

import { Badge } from "@/components/ui/badge";
import { nextStep } from "@/lib/next-step";
import { P, can } from "@/lib/permissions";
import type { SessionUser } from "@/lib/session";
import type { StaffTicketRow } from "@/lib/types/generated";

export default function NextStepBadge({ ticket, user }: { ticket: StaffTicketRow; user: SessionUser }) {
  const step = nextStep(ticket, user.username, can(user, P.reviewQueue));
  return <Badge variant={step.tone}>{step.label}</Badge>;
}
