"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { ArrowRight } from "lucide-react";
import { Stat, Takeaway, ReportLoading } from "@/components/reports/shared";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { PageHeader } from "@/components/ui/page-header";
import { EmptyState, ErrorState } from "@/components/ui/states";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { api } from "@/lib/api";
import type { TagsReportOut } from "@/lib/types/generated";

const WINDOWS = [7, 14, 30] as const;

const fmtPct = (v: number) => `${(v * 100).toFixed(1)}%`;

export function TagsReport({ embedded = false }: { embedded?: boolean }) {
  const [windowDays, setWindowDays] = useState<number>(14);
  const [data, setData] = useState<TagsReportOut | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async (days: number) => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.get<TagsReportOut>(`/api/tags/report?window_days=${days}`);
      setData(res);
    } catch {
      setError("Couldn't load the Tags Health & Overlap report.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load(windowDays);
  }, [windowDays, load]);

  const tagRows = data?.tags ?? [];
  const overlapRows = data?.overlap_pairs ?? [];
  const driftCount = tagRows.filter((t) => t.drift_status === "drift").length;
  const watchCount = tagRows.filter((t) => t.drift_status === "watch").length;
  const topPair = overlapRows[0] ?? null;

  return (
    <div className="flex flex-col gap-4">
      {!embedded && (
        <PageHeader
          eyebrow="Admin / Reports"
          title="Tags health & overlap"
          description="Human override drift, multi-tag co-firing rates, and fuzzy border pairs across active tags."
          actions={
            <WindowPicker value={windowDays} onChange={setWindowDays} />
          }
        />
      )}

      {embedded && (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold">Tags Health &amp; Overlap Report</h2>
            <p className="text-xs text-muted-foreground">
              Monitor override drift, co-firing borders, and jump directly into Eval &amp; Improve for any tag.
            </p>
          </div>
          <WindowPicker value={windowDays} onChange={setWindowDays} />
        </div>
      )}

      {loading && !data && <ReportLoading cards={4} />}
      {error && <ErrorState title={error} onRetry={() => void load(windowDays)} />}

      {data && (
        <>
          <Takeaway
            tone={driftCount > 0 || watchCount > 0 ? "warn" : "ok"}
            action={
              <Link href="/admin/settings/tags" className="font-medium text-primary hover:underline">
                Manage tags →
              </Link>
            }
          >
            {driftCount > 0
              ? `${driftCount} tag(s) show override or eval drift over the last ${data.window_days} days.`
              : watchCount > 0
                ? `${watchCount} tag(s) have elevated border overlap or overrides to watch.`
                : `All tags are healthy over the last ${data.window_days} days.`}
          </Takeaway>

          <div className="grid grid-cols-1 gap-3 md:grid-cols-4">
            <Stat label={`Tickets (${data.window_days}d)`} value={String(data.total_tickets)} />
            <Stat
              label="Multi-tag rate"
              value={fmtPct(data.multi_tag_rate)}
              tone={data.multi_tag_rate > 0.35 ? "warn" : undefined}
              note="Tickets with 2+ tags"
            />
            <Stat
              label="Tags in drift"
              value={String(driftCount)}
              tone={driftCount > 0 ? "danger" : "ok"}
              note={watchCount > 0 ? `${watchCount} on watch` : "0 on watch"}
            />
            <Stat
              label="Top fuzzy border"
              value={topPair ? `${topPair.tag_a} ↔ ${topPair.tag_b}` : "None"}
              note={topPair ? `${topPair.total_friction} overlap/override events` : "Sharp borders"}
            />
          </div>

          <Card className="overflow-x-auto">
            <div className="border-b px-4 py-3">
              <h3 className="text-sm font-semibold">Per-tag health</h3>
            </div>
            <Table className="min-w-[820px]">
              <TableHeader>
                <TableRow>
                  <TableHead>Tag</TableHead>
                  <TableHead className="text-right">Volume</TableHead>
                  <TableHead className="text-right">Override %</TableHead>
                  <TableHead className="text-right">Co-firing %</TableHead>
                  <TableHead className="text-right">HITL %</TableHead>
                  <TableHead className="text-right">Latest F1</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead className="text-right">Action</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {tagRows.length === 0 ? (
                  <TableRow>
                    <TableCell colSpan={8}>
                      <EmptyState compact title="No tags found" />
                    </TableCell>
                  </TableRow>
                ) : (
                  tagRows.map((row) => (
                    <TableRow key={row.slug}>
                      <TableCell>
                        <div className="font-medium">{row.name}</div>
                        <div className="flex items-center gap-1 font-mono text-[11px] text-muted-foreground">
                          <span>{row.slug}</span>
                          {!row.is_routable && <Badge variant="neutral">shadow</Badge>}
                          {row.is_security && <Badge variant="info">security</Badge>}
                        </div>
                      </TableCell>
                      <TableCell className="text-right tabular-nums">
                        {row.total_tickets}
                        <span className="block text-[11px] text-muted-foreground">
                          {row.primary_tickets} primary
                        </span>
                      </TableCell>
                      <TableCell className="text-right tabular-nums">
                        {fmtPct(row.override_rate)}
                        <span className="block text-[11px] text-muted-foreground">
                          {row.override_count}
                        </span>
                      </TableCell>
                      <TableCell className="text-right tabular-nums">
                        {fmtPct(row.co_firing_rate)}
                        <span className="block text-[11px] text-muted-foreground">
                          {row.co_firing_count}
                        </span>
                      </TableCell>
                      <TableCell className="text-right tabular-nums">
                        {fmtPct(row.hitl_rate)}
                        <span className="block text-[11px] text-muted-foreground">
                          {row.hitl_count}
                        </span>
                      </TableCell>
                      <TableCell className="text-right tabular-nums">
                        {row.latest_eval_f1 != null ? fmtPct(row.latest_eval_f1) : "—"}
                        {(row.latest_border_overlaps ?? 0) > 0 && (
                          <span className="block text-[11px] text-warn">
                            {row.latest_border_overlaps} overlaps
                          </span>
                        )}
                      </TableCell>
                      <TableCell>
                        <Badge
                          variant={
                            row.drift_status === "drift"
                              ? "danger"
                              : row.drift_status === "watch"
                                ? "warn"
                                : "ok"
                          }
                        >
                          {row.drift_status}
                        </Badge>
                      </TableCell>
                      <TableCell className="text-right">
                        <Button asChild size="xs" variant="outline">
                          <Link href={`/admin/settings/tags?tag=${encodeURIComponent(row.slug)}&tab=eval`}>
                            Eval &amp; Improve <ArrowRight className="ml-1 size-3" />
                          </Link>
                        </Button>
                      </TableCell>
                    </TableRow>
                  ))
                )}
              </TableBody>
            </Table>
          </Card>

          <Card className="overflow-x-auto">
            <div className="border-b px-4 py-3">
              <h3 className="text-sm font-semibold">Border overlap &amp; override pairs</h3>
              <p className="text-xs text-muted-foreground">
                Pairs of tags co-firing on the same tickets or getting overridden between each other.
              </p>
            </div>
            <Table className="min-w-[680px]">
              <TableHeader>
                <TableRow>
                  <TableHead>Pair</TableHead>
                  <TableHead className="text-right">Co-fires</TableHead>
                  <TableHead className="text-right">A → B</TableHead>
                  <TableHead className="text-right">B → A</TableHead>
                  <TableHead className="text-right">Total friction</TableHead>
                  <TableHead>Sample tickets</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {overlapRows.length === 0 ? (
                  <TableRow>
                    <TableCell colSpan={6}>
                      <EmptyState compact title="No border overlaps or overrides in this window" />
                    </TableCell>
                  </TableRow>
                ) : (
                  overlapRows.map((p) => (
                    <TableRow key={`${p.tag_a}:${p.tag_b}`}>
                      <TableCell className="font-mono text-xs font-medium">
                        {p.tag_a} ↔ {p.tag_b}
                      </TableCell>
                      <TableCell className="text-right tabular-nums">{p.co_fire_count}</TableCell>
                      <TableCell className="text-right tabular-nums">{p.override_a_to_b}</TableCell>
                      <TableCell className="text-right tabular-nums">{p.override_b_to_a}</TableCell>
                      <TableCell className="text-right font-semibold tabular-nums">{p.total_friction}</TableCell>
                      <TableCell className="text-xs">
                        {p.sample_ticket_ids?.length ? (
                          <div className="flex flex-wrap gap-1.5">
                            {p.sample_ticket_ids.map((tid) => (
                              <Link
                                key={tid}
                                href={`/tickets/${tid}`}
                                className="font-mono text-primary hover:underline"
                              >
                                {tid}
                              </Link>
                            ))}
                          </div>
                        ) : (
                          "—"
                        )}
                      </TableCell>
                    </TableRow>
                  ))
                )}
              </TableBody>
            </Table>
          </Card>
        </>
      )}
    </div>
  );
}

function WindowPicker({ value, onChange }: { value: number; onChange: (days: number) => void }) {
  return (
    <ToggleGroup
      type="single"
      variant="outline"
      value={String(value)}
      onValueChange={(next) => next && onChange(Number(next))}
      aria-label="Report window"
    >
      {WINDOWS.map((d) => (
        <ToggleGroupItem key={d} value={String(d)} className="px-3 text-xs">
          {d}d
        </ToggleGroupItem>
      ))}
    </ToggleGroup>
  );
}
