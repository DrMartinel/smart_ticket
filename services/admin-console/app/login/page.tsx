"use client";

// Sign-in (F13): the company account through Keycloak; a local password only
// for break-glass accounts (?local=1); a refusal's code and meaning (?error=).

import { Suspense, useEffect, useId, useState, type CSSProperties } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { BookOpen, ListChecks, Lock, ShieldCheck, Siren } from "lucide-react";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import { startSignIn } from "@/lib/oidc";
import { AuthError } from "@/lib/session";
import { signInError } from "@/lib/signInErrors";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Labeled } from "@/components/Modal";
import { ThemeLangControls } from "@/components/ThemeLangControls";
import "./login.css";

const LANDING = "/tickets";

const CAPABILITIES = [
  {
    icon: ListChecks,
    tone: "ochre" as const,
    accent: "proposal" as const,
    titleKey: "login.cap1Title" as const,
    descKey: "login.cap1Desc" as const,
  },
  {
    icon: Siren,
    tone: "mint" as const,
    accent: "decision" as const,
    titleKey: "login.cap2Title" as const,
    descKey: "login.cap2Desc" as const,
  },
  {
    icon: BookOpen,
    tone: "mint" as const,
    accent: "decision" as const,
    titleKey: "login.cap3Title" as const,
    descKey: "login.cap3Desc" as const,
  },
  {
    icon: ShieldCheck,
    tone: "ochre" as const,
    accent: "proposal" as const,
    titleKey: "login.cap4Title" as const,
    descKey: "login.cap4Desc" as const,
  },
];

function Login() {
  const params = useSearchParams();
  const router = useRouter();
  const { user, notStaff } = useAuth();
  const { t, locale } = useI18n();
  const paramError = params.get("error");
  const [error, setError] = useState<string | null>(paramError);

  useEffect(() => {
    setError(paramError);
  }, [paramError]);

  // Redirect once the role check has run: a requester stays here and sees
  // the staff-only notice instead of landing on an empty queue.
  useEffect(() => {
    if (user) router.replace(LANDING);
  }, [user, router]);

  if (params.get("local") === "1") return <BreakGlass />;
  if (error) {
    return (
      <SignInError
        code={error}
        onRetry={() => {
          setError(null);
          if (paramError) router.replace("/login");
        }}
      />
    );
  }

  const signIn = async () => {
    try {
      await startSignIn(LANDING);
    } catch (err) {
      setError(err instanceof AuthError && err.code ? err.code : "idp_unavailable");
    }
  };

  return (
    <LoginLayout>
      <p className="eyebrow flex flex-wrap items-baseline gap-1.5 !text-primary">
        <span>{t("login.eyebrow")}</span>
        {locale !== "vi" && (
          <>
            <span aria-hidden className="text-muted-foreground">·</span>
            <span lang="vi" className="normal-case italic tracking-normal text-muted-foreground">
              Bảng điều khiển IT
            </span>
          </>
        )}
      </p>
      <h1 className="mt-1 font-display text-title font-semibold leading-tight text-balance">
        {t("login.heading")}
      </h1>
      <p className="text-sm leading-relaxed text-muted-foreground">
        {t("login.desc")}
      </p>
      {notStaff && (
        <Alert variant="warn" className="mt-1 text-sm">
          <AlertDescription>
            {t("login.notStaff")}
          </AlertDescription>
        </Alert>
      )}
      <Button size="lg" onClick={() => void signIn()} className="mt-3 h-auto min-h-11 w-full whitespace-normal py-2.5">
        {t("login.ssoBtn")}
      </Button>
      {locale !== "vi" && (
        <p lang="vi" className="text-center text-xs italic text-muted-foreground">
          Đăng nhập bằng tài khoản công ty
        </p>
      )}
      <p className="mt-2 border-t border-border pt-3.5 text-xs leading-relaxed text-muted-foreground">
        {t("login.ssoHint")}
      </p>
    </LoginLayout>
  );
}

function BreakGlass() {
  const { login } = useAuth();
  const { t, locale } = useI18n();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const onSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await login(username, password);
    } catch {
      setError(t("login.breakGlassError"));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <LoginLayout danger>
      <p className="eyebrow flex flex-wrap items-baseline gap-1.5 !text-danger">
        <span>{t("login.emergencyEyebrow")}</span>
        {locale !== "vi" && (
          <>
            <span aria-hidden className="text-muted-foreground">·</span>
            <span lang="vi" className="normal-case italic tracking-normal text-muted-foreground">
              Truy cập khẩn cấp
            </span>
          </>
        )}
      </p>
      <h1 className="mt-1 font-display text-title font-semibold leading-tight">{t("login.breakGlassHeading")}</h1>
      <Alert variant="danger" className="mt-1 text-xs">
        <AlertDescription>
          {t("login.breakGlassWarn")}
        </AlertDescription>
      </Alert>
      <form onSubmit={onSubmit} className="mt-2 flex flex-col gap-3">
        <Labeled label={t("login.username")} required>
          <Input autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} autoFocus required />
        </Labeled>
        <Labeled label={t("login.password")} required>
          <Input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
        </Labeled>
        {error && (
          <p role="alert" className="text-sm text-danger">
            {error}
          </p>
        )}
        <Button variant="destructive" type="submit" disabled={submitting} className="mt-1 h-auto min-h-10 w-full whitespace-normal py-2">
          {submitting ? t("login.signingIn") : t("login.signInLocal")}
        </Button>
      </form>
    </LoginLayout>
  );
}

function SignInError({ code, onRetry }: { code: string; onRetry: () => void }) {
  const { t, locale } = useI18n();
  const text = signInError(code);
  return (
    <LoginLayout danger>
      <p className="eyebrow !text-danger">{t("login.errorEyebrow")}</p>
      <h1 className="mt-1 font-display text-xl font-semibold leading-snug">{locale === "vi" ? text.vi : text.en}</h1>
      {locale !== "vi" && (
        <p lang="vi" className="text-sm italic text-muted-foreground">
          {text.vi}
        </p>
      )}
      <Button onClick={onRetry} className="mt-3 h-auto min-h-11 w-full whitespace-normal">
        {t("login.tryAgain")}
      </Button>
      <p className="mt-1 text-xs text-muted-foreground">
        {t("login.errorCodePre")}<span className="num rounded-sm bg-muted px-1.5 py-0.5">{text.code}</span>.
      </p>
    </LoginLayout>
  );
}

function LoginLayout({ danger = false, children }: { danger?: boolean; children: React.ReactNode }) {
  const gridId = useId();
  const { t, locale } = useI18n();

  return (
    <div className="console-login-shell">
      <aside className={`console-showcase${danger ? " console-showcase--danger" : ""}`}>
        <svg className="console-showcase-grid" aria-hidden="true">
          <defs>
            <pattern id={gridId} width="32" height="32" patternUnits="userSpaceOnUse">
              <path d="M 32 0 L 0 0 0 32" fill="none" stroke="rgba(255, 255, 255, 0.08)" strokeWidth="1" />
            </pattern>
          </defs>
          <rect width="100%" height="100%" fill={`url(#${gridId})`} />
        </svg>
        <div className="console-showcase-glow" aria-hidden="true" />

        <header className="console-showcase-top">
          <span className="flex items-center gap-2.5">
            <span
              aria-hidden
              className="flex size-8 items-center justify-center rounded-md bg-white font-display text-base font-semibold text-[#ef0032]"
            >
              S
            </span>
            <span className="text-[16px] font-semibold tracking-tight text-white">{t("brand.title")}</span>
          </span>
          <span className="console-brand-pill">
            <span className="console-brand-dot" aria-hidden="true" />
            {t("login.pill")}
          </span>
        </header>

        <div className="console-showcase-body">
          <p className="console-kicker">{t("login.kicker")}</p>
          <h2 className="console-hero-title">
            {t("login.heroTitle")}
          </h2>
          {locale !== "vi" && (
            <p lang="vi" className="console-hero-vi">
              Không gian làm việc cho đội ngũ IT xử lý yêu cầu, điều phối sự cố và quản trị tài liệu hướng dẫn.
            </p>
          )}
          <p className="console-hero-lead">
            {t("login.heroLead")}
          </p>

          <ul className="console-feature-grid" aria-label="What this console is for">
            {CAPABILITIES.map(({ icon: Icon, tone, accent, titleKey, descKey }, idx) => (
              <li
                key={titleKey}
                className={`console-feature-card console-feature-card--${accent}`}
                style={{ "--card-i": idx } as CSSProperties}
              >
                <div className="console-feature-head">
                  <span className={`console-feature-icon console-feature-icon--${tone}`} aria-hidden="true">
                    <Icon className="size-4" strokeWidth={1.75} />
                  </span>
                  <span className="console-feature-title">{t(titleKey)}</span>
                </div>
                <p className="console-feature-desc">{t(descKey)}</p>
              </li>
            ))}
          </ul>
        </div>

        <footer className="console-showcase-footer">
          <span className="console-footer-tag">
            <Lock className="size-3.5" aria-hidden="true" />
            {t("login.privacyBadge")}
          </span>
          <span aria-hidden="true">·</span>
          <span>{t("login.privacyDesc")}</span>
        </footer>
      </aside>

      <main className="console-login-main">
        <div className="mb-6 flex w-full max-w-[396px] items-center justify-between gap-3 lg:absolute lg:top-6 lg:right-8 lg:mb-0 lg:w-auto lg:max-w-none">
          <div className="flex items-center gap-2.5 lg:hidden">
            <span
              aria-hidden
              className="flex size-8 items-center justify-center rounded-md bg-primary font-display font-semibold text-primary-foreground"
            >
              S
            </span>
            <span className="font-semibold">{t("brand.title")}</span>
          </div>
          <ThemeLangControls variant="login" className="ml-auto" />
        </div>
        <section className={`console-login-card${danger ? " console-login-card--danger" : ""}`}>
          <div className="flex flex-col gap-3">{children}</div>
        </section>
      </main>
    </div>
  );
}

export default function LoginPage() {
  return (
    <Suspense>
      <Login />
    </Suspense>
  );
}
