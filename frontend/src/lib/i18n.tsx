/**
 * @file frontend/src/lib/i18n.tsx
 * @description The interface language (ADR-034): English by default, or
 * Italian. The choice is the backend setting AEHUB_UI_LANGUAGE, so
 * IMPOSTAZIONI and Aurora change it the same way. GET /api/interface gives
 * it to every page, and `interface.changed` switches the open pages at once.
 * This browser keeps a copy only to paint the first screen in the right
 * language.
 *
 * Text sits next to the code that shows it, as a catalog named by its area
 * with one entry per language: `catalog("area", { en: {...}, it: {...} })`.
 * The Italian entry must have the shape of the English one, so a missing
 * translation is a type error.
 *
 * Other languages are generated from English (ADR-080):
 * `python scripts/translate.py --lang fr` writes `src/locales/fr.json`, and
 * one line in LANGS (and one in the backend's INTERFACE_LANGUAGES) offers it.
 * A text it lacks stays English.
 */
"use client";

import { readLocal, writeLocal } from "@/lib/storage";
import { useSyncExternalStore } from "react";
import type { Schemas } from "@/lib/api/types";
import { translate } from "@/lib/translations";
import { GENERATED } from "@/locales";

/** The interface languages: a generated one is one more line here. */
export const LANGS = [
    { value: "en", label: "English", locale: "en-GB" },
    { value: "it", label: "Italiano", locale: "it-IT" },
] as const;

export type Lang = (typeof LANGS)[number]["value"];

export const DEFAULT_LANG: Lang = "en";

/** What GET /api/interface returns. */
/** What GET /api/interface says: generated from the backend's schema (Z3). */
export type InterfaceState = Schemas["InterfaceState"];

const STORAGE_KEY = "aehub.language";

export function isLang(value: unknown): value is Lang {
    return LANGS.some((lang) => lang.value === value);
}

/** The English text of every catalog, by area (tests/translations.test.ts writes it out). */
export const ENGLISH = new Map<string, unknown>();

function storedLanguage(): Lang {
    const stored = readLocal(STORAGE_KEY);
    return isLang(stored) ? stored : DEFAULT_LANG;
}

// The interface as last read from the backend; null until then.
let backend: InterfaceState | null = null;
// The language chosen on this page before the backend confirmed it.
let chosen: Lang | null = null;
const listeners = new Set<() => void>();

function notify(): void {
    listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void): () => void {
    listeners.add(listener);
    return () => listeners.delete(listener);
}

function currentLanguage(): Lang {
    return chosen ?? backend?.language ?? storedLanguage();
}

function remember(lang: Lang): void {
    writeLocal(STORAGE_KEY, lang);
    if (typeof document !== "undefined") {
        document.documentElement.lang = lang;
    }
}

/** A new state from the backend (GET /api/interface or `interface.changed`). */
export function applyInterface(state: InterfaceState): void {
    backend = { ...state, language: isLang(state.language) ? state.language : DEFAULT_LANG };
    chosen = null;
    remember(backend.language);
    notify();
}

/** Switch the pages now; the caller saves AEHUB_UI_LANGUAGE. */
export function chooseLanguage(lang: Lang): void {
    chosen = lang;
    if (backend) {
        backend = { ...backend, language: lang };
    }
    remember(lang);
    notify();
}

/** Show or hide the voice notice now; the caller saves the setting. */
export function chooseVoiceWarning(enabled: boolean): void {
    if (backend) {
        backend = { ...backend, voice_language_warning: enabled };
        notify();
    }
}

// The InterfaceProvider's loader, so a login can read the interface at once.
let loader: (() => void) | null = null;

export function registerInterfaceLoader(load: (() => void) | null): void {
    loader = load;
}

/** Read GET /api/interface again (after a login). */
export function refreshInterface(): void {
    loader?.();
}

/** For tests: forget the backend state. */
export function resetInterface(): void {
    backend = null;
    chosen = null;
    notify();
}

/** The interface language; every page re-renders when it changes. */
export function useLanguage(): Lang {
    return useSyncExternalStore(subscribe, currentLanguage, () => DEFAULT_LANG);
}

/** The whole interface state, null until the backend answered. */
export function useInterface(): InterfaceState | null {
    return useSyncExternalStore(
        subscribe,
        () => backend,
        () => null
    );
}

export type Catalog<T> = Record<Lang, T>;

/**
 * The text of one area in every language; Italian must match the English
 * shape. A generated language is built from English on first use.
 */
export function catalog<T>(area: string, texts: { en: T; it: NoInfer<T> }): Catalog<T> {
    ENGLISH.set(area, texts.en);
    const all: Record<string, T> = { ...texts };
    for (const { value } of LANGS) {
        if (!(value in all)) {
            let built: T | null = null;
            Object.defineProperty(all, value, {
                enumerable: true,
                get: () => (built ??= translate(area, texts.en, GENERATED[value] ?? {})),
            });
        }
    }
    return all as Catalog<T>;
}

/** The text of a catalog in the current language. */
export function useText<T>(texts: Catalog<T>): T {
    return texts[useLanguage()];
}

/** The locale for dates and numbers. */
export function localeOf(lang: Lang): string {
    return LANGS.find((entry) => entry.value === lang)?.locale ?? "en-GB";
}

/** Names of the languages a voice may speak, in each interface language. */
export const LANGUAGE_NAMES = catalog<Record<string, string>>("i18n.LANGUAGE_NAMES", {
    en: {
        en: "English",
        it: "Italian",
        es: "Spanish",
        fr: "French",
        de: "German",
        pt: "Portuguese",
    },
    it: {
        en: "inglese",
        it: "italiano",
        es: "spagnolo",
        fr: "francese",
        de: "tedesco",
        pt: "portoghese",
    },
});
