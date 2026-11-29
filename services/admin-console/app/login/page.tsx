"use client";

// Sign-in (F13): the company account through Keycloak; a local password only
// for break-glass accounts (?local=1); a refusal's code and meaning (?error=).

import { Suspense, useEffect, useId, useState, type CSSProperties } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { BookOpen, ListChecks, Lock, ShieldCheck, Siren } from "lucide-react";
import { useAuth } from "@/lib/auth";
import { startSignIn } from "@/lib/oidc";
import { AuthError } from "@/lib/session";
import { signInError } from "@/lib/signInErrors";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Labeled } from "@/components/Modal";
import "./login.css";

const LANDING = "/tickets?view=review";

const CAPABILITIES = [
  {
    icon: ListChecks,
    tone: "ochre" as const,
    accent: "proposal" as const,
    title: "Ticket triage & review",
    description: "Inspect incoming employee requests, approve or override AI suggestions, and route work to the right team.",
  },
  {
    icon: Siren,
    tone: "mint" as const,
    accent: "decision" as const,
    title: "Incidents & SLA control",
    description: "Coordinate active outages, monitor response targets, and balance workload across support queues.",
  },
  {
    icon: BookOpen,
    tone: "mint" as const,
    accent: "decision" as const,
    title: "Help-page governance",
    description: "Author, verify, and publish approved IT guides that power instant, cited answers in employee chat.",
  },
  {
    icon: ShieldCheck,
    tone: "ochre" as const,
    accent: "proposal" as const,
    title: "Access & audit accountability",
    description: "Manage roles, workflows, masked personal-data reveals, and security alerts with a complete audit record.",
  },
];

function Login() {
  const params = useSearchParams();
  const router = useRouter();
  const { user, notStaff } = useAuth();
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
        <span>Support console</span>
        <span aria-hidden className="text-muted-foreground">·</span>
        <span lang="vi" className="normal-case italic tracking-normal text-muted-foreground">
          Bảng điều khiển IT
        </span>
      </p>
      <h1 className="mt-1 font-display text-title font-semibold leading-tight text-balance">
        Sign in to your workspace
      </h1>
      <p className="text-sm leading-relaxed text-muted-foreground">
        For IT technicians, team leads, managers, and security officers. Sign in with your company account—your manager sets your role and teams.
      </p>
      {notStaff && (
        <Alert variant="warn" className="mt-1 text-sm">
          <AlertDescription>
            This console is for support staff. To ask a question or open a ticket, use the IT Help chat.
          </AlertDescription>
        </Alert>
      )}
      <Button size="lg" onClick={() => void signIn()} className="mt-3 h-auto min-h-11 w-full whitespace-normal py-2.5">
        Sign in with company account
      </Button>
      <p lang="vi" className="text-center text-xs italic text-muted-foreground">
        Đăng nhập bằng tài khoản công ty
      </p>
      <p className="mt-2 border-t border-border pt-3.5 text-xs leading-relaxed text-muted-foreground">
        You&apos;ll sign in on the company identity page with your password and MFA, then return directly to your queue.
      </p>
    </LoginLayout>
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
    <LoginLayout danger>
      <p className="eyebrow flex flex-wrap items-baseline gap-1.5 !text-danger">
        <span>Emergency access</span>
        <span aria-hidden className="text-muted-foreground">·</span>
        <span lang="vi" className="normal-case italic tracking-normal text-muted-foreground">
          Truy cập khẩn cấp
        </span>
      </p>
      <h1 className="mt-1 font-display text-title font-semibold leading-tight">Break-glass sign-in</h1>
      <Alert variant="danger" className="mt-1 text-xs">
        <AlertDescription>
          Only for break-glass accounts when company sign-in is unavailable. Every use is logged and alerts IT security at once.
        </AlertDescription>
      </Alert>
      <form onSubmit={onSubmit} className="mt-2 flex flex-col gap-3">
        <Labeled label="Username" required>
          <Input autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} autoFocus required />
        </Labeled>
        <Labeled label="Password" required>
          <Input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
        </Labeled>
        {error && (
          <p role="alert" className="text-sm text-danger">
            {error}
          </p>
        )}
        <Button variant="destructive" type="submit" disabled={submitting} className="mt-1 h-auto min-h-10 w-full whitespace-normal py-2">
          {submitting ? "Signing in…" : "Sign in with local account"}
        </Button>
      </form>
    </LoginLayout>
  );
}

function SignInError({ code, onRetry }: { code: string; onRetry: () => void }) {
  const text = signInError(code);
  return (
    <LoginLayout danger>
      <p className="eyebrow !text-danger">Sign-in didn&apos;t finish</p>
      <h1 className="mt-1 font-display text-xl font-semibold leading-snug">{text.en}</h1>
      <p lang="vi" className="text-sm italic text-muted-foreground">
        {text.vi}
      </p>
      <Button onClick={onRetry} className="mt-3 h-auto min-h-11 w-full whitespace-normal">
        Try again
      </Button>
      <p className="mt-1 text-xs text-muted-foreground">
        If it keeps happening, tell IT the code <span className="num rounded-sm bg-muted px-1.5 py-0.5">{text.code}</span>.
      </p>
    </LoginLayout>
  );
}

function LoginLayout({ danger = false, children }: { danger?: boolean; children: React.ReactNode }) {
  const gridId = useId();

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
              className="flex size-8 items-center justify-center rounded-md bg-[#7cc3a5] font-display text-base font-semibold text-[#10201a]"
            >
              S
            </span>
            <span className="text-[16px] font-semibold tracking-tight text-white">Smart Ticket</span>
          </span>
          <span className="console-brand-pill">
            <span className="console-brand-dot" aria-hidden="true" />
            Support &amp; Operations
          </span>
        </header>

        <div className="console-showcase-body">
          <p className="console-kicker">Internal IT Operations Workspace</p>
          <h2 className="console-hero-title">
            Where IT teams triage tickets, coordinate incidents, and govern help pages.
          </h2>
          <p lang="vi" className="console-hero-vi">
            Không gian làm việc cho đội ngũ IT xử lý yêu cầu, điều phối sự cố và quản trị tài liệu hướng dẫn.
          </p>
          <p className="console-hero-lead">
            AI proposes answers and team routes; your staff and fixed rules decide what actually goes out—so every response is accurate, accountable, and recorded.
          </p>

          <ul className="console-feature-grid" aria-label="What this console is for">
            {CAPABILITIES.map(({ icon: Icon, tone, accent, title, description }, idx) => (
              <li
                key={title}
                className={`console-feature-card console-feature-card--${accent}`}
                style={{ "--card-i": idx } as CSSProperties}
              >
                <div className="console-feature-head">
                  <span className={`console-feature-icon console-feature-icon--${tone}`} aria-hidden="true">
                    <Icon className="size-4" strokeWidth={1.75} />
                  </span>
                  <span className="console-feature-title">{title}</span>
                </div>
                <p className="console-feature-desc">{description}</p>
              </li>
            ))}
          </ul>
        </div>

        <footer className="console-showcase-footer">
          <span className="console-footer-tag">
            <Lock className="size-3.5" aria-hidden="true" />
            Privacy-first
          </span>
          <span aria-hidden="true">·</span>
          <span>Personal data is masked automatically before any model reads a ticket.</span>
        </footer>
      </aside>

      <main className="console-login-main">
        <div className="mb-6 flex items-center gap-2.5 lg:hidden">
          <span
            aria-hidden
            className="flex size-8 items-center justify-center rounded-md bg-primary font-display font-semibold text-primary-foreground"
          >
            S
          </span>
          <span className="font-semibold">Smart Ticket</span>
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
