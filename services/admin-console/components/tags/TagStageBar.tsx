// Where a tag sits between synthetic Day-0 QA and live auto-routing, modeled on NextStepBar.

import type { ReactNode } from "react";
import StageBar, { type Stage } from "@/components/StageBar";

export type TagStage = "synthetic" | "shadow" | "validate" | "live" | "done";

const STAGES: Stage<Exclude<TagStage, "done">>[] = [
  { key: "synthetic", name: "Made-up tickets", about: "Test and improve the description on tickets the AI writes." },
  { key: "shadow", name: "Shadow mode", about: "Tickets with this tag go to a person, who corrects a wrong tag." },
  { key: "validate", name: "Past tickets", about: "Evaluate the description on the tickets collected." },
  { key: "live", name: "Go live", about: "Tickets go straight to the owning team." },
];

export default function TagStageBar(props: {
  stage: TagStage;
  notes?: Partial<Record<Exclude<TagStage, "done">, string>>;
  title?: string;
  detail?: string;
  children?: ReactNode;
}) {
  return <StageBar stages={STAGES} label="Tag readiness" {...props} />;
}
