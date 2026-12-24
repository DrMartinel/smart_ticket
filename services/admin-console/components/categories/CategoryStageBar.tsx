// Where a category sits between synthetic Day-0 QA and live auto-routing, modeled on NextStepBar.

import type { ReactNode } from "react";
import StageBar, { type Stage } from "@/components/StageBar";

export type CategoryStage = "synthetic" | "shadow" | "validate" | "live" | "done";

const STAGES: Stage<Exclude<CategoryStage, "done">>[] = [
  {
    key: "synthetic",
    name: "Synthetic QA",
    about:
      "Generate QA-reviewed synthetic tickets (clear and borderline) and refine 'What it covers' before real traffic exists.",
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
      "Enable automatic routing; the review-drift loop watches human overrides and auto-fixes regressions safely.",
  },
];

export default function CategoryStageBar(props: {
  stage: CategoryStage;
  notes?: Partial<Record<Exclude<CategoryStage, "done">, string>>;
  title: string;
  detail?: string;
  children?: ReactNode;
}) {
  return <StageBar stages={STAGES} label="Category readiness" {...props} />;
}
