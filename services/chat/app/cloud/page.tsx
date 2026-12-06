"use client";

// The cloud console (ADR-0069): the person's own servers, volumes and networks, the server changes
// they may make, and the Help Box on every resource. A change the cloud refuses opens the Help Box
// with the cloud request attached.

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { Cloud, LifeBuoy } from "lucide-react";
import HelpBox, { type CloudRequest, type HelpTarget } from "@/components/HelpBox";
import { Badge, type Tone } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Page, PageHeader } from "@/components/ui/page-header";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/states";
import { ApiError, infraApi, type ServerAction } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import { CHANGE_REFUSAL, serverState } from "@/lib/infra";
import { HELP_BOX, INFRA_READ_OWN } from "@/lib/session";
import type { NetworkOut, ResourceKind, ServerOut, VolumeOut } from "@/lib/types/generated";

type Holdings = { servers: ServerOut[]; volumes: VolumeOut[]; networks: NetworkOut[] };

/** What a failed change left: what the person sees, and the request the Help Box attaches. */
type Failure = { message: string; request: CloudRequest | null };

const ACTIONS: { action: ServerAction; labelKey: "cloud.restart" | "cloud.start" | "cloud.stop" }[] = [
  { action: "reboot", labelKey: "cloud.restart" },
  { action: "start", labelKey: "cloud.start" },
  { action: "stop", labelKey: "cloud.stop" },
];

function tone(status: string): Tone {
  if (["ACTIVE", "available", "in-use"].includes(status)) return "ok";
  if (["ERROR", "error", "DOWN"].includes(status)) return "danger";
  return "warn";
}

/** The cloud request a refusal names, when the cloud gave one. */
function cloudRequest(error: unknown, action: ServerAction): CloudRequest | null {
  if (!(error instanceof ApiError)) return null;
  const id = error.details?.request_id;
  if (typeof id !== "string") return null;
  return { id, status: error.status, action };
}

export default function CloudConsolePage() {
  const { user, loading } = useAuth();
  const { t } = useI18n();
  const router = useRouter();
  const [holdings, setHoldings] = useState<Holdings | null>(null);
  const [error, setError] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [failures, setFailures] = useState<Record<string, Failure>>({});
  const [help, setHelp] = useState<HelpTarget | null>(null);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  const allowed = !!user?.permissions?.includes(INFRA_READ_OWN);
  const canFile = !!user?.permissions?.includes(HELP_BOX);

  const load = useCallback(() => {
    setError(false);
    Promise.all([infraApi.servers(), infraApi.volumes(), infraApi.networks()])
      .then(([servers, volumes, networks]) => setHoldings({ servers, volumes, networks }))
      .catch(() => setError(true));
  }, []);

  useEffect(() => {
    if (user && allowed) load();
  }, [user, allowed, load]);

  const change = async (server: ServerOut, action: ServerAction) => {
    setBusy(server.id);
    setFailures(({ [server.id]: _, ...rest }) => rest);
    try {
      await infraApi.changeServer(server.id, action);
      load();
    } catch (e) {
      const code = e instanceof ApiError ? e.code : null;
      const message = (code && CHANGE_REFUSAL[code]) ?? t("cloud.changeFailed");
      const request = cloudRequest(e, action);
      setFailures((all) => ({ ...all, [server.id]: { message, request } }));
      if (canFile) setHelp({ kind: "server", id: server.id, name: server.name, request });
    } finally {
      setBusy(null);
    }
  };

  const ask = (kind: ResourceKind, id: string, name: string) =>
    setHelp({ kind, id, name, request: failures[id]?.request ?? null });

  if (!user) return null;
  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
      <main id="main" className="flex-1">
        <Page width="list" className="motion-page flex flex-col gap-6 px-4 py-6 sm:px-6">
          <PageHeader
            eyebrow={t("cloud.eyebrow")}
            title={t("cloud.title")}
            description={t("cloud.desc")}
          />
          {!allowed && (
            <EmptyState icon={Cloud} title={t("cloud.noAccount")}>
              {t("cloud.noAccountDesc")}
            </EmptyState>
          )}
          {allowed && error && <ErrorState title={t("cloud.loadError")} onRetry={load} />}
          {allowed && !holdings && !error && <LoadingState rows={5} />}
          {allowed && holdings && (
            <>
              <Section title={t("cloud.servers")} empty={holdings.servers.length === 0}>
                {holdings.servers.map((s) => (
                  <Row
                    key={s.id}
                    name={s.name}
                    status={s.status}
                    statusText={serverState(s.status)}
                    detail={`${s.flavor} · ${s.addresses.map((a) => a.ip).join(", ") || t("cloud.noAddress")}`}
                    failure={failures[s.id]?.message}
                    onHelp={canFile ? () => ask("server", s.id, s.name) : undefined}
                  >
                    {ACTIONS.map((a) => (
                      <Button key={a.action} size="xs" variant="outline" disabled={busy !== null} onClick={() => void change(s, a.action)}>
                        {t(a.labelKey)}
                      </Button>
                    ))}
                  </Row>
                ))}
              </Section>
              <Section title={t("cloud.volumes")} empty={holdings.volumes.length === 0}>
                {holdings.volumes.map((v) => (
                  <Row
                    key={v.id}
                    name={v.name}
                    status={v.status}
                    statusText={v.status}
                    detail={`${v.size_gb} GB ${v.volume_type}`}
                    onHelp={canFile ? () => ask("volume", v.id, v.name) : undefined}
                  />
                ))}
              </Section>
              <Section title={t("cloud.networks")} empty={holdings.networks.length === 0}>
                {holdings.networks.map((n) => (
                  <Row
                    key={n.id}
                    name={n.name}
                    status={n.status}
                    statusText={n.status.toLowerCase()}
                    detail={n.description}
                    onHelp={canFile ? () => ask("network", n.id, n.name) : undefined}
                  />
                ))}
              </Section>
            </>
          )}
        </Page>
      </main>
      <HelpBox target={help} onClose={() => setHelp(null)} />
    </div>
  );
}

function Section({ title, empty, children }: { title: string; empty: boolean; children: React.ReactNode }) {
  const { t } = useI18n();
  return (
    <section className="flex flex-col gap-2">
      <h2 className="text-sm font-semibold">{title}</h2>
      {empty ? (
        <p className="text-sm text-muted-foreground">{t("cloud.none")}</p>
      ) : (
        <Card className="divide-y divide-border">{children}</Card>
      )}
    </section>
  );
}

function Row({
  name,
  status,
  statusText,
  detail,
  failure,
  onHelp,
  children,
}: {
  name: string;
  status: string;
  statusText: string;
  detail: string;
  failure?: string;
  onHelp?: () => void;
  children?: React.ReactNode;
}) {
  const { t } = useI18n();
  return (
    <div className="flex flex-col gap-1.5 px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          <span className="truncate font-medium">{name}</span>
          <Badge variant={tone(status)}>{statusText}</Badge>
        </div>
        <div className="flex flex-wrap gap-1.5">
          {children}
          {onHelp && (
            <Button size="xs" variant={failure ? "default" : "ghost"} onClick={onHelp}>
              <LifeBuoy /> {t("cloud.getHelp")}
            </Button>
          )}
        </div>
      </div>
      {detail && <p className="text-xs text-muted-foreground">{detail}</p>}
      {failure && (
        <p role="alert" className="text-sm text-destructive">
          {failure} {onHelp && t("cloud.pressGetHelp")}
        </p>
      )}
    </div>
  );
}
