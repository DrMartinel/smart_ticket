"use client";

// Sign-in (F13): the company account through Keycloak; a local password only
// for break-glass accounts (?local=1); a refusal's code and meaning (?error=).

import { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { startSignIn } from "@/lib/oidc";
import { AuthError } from "@/lib/session";
import { signInError } from "@/lib/signInErrors";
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
        <span className="login-eyebrow-en">SIGN IN</span>
        <span aria-hidden="true" className="login-eyebrow-sep">
          ·
        </span>
        <span lang="vi" className="login-eyebrow-vi">
          Đăng nhập
        </span>
      </p>
      <h1 className="login-heading">Ask IT, and track what you asked</h1>
      <p lang="vi" className="login-subheading-vi">
        Hỏi bộ phận IT và theo dõi yêu cầu của bạn
      </p>
      <p className="login-description">
        Answers come from IT&apos;s approved help pages. Anything they don&apos;t cover goes to a person.
      </p>
      <button type="button" onClick={() => void signIn()} className="login-btn login-btn--primary">
        Sign in with your company account
      </button>
      <div className="login-hint">
        <p className="login-hint-en">The same sign-in you use for email and VPN.</p>
        <p lang="vi" className="login-hint-vi">
          Dùng tài khoản email và VPN công ty của bạn.
        </p>
      </div>
    </LoginShell>
  );
}

function BreakGlass() {
  const { login } = useAuth();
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
      setError("Invalid username or password, or this isn't a break-glass account.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <LoginShell danger>
      <p className="login-eyebrow">
        <span className="login-eyebrow-en login-eyebrow-en--danger">EMERGENCY ACCESS</span>
        <span aria-hidden="true" className="login-eyebrow-sep">
          ·
        </span>
        <span lang="vi" className="login-eyebrow-vi">
          Truy cập khẩn cấp
        </span>
      </p>
      <h1 className="login-heading">Break-glass sign-in</h1>
      <div role="alert" className="login-warning">
        <WarningTriangleIcon className="login-warning-icon" />
        <p>
          Only for break-glass accounts when company sign-in is unavailable. Every emergency local sign-in is logged and
          alerts IT security immediately.
        </p>
      </div>
      <form onSubmit={onSubmit} className="login-form">
        <label className="login-field">
          <span className="login-label">Username</span>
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
          <span className="login-label">Password</span>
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
          {submitting ? "Signing in…" : "Sign in with local account"}
        </button>
      </form>
    </LoginShell>
  );
}

function SignInError({ code, onRetry }: { code: string; onRetry: () => void }) {
  const text = signInError(code);
  const displayCode = safeErrorCode(code, text.code);

  return (
    <LoginShell danger>
      <p className="login-eyebrow">
        <span className="login-eyebrow-en login-eyebrow-en--danger">SIGN-IN DIDN&apos;T WORK</span>
      </p>
      <h1 className="login-heading">{text.en}</h1>
      <p lang="vi" className="login-subheading-vi">
        {text.vi}
      </p>
      <p className="login-error-code">Error code: {displayCode}</p>
      <button type="button" onClick={onRetry} className="login-btn login-btn--outline">
        Try again
      </button>
    </LoginShell>
  );
}

function LoginShell({ danger = false, children }: { danger?: boolean; children: React.ReactNode }) {
  return (
    <div className="login-shell">
      <main id="main" className="login-column">
        <header className="login-topbar">
          <BrandMark />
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
