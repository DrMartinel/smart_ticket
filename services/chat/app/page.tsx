"use client";

// The assistant (F15) is the chat: it answers questions from the approved help pages, opens
// tickets, and looks up and acts on the employee's own tickets. Every change it proposes waits
// for the employee's Send; a turn it can't finish goes to a person.

import { useEffect, useRef } from "react";
import { useRouter } from "next/navigation";
import { Bot, Plus } from "lucide-react";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import { AGENT_MESSAGE_MAX, AGENT_MESSAGE_MIN } from "@/lib/agent";
import { AGENT_USE, INFRA_READ_OWN } from "@/lib/session";
import { useAssistant } from "@/components/AssistantProvider";
import AgentTurnView from "@/components/AgentTurnView";
import Composer from "@/components/Composer";
import Welcome from "@/components/Welcome";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/states";

// Shown to holders of infra:read:own only (F17 BR-F17-27).
const NAME_THE_RESOURCE = {
  vi: "Nếu vấn đề liên quan đến máy chủ, ổ đĩa hoặc mạng, hãy ghi tên hoặc ID của nó (ví dụ: db-01).",
  en: "If this is about a server, volume or network, include its name or ID (for example, db-01).",
};

export default function AssistantPage() {
  const { user, loading } = useAuth();
  const { t } = useI18n();
  const router = useRouter();
  const allowed = !!user?.permissions?.includes(AGENT_USE);
  const cloudCustomer = !!user?.permissions?.includes(INFRA_READ_OWN);
  const agent = useAssistant();
  const endRef = useRef<HTMLDivElement>(null);
  const last = agent.rows.at(-1);
  const lastState = last?.kind === "server" ? last.turn.state : last?.kind;

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [agent.rows.length, lastState, agent.pending.length]);

  if (!user) return null;

  return (
    <div className="relative flex min-h-0 flex-1 flex-col">
      <main id="main" className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto flex max-w-3xl flex-col gap-4 px-4 pt-6 pb-4 md:px-6">
          {!allowed ? (
            <EmptyState icon={Bot} title={t("chat.unavailableTitle")}>
              {t("chat.unavailableDesc")}
            </EmptyState>
          ) : agent.rows.length === 0 ? (
            <Welcome name={user.username} onPick={agent.send} />
          ) : (
            <>
              <p className="motion-surface-in border-b border-border pb-3 text-xs text-muted-foreground">
                <span className="eyebrow mr-2">{t("chat.eyebrow")}</span>
                {t("chat.piiBanner")}
              </p>
              {agent.rows.map((row) => (
                <AgentTurnView
                  key={row.key}
                  row={row}
                  pending={agent.pending}
                  handoff={row.kind === "server" && row.turn.handoff_ticket ? agent.handoffs[row.turn.handoff_ticket] : undefined}
                  busyAction={agent.busyAction}
                  actionError={agent.actionError}
                  results={agent.results}
                  creating={agent.creating}
                  createError={agent.createError}
                  onConfirm={agent.confirm}
                  onDismiss={agent.dismiss}
                  onOpenTicket={(id, sent) => void agent.openTicket(id, sent)}
                  onRetry={agent.retry}
                  onChoose={agent.choose}
                  busy={agent.busy}
                  viewingEnded={agent.viewingEnded}
                />
              ))}
              {agent.pendingError && (
                <p role="alert" className="motion-surface-in text-sm text-muted-foreground">
                  {t("chat.pendingError")}
                </p>
              )}
              {agent.viewingEnded && (
                <div role="status" className="motion-surface-in flex flex-wrap items-center justify-between gap-2 rounded-md border border-border bg-muted px-4 py-3 text-sm">
                  {t("chat.endedNotice")}
                  <Button size="sm" onClick={() => void agent.startNew()}>
                    <Plus aria-hidden /> {t("chat.startNew")}
                  </Button>
                </div>
              )}
            </>
          )}
          <div ref={endRef} className={allowed ? "h-36 shrink-0" : "h-2 shrink-0"} aria-hidden="true" />
        </div>
      </main>
      {allowed && (
        <footer className="pointer-events-none absolute inset-x-0 bottom-0 z-10 bg-gradient-to-t from-background from-55% via-background/85 to-transparent px-4 pt-8 pb-3 md:px-6">
          <div className="pointer-events-auto mx-auto w-full max-w-2xl">
            <Composer
              onSend={agent.send}
              disabled={agent.busy || agent.viewingEnded}
              minChars={AGENT_MESSAGE_MIN}
              maxChars={AGENT_MESSAGE_MAX}
              note={cloudCustomer ? t("chat.nameResource") : undefined}
            />
            <p className="mt-2 text-center text-2xs text-muted-foreground/80">
              {t("chat.footerNote")}
            </p>
          </div>
        </footer>
      )}
    </div>
  );
}
