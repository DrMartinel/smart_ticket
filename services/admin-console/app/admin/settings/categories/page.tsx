"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

export default function LegacyCategoriesRedirectPage() {
  const router = useRouter();
  useEffect(() => {
    router.replace("/admin/settings/tags");
  }, [router]);
  return null;
}
