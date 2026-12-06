"use client";

// Ticket categories (ADR-0049): each category, what it means and the team that owns it; rename and
// reorder, and for a manager, what it means and whether it is routed automatically.

import { useCallback, useEffect, useState } from "react";
import Modal, { Labeled } from "@/components/Modal";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Page, PageHeader } from "@/components/ui/page-header";
import { EmptyState, ErrorState, TableStatus } from "@/components/ui/states";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";
import { ApiError, api } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import { forgetCategories } from "@/lib/categories";
import { P, can } from "@/lib/permissions";
import type { CategoryCuesIn, CategoryCuesOut, CategoryOut, CategoryPatch, CueProfilesOut, TeamOut } from "@/lib/types/generated";

interface Draft {
  slug: string;
  name: string;
  sort_order: string;
  description: string;
  is_routable: boolean;
  was_routable: boolean;
  reason: string;
}

interface CuesDraft {
  slug: string;
  templates: string[];
  reason: string;
}

export default function CategoriesPage() {
  const user = useRequireAuth();
  const [categories, setCategories] = useState<CategoryOut[] | null>(null);
  const [owners, setOwners] = useState<Record<string, string>>({});
  const [teamsFailed, setTeamsFailed] = useState(false);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [profiles, setProfiles] = useState<CueProfilesOut | null>(null);
  const [cuesDraft, setCuesDraft] = useState<CuesDraft | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [all, teams, cues] = await Promise.all([
        api.get<CategoryOut[]>("/api/categories"),
        api.get<TeamOut[]>("/api/teams").catch(() => null),
        api.get<CueProfilesOut>("/api/infra/cue-templates").catch(() => null),
      ]);
      setCategories(all);
      setProfiles(cues);
      setTeamsFailed(teams === null);
      setOwners(
        Object.fromEntries((teams ?? []).filter((t) => t.is_active).flatMap((t) => t.categories.map((c) => [c, t.name]))),
      );
    } catch {
      setError("Couldn't load the categories.");
    }
  }, []);

  useEffect(() => {
    if (user) void load();
  }, [user, load]);

  if (!user) return null;
  const canEdit = can(user, P.categoriesManage);
  const canDefine = can(user, P.categoriesDefine);
  const canCues = can(user, P.categoriesCues) && !!profiles;
  const carried = (slug: string) => profiles?.categories.find((c) => c.slug === slug)?.templates ?? [];
  const labelOf = (template: string) => profiles?.offered.find((o) => o.template === template)?.label ?? template;

  const saveCues = async () => {
    if (!cuesDraft) return;
    setSaveError(null);
    const body: CategoryCuesIn = { templates: cuesDraft.templates, reason: cuesDraft.reason.trim() };
    try {
      await api.put<CategoryCuesOut>(`/api/infra/categories/${cuesDraft.slug}/cue-templates`, body);
      setCuesDraft(null);
      await load();
    } catch (err) {
      setSaveError(err instanceof ApiError ? err.message : "Couldn't save the cues.");
    }
  };

  const save = async () => {
    if (!draft) return;
    setSaveError(null);
    const body: CategoryPatch = {
      name: draft.name.trim(),
      sort_order: Number(draft.sort_order),
      reason: draft.reason.trim(),
      ...(canDefine ? { description: draft.description.trim(), is_routable: draft.is_routable } : {}),
    };
    try {
      await api.patch<CategoryOut>(`/api/categories/${draft.slug}`, body);
      forgetCategories();
      setDraft(null);
      await load();
    } catch (err) {
      setSaveError(err instanceof ApiError ? err.message : "Couldn't save the category.");
    }
  };

  const order = Number(draft?.sort_order);
  const valid =
    !!draft?.name.trim() &&
    !!draft?.reason.trim() &&
    (!canDefine || !!draft?.description.trim()) &&
    draft.sort_order !== "" &&
    Number.isInteger(order) &&
    order >= 0;

  return (
    <Page width="record" className="flex flex-col gap-4">
      <PageHeader
        className="mb-2"
        eyebrow="Admin / Settings"
        title="Categories"
        description="The categories a ticket can be given. The text beside each one is what the classifier is told it means: a manager's change to it reaches the classifier on the next ticket, with no evaluation run."
      />

      {error && <ErrorState title={error} onRetry={() => { setError(null); void load(); }} />}
      {!error && teamsFailed && <ErrorState compact title="Couldn't load the owning teams." onRetry={() => void load()} />}

      <Card className="overflow-x-auto">
        <Table className="min-w-[820px]">
          <TableHeader>
            <TableRow>
              <TableHead className="w-12">Order</TableHead>
              <TableHead>Category</TableHead>
              <TableHead>What it covers</TableHead>
              <TableHead>Owning team</TableHead>
              <TableHead>Cues</TableHead>
              <TableHead />
            </TableRow>
          </TableHeader>
          <TableBody>
            <TableStatus colSpan={6} rows={categories} error={!!error} empty={<EmptyState compact title="No categories" />} />
            {categories?.map((c) => (
              <TableRow key={c.slug} className={c.is_active ? "" : "text-muted-foreground"}>
                <TableCell className="align-top tabular-nums">{c.sort_order}</TableCell>
                <TableCell className="align-top">
                  <span className="font-medium">{c.name}</span>
                  <span className="block font-mono text-[11px] text-muted-foreground">
                    {c.slug} · v{c.version}
                  </span>
                  <span className="mt-1 flex flex-wrap gap-1">
                    {c.is_security && <Badge variant="info">security</Badge>}
                    {!c.is_routable && <Badge variant="neutral">not routed</Badge>}
                    {!c.is_active && <Badge variant="neutral">inactive</Badge>}
                  </span>
                </TableCell>
                <TableCell className="max-w-[420px] align-top text-xs leading-relaxed whitespace-normal text-muted-foreground">
                  {c.description}
                </TableCell>
                <TableCell className="align-top">
                  {teamsFailed ? (
                    <span className="text-muted-foreground">?</span>
                  ) : (
                    (owners[c.slug] ?? <span className="text-muted-foreground">—</span>)
                  )}
                </TableCell>
                <TableCell className="max-w-[260px] align-top text-xs whitespace-normal text-muted-foreground">
                  {!profiles ? (
                    "?"
                  ) : carried(c.slug).length ? (
                    carried(c.slug).map(labelOf).map((l) => l.split(":")[0]).join(", ")
                  ) : (
                    "None configured"
                  )}
                  {canCues && (
                    <Button
                      className="mt-1 block"
                      variant="outline"
                      size="xs"
                      onClick={() => {
                        setSaveError(null);
                        setCuesDraft({ slug: c.slug, templates: carried(c.slug), reason: "" });
                      }}
                    >
                      Edit cues
                    </Button>
                  )}
                </TableCell>
                <TableCell className="align-top text-right">
                  {canEdit && (
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => {
                        setSaveError(null);
                        setDraft({
                          slug: c.slug,
                          name: c.name,
                          sort_order: String(c.sort_order),
                          description: c.description,
                          is_routable: c.is_routable,
                          was_routable: c.is_routable,
                          reason: "",
                        });
                      }}
                    >
                      Edit
                    </Button>
                  )}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Card>

      <Modal
        open={!!draft}
        onClose={() => setDraft(null)}
        title={draft ? `Edit ${draft.slug}` : "Edit category"}
        subtitle={
          canDefine
            ? "The name and order are what people see; the description is what the classifier reads. Tickets keep the category's slug."
            : "The name and order are what people see; tickets keep the category's slug."
        }
        footer={
          <>
            <Button variant="outline" onClick={() => setDraft(null)}>
              Cancel
            </Button>
            <Button disabled={!valid} onClick={() => void save()}>
              Save
            </Button>
          </>
        }
      >
        {draft && (
          <div className="flex flex-col gap-3">
            <Labeled label="Name" required>
              <Input value={draft.name} maxLength={100} onChange={(e) => setDraft({ ...draft, name: e.target.value })} />
            </Labeled>
            <Labeled label="Order" hint="Lower comes first in every category list.">
              <Input type="number" min={0} value={draft.sort_order} onChange={(e) => setDraft({ ...draft, sort_order: e.target.value })} />
            </Labeled>
            {canDefine && (
              <>
                <Labeled label="What it covers" required hint="The classifier reads this on every ticket.">
                  <Textarea rows={6} value={draft.description} maxLength={2000} onChange={(e) => setDraft({ ...draft, description: e.target.value })} />
                </Labeled>
                <label className="flex items-start gap-2 text-sm">
                  <Checkbox className="mt-0.5" checked={draft.is_routable} onCheckedChange={(on) => setDraft({ ...draft, is_routable: on === true })} />
                  <span>
                    Routed automatically
                    <span className="block text-xs text-muted-foreground">Off: a ticket the AI puts in this category goes to a person to route.</span>
                  </span>
                </label>
              </>
            )}
            {canDefine && draft.is_routable && !draft.was_routable && (
              <Alert variant="warn">
                <AlertDescription>
                  Its tickets may now be routed automatically. How accurately is measured only by the next full
                  evaluation run, and only if the golden set has cases for this category.
                </AlertDescription>
              </Alert>
            )}
            <Labeled label="Reason" required>
              <Textarea value={draft.reason} maxLength={500} onChange={(e) => setDraft({ ...draft, reason: e.target.value })} />
            </Labeled>
            {saveError && <ErrorState compact title="The category wasn't saved">{saveError}</ErrorState>}
          </div>
        )}
      </Modal>

      <Modal
        open={!!cuesDraft}
        onClose={() => setCuesDraft(null)}
        title={cuesDraft ? `Cues for ${cuesDraft.slug}` : "Cues"}
        subtitle="What a ticket in this category shows in What we know. A resource the ticket names, or a request, adds its own checks on top."
        footer={
          <>
            <Button variant="outline" onClick={() => setCuesDraft(null)}>
              Cancel
            </Button>
            <Button disabled={!cuesDraft?.reason.trim()} onClick={() => void saveCues()}>
              Save
            </Button>
          </>
        }
      >
        {cuesDraft && profiles && (
          <div className="flex flex-col gap-3">
            {profiles.offered.map((o) => (
              <label key={o.template} className="flex items-start gap-2 text-sm">
                <Checkbox
                  className="mt-0.5"
                  checked={cuesDraft.templates.includes(o.template)}
                  onCheckedChange={(on) =>
                    setCuesDraft({
                      ...cuesDraft,
                      templates: on === true ? [...cuesDraft.templates, o.template] : cuesDraft.templates.filter((t) => t !== o.template),
                    })
                  }
                />
                <span>{o.label}</span>
              </label>
            ))}
            <Labeled label="Reason" required>
              <Textarea value={cuesDraft.reason} maxLength={500} onChange={(e) => setCuesDraft({ ...cuesDraft, reason: e.target.value })} />
            </Labeled>
            {saveError && <ErrorState compact title="The cues weren't saved">{saveError}</ErrorState>}
          </div>
        )}
      </Modal>
    </Page>
  );
}
