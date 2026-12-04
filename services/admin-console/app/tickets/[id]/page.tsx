"use client";

// One ticket on its own page.

import { useParams } from "next/navigation";
import TicketView from "@/components/ticket/TicketView";

export default function TicketPage() {
  const { id } = useParams<{ id: string }>();
  return (
    <div className="mx-auto w-full max-w-[1100px]">
      <TicketView key={id} id={id} back />
    </div>
  );
}
