/**
 * @file frontend/src/components/control-plane/ClaudeCodeCard.tsx
 * @description Provider-owned browser access and plan status in AI subscriptions.
 */
"use client";

import CliPlanCard from "@/components/control-plane/CliPlanCard";
import PlanLimits from "@/components/control-plane/PlanLimits";
import { getJson, postJson } from "@/lib/api/client";
import type { Schemas } from "@/lib/api/types";
import { catalog, useLanguage } from "@/lib/i18n";

export type ClaudeCodeStatus = Schemas["ClaudeCodeStatus"];
const provider = {
    read: (refresh: boolean) =>
        refresh
            ? getJson<ClaudeCodeStatus>("/api/models/claude-code?refresh=true")
            : getJson<ClaudeCodeStatus>("/api/models/claude-code"),
    signIn: () => postJson<Schemas["ClaudeCodeLogin"]>("/api/models/claude-code/login", {}),
};

const TEXT = catalog("ClaudeCodeCard.TEXT", {
    en: {
        title: "Claude plan (Claude Code)",
        help: "Sign in with your Claude account in the browser through Claude Code. Then assign models to your roles.",
        checking: "Checking Claude Code…",
        missing: "Claude Code is not installed on this computer.",
        install: "How to install it",
        installed: (version: string) =>
            `Claude Code ${version} is installed, but not signed in with a Claude plan.`,
        otherMethod: (method: string) =>
            `Claude Code is signed in with ${method}, which is billed per token: sign in with your Claude plan to use it here.`,
        connected: (version: string) => `Using Claude plan · Claude Code ${version}`,
        error: (code: string) => `Claude Code did not answer (${code}).`,
        signIn: "Continue with Claude",
        recheck: "Check again",
        opened: "Complete the sign-in process in the browser. The plan status updates automatically.",
        typeIt: "If the browser does not open, run this on the computer hosting the provider.",
        copy: "Copy",
        copied: "Copied",
        limits: "Limits",
        limitsHelp:
            "The plan's five-hour and weekly limits apply, shared with your other Claude apps. Anthropic gives apps no way to read what is left: the windows appear here once Claude Code reports them during a run.",
        limit: {
            limit: (at: string) =>
                `Plan limit reached at ${at}: runs moved to the next model of each chain.`,
            signed_out: (at: string) =>
                `At ${at} Claude Code was no longer signed in: sign in again.`,
            error: (at: string) =>
                `At ${at} Claude Code could not answer a turn: runs moved to the next model.`,
            not_installed: (at: string) => `At ${at} Claude Code was not found on this computer.`,
        },
        window: (minutes: number | null): string =>
            minutes === 300 ? "5 hours" : minutes === 10080 ? "Week" : "Window",
        used: (percent: number) => `${Math.round(percent)}% used`,
        resets: (seconds: number) =>
            seconds >= 86400
                ? `resets in ${Math.round(seconds / 86400)} d`
                : `resets in ${Math.max(1, Math.round(seconds / 3600))} h`,
        reportedAt: (at: string) => `as reported at ${at}`,
        manage: "Manage usage",
        failed: "Not done:",
    },
    it: {
        title: "Piano Claude (Claude Code)",
        help: "Accedi con il tuo account Claude nel browser tramite Claude Code. Poi assegna i modelli ai ruoli.",
        checking: "Controllo Claude Code…",
        missing: "Claude Code non è installato su questo computer.",
        install: "Come installarlo",
        installed: (version: string) =>
            `Claude Code ${version} è installato, ma non ha fatto l'accesso con un piano Claude.`,
        otherMethod: (method: string) =>
            `Claude Code ha fatto l'accesso con ${method}, che si paga a token: accedi con il tuo piano Claude per usarlo qui.`,
        connected: (version: string) => `Piano Claude in uso · Claude Code ${version}`,
        error: (code: string) => `Claude Code non ha risposto (${code}).`,
        signIn: "Continua con Claude",
        recheck: "Ricontrolla",
        opened: "Completa l'accesso nel browser. Lo stato del piano si aggiorna automaticamente.",
        typeIt: "Se il browser non si apre, esegui il comando sul computer del provider.",
        copy: "Copia",
        copied: "Copiato",
        limits: "Limiti",
        limitsHelp:
            "Valgono i limiti di cinque ore e settimanali del piano, condivisi con le altre app Claude. Anthropic non dà alle app un modo di leggere quanto resta: le finestre compaiono qui quando Claude Code le riporta durante una run.",
        limit: {
            limit: (at: string) =>
                `Limite del piano raggiunto alle ${at}: le run sono passate al modello successivo di ogni catena.`,
            signed_out: (at: string) =>
                `Alle ${at} Claude Code non aveva più l'accesso: accedi di nuovo.`,
            error: (at: string) =>
                `Alle ${at} Claude Code non ha saputo rispondere a un turno: le run sono passate al modello successivo.`,
            not_installed: (at: string) => `Alle ${at} Claude Code non era su questo computer.`,
        },
        window: (minutes: number | null): string =>
            minutes === 300 ? "5 ore" : minutes === 10080 ? "Settimana" : "Finestra",
        used: (percent: number) => `${Math.round(percent)}% usato`,
        resets: (seconds: number) =>
            seconds >= 86400
                ? `si azzera tra ${Math.round(seconds / 86400)} g`
                : `si azzera tra ${Math.max(1, Math.round(seconds / 3600))} h`,
        reportedAt: (at: string) => `come riportato alle ${at}`,
        manage: "Gestisci l'uso",
        failed: "Non fatto:",
    },
});

export default function ClaudeCodeCard({ onChange }: { onChange?: () => void }) {
    const lang = useLanguage();
    const t = TEXT[lang];
    return (
        <CliPlanCard
            provider={provider}
            text={t}
            onChange={onChange}
            renderLimits={(status, manage) => (
                <PlanLimits
                    provider="claude-code"
                    status={status}
                    lang={lang}
                    text={t}
                    manage={manage}
                />
            )}
        />
    );
}
