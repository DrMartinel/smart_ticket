"use client";

import { Page, PageHeader } from "@/components/ui/page-header";

import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import { useTours } from "@/components/tour/TourProvider";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";

export default function GuidesPage() {
  const { user } = useAuth();
  const { tours, done, start } = useTours();
  const { locale, t } = useI18n();

  return (
    <Page className="flex flex-col gap-4">
      <PageHeader
        className="mb-2"
        eyebrow={t("guides.eyebrow")}
        vi="Hướng dẫn"
        title={t("guides.title")}
        description={t("guides.desc")}
      />

      <ul className="grid grid-cols-1 gap-3 md:grid-cols-2">
        {tours.map((tour) => (
          <Card asChild key={tour.id}>
            <li className="flex flex-col gap-2 p-4">
              <div className="flex items-start justify-between gap-3">
                <h2 className="text-sm font-semibold">{tour.title[locale]}</h2>
                {done.includes(tour.id) && (
                  <Badge variant="ok">{t("guides.done")}</Badge>
                )}
              </div>
              <p className="flex-1 text-sm text-muted-foreground">{tour.summary[locale]}</p>
              <div className="flex items-center justify-between gap-3 pt-1">
                <span className="text-xs text-muted-foreground">
                  {tour.steps.length} {tour.steps.length === 1 ? t("guides.step") : t("guides.steps")}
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
  );
}
