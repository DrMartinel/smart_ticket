import type { Metadata } from "next";
import { Suspense } from "react";
import "@fontsource/ibm-plex-sans/400.css";
import "@fontsource/ibm-plex-sans/500.css";
import "@fontsource/ibm-plex-sans/600.css";
import "@fontsource/ibm-plex-sans/400-italic.css";
import "@fontsource/ibm-plex-sans/500-italic.css";
import "@fontsource/ibm-plex-sans/600-italic.css";
import "@fontsource/ibm-plex-serif/500.css";
import "@fontsource/ibm-plex-serif/600.css";
import "@fontsource/ibm-plex-mono/400.css";
import "@fontsource/ibm-plex-mono/500.css";
import "@fontsource/ibm-plex-mono/600.css";
import "./globals.css";
import { AuthProvider } from "@/lib/auth";
import { I18nProvider } from "@/lib/i18n";
import { PageContextProvider } from "@/lib/page-context";
import { ThemeProvider } from "@/lib/theme";
import AppShell from "@/components/AppShell";
import { TourProvider } from "@/components/tour/TourProvider";
import { Toaster } from "@/components/ui/toast";

export const metadata: Metadata = {
  title: "Smart Ticket · Support console",
  description: "Tickets, review, routing and help-page governance for Smart Ticket Triage. Humans decide, AI proposes.",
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
    <html lang="en" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: INIT_THEME_AND_LOCALE_SCRIPT }} />
      </head>
      <body>
        <ThemeProvider>
          <I18nProvider>
            <AuthProvider>
              <Suspense>
                <Toaster>
                  <TourProvider>
                    <PageContextProvider>
                      <AppShell>{children}</AppShell>
                    </PageContextProvider>
                  </TourProvider>
                </Toaster>
              </Suspense>
            </AuthProvider>
          </I18nProvider>
        </ThemeProvider>
      </body>
    </html>
  );
}
