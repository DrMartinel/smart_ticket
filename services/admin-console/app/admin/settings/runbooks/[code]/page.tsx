"use client";

// One runbook on a page of its own.

import { useParams } from "next/navigation";
import { RunbookView } from "@/components/runbooks/RunbookView";
import { Page } from "@/components/ui/page-header";
import { useRequireAuth } from "@/lib/auth";

export default function RunbookPage() {
  const user = useRequireAuth();
  const { code } = useParams<{ code: string }>();
  if (!user) return null;
  return (
    <Page width="record">
      <RunbookView code={code} back={{ href: "/admin/settings/runbooks", label: "Runbooks" }} />
    </Page>
  );
}
