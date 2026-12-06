"use client";

import { useRouter } from "next/navigation";
import { useEffect, type CSSProperties } from "react";
import { useTours } from "@/components/tour/TourProvider";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Page, PageHeader } from "@/components/ui/page-header";

export default function GuidesPage() {
  const { user, loading } = useAuth();
  const router = useRouter();
  const { tours, done, start } = useTours();
  const { locale, t } = useI18n();

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  if (!user) return null;

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
      <main id="main" className="flex-1">
        <Page width="form" className="motion-page flex flex-col gap-5 px-4 py-6 sm:px-6">
          <PageHeader
            eyebrow={t("guides.eyebrow")}
            vi="Hướng dẫn"
            title={t("guides.title")}
            description={t("guides.desc")}
          />
          <ul className="flex flex-col gap-3">
            {tours.map((tour, idx) => (
              <Card
                asChild
                key={tour.id}
                className="motion-stagger transition-[border-color,transform] duration-150 hover:-translate-y-0.5 hover:border-border-strong"
                style={{ "--stagger-i": idx } as CSSProperties}
              >
                <li className="flex flex-col gap-2 px-4 py-4">
                  <div className="flex items-start justify-between gap-3">
                    <h2 className="font-medium">{tour.title[locale]}</h2>
                    {done.includes(tour.id) && <Badge variant="ok">{t("guides.done")}</Badge>}
                  </div>
                  <p className="text-sm text-muted-foreground">{tour.summary[locale]}</p>
                  <div className="flex items-center justify-between gap-3 pt-1">
                    <span className="text-xs text-muted-foreground">
                      <span className="num">{tour.steps.length}</span> {t("guides.steps")}
                    </span>
                    <Button size="sm" variant={done.includes(tour.id) ? "outline" : "default"} onClick={() => start(tour.id)}>
                      {done.includes(tour.id) ? t("guides.replay") : t("guides.start")}
                    </Button>
                  </div>
                </li>
              </Card>
            ))}
          </ul>
        </Page>
      </main>
    </div>
  );
}
