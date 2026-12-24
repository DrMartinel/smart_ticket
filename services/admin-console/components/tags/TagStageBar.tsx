// Where a tag sits between synthetic Day-0 QA and live auto-routing, modeled on NextStepBar.

import type { ReactNode } from "react";
import StageBar, { type Stage } from "@/components/StageBar";

export type TagStage = "synthetic" | "shadow" | "validate" | "live" | "done";

const STAGES: Stage<Exclude<TagStage, "done">>[] = [
  {
    key: "synthetic",
    name: "Synthetic QA",
    about:
      "Generate QA-reviewed synthetic tickets (clear and borderline) and refine 'What it covers' with actionable involvement + exclusions.",
  },
  {
    key: "shadow",
    name: "Shadow mode",
    about:
      "Apply the refined description with automatic routing off so real tickets accumulate safely under human review.",
  },
  {
    key: "validate",
    name: "Real-traffic eval",
    about:
      "Run Hybrid Eval & Improve on high-trust resolved/closed and reviewed DB tickets (>= 5 real tickets) to confirm F1 >= 0.85 with zero regressions.",
  },
  {
    key: "live",
    name: "Live & monitored",
    about:
      "Enable automatic routing; the review-drift loop watches human overrides and co-firing borders and auto-fixes regressions safely.",
  },
];

export default function TagStageBar(props: {
  stage: TagStage;
  notes?: Partial<Record<Exclude<TagStage, "done">, string>>;
  title: string;
  detail?: string;
  children?: ReactNode;
}) {
  return <StageBar stages={STAGES} label="Tag readiness" {...props} />;
}
