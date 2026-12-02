"use client";

import type { CSSProperties } from "react";
import { ArrowRight } from "lucide-react";

// Three kinds of common question:
// - an introduction to the assistant itself,
// - questions about the signed-in user's own resources (answered by the chat
//   agent's infra and ticket tools: list_servers, list_alerts, list_my_tickets),
// - KB questions. Each KB one is answered by a page approved for auto-reply in
//   demo_kb/curation.json, worded after the golden set's auto-reply tickets
//   (g001, g016, g026). A KB suggestion whose page is not approved can only
//   ever end in "Create a ticket"; change those together with curation.json.
const SUGGESTIONS = [
  "What is this assistant and what can it help me with?",
  "Which servers and services do I have right now, and are any of them alerting?",
  "Show me the status of my open tickets.",
  "I forgot my AWS access portal password and I'm locked out. How do I reset it?",
  "The AWS VPN Client on my Windows laptop won't connect to the company VPN.",
  "When I ssh to my Linux EC2 instance I get Connection timed out.",
];

function WelcomeEmblem() {
  return (
    <span
      aria-hidden="true"
      className="motion-welcome-float mb-4 inline-flex size-11 items-center justify-center rounded-lg border border-primary/20 bg-primary-soft text-primary"
    >
      <svg width="24" height="24" viewBox="0 0 24 24" fill="none">
        <path
          d="M4.5 6.75A2.25 2.25 0 0 1 6.75 4.5h10.5A2.25 2.25 0 0 1 19.5 6.75v7.5a2.25 2.25 0 0 1-2.25 2.25H10.5L6 20v-3.5h-.75A2.25 2.25 0 0 1 3 14.25v-7.5Z"
          stroke="currentColor"
          strokeWidth="1.5"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <path
          d="M12 7.5L13.1 10.1L15.7 11.2L13.1 12.3L12 14.9L10.9 12.3L8.3 11.2L10.9 10.1Z"
          fill="var(--proposal)"
          className="motion-welcome-sparkle"
        />
      </svg>
    </span>
  );
}

export default function Welcome({ name, onPick }: { name: string; onPick: (text: string) => void }) {
  return (
    <section className="motion-page pt-6 sm:pt-12">
      <WelcomeEmblem />
      <p className="eyebrow">Signed in as {name}</p>
      <h1 className="mt-2 font-display text-title font-semibold tracking-tight sm:text-display">What&apos;s the problem?</h1>
      <p className="mt-2 max-w-xl text-[15px] leading-6 text-muted-foreground">
        If one of IT&apos;s approved help pages covers it, the answer appears here with the page it came from.
        If not, you can hand it to the support team as a ticket.
      </p>

      <h2 className="eyebrow mt-8">Common requests</h2>
      <ul className="mt-2 divide-y divide-border overflow-hidden rounded-md border border-border bg-card">
        {SUGGESTIONS.map((s, idx) => (
          <li
            key={s}
            className="motion-stagger"
            style={{ "--stagger-i": idx } as CSSProperties}
          >
            <button
              onClick={() => onPick(s)}
              className="group flex min-h-11 w-full items-center justify-between gap-4 px-4 py-3 text-left text-[15px] leading-6 transition-[background-color,color,padding-left] duration-150 hover:bg-muted/70 hover:pl-5 hover:text-primary active:bg-muted"
            >
              <span>{s}</span>
              <ArrowRight
                aria-hidden
                className="size-4 shrink-0 text-muted-foreground transition-transform duration-150 group-hover:translate-x-1 group-hover:text-primary"
              />
            </button>
          </li>
        ))}
      </ul>

      <p className="mt-6 text-xs leading-5 text-muted-foreground">
        Names, emails and other personal details are removed before your question is read. Anything the assistant
        isn&apos;t sure about goes to a person.
      </p>
    </section>
  );
}
