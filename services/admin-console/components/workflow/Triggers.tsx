"use client";

// A workflow's triggers: the tickets handed off at a handoff that enter it (ADR-0058). The keys a
// trigger sets, the dialog that adds, edits and deletes one, and the preview of what they choose.

import { useEffect, useState } from "react";
import { CategoryReadError } from "@/components/CategorySelect";
import Modal, { Labeled } from "@/components/Modal";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { ErrorState } from "@/components/ui/states";
import { Textarea } from "@/components/ui/textarea";
import { ApiError, api } from "@/lib/api";
import { useCategories } from "@/lib/categories";
import { BRANCH_LABEL } from "@/lib/explain";
import type { Workflow } from "@/lib/lifecycle";
import type {
  Branch,
  Priority,
  WorkflowTriggerDeleteIn,
  WorkflowTriggerIn,
  WorkflowTriggerOut,
  WorkflowTriggerPatch,
  WorkflowTriggerPreviewOut,
} from "@/lib/types/generated";

// The branches a trigger may name: every one that hands a ticket to people.
const BRANCHES: Branch[] = ["auto_route", "hitl", "escalate", "block"];
const PRIORITIES: Priority[] = ["P1", "P2", "P3", "P4"];

interface Keys {
  category: string;
  branch: string;
  priority: string;
}

interface Tie {
  category: string | null;
  branch: string | null;
  priority: string | null;
  workflows: string[];
}

const ANY: Keys = { category: "", branch: "", priority: "" };
/** What the default workflow takes besides its own entry rules. */
export const DEFAULT_TAKES = "Every ticket with a category that no other workflow's entry rule takes";

function failure(err: unknown, fallback: string): string {
  if (!(err instanceof ApiError)) return fallback;
  const details = err.details as { statuses?: string[]; tickets?: Tie[] } | null;
  if (details?.statuses) return `${err.message}: ${details.statuses.join(", ")}`;
  if (details?.tickets) {
    const shown = details.tickets.map((t) => `${tieWords(t).join(", ")} (${t.workflows.join(" and ")})`);
    return `${err.message}: ${shown.join("; ")}`;
  }
  return err.message;
}

function keyWords(keys: { category: string | null; branch: string | null; priority: string | null }): string[] {
  return [
    keys.category && `category ${keys.category}`,
    keys.branch && (BRANCH_LABEL[keys.branch] ?? keys.branch).toLowerCase(),
    keys.priority,
  ].filter(Boolean) as string[];
}

// In a tie, a key left out stands for every value no trigger names.
function tieWords(tie: Tie): string[] {
  return [
    tie.category ? `category ${tie.category}` : "any other category",
    tie.branch ? (BRANCH_LABEL[tie.branch] ?? tie.branch).toLowerCase() : "any other handoff",
    tie.priority ?? "any other priority",
  ];
}

/** A trigger's keys as chips; "Every ticket" when it sets none. */
export function TriggerKeys({ trigger }: { trigger: WorkflowTriggerOut }) {
  const words = keyWords(trigger);
  if (words.length === 0) return <span className="text-muted-foreground">Every ticket</span>;
  return (
    <span className="flex flex-wrap gap-1">
      {words.map((k) => (
        <Badge key={k} variant="neutral">
          {k}
        </Badge>
      ))}
    </span>
  );
}

/** One line naming what a workflow's triggers start it on. */
export function triggerSummary(workflow: Workflow): string {
  const active = workflow.triggers.filter((t) => t.is_active);
  if (active.length === 0) return workflow.is_default ? DEFAULT_TAKES : "No active entry rule";
  const lines = active.map((t) => keyWords(t).join(" · ") || "every ticket");
  return workflow.is_default ? `${lines.join("; ")}; and ${DEFAULT_TAKES.toLowerCase()}` : lines.join("; ");
}

function KeyPickers({
  keys,
  onChange,
  categories,
  categoryError,
  onRetryCategories,
}: {
  keys: Keys;
  onChange: (keys: Keys) => void;
  categories: { slug: string; name: string }[];
  categoryError: string | null;
  onRetryCategories: () => void;
}) {
  return (
    <>
      <Labeled label="Category">
        <Select value={keys.category} onValueChange={(v) => onChange({ ...keys, category: v })}>
          <SelectTrigger aria-invalid={categoryError ? true : undefined}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="">Any category</SelectItem>
            {categories.map((c) => (
              <SelectItem key={c.slug} value={c.slug}>
                {c.name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {categoryError && <CategoryReadError error={categoryError} onRetry={onRetryCategories} />}
      </Labeled>
      <Labeled label="How it was handed off">
        <Select value={keys.branch} onValueChange={(v) => onChange({ ...keys, branch: v })}>
          <SelectTrigger>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="">Any way</SelectItem>
            {BRANCHES.map((b) => (
              <SelectItem key={b} value={b}>
                {BRANCH_LABEL[b] ?? b}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </Labeled>
      <Labeled label="Priority">
        <Select value={keys.priority} onValueChange={(v) => onChange({ ...keys, priority: v })}>
          <SelectTrigger>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="">Any priority</SelectItem>
            {PRIORITIES.map((p) => (
              <SelectItem key={p} value={p}>
                {p}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </Labeled>
    </>
  );
}

/** Adds a trigger to `workflow` (`trigger` null) or edits or deletes one, each with a reason. */
export function TriggerDialog({
  open,
  workflow,
  trigger,
  onClose,
  onSaved,
}: {
  open: boolean;
  workflow: Workflow;
  trigger: WorkflowTriggerOut | null;
  onClose: () => void;
  onSaved: () => void;
}) {
  const { categories, error: categoriesError, retry: retryCategories } = useCategories();
  const [keys, setKeys] = useState<Keys>(ANY);
  const [active, setActive] = useState(true);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setKeys(
      trigger ? { category: trigger.category ?? "", branch: trigger.branch ?? "", priority: trigger.priority ?? "" } : ANY,
    );
    setActive(trigger?.is_active ?? true);
    setReason("");
    setError(null);
  }, [open, trigger]);

  const url = `/api/lifecycle/workflows/${workflow.id}/triggers`;

  const save = async () => {
    if (busy) return;
    setBusy(true);
    setError(null);
    const body = {
      category: keys.category || null,
      branch: (keys.branch || null) as Branch | null,
      priority: (keys.priority || null) as Priority | null,
      is_active: active,
      reason: reason.trim(),
    };
    try {
      if (trigger) await api.patch<WorkflowTriggerOut>(`${url}/${trigger.id}`, body satisfies WorkflowTriggerPatch);
      else await api.post<WorkflowTriggerOut>(url, body satisfies WorkflowTriggerIn);
      onSaved();
    } catch (err) {
      setError(failure(err, "Couldn't save the entry rule."));
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    if (!trigger || busy) return;
    setBusy(true);
    setError(null);
    try {
      await api.delete(`${url}/${trigger.id}`, { reason: reason.trim() } satisfies WorkflowTriggerDeleteIn);
      onSaved();
    } catch (err) {
      setError(failure(err, "Couldn't delete the entry rule."));
    } finally {
      setBusy(false);
    }
  };

  const missingCategory =
    trigger?.category && !categories.some((c) => c.slug === trigger.category) ? trigger.category : null;
  const shownCategories = missingCategory
    ? [
        ...categories,
        {
          slug: missingCategory,
          name: categoriesError || categories.length === 0 ? missingCategory : `${missingCategory} (inactive)`,
        },
      ]
    : categories;

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={trigger ? "Edit entry rule" : "New entry rule"}
      subtitle="A ticket handed off with these keys enters this workflow. A key left as any matches every ticket; when two workflows' entry rules match, the one that sets more keys wins."
      footer={
        <>
          {trigger && (
            <Button
              variant="destructive"
              className="mr-auto"
              disabled={busy || !reason.trim()}
              onClick={() => void remove()}
            >
              Delete
            </Button>
          )}
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button disabled={busy || !reason.trim()} onClick={() => void save()}>
            Save
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        <KeyPickers
          keys={keys}
          onChange={setKeys}
          categories={shownCategories}
          categoryError={categoriesError}
          onRetryCategories={retryCategories}
        />
        <label className="flex items-start gap-2 text-sm">
          <Checkbox className="mt-0.5" checked={active} onCheckedChange={(on) => setActive(on === true)} />
          <span>
            Active
            <span className="block text-xs text-muted-foreground">Off: the entry rule matches no ticket; the preview can still count it.</span>
          </span>
        </label>
        <Labeled label="Reason" required hint="Saving and deleting both need one.">
          <Textarea value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} />
        </Labeled>
        {error && <ErrorState compact title="The entry rule wasn't changed">{error}</ErrorState>}
      </div>
    </Modal>
  );
}

/** Which workflow a ticket handed off now with the chosen keys would enter. */
export function TriggerPreview({ workflows }: { workflows: Workflow[] }) {
  const { categories, error: categoriesError, retry: retryCategories } = useCategories();
  const [probe, setProbe] = useState<Keys>(ANY);
  const [withInactive, setWithInactive] = useState(false);
  const [preview, setPreview] = useState<WorkflowTriggerPreviewOut | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let current = true;
    const query = new URLSearchParams();
    if (probe.category) query.set("category", probe.category);
    if (probe.branch) query.set("branch", probe.branch);
    if (probe.priority) query.set("priority", probe.priority);
    if (withInactive) query.set("include_inactive", "true");
    api
      .get<WorkflowTriggerPreviewOut>(`/api/lifecycle/triggers/preview?${query}`)
      .then((answer) => {
        if (!current) return;
        setPreview(answer);
        setError(null);
      })
      .catch((err) => {
        if (!current) return;
        setPreview(null);
        setError(failure(err, "Couldn't run the preview."));
      });
    return () => {
      current = false;
    };
  }, [probe, withInactive, workflows]);

  return (
    <Card className="flex flex-col gap-3 p-4">
      <div>
        <h2 className="text-sm font-semibold">Which workflow would a ticket enter?</h2>
        <p className="text-xs text-muted-foreground">
          When a ticket is handed to people, the most specific active entry rule that matches its category, how it was handed off
          and its priority chooses its workflow; no match, the default. A ticket already in a workflow is never moved by a later
          change.
        </p>
      </div>
      <div className="grid gap-3 sm:grid-cols-3">
        <KeyPickers
          keys={probe}
          onChange={setProbe}
          categories={categories}
          categoryError={categoriesError}
          onRetryCategories={retryCategories}
        />
      </div>
      <label className="flex items-center gap-2 text-sm">
        <Checkbox checked={withInactive} onCheckedChange={(on) => setWithInactive(on === true)} />
        Count inactive entry rules as if they were on
      </label>
      {error && <ErrorState compact title={error} />}
      {preview && (
        <p className="text-sm" aria-live="polite">
          {preview.workflow_name ? (
            <>
              It would enter <span className="font-semibold">{preview.workflow_name}</span>
              {preview.trigger_id ? ", by its entry rule." : ", the default: no entry rule matches."}
              {preview.tied_workflows.length > 0 && (
                <span className="block text-warn">
                  {preview.tied_workflows.join(" and ")} tie here: turning both entry rules on would be refused.
                </span>
              )}
            </>
          ) : (
            "No entry rule matches and there is no category: it would stay in the workflow it is in."
          )}
        </p>
      )}
    </Card>
  );
}
