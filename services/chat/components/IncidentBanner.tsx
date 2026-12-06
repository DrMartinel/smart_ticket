"use client";

// The known issue a ticket is linked to (F7 · Incident banner 14-1332): title, latest update, ETA.

import { AlertTriangle, CheckCircle2 } from "lucide-react";
import { useI18n } from "@/lib/i18n";
import type { IncidentBannerOut } from "@/lib/types/generated";

function hm(iso: string): string {
  return new Date(iso).toLocaleTimeString("en-GB", { timeZone: "Asia/Ho_Chi_Minh", hour: "2-digit", minute: "2-digit" });
}

export default function IncidentBanner({ incident, publicId }: { incident: IncidentBannerOut; publicId: string }) {
  const { t } = useI18n();
  const resolved = incident.status === "resolved";
  const eta = incident.eta_unknown ? t("incident.etaUnknown") : incident.eta ? hm(incident.eta) : null;
  const Icon = resolved ? CheckCircle2 : AlertTriangle;
  return (
    <section
      role="status"
      className={`motion-surface-in flex gap-3 rounded-md border px-4 py-3 text-sm ${
        resolved ? "border-ok/25 bg-ok-soft" : "border-warn/25 bg-warn-soft"
      }`}
    >
      <Icon className={`mt-0.5 size-4 shrink-0 ${resolved ? "text-ok" : "text-warn"}`} aria-hidden />
      <div className="min-w-0">
        <p className={`font-semibold ${resolved ? "text-ok" : "text-warn"}`}>
          {resolved ? t("incident.resolved") : t("incident.knownIssue")}: {incident.title}
        </p>
        <p className="mt-1 text-foreground">
          {incident.last_update ?? t("incident.defaultUpdate")}
          {!resolved && eta && t("incident.expectedFix", { eta })} {t("incident.linkedPre")} <span className="num">{publicId}</span>{" "}
          {t("incident.linkedPost")}
        </p>
        {incident.last_update_at && (
          <p className="mt-1 text-xs text-muted-foreground">
            {t("incident.updated")} <span className="num">{hm(incident.last_update_at)}</span> · {t("incident.stage", { stage: incident.stage })}
          </p>
        )}
      </div>
    </section>
  );
}
