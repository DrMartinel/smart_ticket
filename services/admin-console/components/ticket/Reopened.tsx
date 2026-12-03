"use client";

// Says the requester reopened the ticket, with the last message they sent.

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { dateTime, relativeTime } from "@/lib/format";
import type { CommentOut } from "@/lib/types/generated";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";

export default function Reopened({ publicId, times, version }: { publicId: string; times: number; version: number }) {
  const [last, setLast] = useState<CommentOut | null>(null);

  useEffect(() => {
    let current = true;
    api
      .get<CommentOut[]>(`/api/tickets/${encodeURIComponent(publicId)}/comments`)
      .then((all) => {
        const theirs = all.filter((c) => c.author_kind === "requester" && !c.hidden_for_review && !c.discarded);
        if (current) setLast(theirs.at(-1) ?? null);
      })
      // The thread below shows its own error.
      .catch(() => undefined);
    return () => {
      current = false;
    };
  }, [publicId, version]);

  return (
    <Alert variant="warn">
      <AlertTitle>{times === 1 ? "The customer reopened this ticket" : `The customer reopened this ticket ${times} times`}</AlertTitle>
      {last && (
        <AlertDescription>
          <p className="break-words whitespace-pre-wrap">{last.body_masked}</p>
          <p className="mt-1 text-xs" title={dateTime(last.created_at)}>
            Their last message, {relativeTime(last.created_at)}
          </p>
        </AlertDescription>
      )}
    </Alert>
  );
}
