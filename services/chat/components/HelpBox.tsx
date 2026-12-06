"use client";

// The Help Box (ADR-0069): files a ticket about one cloud resource in one step. The person picks the
// problem and may add a note; core-api checks the resource, writes the ticket and gathers the rest.

import Link from "next/link";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/textarea";
import { ApiError, infraApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { HelpBoxOut, HelpProblem, ResourceKind } from "@/lib/types/generated";

/** What each problem is called in the Help Box. */
const PROBLEMS: { value: HelpProblem; labelKey: "helpBox.p.unreachable" | "helpBox.p.slow" | "helpBox.p.wont_start" | "helpBox.p.disk_full" | "helpBox.p.access_denied" | "helpBox.p.quota" | "helpBox.p.security" | "helpBox.p.other"; kinds: ResourceKind[] }[] = [
  { value: "unreachable", labelKey: "helpBox.p.unreachable", kinds: ["server", "network"] },
  { value: "slow", labelKey: "helpBox.p.slow", kinds: ["server", "volume", "network"] },
  { value: "wont_start", labelKey: "helpBox.p.wont_start", kinds: ["server"] },
  { value: "disk_full", labelKey: "helpBox.p.disk_full", kinds: ["server", "volume"] },
  { value: "access_denied", labelKey: "helpBox.p.access_denied", kinds: ["server", "volume", "network"] },
  { value: "quota", labelKey: "helpBox.p.quota", kinds: ["server", "volume"] },
  { value: "security", labelKey: "helpBox.p.security", kinds: ["server", "volume", "network"] },
  { value: "other", labelKey: "helpBox.p.other", kinds: ["server", "volume", "network"] },
];

/** What each Help Box refusal tells the person. */
const REFUSAL: Record<string, string> = {
  infra_not_found: "This resource isn't among yours, so no ticket was filed.",
  help_box_limit: "You've filed many tickets this hour. Try again later, or ask in the chat.",
  help_box_in_progress: "Your earlier request is still being filed. Wait a moment, then send again.",
};

/** The cloud request a failed change named: its ID, sent with the filing, and what the console
 * saw of it, used only to start the box on a likely problem. */
export type CloudRequest = { id: string; status: number; action: string };

/** The problem the box starts on: what the request's status suggests, else the first. */
function firstProblem(request: CloudRequest | null): HelpProblem {
  if (!request) return "unreachable";
  if (request.status === 401 || request.status === 403) return "access_denied";
  if (request.status === 413) return "quota";
  return "other";
}

export type HelpTarget = { kind: ResourceKind; id: string; name: string; request: CloudRequest | null };

export default function HelpBox({ target, onClose }: { target: HelpTarget | null; onClose: () => void }) {
  const [lastTarget, setLastTarget] = useState<HelpTarget | null>(target);
  if (target !== null && target !== lastTarget) {
    setLastTarget(target);
  }
  const activeTarget = target ?? lastTarget;

  return (
    <Dialog open={target !== null} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-md">
        {activeTarget && <Filing key={`${activeTarget.kind}:${activeTarget.id}`} target={activeTarget} onClose={onClose} />}
      </DialogContent>
    </Dialog>
  );
}

function Filing({ target, onClose }: { target: HelpTarget; onClose: () => void }) {
  const { t } = useI18n();
  // One ID per open box, so pressing Send twice, or again after a lost answer, files one ticket.
  const [filingId] = useState(() => crypto.randomUUID());
  const [problem, setProblem] = useState<HelpProblem>(() => firstProblem(target.request));
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [filed, setFiled] = useState<HelpBoxOut | null>(null);

  const send = async () => {
    setBusy(true);
    setError(null);
    try {
      setFiled(
        await infraApi.help({
          filing_id: filingId,
          kind: target.kind,
          resource_id: target.id,
          problem,
          note: note.trim(),
          request_id: target.request?.id ?? null,
        }),
      );
    } catch (e) {
      const code = e instanceof ApiError ? e.code : null;
      setError((code && REFUSAL[code]) ?? t("helpBox.genericError"));
    } finally {
      setBusy(false);
    }
  };

  if (filed) {
    return (
      <>
        <DialogHeader>
          <DialogTitle>{t("helpBox.filedTitle", { id: filed.ticket })}</DialogTitle>
          <DialogDescription>
            {t("helpBox.filedDesc", { name: target.name })}
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            {t("helpBox.close")}
          </Button>
          <Button asChild>
            <Link href={`/tickets/${filed.ticket}`}>{t("helpBox.openTicket")}</Link>
          </Button>
        </DialogFooter>
      </>
    );
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t("helpBox.title", { name: target.name })}</DialogTitle>
        <DialogDescription>{t("helpBox.desc")}</DialogDescription>
      </DialogHeader>
      {target.request && (
        <p className="rounded-md border border-border bg-muted/40 px-3 py-2 text-sm">
          Includes the failed {target.request.action.replace("_", " ")} ({target.request.status}),{" "}
          <span className="font-mono text-xs">{target.request.id}</span>
        </p>
      )}
      <fieldset className="flex flex-col gap-1.5" disabled={busy}>
        <legend className="mb-1 text-sm font-medium">{t("helpBox.whatsWrong")}</legend>
        {PROBLEMS.filter((p) => p.kinds.includes(target.kind)).map((p) => (
          <label key={p.value} className="flex items-center gap-2 text-sm">
            <input type="radio" name="problem" value={p.value} checked={problem === p.value} onChange={() => setProblem(p.value)} />
            {t(p.labelKey)}
          </label>
        ))}
      </fieldset>
      <label className="flex flex-col gap-1.5 text-sm">
        <span className="font-medium">{t("helpBox.anythingElse")}</span>
        <Textarea value={note} maxLength={2000} rows={3} disabled={busy} onChange={(e) => setNote(e.target.value)} />
        <span className="text-xs text-muted-foreground">{t("helpBox.privacyNote")}</span>
      </label>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <DialogFooter>
        <Button variant="outline" onClick={onClose} disabled={busy}>
          {t("helpBox.cancel")}
        </Button>
        <Button onClick={() => void send()} disabled={busy}>
          {busy ? t("helpBox.filing") : t("helpBox.submit")}
        </Button>
      </DialogFooter>
    </>
  );
}
