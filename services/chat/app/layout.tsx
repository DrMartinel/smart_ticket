import type { Metadata, Viewport } from "next";
import { IBM_Plex_Mono, IBM_Plex_Sans, IBM_Plex_Serif } from "next/font/google";
import "./globals.css";
import { Suspense } from "react";
import { AuthProvider } from "@/lib/auth";
import { I18nProvider } from "@/lib/i18n";
import { ThemeProvider } from "@/lib/theme";
import AppShell from "@/components/AppShell";
import { AssistantProvider } from "@/components/AssistantProvider";
import { TourProvider } from "@/components/tour/TourProvider";
import { Toaster } from "@/components/ui/toast";

const sans = IBM_Plex_Sans({
  subsets: ["latin", "latin-ext", "vietnamese"],
  weight: ["400", "500", "600"],
  style: ["normal", "italic"],
  variable: "--font-plex-sans",
});
const serif = IBM_Plex_Serif({ subsets: ["latin", "latin-ext", "vietnamese"], weight: ["500", "600"], variable: "--font-plex-serif" });
const mono = IBM_Plex_Mono({ subsets: ["latin", "latin-ext", "vietnamese"], weight: ["400", "500", "600"], variable: "--font-plex-mono" });

export const metadata: Metadata = {
  title: "IT Help",
  description: "Ask IT a question. Answers come from approved knowledge-base pages; anything else goes to a person.",
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
};

const INIT_THEME_AND_LOCALE_SCRIPT = `(() => {
  try {
    var t = localStorage.getItem("st_theme");
    if (t !== "light" && t !== "dark") {
      t = window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    }
    var r = document.documentElement;
    r.classList.toggle("dark", t === "dark");
    r.style.colorScheme = t;
    var l = localStorage.getItem("st_locale");
    if (l === "en" || l === "vi") r.lang = l;
  } catch (e) {}
})();`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning className={`${sans.variable} ${serif.variable} ${mono.variable}`}>
      <head>
        <script dangerouslySetInnerHTML={{ __html: INIT_THEME_AND_LOCALE_SCRIPT }} />
      </head>
      <body>
        <ThemeProvider>
          <I18nProvider>
            <AuthProvider>
              <Suspense>
                <Toaster>
                  <AssistantProvider>
                    <TourProvider>
                      <AppShell>{children}</AppShell>
                    </TourProvider>
                  </AssistantProvider>
                </Toaster>
              </Suspense>
            </AuthProvider>
          </I18nProvider>
        </ThemeProvider>
      </body>
    </html>
  );
}
