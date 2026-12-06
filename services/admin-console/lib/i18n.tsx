"use client";

import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { MESSAGES, type Locale, type MessageKey } from "./messages";
import { translateText } from "./phrases";

export type { Locale, MessageKey };

const STORAGE_KEY = "st_locale";

const SKIP_TAGS = new Set([
  "SCRIPT",
  "STYLE",
  "NOSCRIPT",
  "CODE",
  "PRE",
  "TEXTAREA",
  "INPUT",
  "SVG",
  "KBD",
  "SAMP",
]);
const TRANSLATABLE_ATTRS = ["placeholder", "title", "aria-label"] as const;

const textOriginals = new WeakMap<Text, string>();
const textTranslated = new WeakMap<Text, string>();
const attrOriginals = new WeakMap<Element, Map<string, string>>();
const attrTranslated = new WeakMap<Element, Map<string, string>>();

function shouldSkipElement(el: Element | null): boolean {
  if (!el) return true;
  if (SKIP_TAGS.has(el.tagName)) return true;
  if ((el as HTMLElement).isContentEditable) return true;
  if (el.closest("[data-no-translate], svg, code, pre, kbd, samp")) return true;
  return false;
}

function translatePreservingWhitespace(raw: string, locale: Locale): string {
  const m = raw.match(/^(\s*)([\s\S]*?)(\s*)$/);
  if (!m) return raw;
  const [, lead, core, trail] = m;
  if (!core) return raw;
  let next = translateText(core, locale);
  if (next === core && /\s{2,}|\n/.test(core)) {
    const collapsed = core.replace(/\s+/g, " ").trim();
    const candidate = translateText(collapsed, locale);
    if (candidate !== collapsed) next = candidate;
  }
  return next === core ? raw : `${lead}${next}${trail}`;
}

interface I18nContextValue {
  locale: Locale;
  setLocale: (next: Locale) => void;
  toggleLocale: () => void;
  t: (key: MessageKey, vars?: Record<string, string | number>) => string;
}

const I18nContext = createContext<I18nContextValue | null>(null);

function interpolate(template: string, vars?: Record<string, string | number>): string {
  if (!vars) return template;
  return template.replace(/\{(\w+)\}/g, (_, k) => (k in vars ? String(vars[k]) : `{${k}}`));
}

function readStoredLocale(): Locale {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (saved === "en" || saved === "vi") return saved;
  } catch {
    // ignore storage access errors
  }
  return "en";
}

export function I18nProvider({ children }: { children: ReactNode }) {
  const [locale, setLocaleState] = useState<Locale>("en");

  useEffect(() => {
    const initial = readStoredLocale();
    setLocaleState(initial);
    document.documentElement.lang = initial;

    const onStorage = (e: StorageEvent) => {
      if (e.key === STORAGE_KEY && (e.newValue === "en" || e.newValue === "vi")) {
        setLocaleState(e.newValue);
        document.documentElement.lang = e.newValue;
      }
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, []);

  const setLocale = useCallback((next: Locale) => {
    setLocaleState(next);
    document.documentElement.lang = next;
    try {
      localStorage.setItem(STORAGE_KEY, next);
    } catch {
      // ignore storage access errors
    }
  }, []);

  const toggleLocale = useCallback(() => {
    setLocaleState((prev) => {
      const next: Locale = prev === "en" ? "vi" : "en";
      document.documentElement.lang = next;
      try {
        localStorage.setItem(STORAGE_KEY, next);
      } catch {
        // ignore storage access errors
      }
      return next;
    });
  }, []);

  useEffect(() => {
    if (typeof document === "undefined" || !document.body) return;

    let mutating = false;

    const syncTextNode = (node: Text, targetLocale: Locale) => {
      if (shouldSkipElement(node.parentElement)) return;
      const current = node.nodeValue ?? "";
      if (!current.trim()) return;

      const prevTranslated = textTranslated.get(node);
      if (current !== prevTranslated) {
        textOriginals.set(node, current);
      }

      const original = textOriginals.get(node);
      if (original === undefined) return;

      if (targetLocale === "vi") {
        const next = translatePreservingWhitespace(original, "vi");
        if (next !== original) {
          textTranslated.set(node, next);
          if (current !== next) {
            mutating = true;
            node.nodeValue = next;
            mutating = false;
          }
        }
      } else if (prevTranslated !== undefined && current === prevTranslated && current !== original) {
        textTranslated.delete(node);
        mutating = true;
        node.nodeValue = original;
        mutating = false;
      }
    };

    const syncElementAttrs = (el: Element, targetLocale: Locale) => {
      if (el.closest("[data-no-translate], svg")) return;
      let origMap = attrOriginals.get(el);
      let transMap = attrTranslated.get(el);

      for (const attr of TRANSLATABLE_ATTRS) {
        const current = el.getAttribute(attr);
        if (current == null || !current.trim()) continue;

        const prevTrans = transMap?.get(attr);
        if (current !== prevTrans) {
          if (!origMap) {
            origMap = new Map();
            attrOriginals.set(el, origMap);
          }
          origMap.set(attr, current);
        }

        const original = origMap?.get(attr);
        if (original === undefined) continue;

        if (targetLocale === "vi") {
          const next = translatePreservingWhitespace(original, "vi");
          if (next !== original) {
            if (!transMap) {
              transMap = new Map();
              attrTranslated.set(el, transMap);
            }
            transMap.set(attr, next);
            if (current !== next) {
              mutating = true;
              el.setAttribute(attr, next);
              mutating = false;
            }
          }
        } else if (prevTrans !== undefined && current === prevTrans && current !== original) {
          transMap?.delete(attr);
          mutating = true;
          el.setAttribute(attr, original);
          mutating = false;
        }
      }
    };

    const processSubtree = (root: Node, targetLocale: Locale) => {
      if (root.nodeType === Node.TEXT_NODE) {
        syncTextNode(root as Text, targetLocale);
        return;
      }
      if (root.nodeType !== Node.ELEMENT_NODE) return;
      const el = root as Element;
      syncElementAttrs(el, targetLocale);

      const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
      let current = walker.nextNode();
      while (current) {
        syncTextNode(current as Text, targetLocale);
        current = walker.nextNode();
      }

      const attrEls = el.querySelectorAll("[placeholder],[title],[aria-label]");
      for (let i = 0; i < attrEls.length; i += 1) {
        syncElementAttrs(attrEls[i], targetLocale);
      }
    };

    processSubtree(document.body, locale);

    if (locale !== "vi") return;

    const rafId = window.requestAnimationFrame(() => {
      if (document.body) processSubtree(document.body, "vi");
    });

    const observer = new MutationObserver((mutations) => {
      if (mutating) return;
      for (const m of mutations) {
        if (m.type === "characterData") {
          if (m.target.nodeType === Node.TEXT_NODE) syncTextNode(m.target as Text, "vi");
        } else if (m.type === "attributes") {
          if (m.target.nodeType === Node.ELEMENT_NODE) syncElementAttrs(m.target as Element, "vi");
        } else if (m.type === "childList") {
          for (let i = 0; i < m.addedNodes.length; i += 1) {
            processSubtree(m.addedNodes[i], "vi");
          }
        }
      }
    });

    observer.observe(document.body, {
      childList: true,
      subtree: true,
      characterData: true,
      attributes: true,
      attributeFilter: ["placeholder", "title", "aria-label"],
    });

    return () => {
      window.cancelAnimationFrame(rafId);
      observer.disconnect();
    };
  }, [locale]);

  const t = useCallback(
    (key: MessageKey, vars?: Record<string, string | number>) => {
      const dict = MESSAGES[locale] ?? MESSAGES.en;
      const raw = dict[key] ?? MESSAGES.en[key] ?? key;
      return interpolate(raw, vars);
    },
    [locale],
  );

  return <I18nContext.Provider value={{ locale, setLocale, toggleLocale, t }}>{children}</I18nContext.Provider>;
}

export function useOptionalLocale(): Locale {
  return useContext(I18nContext)?.locale ?? "en";
}

export function useI18n(): I18nContextValue {
  const ctx = useContext(I18nContext);
  if (!ctx) {
    return {
      locale: "en",
      setLocale: () => undefined,
      toggleLocale: () => undefined,
      t: (key, vars) => interpolate(MESSAGES.en[key] ?? key, vars),
    };
  }
  return ctx;
}
