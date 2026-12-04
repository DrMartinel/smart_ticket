"use client";

// Lists of actions and rules edited in place, driven by the lifecycle catalog.

import type { Action, Catalog, Field, Rule, Status } from "@/lib/lifecycle";
import { humanize } from "@/lib/format";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Textarea } from "@/components/ui/textarea";
import { Input } from "@/components/ui/input";
import { Checkbox } from "@/components/ui/checkbox";

export interface ActionContext {
  fields: Field[];
  statuses: Status[];
  workflows: { id: string; name: string }[];
}

type Where = "transition" | "status" | "event";

const PHASE_OF: Record<Where, string[]> = {
  transition: ["before", "after"],
  status: ["enter"],
  event: ["event"],
};

export function ActionsEditor({
  actions,
  onChange,
  catalog,
  where,
  context,
}: {
  actions: Action[];
  onChange: (actions: Action[]) => void;
  catalog: Catalog;
  where: Where;
  context: ActionContext;
}) {
  const available = catalog.actions.filter((a) => a.phases.some((p) => PHASE_OF[where].includes(p)));
  const update = (i: number, patch: Partial<Action>) => onChange(actions.map((a, j) => (j === i ? { ...a, ...patch } : a)));

  return (
    <div className="flex flex-col gap-3">
      {actions.length === 0 && (
        <p className="text-sm text-muted-foreground">
          {where === "status" ? "Nothing runs when a ticket enters this status." : where === "event" ? "Nothing runs on this event." : "Nothing runs on this move."}
        </p>
      )}
      {actions.map((a, i) => {
        const spec = catalog.actions.find((s) => s.code === a.action);
        const positions = (["before", "after", "both"] as const).filter((p) =>
          p === "both" ? spec?.phases.includes("before") && spec?.phases.includes("after") : spec?.phases.includes(p),
        );
        return (
          <div key={i} className="rounded-lg border border-border bg-muted p-3">
            <div className="flex flex-wrap items-center gap-2">
              <span className="w-5 text-xs text-muted-foreground">{i + 1}.</span>
              <Select value={a.action} onValueChange={(v) => update(i, { action: v, params: {}, position: defaultPosition(catalog, v) })}>
                <SelectTrigger className="min-w-0 flex-1">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {available.map((s) => (
                    <SelectItem key={s.code} value={s.code}>
                      {s.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              {where === "transition" && (
                <Select value={a.position} onValueChange={(v) => update(i, { position: v as Action["position"] })}>
                  <SelectTrigger className="w-44">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {positions.map((p) => (
                      <SelectItem key={p} value={p}>
                        {p === "before" ? "Before the move" : p === "after" ? "After the move" : "Before and after"}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              )}
              <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
                <Checkbox checked={a.is_active} onCheckedChange={(checked) => update(i, { is_active: checked === true })} />
                On
              </label>
              <span className="flex gap-1">
                <IconButton label="Move up" disabled={i === 0} onClick={() => onChange(swap(actions, i, i - 1))}>
                  ↑
                </IconButton>
                <IconButton label="Move down" disabled={i === actions.length - 1} onClick={() => onChange(swap(actions, i, i + 1))}>
                  ↓
                </IconButton>
                <IconButton label="Remove" onClick={() => onChange(actions.filter((_, j) => j !== i))}>
                  ×
                </IconButton>
              </span>
            </div>
            {spec && (
              <>
                <p className="ml-7 mt-1.5 text-xs text-muted-foreground">
                  {spec.description}
                  {spec.blocking && " Waits for an answer before the move continues."}
                </p>
                <div className="ml-7 mt-2 grid gap-2 sm:grid-cols-2">
                  {spec.params.map((p) => (
                    <div key={p.name} className={p.type === "textarea" ? "sm:col-span-2" : ""}>
                      <ParamInput
                        param={p}
                        value={a.params[p.name] ?? ""}
                        onChange={(v) => update(i, { params: { ...a.params, [p.name]: v } })}
                        context={context}
                        actionCode={a.action}
                      />
                    </div>
                  ))}
                </div>
              </>
            )}
          </div>
        );
      })}
      <div className="flex items-center justify-between">
        <Button variant="outline"
          type="button"
          disabled={available.length === 0}
          onClick={() =>
            onChange([...actions, { action: available[0].code, params: {}, position: defaultPosition(catalog, available[0].code), is_active: true }])
          }
        >
          Add action
        </Button>
        <Placeholders variables={catalog.variables} />
      </div>
    </div>
  );
}

function defaultPosition(catalog: Catalog, code: string): Action["position"] {
  const spec = catalog.actions.find((s) => s.code === code);
  return spec && !spec.phases.includes("after") && spec.phases.includes("before") ? "before" : "after";
}

function ParamInput({
  param,
  value,
  onChange,
  context,
  actionCode,
}: {
  param: Catalog["actions"][number]["params"][number];
  value: string;
  onChange: (v: string) => void;
  context: ActionContext;
  actionCode: string;
}) {
  const label = (
    <span className="text-xs text-muted-foreground">
      {param.description}
      {!param.required && " (optional)"}
    </span>
  );
  let input;
  if (param.type === "checkbox") {
    return (
      <label className="flex items-center gap-2 text-xs text-muted-foreground">
        <Checkbox checked={value === "true"} onCheckedChange={(checked) => onChange(checked === true ? "true" : "false")} />
        {param.description}
      </label>
    );
  }
  if (param.type === "textarea") {
    input = <Textarea className="min-h-20 font-mono text-[13px]" value={value} onChange={(e) => onChange(e.target.value)} />;
  } else if (param.type === "customfield") {
    input = (
      <Select value={value} onValueChange={(v) => onChange(v)}>
        <SelectTrigger>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="">Choose a field…</SelectItem>
          {context.fields.map((f) => (
            <SelectItem key={f.id} value={f.name}>
              {f.name}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    );
  } else if (param.type === "workflowstatus" && actionCode !== "change_workflow") {
    input = (
      <Select value={value} onValueChange={(v) => onChange(v)}>
        <SelectTrigger>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="">Choose a status…</SelectItem>
          {context.statuses
            .filter((s) => !s.is_pipeline)
            .map((s) => (
              <SelectItem key={s.id} value={s.key}>
                {s.name}
              </SelectItem>
            ))}
        </SelectContent>
      </Select>
    );
  } else if (param.type === "workflow") {
    input = (
      <Select value={value} onValueChange={(v) => onChange(v)}>
        <SelectTrigger>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="">Choose a workflow…</SelectItem>
          {context.workflows.map((w) => (
            <SelectItem key={w.id} value={w.name}>
              {w.name}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    );
  } else {
    input = <Input value={value} onChange={(e) => onChange(e.target.value)} placeholder={param.type === "user" ? "username" : param.type === "team" ? "team slug, e.g. network" : undefined} />;
  }
  return (
    <label className="flex flex-col gap-1">
      {label}
      {input}
    </label>
  );
}

export function Placeholders({ variables }: { variables: Record<string, string> }) {
  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button type="button" variant="link" size="inline" className="text-xs text-muted-foreground hover:text-foreground">
          Placeholders
        </Button>
      </PopoverTrigger>
      <PopoverContent side="top" align="end" className="max-h-72 w-96 overflow-y-auto p-3 text-xs">
        <p className="mb-2 text-muted-foreground">
          Write <code className="font-mono">{"{{ticket.id}}"}</code> in any text to insert the value.
        </p>
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
          {Object.entries(variables).map(([k, v]) => (
            <div key={k} className="contents">
              <dt className="font-mono">{k}</dt>
              <dd className="text-muted-foreground">{v}</dd>
            </div>
          ))}
        </dl>
      </PopoverContent>
    </Popover>
  );
}

export function RulesEditor({
  rules,
  onChange,
  catalog,
  fields,
}: {
  rules: Rule[];
  onChange: (rules: Rule[]) => void;
  catalog: Catalog;
  fields: Field[];
}) {
  const update = (i: number, patch: Partial<Rule>) => onChange(rules.map((r, j) => (j === i ? { ...r, ...patch } : r)));

  if (fields.length === 0) {
    return <p className="text-sm text-muted-foreground">Checks test the ticket's fields. Add a field to this workflow first.</p>;
  }

  return (
    <div className="flex flex-col gap-3">
      {rules.length === 0 && <p className="text-sm text-muted-foreground">Anyone allowed to move the ticket can make this move.</p>}
      {rules.map((r, i) => {
        const field = fields.find((f) => f.id === r.field_id);
        const choices = catalog.rules.filter((s) => !field || s.field_types.includes(field.field_type));
        const spec = catalog.rules.find((s) => s.code === r.rule);
        return (
          <div key={i} className="rounded-lg border border-border bg-muted p-3">
            <div className="flex flex-wrap items-center gap-2">
              <Select value={r.field_id} onValueChange={(v) => {
                  const f = fields.find((x) => x.id === v);
                  const ok = catalog.rules.find((s) => s.code === r.rule)?.field_types.includes(f?.field_type ?? "");
                  update(i, { field_id: v, ...(ok ? {} : { rule: "required", params: {} }) });
                }}>
                <SelectTrigger className="min-w-0 flex-1">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {fields.map((f) => (
                    <SelectItem key={f.id} value={f.id}>
                      {f.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <Select value={r.rule} onValueChange={(v) => update(i, { rule: v, params: {} })}>
                <SelectTrigger className="min-w-0 flex-1">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {choices.map((s) => (
                    <SelectItem key={s.code} value={s.code}>
                      {s.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              {spec?.params.map((p) => (
                <Input
                  key={p}
                  className="w-40"
                  placeholder={p === "values" ? "a, b, c" : p}
                  value={r.params[p] ?? ""}
                  onChange={(e) => update(i, { params: { ...r.params, [p]: e.target.value } })}
                  aria-label={humanize(p)}
                />
              ))}
              <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
                <Checkbox checked={r.is_active} onCheckedChange={(checked) => update(i, { is_active: checked === true })} />
                On
              </label>
              <IconButton label="Remove" onClick={() => onChange(rules.filter((_, j) => j !== i))}>
                ×
              </IconButton>
            </div>
            {spec && <p className="mt-1.5 text-xs text-muted-foreground">{spec.description}</p>}
          </div>
        );
      })}
      <div>
        <Button variant="outline"
          type="button"
          onClick={() => onChange([...rules, { field_id: fields[0].id, rule: "required", params: {}, is_active: true }])}
        >
          Add check
        </Button>
      </div>
    </div>
  );
}

export function IconButton({
  label,
  onClick,
  disabled,
  children,
}: {
  label: string;
  onClick: () => void;
  disabled?: boolean;
  children: React.ReactNode;
}) {
  return (
    <Button type="button" variant="ghost" size="icon-sm" aria-label={label} title={label} disabled={disabled} onClick={onClick} className="size-7 text-muted-foreground">
      {children}
    </Button>
  );
}

function swap<T>(items: T[], a: number, b: number): T[] {
  const next = [...items];
  [next[a], next[b]] = [next[b], next[a]];
  return next;
}

export function cleanActions(actions: Action[]) {
  return actions.map(({ action, params, position, is_active }) => ({ action, params: stripEmpty(params), position, is_active }));
}

export function cleanRules(rules: Rule[]) {
  return rules.map(({ field_id, rule, params, is_active }) => ({ field_id, rule, params: stripEmpty(params), is_active }));
}

export function stripEmpty(params: Record<string, string>) {
  return Object.fromEntries(Object.entries(params).filter(([, v]) => v !== ""));
}
