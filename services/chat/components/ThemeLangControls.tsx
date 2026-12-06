"use client";

import { Moon, Sun } from "lucide-react";
import { useTheme } from "@/lib/theme";
import { useI18n } from "@/lib/i18n";
import { cn } from "@/lib/utils";

export function ThemeLangControls({
  compact = false,
  variant = "sidebar",
  className,
}: {
  compact?: boolean;
  variant?: "sidebar" | "header" | "login";
  className?: string;
}) {
  const { theme, toggleTheme } = useTheme();
  const { locale, setLocale, toggleLocale, t } = useI18n();
  const isDark = theme === "dark";

  const themeLabel = isDark ? t("controls.switchToLight") : t("controls.switchToDark");
  const langLabel = locale === "en" ? t("controls.switchToVi") : t("controls.switchToEn");

  if (compact) {
    return (
      <div className={cn("flex flex-col items-center gap-1", className)}>
        <button
          type="button"
          data-slot="button"
          onClick={toggleTheme}
          title={themeLabel}
          aria-label={themeLabel}
          className="inline-flex size-8 items-center justify-center rounded-md text-muted-foreground transition-colors duration-150 hover:bg-muted hover:text-foreground"
        >
          {isDark ? <Sun className="size-4" aria-hidden /> : <Moon className="size-4" aria-hidden />}
        </button>
        <button
          type="button"
          data-slot="button"
          onClick={toggleLocale}
          title={langLabel}
          aria-label={langLabel}
          className="inline-flex size-8 items-center justify-center rounded-md font-mono text-[11px] font-semibold tracking-wider text-muted-foreground transition-colors duration-150 hover:bg-muted hover:text-foreground"
        >
          {locale === "en" ? "VI" : "EN"}
        </button>
      </div>
    );
  }

  return (
    <div
      className={cn(
        "flex items-center gap-1.5",
        variant === "login" && "shrink-0",
        className,
      )}
    >
      <button
        type="button"
        data-slot="button"
        onClick={toggleTheme}
        title={themeLabel}
        aria-label={themeLabel}
        className={cn(
          "inline-flex h-8 items-center justify-center gap-1.5 rounded-md border border-border bg-card px-2 text-xs font-medium text-muted-foreground transition-colors duration-150 hover:bg-muted hover:text-foreground",
          variant === "header" && "border-transparent bg-transparent",
        )}
      >
        {isDark ? <Sun className="size-3.5 shrink-0" aria-hidden /> : <Moon className="size-3.5 shrink-0" aria-hidden />}
        {variant !== "header" && <span>{isDark ? t("controls.light") : t("controls.dark")}</span>}
      </button>

      <div
        role="group"
        aria-label={t("controls.language")}
        className="inline-flex h-8 items-center rounded-md border border-border bg-muted/60 p-0.5 font-mono text-[11px] font-medium"
      >
        <button
          type="button"
          onClick={() => setLocale("en")}
          aria-pressed={locale === "en"}
          title="English"
          className={cn(
            "inline-flex h-full items-center justify-center rounded-[4px] px-2 transition-colors duration-150",
            locale === "en"
              ? "bg-card text-primary shadow-xs font-semibold"
              : "text-muted-foreground hover:text-foreground",
          )}
        >
          EN
        </button>
        <button
          type="button"
          onClick={() => setLocale("vi")}
          aria-pressed={locale === "vi"}
          title="Tiếng Việt"
          className={cn(
            "inline-flex h-full items-center justify-center rounded-[4px] px-2 transition-colors duration-150",
            locale === "vi"
              ? "bg-card text-primary shadow-xs font-semibold"
              : "text-muted-foreground hover:text-foreground",
          )}
        >
          VI
        </button>
      </div>
    </div>
  );
}
