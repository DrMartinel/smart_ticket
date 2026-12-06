"use client";

// Sign-in (F13): the company account through Keycloak; a local password only
// for break-glass accounts (?local=1); a refusal's code and meaning (?error=).

import { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import { startSignIn } from "@/lib/oidc";
import { AuthError } from "@/lib/session";
import { signInError } from "@/lib/signInErrors";
import { ThemeLangControls } from "@/components/ThemeLangControls";
import LoginVisual, { BrandMark, WarningTriangleIcon } from "./LoginVisual";
import "./login.css";

const LANDING = "/";

function safeErrorCode(raw: string | null, fallback: string): string {
  if (raw && /^[a-z0-9_-]{1,64}$/i.test(raw)) return raw;
  return fallback;
}

function Login() {
  const params = useSearchParams();
  const router = useRouter();
  const { user } = useAuth();
  const { t, locale } = useI18n();
  const paramError = params.get("error");
  const isLocal = params.get("local") === "1";
  const [error, setError] = useState<string | null>(paramError);

  useEffect(() => {
    setError(paramError);
  }, [paramError]);

  useEffect(() => {
    if (user) router.replace(LANDING);
  }, [user, router]);

  if (isLocal) return <BreakGlass />;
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
    <LoginShell>
      <p className="login-eyebrow">
        <span className="login-eyebrow-en">{t("login.eyebrowEn")}</span>
        {locale !== "vi" && (
          <>
            <span aria-hidden="true" className="login-eyebrow-sep">
              ·
            </span>
            <span lang="vi" className="login-eyebrow-vi">
              Đăng nhập
            </span>
          </>
        )}
      </p>
      <h1 className="login-heading">{t("login.heading")}</h1>
      {locale !== "vi" && (
        <p lang="vi" className="login-subheading-vi">
          Hỏi bộ phận IT và theo dõi yêu cầu của bạn
        </p>
      )}
      <p className="login-description">
        {t("login.desc")}
      </p>
      <button type="button" onClick={() => void signIn()} className="login-btn login-btn--primary">
        {t("login.ssoBtn")}
      </button>
      <div className="login-hint">
        <p className="login-hint-en">{t("login.hint")}</p>
        {locale !== "vi" && (
          <p lang="vi" className="login-hint-vi">
            Dùng tài khoản email và VPN công ty của bạn.
          </p>
        )}
      </div>
    </LoginShell>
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
    <LoginShell danger>
      <p className="login-eyebrow">
        <span className="login-eyebrow-en login-eyebrow-en--danger">{t("login.emergencyEyebrow")}</span>
        {locale !== "vi" && (
          <>
            <span aria-hidden="true" className="login-eyebrow-sep">
              ·
            </span>
            <span lang="vi" className="login-eyebrow-vi">
              Truy cập khẩn cấp
            </span>
          </>
        )}
      </p>
      <h1 className="login-heading">{t("login.breakGlassHeading")}</h1>
      <div role="alert" className="login-warning">
        <WarningTriangleIcon className="login-warning-icon" />
        <p>
          {t("login.breakGlassWarn")}
        </p>
      </div>
      <form onSubmit={onSubmit} className="login-form">
        <label className="login-field">
          <span className="login-label">{t("login.username")}</span>
          <input
            type="text"
            autoComplete="username"
            className="login-input"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            autoFocus
            required
          />
        </label>
        <label className="login-field">
          <span className="login-label">{t("login.password")}</span>
          <input
            type="password"
            autoComplete="current-password"
            className="login-input"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
        </label>
        {error && (
          <p role="alert" className="login-form-error">
            {error}
          </p>
        )}
        <button type="submit" disabled={submitting} className="login-btn login-btn--danger">
          {submitting ? t("login.signingIn") : t("login.signInLocal")}
        </button>
      </form>
    </LoginShell>
  );
}

function SignInError({ code, onRetry }: { code: string; onRetry: () => void }) {
  const { t, locale } = useI18n();
  const text = signInError(code);
  const displayCode = safeErrorCode(code, text.code);

  return (
    <LoginShell danger>
      <p className="login-eyebrow">
        <span className="login-eyebrow-en login-eyebrow-en--danger">{t("login.errorEyebrow")}</span>
      </p>
      <h1 className="login-heading">{locale === "vi" ? text.vi : text.en}</h1>
      {locale !== "vi" && (
        <p lang="vi" className="login-subheading-vi">
          {text.vi}
        </p>
      )}
      <p className="login-error-code">{t("login.errorCode", { code: displayCode })}</p>
      <button type="button" onClick={onRetry} className="login-btn login-btn--outline">
        {t("login.tryAgain")}
      </button>
    </LoginShell>
  );
}

function LoginShell({ danger = false, children }: { danger?: boolean; children: React.ReactNode }) {
  const { t } = useI18n();
  return (
    <div className="login-shell">
      <main id="main" className="login-column">
        <header className="login-topbar">
          <BrandMark title={t("brand.title")} />
          <ThemeLangControls variant="login" />
        </header>
        <div className="login-column-body">
          <section className="login-card">{children}</section>
        </div>
      </main>
      <LoginVisual mood={danger ? "danger" : "default"} />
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
