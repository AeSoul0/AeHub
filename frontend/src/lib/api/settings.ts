/**
 * @file frontend/src/lib/api/settings.ts
 * @description Settings and first-run setup (M12): types and a hook over
 * GET/PUT /api/settings and POST /api/settings/onboarding.
 *
 * Secrets never come through here: the API only says whether each one is
 * set. They live in the OS keyring, managed by `python scripts/aehub.py`
 * (or typed once in the desktop app, PUT /api/desktop/secrets).
 */
"use client";

import { useCallback, useEffect, useState } from "react";

import { ApiError, deleteJson, getJson, postJson, putJson } from "@/lib/api/client";
import type { paths } from "@/lib/api/gen/schema";
import type { Schemas } from "@/lib/api/types";
import { errorMessage } from "@/lib/errors";
import { useJsonView } from "@/lib/api/useJsonView";

/** Start editing from each newly loaded settings snapshot, including after a save.
 * Memoize the snapshot so typing in the form does not reset local edits. */
export function useSettingsForm<T extends object>(saved: T | null) {
    const [form, setForm] = useState<T | null>(null);
    useEffect(() => {
        if (!saved) return;
        const reset = setTimeout(() => setForm(saved), 0);
        return () => clearTimeout(reset);
    }, [saved]);
    return [form, setForm] as const;
}

export type SettingGroup = Schemas["SettingField"]["group"];
export type SettingKind = Schemas["SettingField"]["kind"];
export type SettingSource = Schemas["SettingField"]["source"];
export type Severity = Schemas["ConfigIssue"]["severity"];

export type SettingField = Schemas["SettingField"];

export type SecretStatus = Schemas["SecretStatus"];

/** message is English, for the log; the pages show issueText(issue). */
export type ConfigIssue = Schemas["ConfigIssue"];

export type RoutedModel = Schemas["RoutedModel"];

export type RoleName = keyof Schemas["RoleChains"];
export type ProviderName = keyof Schemas["ProviderStates"];

const cliPlanRoutes = {
    "claude-code": { status: "/api/models/claude-code", login: "/api/models/claude-code/login" },
    "gemini-plan": { status: "/api/models/gemini-plan", login: "/api/models/gemini-plan/login" },
    vibe: { status: "/api/models/vibe", login: "/api/models/vibe/login" },
} as const;

type CliPlanRoutes = typeof cliPlanRoutes;

export function cliPlanApi<Plan extends keyof CliPlanRoutes>(plan: Plan) {
    type Status =
        paths[CliPlanRoutes[Plan]["status"]]["get"]["responses"][200]["content"]["application/json"];
    type Login =
        paths[CliPlanRoutes[Plan]["login"]]["post"]["responses"][200]["content"]["application/json"];
    const { status, login } = cliPlanRoutes[plan];
    return {
        read: (refresh: boolean) =>
            getJson<Status>(status, refresh ? { params: { refresh } } : undefined),
        signIn: () => postJson<Login>(login, {}),
        // Stops ÆHub from using the plan; the provider's program stays signed in.
        disconnect: () => deleteJson<{ disconnected: boolean }>(status),
    };
}

/** A role's chain as the engine uses it now; custom when set in AEHUB_MODEL_ROLES. */
export type RoleChain = Schemas["RoleChain"];

export type ProviderState = Schemas["ProviderState"] & { base_url?: string };

/** One model a provider offers (GET /api/settings/provider-models/{provider}). */
export type ProviderModel = Schemas["ProviderModel"];

export type SettingsView = Schemas["SettingsView"];

/** Setting name -> new value; null goes back to the environment or default. */
export type SettingChanges = Record<string, string | null>;

export interface SaveOutcome {
    ok: boolean;
    message?: string;
    errors: Record<string, string>;
}

function failure(err: unknown): SaveOutcome {
    if (err instanceof ApiError) {
        return { ok: false, message: err.message, errors: err.errors };
    }
    return { ok: false, message: errorMessage(err), errors: {} };
}

export function useSettings() {
    const { view, setView, error, refresh: load } = useJsonView<SettingsView>("/api/settings");
    const refresh = useCallback(async () => {
        await load();
    }, [load]);

    const save = useCallback(
        async (values: SettingChanges, confirmMcpDowngrade = false): Promise<SaveOutcome> => {
            try {
                const body = confirmMcpDowngrade
                    ? { values, confirm_mcp_downgrade: true }
                    : { values };
                setView(await putJson<SettingsView>("/api/settings", body));
                return { ok: true, errors: {} };
            } catch (err) {
                return failure(err);
            }
        },
        [setView]
    );

    const finishOnboarding = useCallback(async (): Promise<SaveOutcome> => {
        try {
            setView(await postJson<SettingsView>("/api/settings/onboarding", {}));
            return { ok: true, errors: {} };
        } catch (err) {
            return failure(err);
        }
    }, [setView]);

    return { view, error, refresh, save, finishOnboarding };
}

/** Build AEHUB_MODEL_PRICES from the current JSON plus edited rows. */
export function mergePrices(
    current: string,
    rows: Record<string, { input: string; output: string }>
): string {
    let table: Record<string, { input: number; output: number }> = {};

    try {
        const parsed = current.trim() ? JSON.parse(current) : {};
        if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
            table = parsed;
        }
    } catch {
        // Invalid JSON is replaced by the rows; the backend validates anyway.
    }

    for (const [model, price] of Object.entries(rows)) {
        if (price.input.trim() === "" && price.output.trim() === "") {
            delete table[model];
            continue;
        }
        table[model] = { input: Number(price.input), output: Number(price.output) };
    }

    return JSON.stringify(table);
}

/**
 * The models each provider offers (F4), loaded once per page: a list, or
 * the reason it is missing (no key, server off). Suggestions only.
 */
export function useProviderModels(providers: ProviderName[]) {
    const [models, setModels] = useState<Partial<Record<ProviderName, ProviderModel[]>>>({});
    const [missing, setMissing] = useState<Partial<Record<ProviderName, string>>>({});
    const wanted = providers.join(",");

    useEffect(() => {
        let active = true;
        for (const provider of wanted.split(",").filter(Boolean) as ProviderName[]) {
            getJson<Schemas["ProviderModels"]>(`/api/settings/provider-models/${provider}`)
                .then(
                    (result) =>
                        active &&
                        setModels((current) => ({ ...current, [provider]: result.models }))
                )
                .catch(
                    (err: unknown) =>
                        active &&
                        setMissing((current) => ({
                            ...current,
                            [provider]: errorMessage(err),
                        }))
                );
        }
        return () => {
            active = false;
        };
    }, [wanted]);

    return { models, missing };
}
