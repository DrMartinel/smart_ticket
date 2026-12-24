"use client";

// Ticket tags (ADR-0049): view, create (in shadow mode), edit, configure cues,
// inspect the Tags Health & Overlap Report, and run Eval & Improve jobs before enabling auto-routing.

import { ChevronDown, ChevronRight } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import Modal, { Labeled, Tabs } from "@/components/Modal";
import { TagsReport } from "@/components/reports/TagsReport";
import { DescriptionDiff } from "@/components/tags/DescriptionDiff";
import { EvalConclusion } from "@/components/tags/EvalConclusion";
import TagStageBar, { type TagStage } from "@/components/tags/TagStageBar";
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
import { NAMES as CUE_NAMES } from "@/lib/cues";
import { P, can } from "@/lib/permissions";
import { forgetTags } from "@/lib/tags";
import type {
  CategoryCreate,
  CategoryCuesIn,
  CategoryCuesOut,
  CategoryEvalRunApply,
  CategoryEvalRunCreate,
  CategoryEvalRunOut,
  CategoryOut,
  CategoryPatch,
  CategoryReadinessOut,
  CueProfilesOut,
  EvalMetricsOut,
  GenerateCategorySeedsResponse,
  GenerateSeedsIn,
  ReviewDriftSweepIn,
  ReviewDriftSweepOut,
  SeedExampleIn,
  SeedReviewSummaryOut,
  TeamOut,
} from "@/lib/types/generated";

interface Draft {
  slug: string;
  name: string;
  sort_order: string;
  description: string;
  is_routable: boolean;
  was_routable: boolean;
  reason: string;
}

interface CreateDraft {
  slug: string;
  name: string;
  sort_order: string;
  description: string;
  reason: string;
}

interface CuesDraft {
  slug: string;
  templates: string[];
  reason: string;
}

interface SeedDraft extends SeedExampleIn {
  difficulty?: "clear" | "borderline";
  review_status?: "passed" | "auto_fixed" | "needs_review";
  review_note?: string;
}

type TagModalTab = "details" | "cues" | "eval";
type PageTab = "tags" | "report";

const SLUG_RE = /^[a-z0-9][a-z0-9_-]{0,19}$/;

const fmtPct = (v: number | null | undefined) => (v == null ? "—" : `${(v * 100).toFixed(1)}%`);
const fmtNum = (v: number | null | undefined) => (v == null ? "—" : v.toFixed(3));

export default function TagsPage() {
  return (
    <Suspense fallback={null}>
      <TagsPageInner />
    </Suspense>
  );
}

function TagsPageInner() {
  const user = useRequireAuth();
  const searchParams = useSearchParams();
  const [pageTab, setPageTab] = useState<PageTab>("tags");
  const [tags, setTags] = useState<CategoryOut[] | null>(null);
  const [owners, setOwners] = useState<Record<string, string>>({});
  const [teamsFailed, setTeamsFailed] = useState(false);
  const [activeSlug, setActiveSlug] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<TagModalTab>("details");
  const [draft, setDraft] = useState<Draft | null>(null);
  const [createDraft, setCreateDraft] = useState<CreateDraft | null>(null);
  const [profiles, setProfiles] = useState<CueProfilesOut | null>(null);
  const [cuesDraft, setCuesDraft] = useState<CuesDraft | null>(null);
  const [expandedCues, setExpandedCues] = useState<Record<string, boolean>>({});
  const [tabNotice, setTabNotice] = useState<string | null>(null);
  const [handledDeepLink, setHandledDeepLink] = useState(false);

  // Eval & Improve tab state
  const evalSlug = activeSlug;
  const [readiness, setReadiness] = useState<CategoryReadinessOut | null>(null);
  const [evalRuns, setEvalRuns] = useState<CategoryEvalRunOut[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [seedInputs, setSeedInputs] = useState<SeedDraft[]>([]);
  const [seedReviewSummary, setSeedReviewSummary] = useState<SeedReviewSummaryOut | null>(null);
  const [generatingSeeds, setGeneratingSeeds] = useState(false);
  const [applyReason, setApplyReason] = useState("");
  const [evalBusy, setEvalBusy] = useState(false);
  const [evalError, setEvalError] = useState<string | null>(null);
  const [driftBusy, setDriftBusy] = useState(false);
  const [driftBanner, setDriftBanner] = useState<string | null>(null);

  const [error, setError] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [all, teams, cues] = await Promise.all([
        api.get<CategoryOut[]>("/api/tags"),
        api.get<TeamOut[]>("/api/teams").catch(() => null),
        api.get<CueProfilesOut>("/api/infra/cue-templates").catch(() => null),
      ]);
      setTags(all);
      setProfiles(cues);
      setTeamsFailed(teams === null);
      setOwners(
        Object.fromEntries((teams ?? []).filter((t) => t.is_active).flatMap((t) => t.categories.map((c) => [c, t.name]))),
      );
    } catch {
      setError("Couldn't load the tags.");
    }
  }, []);

  useEffect(() => {
    if (user) void load();
  }, [user, load]);

  const loadEvalRuns = useCallback(async (slug: string, preferRunId?: string) => {
    try {
      const [runs, ready] = await Promise.all([
        api.get<CategoryEvalRunOut[]>(`/api/tags/${slug}/eval-runs`),
        api.get<CategoryReadinessOut>(`/api/tags/${slug}/readiness`).catch(() => null),
      ]);
      setEvalRuns(runs);
      setReadiness(ready);
      setSelectedRunId((prev) => preferRunId ?? (prev && runs.some((r) => r.id === prev) ? prev : runs[0]?.id ?? null));
    } catch (err) {
      setEvalError(err instanceof ApiError ? err.message : "Couldn't load eval runs.");
    }
  }, []);

  const selectedRun = evalRuns.find((r) => r.id === selectedRunId) ?? null;
  const effectiveDatasetSource: "hybrid" | "synthetic_only" =
    readiness?.recommended_dataset_source ?? "synthetic_only";

  // Poll pending/running eval run every 2.5s while modal is open.
  useEffect(() => {
    if (!evalSlug || !selectedRun) return;
    if (selectedRun.status !== "pending" && selectedRun.status !== "running") return;

    const timer = window.setInterval(async () => {
      try {
        const fresh = await api.get<CategoryEvalRunOut>(`/api/tags/${evalSlug}/eval-runs/${selectedRun.id}`);
        setEvalRuns((prev) => prev.map((r) => (r.id === fresh.id ? fresh : r)));
      } catch {
        // Ignore transient poll error; next tick will retry.
      }
    }, 2500);
    return () => window.clearInterval(timer);
  }, [evalSlug, selectedRun]);

  const canEdit = user ? can(user, P.categoriesManage) : false;
  const canDefine = user ? can(user, P.categoriesDefine) : false;
  const canCues = user ? can(user, P.categoriesCues) && !!profiles : false;
  const carried = (slug: string) => profiles?.categories.find((c) => c.slug === slug)?.templates ?? [];
  const labelOf = (template: string) => profiles?.offered.find((o) => o.template === template)?.label ?? template;

  const openTagModal = useCallback(
    (tag: CategoryOut, initialTab: TagModalTab = "details") => {
      setActiveSlug(tag.slug);
      setActiveTab(initialTab);
      setSaveError(null);
      setTabNotice(null);
      setDraft({
        slug: tag.slug,
        name: tag.name,
        sort_order: String(tag.sort_order),
        description: tag.description,
        is_routable: tag.is_routable,
        was_routable: tag.is_routable,
        reason: "",
      });
      setCuesDraft({ slug: tag.slug, templates: carried(tag.slug), reason: "" });
      setExpandedCues({});
      setReadiness(null);
      setEvalRuns([]);
      setSelectedRunId(null);
      setSeedInputs([]);
      setSeedReviewSummary(null);
      setApplyReason("");
      setEvalError(null);
      if (canDefine) {
        void loadEvalRuns(tag.slug);
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [canDefine, profiles, loadEvalRuns],
  );

  // Support deep-links such as /admin/settings/tags?tag=network&tab=eval or ?view=report.
  useEffect(() => {
    if (handledDeepLink || !tags) return;
    const viewParam = searchParams.get("view");
    if (viewParam === "report") {
      setPageTab("report");
    }
    const tagParam = searchParams.get("tag");
    const tabParam = searchParams.get("tab");
    if (tagParam) {
      const target = tags.find((t) => t.slug === tagParam);
      if (target) {
        const modalTab: TagModalTab =
          tabParam === "eval" && canDefine
            ? "eval"
            : tabParam === "cues" && canCues
              ? "cues"
              : "details";
        openTagModal(target, modalTab);
      }
    }
    setHandledDeepLink(true);
  }, [handledDeepLink, tags, searchParams, canDefine, canCues, openTagModal]);

  if (!user) return null;

  const activeTag = tags?.find((t) => t.slug === activeSlug) ?? null;

  const closeTagModal = () => {
    setActiveSlug(null);
    setDraft(null);
    setCuesDraft(null);
    setExpandedCues({});
    setSaveError(null);
    setTabNotice(null);
    setEvalError(null);
  };

  const toggleCueDetail = (template: string) =>
    setExpandedCues((prev) => ({ ...prev, [template]: !prev[template] }));

  const saveCues = async () => {
    if (!cuesDraft) return;
    setSaveError(null);
    setTabNotice(null);
    const body: CategoryCuesIn = { templates: cuesDraft.templates, reason: cuesDraft.reason.trim() };
    try {
      await api.put<CategoryCuesOut>(`/api/infra/categories/${cuesDraft.slug}/cue-templates`, body);
      setCuesDraft({ ...cuesDraft, reason: "" });
      setTabNotice("Cues saved.");
      await load();
    } catch (err) {
      setSaveError(err instanceof ApiError ? err.message : "Couldn't save the cues.");
    }
  };

  const save = async () => {
    if (!draft) return;
    setSaveError(null);
    setTabNotice(null);
    const body: CategoryPatch = {
      name: draft.name.trim(),
      sort_order: Number(draft.sort_order),
      reason: draft.reason.trim(),
      ...(canDefine ? { description: draft.description.trim(), is_routable: draft.is_routable } : {}),
    };
    try {
      const updated = await api.patch<CategoryOut>(`/api/tags/${draft.slug}`, body);
      forgetTags();
      setDraft({
        slug: updated.slug,
        name: updated.name,
        sort_order: String(updated.sort_order),
        description: updated.description,
        is_routable: updated.is_routable,
        was_routable: updated.is_routable,
        reason: "",
      });
      setTabNotice("Tag details saved.");
      await load();
    } catch (err) {
      setSaveError(err instanceof ApiError ? err.message : "Couldn't save the tag.");
    }
  };

  const createTag = async () => {
    if (!createDraft) return;
    setSaveError(null);
    const body: CategoryCreate = {
      slug: createDraft.slug.trim(),
      name: createDraft.name.trim(),
      sort_order: Number(createDraft.sort_order),
      description: createDraft.description.trim(),
      reason: createDraft.reason.trim(),
    };
    try {
      const created = await api.post<CategoryOut>("/api/tags", body);
      forgetTags();
      setCreateDraft(null);
      await load();
      openTagModal(created, "eval");
    } catch (err) {
      setSaveError(err instanceof ApiError ? err.message : "Couldn't create the tag.");
    }
  };

  const generateSyntheticSeeds = async () => {
    if (!evalSlug) return;
    setEvalError(null);
    setGeneratingSeeds(true);
    const body: GenerateSeedsIn = { count: 16, max_review_rounds: 2 };
    try {
      const res = await api.post<GenerateCategorySeedsResponse>(
        `/api/tags/${evalSlug}/eval-runs/generate-seeds`,
        body,
      );
      setSeedReviewSummary(res.review_summary ?? null);
      setSeedInputs((prev) => [
        ...prev,
        ...res.examples.map((s) => ({
          subject: s.subject,
          body: s.body,
          difficulty: s.difficulty,
          review_status: s.review_status,
          review_note: s.review_note,
        })),
      ]);
    } catch (err) {
      setEvalError(err instanceof ApiError ? err.message : "Couldn't generate synthetic seeds.");
    } finally {
      setGeneratingSeeds(false);
    }
  };

  const checkReviewDrift = async () => {
    setDriftBusy(true);
    setDriftBanner(null);
    const body: ReviewDriftSweepIn = { window_days: 14, min_overrides: 5 };
    try {
      const res = await api.post<ReviewDriftSweepOut>("/api/tags/review-drift-sweep", body);
      const triggered = res.triggered_slugs ?? [];
      const skipped = res.skipped_slugs ?? [];
      if (triggered.length > 0) {
        setDriftBanner(
          `Review drift detected — started auto-fix eval runs for: ${triggered.join(", ")}.`,
        );
      } else if (skipped.length > 0) {
        setDriftBanner(
          `Tags recently checked (24h cooldown or in-flight): ${skipped.join(", ")}.`,
        );
      } else {
        setDriftBanner("No tags exceeded the review-override threshold (5 overrides in 14 days).");
      }
    } catch (err) {
      setDriftBanner(err instanceof ApiError ? err.message : "Couldn't check review drift.");
    } finally {
      setDriftBusy(false);
    }
  };

  const startEvalRun = async () => {
    if (!evalSlug || !readiness) return;
    setEvalError(null);
    setEvalBusy(true);
    const validSeeds = seedInputs
      .map((s) => ({ subject: s.subject.trim(), body: s.body.trim() }))
      .filter((s) => s.subject && s.body);
    const body: CategoryEvalRunCreate = {
      mode: "eval_and_improve",
      dataset_source: effectiveDatasetSource,
      seed_examples: validSeeds,
      auto_generate_seeds: effectiveDatasetSource === "synthetic_only" || validSeeds.length === 0,
    };
    try {
      const created = await api.post<CategoryEvalRunOut>(`/api/tags/${evalSlug}/eval-runs`, body);
      await loadEvalRuns(evalSlug, created.id);
    } catch (err) {
      setEvalError(err instanceof ApiError ? err.message : "Couldn't start the eval run.");
    } finally {
      setEvalBusy(false);
    }
  };

  const applyEvalRun = async (enableRouting: boolean) => {
    if (!evalSlug || !selectedRun) return;
    setEvalError(null);
    setEvalBusy(true);
    const body: CategoryEvalRunApply = {
      use_suggested: true,
      enable_routing: enableRouting,
      reason: applyReason.trim(),
    };
    try {
      const updated = await api.post<CategoryOut>(`/api/tags/${evalSlug}/eval-runs/${selectedRun.id}/apply`, body);
      forgetTags();
      setApplyReason("");
      setDraft((prev) =>
        prev && prev.slug === updated.slug
          ? {
              ...prev,
              name: updated.name,
              sort_order: String(updated.sort_order),
              description: updated.description,
              is_routable: updated.is_routable,
              was_routable: updated.is_routable,
            }
          : prev,
      );
      await Promise.all([load(), loadEvalRuns(evalSlug, selectedRun.id)]);
    } catch (err) {
      setEvalError(err instanceof ApiError ? err.message : "Couldn't apply the eval result.");
    } finally {
      setEvalBusy(false);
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

  const createOrder = Number(createDraft?.sort_order);
  const createValid =
    !!createDraft &&
    SLUG_RE.test(createDraft.slug.trim()) &&
    !!createDraft.name.trim() &&
    !!createDraft.description.trim() &&
    !!createDraft.reason.trim() &&
    createDraft.sort_order !== "" &&
    Number.isInteger(createOrder) &&
    createOrder >= 0;

  return (
    <Page width="record" className="flex flex-col gap-4">
      <PageHeader
        className="mb-2"
        eyebrow="Admin / Settings"
        title="Tags"
        description="Multi-label tags with sharp non-overlapping borders. Primary tag owns team assignment and SLA; secondary tags enrich cues."
        actions={
          canDefine && (
            <div className="flex flex-wrap items-center gap-2">
              <Button variant="outline" size="sm" disabled={driftBusy} onClick={() => void checkReviewDrift()}>
                {driftBusy ? "Checking drift…" : "Check review drift"}
              </Button>
              <Button
                size="sm"
                onClick={() => {
                  setSaveError(null);
                  setCreateDraft({
                    slug: "",
                    name: "",
                    sort_order: String((tags?.length ?? 0) + 1),
                    description: "",
                    reason: "",
                  });
                }}
              >
                New tag
              </Button>
            </div>
          )
        }
      />

      <Tabs
        tabs={[
          { key: "tags" as PageTab, label: "Tags", count: tags?.length },
          { key: "report" as PageTab, label: "Report" },
        ]}
        value={pageTab}
        onChange={setPageTab}
      />

      {pageTab === "report" ? (
        <TagsReport embedded />
      ) : (
        <>
          {driftBanner && (
            <Alert>
              <AlertDescription>{driftBanner}</AlertDescription>
            </Alert>
          )}

          {error && <ErrorState title={error} onRetry={() => { setError(null); void load(); }} />}
          {!error && teamsFailed && <ErrorState compact title="Couldn't load the owning teams." onRetry={() => void load()} />}

          <Card className="overflow-x-auto">
            <Table className="min-w-[820px]">
              <TableHeader>
                <TableRow>
                  <TableHead className="w-12">Order</TableHead>
                  <TableHead>Tag</TableHead>
                  <TableHead>What it covers</TableHead>
                  <TableHead>Owning team</TableHead>
                  <TableHead>Cues</TableHead>
                  <TableHead className="w-8" />
                </TableRow>
              </TableHeader>
              <TableBody>
                <TableStatus colSpan={6} rows={tags} error={!!error} empty={<EmptyState compact title="No tags" />} />
                {tags?.map((c) => (
                  <TableRow
                    key={c.slug}
                    tabIndex={0}
                    role="button"
                    aria-label={`Open ${c.name} settings`}
                    onClick={() => openTagModal(c)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        openTagModal(c);
                      }
                    }}
                    className={`cursor-pointer transition-colors hover:bg-muted/40 focus-visible:bg-muted/40 focus-visible:outline-none ${c.is_active ? "" : "text-muted-foreground"}`}
                  >
                    <TableCell className="align-top tabular-nums">{c.sort_order}</TableCell>
                    <TableCell className="align-top">
                      <span className="font-medium">{c.name}</span>
                      <span className="block font-mono text-[11px] text-muted-foreground">
                        {c.slug} · v{c.version}
                      </span>
                      <span className="mt-1 flex flex-wrap gap-1">
                        {c.is_security && <Badge variant="info">security</Badge>}
                        {!c.is_routable && <Badge variant="neutral">shadow</Badge>}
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
                    </TableCell>
                    <TableCell className="align-top text-right">
                      <ChevronRight className="ml-auto mt-0.5 size-4 text-muted-foreground" />
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </Card>
        </>
      )}

      {/* New tag modal */}
      <Modal
        open={!!createDraft}
        onClose={() => setCreateDraft(null)}
        title="New tag"
        subtitle="Creates an active tag in shadow mode (not auto-routed) so you can evaluate and refine its description first."
        footer={
          <>
            <Button variant="outline" onClick={() => setCreateDraft(null)}>
              Cancel
            </Button>
            <Button disabled={!createValid} onClick={() => void createTag()}>
              Create &amp; Eval
            </Button>
          </>
        }
      >
        {createDraft && (
          <div className="flex flex-col gap-3">
            <Alert>
              <AlertDescription>
                New tags start with <strong>Routed automatically</strong> turned off. After creating it, run{" "}
                <strong>Eval &amp; Improve</strong> to verify Jev&apos;s accuracy and border sharpness before promoting it.
              </AlertDescription>
            </Alert>
            <Labeled label="Slug" required hint="Lowercase letters, numbers, hyphens or underscores (max 20 chars).">
              <Input
                value={createDraft.slug}
                placeholder="e.g. kubernetes"
                maxLength={20}
                onChange={(e) => setCreateDraft({ ...createDraft, slug: e.target.value })}
              />
            </Labeled>
            <Labeled label="Name" required>
              <Input
                value={createDraft.name}
                placeholder="e.g. Kubernetes & Containers"
                maxLength={100}
                onChange={(e) => setCreateDraft({ ...createDraft, name: e.target.value })}
              />
            </Labeled>
            <Labeled label="Order" hint="Lower comes first in every tag list.">
              <Input
                type="number"
                min={0}
                value={createDraft.sort_order}
                onChange={(e) => setCreateDraft({ ...createDraft, sort_order: e.target.value })}
              />
            </Labeled>
            <Labeled label="What it covers" required hint="Define actionable involvement + explicit incidental-mention exclusions.">
              <Textarea
                rows={5}
                value={createDraft.description}
                maxLength={2000}
                onChange={(e) => setCreateDraft({ ...createDraft, description: e.target.value })}
              />
            </Labeled>
            <Labeled label="Reason" required>
              <Textarea value={createDraft.reason} maxLength={500} onChange={(e) => setCreateDraft({ ...createDraft, reason: e.target.value })} />
            </Labeled>
            {saveError && <ErrorState compact title="The tag wasn't created">{saveError}</ErrorState>}
          </div>
        )}
      </Modal>

      {/* Unified Tag modal (Details / Cues / Eval & Improve) */}
      <Modal
        open={!!activeTag}
        onClose={closeTagModal}
        size="2xl"
        title={activeTag ? `${activeTag.name} (${activeTag.slug} · v${activeTag.version})` : "Tag"}
        subtitle={
          activeTab === "cues"
            ? "What a ticket with this tag shows in What we know. Cues across all matched tags are unioned."
            : activeTab === "eval"
              ? "Tests Jev multi-label scoring on confirmed DB tickets plus QA-reviewed synthetic tickets, and sharpens neighbor borders."
              : canDefine
                ? "The name and order are what people see; the description is what Jev scores against."
                : "The name and order are what people see; tickets store the tag's slug."
        }
        footer={
          activeTab === "details" && canEdit ? (
            <>
              <Button variant="outline" onClick={closeTagModal}>
                Close
              </Button>
              <Button disabled={!valid} onClick={() => void save()}>
                Save details
              </Button>
            </>
          ) : activeTab === "cues" && canCues ? (
            <>
              <Button variant="outline" onClick={closeTagModal}>
                Close
              </Button>
              <Button disabled={!cuesDraft?.reason.trim()} onClick={() => void saveCues()}>
                Save cues
              </Button>
            </>
          ) : (
            <Button variant="outline" onClick={closeTagModal}>
              Close
            </Button>
          )
        }
      >
        {activeTag && (
          <div>
            <Tabs
              tabs={[
                { key: "details" as TagModalTab, label: "Details" },
                ...(canCues
                  ? [{ key: "cues" as TagModalTab, label: "Cues", count: carried(activeTag.slug).length }]
                  : []),
                ...(canDefine
                  ? [{ key: "eval" as TagModalTab, label: "Eval & Improve", count: evalRuns.length }]
                  : []),
              ]}
              value={activeTab}
              onChange={(next) => {
                setActiveTab(next);
                setSaveError(null);
                setTabNotice(null);
              }}
            />

            {tabNotice && (
              <Alert className="mb-4">
                <AlertDescription>{tabNotice}</AlertDescription>
              </Alert>
            )}

            {activeTab === "details" && draft && (
              <div className="flex flex-col gap-3">
                <Labeled label="Name" required>
                  <Input
                    value={draft.name}
                    maxLength={100}
                    disabled={!canEdit}
                    onChange={(e) => setDraft({ ...draft, name: e.target.value })}
                  />
                </Labeled>
                <Labeled label="Order" hint="Lower comes first in every tag list.">
                  <Input
                    type="number"
                    min={0}
                    value={draft.sort_order}
                    disabled={!canEdit}
                    onChange={(e) => setDraft({ ...draft, sort_order: e.target.value })}
                  />
                </Labeled>
                {canDefine && (
                  <>
                    <Labeled label="What it covers" required hint="Jev reads this on every ticket: to choose its category, and to decide whether to add this as an extra tag.">
                      <Textarea
                        rows={6}
                        value={draft.description}
                        maxLength={2000}
                        onChange={(e) => setDraft({ ...draft, description: e.target.value })}
                      />
                    </Labeled>
                    <label className="flex items-start gap-2 text-sm">
                      <Checkbox
                        className="mt-0.5"
                        checked={draft.is_routable}
                        onCheckedChange={(on) => setDraft({ ...draft, is_routable: on === true })}
                      />
                      <span>
                        Routed automatically
                        <span className="block text-xs text-muted-foreground">
                          Off (Shadow mode): any ticket matching this tag goes to HITL review.
                        </span>
                      </span>
                    </label>
                  </>
                )}
                {canDefine && draft.is_routable && !draft.was_routable && (
                  <Alert variant="warn">
                    <AlertDescription>
                      Tickets matching this tag may now be routed automatically. Verify precision and border overlaps via Eval &amp; Improve.
                    </AlertDescription>
                  </Alert>
                )}
                {canEdit && (
                  <Labeled label="Reason" required>
                    <Textarea
                      value={draft.reason}
                      maxLength={500}
                      onChange={(e) => setDraft({ ...draft, reason: e.target.value })}
                    />
                  </Labeled>
                )}
                {saveError && <ErrorState compact title="The tag wasn't saved">{saveError}</ErrorState>}
              </div>
            )}

            {activeTab === "cues" && canCues && cuesDraft && profiles && (
              <div className="flex flex-col gap-3">
                <div className="flex flex-col gap-2">
                  {profiles.offered.map((o) => {
                    const isChecked = cuesDraft.templates.includes(o.template);
                    const isExpanded = !!expandedCues[o.template];
                    const includes = o.includes ?? [];
                    return (
                      <div
                        key={o.template}
                        className={`rounded-md border bg-card transition-colors ${isChecked ? "border-primary/40" : "border-border"}`}
                      >
                        <div className="flex items-center gap-2.5 px-3 py-2.5">
                          <Checkbox
                            checked={isChecked}
                            aria-label={`Include ${o.label}`}
                            onCheckedChange={(on) =>
                              setCuesDraft({
                                ...cuesDraft,
                                templates:
                                  on === true
                                    ? [...cuesDraft.templates, o.template]
                                    : cuesDraft.templates.filter((t) => t !== o.template),
                              })
                            }
                          />
                          <button
                            type="button"
                            onClick={() => toggleCueDetail(o.template)}
                            aria-expanded={isExpanded}
                            className="flex flex-1 items-center justify-between gap-2 text-left text-sm text-foreground/90 hover:text-foreground"
                          >
                            <span>{o.label}</span>
                            <span className="flex shrink-0 items-center gap-2">
                              {includes.length > 1 ? (
                                <Badge variant="secondary" className="text-[11px] font-normal">
                                  {includes.length} templates
                                </Badge>
                              ) : (
                                <code className="font-mono text-xs text-muted-foreground">{o.template}</code>
                              )}
                              {isExpanded ? (
                                <ChevronDown className="h-4 w-4 shrink-0 text-muted-foreground" />
                              ) : (
                                <ChevronRight className="h-4 w-4 shrink-0 text-muted-foreground" />
                              )}
                            </span>
                          </button>
                        </div>
                        {isExpanded && (
                          <div className="border-t border-border bg-muted/30 px-3 py-2.5">
                            {o.description && (
                              <p className="mb-2 text-xs text-muted-foreground">{o.description}</p>
                            )}
                            <div className="flex flex-col gap-1.5">
                              {includes.map((item) => (
                                <div
                                  key={item.template}
                                  className="rounded border border-border/60 bg-background/80 px-2.5 py-1.5"
                                >
                                  <div className="flex items-center gap-2">
                                    <span className="text-xs font-medium">
                                      {CUE_NAMES[item.template] ?? item.template}
                                    </span>
                                    <code className="font-mono text-[11px] text-muted-foreground">
                                      {item.template}
                                    </code>
                                    <Badge variant="outline" className="ml-auto text-[11px] font-normal">
                                      {item.source}
                                    </Badge>
                                  </div>
                                  <p className="mt-0.5 text-xs text-muted-foreground">{item.summary}</p>
                                </div>
                              ))}
                            </div>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
                <Labeled label="Reason" required>
                  <Textarea
                    value={cuesDraft.reason}
                    maxLength={500}
                    onChange={(e) => setCuesDraft({ ...cuesDraft, reason: e.target.value })}
                  />
                </Labeled>
                {saveError && <ErrorState compact title="The cues weren't saved">{saveError}</ErrorState>}
              </div>
            )}

            {activeTab === "eval" && evalSlug && (
              <div className="flex flex-col gap-5">
                {evalError && <ErrorState compact title="Evaluation error">{evalError}</ErrorState>}

                {readiness && (() => {
                  const minReal = readiness.min_real_tickets_for_hybrid ?? 5;
                  const appliedSynthetic = evalRuns.some((r) => r.status === "applied");
                  let stage: TagStage = "synthetic";
                  let title = "Test and refine on synthetic tickets";
                  if (readiness.is_routable) {
                    stage = "live";
                    title = "Live auto-routing & drift monitoring";
                  } else if (readiness.total_real_tickets >= minReal && readiness.has_real_eval_passed) {
                    stage = "live";
                    title = "Ready to enable auto-routing";
                  } else if (readiness.total_real_tickets >= minReal) {
                    stage = "validate";
                    title = "Validate on real traffic";
                  } else if (appliedSynthetic) {
                    stage = "shadow";
                    title = "Collecting real tickets in shadow mode";
                  }
                  const notes: Partial<Record<Exclude<TagStage, "done">, string>> = {
                    synthetic: `${evalRuns.length} run(s)`,
                    shadow: `${readiness.total_real_tickets}/${minReal} real`,
                    validate: readiness.has_real_eval_passed
                      ? `${readiness.high_trust_ticket_count} high-trust passed`
                      : `${readiness.high_trust_ticket_count} high-trust`,
                  };
                  return (
                    <TagStageBar
                      stage={stage}
                      notes={notes}
                      title={title}
                      detail={readiness.next_step}
                    />
                  );
                })()}

                <div className="rounded-md border p-4 flex flex-col gap-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-sm font-medium">Start a new run</span>
                    {!readiness ? (
                      <Badge variant="neutral">Checking readiness…</Badge>
                    ) : effectiveDatasetSource === "synthetic_only" ? (
                      <Badge variant="info">Synthetic only (reviewed)</Badge>
                    ) : (
                      <Badge variant="ok">Hybrid (DB + synthetic)</Badge>
                    )}
                  </div>
                  <p className="text-xs text-muted-foreground">
                    {effectiveDatasetSource === "synthetic_only"
                      ? `Day 0 stage: synthetic tickets (target + neighbor tags) are generated and QA-reviewed automatically. Hybrid mode unlocks once at least ${readiness?.min_real_tickets_for_hybrid ?? 5} high-trust real tickets accumulate in Shadow mode.`
                      : `Real-traffic stage: high-trust resolved and reviewed DB tickets (${readiness?.high_trust_ticket_count ?? 0}) are evaluated alongside QA-reviewed synthetic tickets.`}
                  </p>

                  {seedReviewSummary && (
                    <Alert>
                      <AlertDescription>
                        Reviewed {seedReviewSummary.total_generated} synthetic seeds across {seedReviewSummary.review_rounds}{" "}
                        round(s): {seedReviewSummary.passed_first_try} passed first try, {seedReviewSummary.auto_fixed}{" "}
                        auto-fixed, {seedReviewSummary.rejected_and_replaced} rejected &amp; replaced.
                      </AlertDescription>
                    </Alert>
                  )}

                  {seedInputs.map((seed, idx) => (
                    <div key={idx} className="rounded border bg-muted/30 p-2.5 flex flex-col gap-2">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="text-xs font-medium text-muted-foreground">Seed example #{idx + 1}</span>
                          {seed.difficulty && <Badge variant="neutral">{seed.difficulty}</Badge>}
                          {seed.review_status && (
                            <Badge
                              variant={
                                seed.review_status === "passed"
                                  ? "ok"
                                  : seed.review_status === "auto_fixed"
                                    ? "info"
                                    : "warn"
                              }
                            >
                              {seed.review_status}
                            </Badge>
                          )}
                        </div>
                        <Button
                          variant="outline"
                          size="xs"
                          onClick={() => setSeedInputs((prev) => prev.filter((_, i) => i !== idx))}
                        >
                          Remove
                        </Button>
                      </div>
                      {seed.review_note && (
                        <p className="text-[11px] text-muted-foreground">QA note: {seed.review_note}</p>
                      )}
                      <Input
                        placeholder="Ticket subject"
                        value={seed.subject}
                        maxLength={200}
                        onChange={(e) =>
                          setSeedInputs((prev) => prev.map((s, i) => (i === idx ? { ...s, subject: e.target.value } : s)))
                        }
                      />
                      <Textarea
                        rows={2}
                        placeholder="Ticket body (PII is masked before storage)"
                        value={seed.body}
                        maxLength={4000}
                        onChange={(e) =>
                          setSeedInputs((prev) => prev.map((s, i) => (i === idx ? { ...s, body: e.target.value } : s)))
                        }
                      />
                    </div>
                  ))}

                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={generatingSeeds || evalBusy}
                      onClick={() => void generateSyntheticSeeds()}
                    >
                      {generatingSeeds ? "Generating tickets…" : "Preview synthetic tickets"}
                    </Button>
                    <Button size="sm" disabled={evalBusy || generatingSeeds || !readiness} onClick={() => void startEvalRun()}>
                      {evalBusy ? "Starting…" : "Run Eval & Improve"}
                    </Button>
                  </div>
                </div>

                {evalRuns.length > 0 && (
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-xs font-medium text-muted-foreground">Recent runs:</span>
                    {evalRuns.map((r) => (
                      <Button
                        key={r.id}
                        size="xs"
                        variant={r.id === selectedRun?.id ? "default" : "outline"}
                        onClick={() => setSelectedRunId(r.id)}
                      >
                        {new Date(r.created_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} · {r.status}
                      </Button>
                    ))}
                  </div>
                )}

                {selectedRun && (
                  <div className="rounded-md border p-4 flex flex-col gap-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <Badge variant={selectedRun.status === "failed" ? "danger" : selectedRun.status === "completed" || selectedRun.status === "applied" ? "ok" : "info"}>
                          {selectedRun.status}
                        </Badge>
                        {selectedRun.effective_mode && (
                          <Badge variant="neutral">{selectedRun.effective_mode}</Badge>
                        )}
                        {Boolean((selectedRun.dataset_counts as Record<string, unknown> | undefined)?.dataset_source) && (
                          <Badge variant="neutral">
                            {String((selectedRun.dataset_counts as Record<string, unknown>).dataset_source)}
                          </Badge>
                        )}
                        {selectedRun.trigger === "review_loop" && (
                          <Badge variant="info">review_loop</Badge>
                        )}
                        {selectedRun.auto_applied && <Badge variant="ok">auto-applied</Badge>}
                        {Number((selectedRun.dataset_counts as Record<string, unknown> | undefined)?.synthetic_seeds ?? 0) > 0 && (
                          <Badge variant="warn">synthetic seeds</Badge>
                        )}
                        {selectedRun.improved && <Badge variant="ok">improved</Badge>}
                      </div>
                      <span className="text-xs text-muted-foreground tabular-nums">
                        Jev calls: {selectedRun.jev_calls ?? 0} · LLM calls: {selectedRun.llm_calls ?? 0}
                      </span>
                    </div>

                    {selectedRun.auto_apply_reason && (
                      <Alert variant={selectedRun.auto_applied ? "default" : "warn"}>
                        <AlertDescription>{selectedRun.auto_apply_reason}</AlertDescription>
                      </Alert>
                    )}

                    {(selectedRun.status === "pending" || selectedRun.status === "running") && (
                      <Alert>
                        <AlertDescription>
                          Evaluating Jev and refining candidate descriptions… polling automatically.
                        </AlertDescription>
                      </Alert>
                    )}

                    {selectedRun.status === "failed" && (
                      <ErrorState compact title="Run failed">{selectedRun.error_message || "Unknown error"}</ErrorState>
                    )}

                    {(selectedRun.status === "completed" || selectedRun.status === "applied") &&
                      selectedRun.baseline_metrics &&
                      selectedRun.suggested_metrics && (
                        <>
                          <EvalConclusion
                            run={selectedRun}
                            targetSlug={evalSlug}
                            readiness={readiness}
                          />

                          <EvalComparisonTable
                            baseline={selectedRun.baseline_metrics}
                            suggested={selectedRun.suggested_metrics}
                          />

                          <PerTagTable
                            baseline={selectedRun.baseline_metrics}
                            suggested={selectedRun.suggested_metrics}
                            targetSlug={evalSlug}
                          />

                          <DescriptionDiff
                            initial={selectedRun.initial_description}
                            suggested={selectedRun.suggested_description || selectedRun.initial_description}
                          />

                          {selectedRun.status === "completed" && (() => {
                            const counts = (selectedRun.dataset_counts ?? {}) as Record<string, unknown>;
                            const isSyntheticRun =
                              counts.dataset_source === "synthetic_only" || Number(counts.synthetic_seeds ?? 0) > 0;
                            const preferShadowFirst = isSyntheticRun && !readiness?.has_real_eval_passed;
                            return (
                              <div className="flex flex-col gap-3 border-t pt-3">
                                {preferShadowFirst && (
                                  <Alert variant="warn">
                                    <AlertDescription>
                                      This run used synthetic seeds and no real-traffic eval has passed yet. Recommended:{" "}
                                      <strong>Apply in Shadow Mode</strong> first, collect real tickets, then run{" "}
                                      <strong>Hybrid</strong> eval before enabling auto-routing.
                                    </AlertDescription>
                                  </Alert>
                                )}
                                <Labeled label="Reason to apply" required>
                                  <Textarea
                                    rows={2}
                                    value={applyReason}
                                    maxLength={500}
                                    placeholder="e.g. Verified improved boundary F1 without border overlaps"
                                    onChange={(e) => setApplyReason(e.target.value)}
                                  />
                                </Labeled>
                                <div className="flex flex-wrap justify-end gap-2">
                                  <Button
                                    variant={preferShadowFirst ? "default" : "outline"}
                                    size="sm"
                                    disabled={evalBusy || !applyReason.trim()}
                                    onClick={() => void applyEvalRun(false)}
                                  >
                                    Apply in Shadow Mode
                                  </Button>
                                  <Button
                                    variant={preferShadowFirst ? "outline" : "default"}
                                    size="sm"
                                    disabled={evalBusy || !applyReason.trim()}
                                    onClick={() => void applyEvalRun(true)}
                                  >
                                    Apply &amp; Enable Auto-Routing
                                  </Button>
                                </div>
                              </div>
                            );
                          })()}
                        </>
                      )}
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </Modal>
    </Page>
  );
}

function EvalComparisonTable({ baseline, suggested }: { baseline: EvalMetricsOut; suggested: EvalMetricsOut }) {
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Variant</TableHead>
          <TableHead className="text-right">Target F1</TableHead>
          <TableHead className="text-right">Min F1</TableHead>
          <TableHead className="text-right">Micro F1</TableHead>
          <TableHead className="text-right">Stolen / Missed</TableHead>
          <TableHead className="text-right">Overlaps</TableHead>
          <TableHead className="text-right">Sure of category</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        <TableRow>
          <TableCell className="font-medium">Baseline</TableCell>
          <TableCell className="text-right tabular-nums">{fmtNum(baseline.target_f1)}</TableCell>
          <TableCell className="text-right tabular-nums">{fmtNum(baseline.min_f1)}</TableCell>
          <TableCell className="text-right tabular-nums">{fmtNum(baseline.micro_f1 ?? 0)}</TableCell>
          <TableCell className="text-right tabular-nums">
            {baseline.stolen_count} / {baseline.missed_count}
          </TableCell>
          <TableCell className="text-right tabular-nums">{baseline.border_overlap_count ?? 0}</TableCell>
          <TableCell className="text-right tabular-nums">{fmtPct(baseline.above_threshold_rate)}</TableCell>
        </TableRow>
        <TableRow>
          <TableCell className="font-medium">Suggested</TableCell>
          <TableCell className="text-right tabular-nums">{fmtNum(suggested.target_f1)}</TableCell>
          <TableCell className="text-right tabular-nums">{fmtNum(suggested.min_f1)}</TableCell>
          <TableCell className="text-right tabular-nums">{fmtNum(suggested.micro_f1 ?? 0)}</TableCell>
          <TableCell className="text-right tabular-nums">
            {suggested.stolen_count} / {suggested.missed_count}
          </TableCell>
          <TableCell className="text-right tabular-nums">{suggested.border_overlap_count ?? 0}</TableCell>
          <TableCell className="text-right tabular-nums">{fmtPct(suggested.above_threshold_rate)}</TableCell>
        </TableRow>
      </TableBody>
    </Table>
  );
}

function PerTagTable({
  baseline,
  suggested,
  targetSlug,
}: {
  baseline: EvalMetricsOut;
  suggested: EvalMetricsOut;
  targetSlug: string;
}) {
  const slugs = Array.from(new Set([...Object.keys(baseline.per_category), ...Object.keys(suggested.per_category)])).sort();
  if (!slugs.length) return null;
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Tag</TableHead>
          <TableHead className="text-right">Support</TableHead>
          <TableHead className="text-right">Baseline F1</TableHead>
          <TableHead className="text-right">Suggested F1</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {slugs.map((slug) => {
          const b = baseline.per_category[slug];
          const s = suggested.per_category[slug];
          return (
            <TableRow key={slug}>
              <TableCell className="font-mono text-xs">
                {slug}
                {slug === targetSlug && " (target)"}
              </TableCell>
              <TableCell className="text-right tabular-nums">{s?.support ?? b?.support ?? 0}</TableCell>
              <TableCell className="text-right tabular-nums">{b ? b.f1.toFixed(3) : "—"}</TableCell>
              <TableCell className="text-right tabular-nums">{s ? s.f1.toFixed(3) : "—"}</TableCell>
            </TableRow>
          );
        })}
      </TableBody>
    </Table>
  );
}
