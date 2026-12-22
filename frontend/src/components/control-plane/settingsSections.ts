/**
 * @file frontend/src/components/control-plane/settingsSections.ts
 * @description Where each setting of the SETTINGS page sits (roadmap point
 * 14): the everyday ones in their own sections, the technical ones under
 * Advanced. A setting of these groups that no list names still shows, under
 * Advanced, so a new one is never lost.
 */
import type { SettingField } from "@/lib/api/settings";

/** "How Aurora answers": how much the models think, and how she writes. */
export const ANSWERS = [
    "AEHUB_MODEL_EFFORT",
    "AEHUB_TERSE_STYLE",
    "AEHUB_INSTANT_COMMANDS",
    "AEHUB_PROMPT_CACHE",
];

/** "Spending": the month, one run, and when to ask first. */
export const SPENDING = [
    "AEHUB_MONTHLY_BUDGET",
    "AEHUB_BUDGET_WARNING_RATIO",
    "AEHUB_RUN_MAX_COST",
    "AEHUB_PLAN_CONFIRM_COST",
    "AEHUB_PLAN_CONFIRM_MINUTES",
];

/** Prices: whether the published prices are read once a day (roadmap point 8). */
export const PRICES = ["AEHUB_PRICE_UPDATES"];

export const ATTACHMENTS = [
    "AEHUB_ATTACHMENTS_MAX_FILES",
    "AEHUB_ATTACHMENTS_MAX_FILE_MB",
    "AEHUB_ATTACHMENTS_MAX_TOTAL_MB",
];

/** Written by the role editor, the price table and the app list. */
export const JSON_FIELDS = ["AEHUB_MODEL_ROLES", "AEHUB_MODEL_PRICES", "AEHUB_APPS"];

/** Advanced, in this order; "other" collects any setting no list names. */
export const ADVANCED = {
    models: [
        "OPENAI_MODEL",
        "AEHUB_CHECKER_MODEL",
        "AEHUB_FORCE_ROLE",
        "AEHUB_LOCAL_BASE_URL",
        "AEHUB_DEFAULT_MODEL_PRICE",
    ],
    safety: [
        "AEHUB_RUN_TIMEOUT_SECONDS",
        "AEHUB_RUN_MAX_FAILED_TOOL_CALLS",
        "AEHUB_RUN_MAX_FILES_MODIFIED",
        "AEHUB_RUN_MAX_SUBAGENTS",
        "AEHUB_APPROVAL_TTL_SECONDS",
    ],
    memory: [
        "AEHUB_CONTEXT_BUDGET",
        "AEHUB_SNAPSHOT_EVERY",
        "AEHUB_CONTEXT_COMPACT_AT",
        "AEHUB_MODEL_CONTEXT",
    ],
    failing: ["AEHUB_BREAKER_THRESHOLD", "AEHUB_BREAKER_COOLDOWN_SECONDS"],
    json: JSON_FIELDS,
} as const;

/** The groups of settings this page shows; the others have pages of their own. */
export const PAGE_GROUPS: SettingField["group"][] = ["models", "prices", "limits", "engine"];

/**
 * Settings of other groups that this page shows too, after PAGE_GROUPS on
 * purpose: they are not part of the page's own groups. What a message
 * written while Aurora works does (roadmap point 5).
 */
export const BUSY = ["AEHUB_BUSY_MESSAGES"];

const PLACED = new Set<string>([
    ...ANSWERS,
    ...SPENDING,
    ...ATTACHMENTS,
    ...PRICES,
    ...Object.values(ADVANCED).flat(),
]);

export { pick } from "@/lib/settingFields";

/** The settings of this page's groups that no section names. */
export function unplaced(fields: SettingField[]): SettingField[] {
    return fields.filter((field) => PAGE_GROUPS.includes(field.group) && !PLACED.has(field.name));
}
