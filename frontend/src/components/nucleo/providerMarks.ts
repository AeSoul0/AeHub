/**
 * @file frontend/src/components/nucleo/providerMarks.ts
 * @description The marks of the model providers, drawn next to a model's
 * name where the Nucleo shows it: the model picker by the command bar and
 * the line in the conversation where the model changed (roadmap point 6).
 *
 * The brand marks' paths (brandMarks.ts) load after the page, the first
 * time a logo shows: they would weigh on the Nucleo's first load (Z9).
 *
 * The brand marks are Simple Icons' (CC0, https://simpleicons.org), except
 * OpenAI's, which is T3 Code's (MIT, Copyright (c) 2026 T3 Tools Inc.,
 * https://github.com/pingdotgg/t3code). A provider without a mark of its own
 * (groq, a local server, one added later) gets a plain chip; the automatic
 * choice (each role's chain) gets the routes' mark.
 */

export interface Mark {
    viewBox: string;
    /** Filled paths, in the brand's colour where it reads on the dark page. */
    path: string;
    color?: string;
    /** Its holes are cut by the even-odd rule (OpenAI's). */
    evenOdd?: boolean;
    /** Drawn with a stroke instead of filled (the plain marks). */
    stroke?: boolean;
}

/** A model on this computer (a local server) or a provider without a mark. */
export const CHIP: Mark = {
    viewBox: "0 0 24 24",
    stroke: true,
    path: "M7 7h10v10H7zM10 3v4M14 3v4M10 17v4M14 17v4M3 10h4M3 14h4M17 10h4M17 14h4",
};
/** Automatic: each role's chain, as configured. */
export const AUTOMATIC: Mark = {
    viewBox: "0 0 24 24",
    stroke: true,
    path: "M4 12h5l3-5h8M12 12l3 5h5M17 4l3 3-3 3M17 14l3 3-3 3",
};

/** The provider of an entry: "openai" for "openai:gpt-5.5", the entry itself without one. */
export function providerOf(entry: string): string {
    return entry.split(":")[0].trim().toLowerCase();
}

// Each provider's brand (brandMarks.ts): the plans wear their maker's.
const BRAND: Record<string, Brand> = {
    openai: "openai",
    chatgpt: "openai",
    anthropic: "anthropic",
    claude_code: "claude",
    google: "gemini",
    gemini_plan: "gemini",
    mistral: "mistral",
    vibe: "mistral",
    openrouter: "openrouter",
};

export type Brand = "openai" | "anthropic" | "claude" | "gemini" | "mistral" | "openrouter";

/** The brand of an entry ("provider:model"), null for automatic and a provider without one. */
export function brandOf(entry: string): Brand | null {
    if (!entry) return null;
    return BRAND[providerOf(entry)] ?? null;
}

/** The mark drawn while there is no brand, or before its paths have loaded. */
export function plainMarkOf(entry: string): Mark {
    return entry ? CHIP : AUTOMATIC;
}
