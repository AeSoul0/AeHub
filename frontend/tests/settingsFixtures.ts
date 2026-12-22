/**
 * @file frontend/tests/settingsFixtures.ts
 * @description Editable fields, provider catalog and roles shared by settings and voice scenarios.
 */
import type { SettingField, SettingsView } from "@/lib/api/settings";

import { providers } from "./helpers";

export function routingIssue(): SettingsView["issues"][number] {
    return {
        code: "routing_invalid",
        severity: "error",
        message: "Model roles are not valid: Critic equals Worker.",
        setting: null,
        params: { error: "Critic equals Worker." },
    };
}

export function piperStatus() {
    return {
        enabled: true,
        missing: [],
        stt: { model: "base", language: "it" },
        tts: {
            engine: "piper" as const,
            piper_voice: "it_IT-paola-medium",
            elevenlabs_voice: "",
            elevenlabs_key: false,
            max_cloud_chars: 2500,
        },
        downloaded: { whisper: [], piper: [] },
    };
}

export function field(overrides: Partial<SettingField> = {}): SettingField {
    return {
        name: "AEHUB_RUN_MAX_COST",
        group: "limits",
        label: "Maximum cost of one run (USD)",
        kind: "number",
        help: "The run stops when it reaches this cost.",
        default: "2.0",
        value: "2.0",
        source: "default",
        options: [],
        ...overrides,
    };
}

function roles(critic: string): SettingsView["roles"] {
    return {
        architect: { chain: ["openai:gpt-5.5"], custom: false },
        research: { chain: ["openai:gpt-5.5"], custom: false },
        critic: { chain: [critic], custom: false },
        fast_worker: { chain: ["openai:gpt-5.5"], custom: false },
        triage: { chain: ["openai:gpt-5.5"], custom: false },
    };
}

export const DEFAULT_ROLES = roles("openai:gpt-5.5-critic");

export function configuredSettings(completedAt: string): SettingsView {
    return {
        settings: [],
        secrets: [],
        issues: [],
        models: [],
        roles: roles("openai:critic"),
        providers: providers({
            openai: { key: true, needs_key: true },
            openrouter: { key: false, needs_key: true },
        }),
        workspace: { path: "/w", exists: true },
        ready: true,
        onboarding: { completed: true, completed_at: completedAt },
    };
}

export function view(overrides: Partial<SettingsView> = {}): SettingsView {
    return {
        settings: [
            field({
                name: "OPENAI_MODEL",
                group: "models",
                label: "Worker model",
                kind: "text",
                value: "gpt-5.5",
            }),
            field({
                name: "AEHUB_CHECKER_MODEL",
                group: "models",
                label: "Critic model",
                kind: "text",
                value: "",
            }),
            field({
                name: "AEHUB_MODEL_ROLES",
                group: "models",
                label: "Role routing",
                kind: "roles",
                value: "",
            }),
            field({
                name: "AEHUB_FORCE_ROLE",
                group: "models",
                label: "Forced role",
                kind: "choice",
                default: "",
                value: "",
                options: ["architect", "research", "fast_worker", "triage"],
            }),
            field({
                name: "AEHUB_MODEL_PRICES",
                group: "prices",
                label: "Model prices",
                kind: "prices",
                value: "",
            }),
            field({ name: "AEHUB_MONTHLY_BUDGET", label: "Monthly budget (USD)", value: "30.0" }),
            field(),
            field({
                name: "AEHUB_BUDGET_WARNING_RATIO",
                label: "Budget warning threshold",
                kind: "ratio",
                value: "0.8",
            }),
            field({
                name: "AEHUB_MODEL_EFFORT",
                group: "models",
                label: "Model effort",
                kind: "choice",
                default: "",
                value: "",
                options: ["auto", "low", "medium", "high", "xhigh", "max"],
            }),
            field({
                name: "AEHUB_TERSE_STYLE",
                group: "engine",
                label: "Terse style",
                kind: "choice",
                default: "on",
                value: "on",
                options: ["on", "off"],
            }),
            field({
                name: "AEHUB_RUN_TIMEOUT_SECONDS",
                label: "Run timeout",
                value: "900",
                default: "900",
            }),
            field({
                name: "AEHUB_BREAKER_THRESHOLD",
                group: "engine",
                label: "Failures",
                kind: "integer",
                value: "3",
                default: "3",
            }),
        ],
        secrets: [
            {
                name: "OPENAI_API_KEY",
                label: "OpenAI API key",
                used_for: "models with the openai provider",
                configured: true,
            },
            {
                name: "OPENROUTER_API_KEY",
                label: "OpenRouter API key",
                used_for: "models with the openrouter provider",
                configured: false,
            },
        ],
        issues: [],
        models: [{ model: "gpt-5.5", providers: ["openai"], roles: ["architect"], priced: false }],
        roles: DEFAULT_ROLES,
        providers: providers({
            openai: { key: true, needs_key: true },
            openrouter: { key: false, needs_key: true },
            local: { key: false, needs_key: false, base_url: "http://localhost:11434/v1" },
        }),
        workspace: { path: "/app/workspace", exists: true },
        ready: true,
        onboarding: { completed: false, completed_at: null },
        ...overrides,
    };
}

export const CATALOG = {
    "GET /api/settings/provider-models/openai": () => ({
        body: { provider: "openai", models: [] },
    }),
    "GET /api/settings/provider-models/openrouter": () => ({
        body: {
            provider: "openrouter",
            models: [
                {
                    id: "anthropic/claude-sonnet-5.5",
                    name: "Claude Sonnet 5.5",
                    context: 200000,
                    price: { input: 3, output: 15 },
                },
            ],
        },
    }),
    "GET /api/settings/provider-models/local": () => ({
        status: 503,
        body: { detail: "not reachable" },
    }),
    "GET /api/desktop": () => ({ body: { desktop: false, keyring: false } }),
};
