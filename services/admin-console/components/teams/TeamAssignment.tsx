"use client";

// A department's assignment figures (F10 team workload): open tickets by age, time to assign and moves between departments, per person.

import { useEffect, useState } from "react";
import { ExportButton, ReportTable, Stat } from "@/components/reports/shared";
import { Panel } from "@/components/ui/panel";
import { TableCell, TableRow } from "@/components/ui/table";
import { api } from "@/lib/api";
import { percent } from "@/lib/format";
import type { TeamReportOut } from "@/lib/types/generated";

function minutes(v: number | null | undefined): string {
  return v === null || v === undefined ? "—" : `${v.toFixed(0)} min`;
}

export function TeamAssignment({ slug }: { slug: string }) {
  const [data, setData] = useState<TeamReportOut | null>(null);

  useEffect(() => {
    setData(null);
    api
      .get<TeamReportOut>(`/api/reports/teams/${encodeURIComponent(slug)}`)
      .then(setData)
      .catch(() => setData(null));
  }, [slug]);

  if (!data) return null;

  return (
    <Panel
      title={`Assignment and moves, ${data.start.slice(5)} → ${data.end.slice(5)}`}
      aside={<ExportButton path={`/api/reports/teams/${encodeURIComponent(slug)}.csv`} filename={`team-${slug}.csv`} />}
    >
      <div className="mb-4 grid grid-cols-1 gap-3 sm:grid-cols-3">
        <Stat label="Unassigned now" value={String(data.unassigned_now)} />
        <Stat label="Time to assign" value={minutes(data.time_to_assign_median_min)} note={`p90 ${minutes(data.time_to_assign_p90_min)}`} />
        <Stat
          label="Moved to another department"
          value={percent(data.reassignment_rate)}
          note={`${data.tickets_reassigned_cross_team} of ${data.tickets_assigned} tickets`}
        />
      </div>
      {data.members.length > 0 && (
        <ReportTable head={["Person", "Open", "0–1 days", "1–3", "3–5", "> 5", "Resolved", "Time to assign", "In / out"]}>
          {data.members.map((m) => (
            <TableRow key={m.username}>
              <TableCell>
                {m.display_name}
                {m.role === "lead" && <span className="ml-1 text-xs text-muted-foreground">· lead</span>}
              </TableCell>
              <TableCell>{m.open_now}</TableCell>
              {Object.values(m.age_buckets).map((n, i) => (
                <TableCell key={i} className={i === 3 && n > 0 ? "text-danger" : ""}>
                  {n}
                </TableCell>
              ))}
              <TableCell>{m.resolved_in_period}</TableCell>
              <TableCell>{minutes(m.time_to_assign_median_min)}</TableCell>
              <TableCell>
                {m.reassigned_in} / {m.reassigned_out}
              </TableCell>
            </TableRow>
          ))}
        </ReportTable>
      )}
    </Panel>
  );
}
