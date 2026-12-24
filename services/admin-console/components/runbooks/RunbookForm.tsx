"use client";

// A runbook's settings, with the technical ones folded.

import { useState } from "react";
import { Labeled } from "@/components/Modal";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Finding } from "@/components/ui/finding";
import { Input } from "@/components/ui/input";
import { Disclosure } from "@/components/ui/motion";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import type { RunbookOut } from "@/lib/types/generated";

type Form = {
  code: string;
  title: string;
  executor: string;
  config: string;
  required_fields: string;
  target_rule: string;
  risk: string;
  is_active: boolean;
};

const EMPTY: Form = {
  code: "",
  title: "",
  executor: "keycloak",
  config: '{\n  "action": "send_password_reset"\n}',
  required_fields: "target_username",
  target_rule: "reporter",
  risk: "low",
  is_active: true,
};

function formOf(r: RunbookOut): Form {
  const now = { ...r, ...(r.pending_change ?? {}) } as RunbookOut;
  return {
    code: r.code,
    title: now.title,
    executor: now.executor,
    config: JSON.stringify(now.config, null, 2),
    required_fields: now.required_fields.join(", "),
    target_rule: now.target_rule,
    risk: now.risk,
    is_active: r.approved_at !== null && now.is_active,
  };
}

function bodyOf(form: Form): Record<string, unknown> {
  return {
    title: form.title,
    executor: form.executor,
    config: JSON.parse(form.config),
    required_fields: form.required_fields.split(",").map((f) => f.trim()).filter(Boolean),
    target_rule: form.target_rule,
    risk: form.risk,
    is_active: form.is_active,
  };
}

function Choice({
  value,
  options,
  onChange,
}: {
  value: string;
  options: Record<string, string>;
  onChange: (value: string) => void;
}) {
  return (
    <Select value={value} onValueChange={onChange}>
      <SelectTrigger>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {Object.entries(options).map(([key, label]) => (
          <SelectItem key={key} value={key}>
            {label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

export function RunbookForm({
  runbook,
  busy,
  readOnly = false,
  onSave,
}: {
  /** Null for a new one. */
  runbook: RunbookOut | null;
  busy: boolean;
  readOnly?: boolean;
  onSave: (code: string, body: Record<string, unknown>) => void;
}) {
  const [saved] = useState<Form>(() => (runbook ? formOf(runbook) : EMPTY));
  const [form, setForm] = useState(saved);
  const [badConfig, setBadConfig] = useState(false);
  const set = (change: Partial<Form>) => setForm({ ...form, ...change });
  const changed = JSON.stringify(form) !== JSON.stringify(saved);

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        try {
          const body = bodyOf(form);
          setBadConfig(false);
          onSave(form.code.trim(), body);
        } catch {
          setBadConfig(true);
        }
      }}
    >
      <fieldset disabled={readOnly} className="grid gap-4 text-sm sm:grid-cols-2">
        <div className="sm:col-span-2">
          <Labeled label="Name" required>
            <Input value={form.title} onChange={(e) => set({ title: e.target.value })} required />
          </Labeled>
        </div>
        <Labeled label="Who it can target">
          <Choice
            value={form.target_rule}
            options={{ reporter: "Only the requester", any: "Anyone" }}
            onChange={(target_rule) => set({ target_rule })}
          />
        </Labeled>
        <Labeled label="Risk">
          <Choice value={form.risk} options={{ low: "Low", high: "High" }} onChange={(risk) => set({ risk })} />
        </Labeled>
        <label className="flex items-center gap-2 sm:col-span-2">
          <Checkbox checked={form.is_active} onCheckedChange={(checked) => set({ is_active: checked === true })} />
          <span>Staff can run it</span>
        </label>
      </fieldset>
      <Disclosure
        showChevron
        defaultOpen={!runbook}
        className="mt-4"
        summaryClassName="inline-flex min-h-8 items-center gap-1.5 text-sm text-muted-foreground transition-colors hover:text-foreground"
        bodyClassName="pt-2"
        summary="Technical settings"
      >
        <fieldset disabled={readOnly} className="grid gap-4 text-sm sm:grid-cols-2">
          <Labeled label="Code (RB-…)" required={!runbook}>
            <Input className="font-mono" value={form.code} disabled={Boolean(runbook)} onChange={(e) => set({ code: e.target.value })} required />
          </Labeled>
          <Labeled label="Executor">
            <Choice
              value={form.executor}
              options={{ keycloak: "keycloak", n8n: "n8n", mock: "mock (testing only)" }}
              onChange={(executor) => set({ executor })}
            />
          </Labeled>
          <div className="sm:col-span-2">
            <Labeled label="Required fields (comma-separated)">
              <Input className="font-mono" value={form.required_fields} onChange={(e) => set({ required_fields: e.target.value })} />
            </Labeled>
          </div>
          <div className="sm:col-span-2">
            <Labeled label="Config (JSON)">
              <Textarea className="min-h-[120px] font-mono text-xs" value={form.config} onChange={(e) => set({ config: e.target.value })} />
            </Labeled>
          </div>
        </fieldset>
      </Disclosure>
      {badConfig && <Finding tone="danger">Config isn&apos;t valid JSON.</Finding>}
      {!readOnly && (
        <div className="mt-4 flex justify-end">
          <Button type="submit" disabled={busy || !(changed || runbook?.pending_change)}>
            {runbook ? "Save changes" : "Create runbook"}
          </Button>
        </div>
      )}
    </form>
  );
}
