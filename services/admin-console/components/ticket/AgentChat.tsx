// The chat a requester had with the assistant before the ticket was opened.

import AnswerText from "@/components/AnswerText";
import { Badge } from "@/components/ui/badge";
import { dateTime, humanize } from "@/lib/format";
import type { AgentConversationTurnOut } from "@/lib/types/generated";

export default function AgentChat({ turns }: { turns: AgentConversationTurnOut[] }) {
  return (
    <ol className="flex flex-col gap-3 border-l border-border pl-3.5 text-sm">
      {turns.map((t) => {
        const isFailureHandoff =
          t.stop_reason !== null &&
          t.stop_reason !== "agent_needs_staff" &&
          t.stop_reason !== "agent_unresolved";
        return (
          <li key={t.seq} className="flex flex-col gap-2">
            <article className="ml-6 rounded-md bg-muted/70 px-3.5 py-2.5">
              <div className="flex flex-wrap items-baseline justify-between gap-2 text-xs text-muted-foreground">
                <span className="font-medium text-foreground">Requester</span>
                <span className="num text-[11px]">{dateTime(t.queued_at)}</span>
              </div>
              <p className="mt-1 whitespace-pre-wrap break-words leading-6">
                {t.message_masked ?? (
                  <span className="italic text-muted-foreground">
                    Withheld: this message held personal data that couldn&apos;t be masked.
                  </span>
                )}
              </p>
            </article>
            {t.reply && (
              <article
                className={`mr-6 rounded-md border border-border border-l-2 bg-card px-3.5 py-2.5 ${
                  isFailureHandoff ? "border-l-warn" : "border-l-primary/70"
                }`}
              >
                <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                  <span className="font-medium text-foreground">Assistant</span>
                  {t.state === "awaiting_confirmation" && (
                    <Badge variant="info">Confirmation requested</Badge>
                  )}
                  {t.stop_reason && (
                    <Badge variant={isFailureHandoff ? "warn" : "neutral"}>
                      {isFailureHandoff ? humanize(t.stop_reason) : "Handed off"}
                    </Badge>
                  )}
                </div>
                <div className="mt-1.5 leading-6">
                  <AnswerText text={t.reply} />
                </div>
              </article>
            )}
          </li>
        );
      })}
    </ol>
  );
}
