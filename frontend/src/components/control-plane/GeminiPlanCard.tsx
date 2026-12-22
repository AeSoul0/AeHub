/**
 * @file frontend/src/components/control-plane/GeminiPlanCard.tsx
 * @description Provider-owned browser access and plan status in AI subscriptions.
 */
"use client";

import CliPlanCard from "@/components/control-plane/CliPlanCard";
import { getJson, postJson } from "@/lib/api/client";
import type { Schemas } from "@/lib/api/types";
import { catalog, useLanguage } from "@/lib/i18n";

export type GeminiPlanStatus = Schemas["GeminiPlanStatus"];
const provider = {
    read: (refresh: boolean) =>
        refresh
            ? getJson<GeminiPlanStatus>("/api/models/gemini-plan?refresh=true")
            : getJson<GeminiPlanStatus>("/api/models/gemini-plan"),
    signIn: () => postJson<Schemas["GeminiPlanLogin"]>("/api/models/gemini-plan/login", {}),
};

const TEXT = catalog("GeminiPlanCard.TEXT", {
    en: {
        title: "Gemini plan (Antigravity)",
        help: "Sign in with your Google account in the browser through Antigravity. Then assign models to your roles.",
        checking: "Checking Antigravity\u2026",
        missing: "The Antigravity CLI (agy) is not installed on this computer.",
        install: "How to install it",
        installed: (version: string) =>
            `Antigravity ${version} is installed, but has no sign-in cached to answer with.`,
        connected: (version: string) => `Using Gemini plan \u00b7 Antigravity ${version}`,
        error: (code: string) => `Antigravity did not answer (${code}).`,
        signIn: "Continue with Google",
        recheck: "Check again",
        opened: "Complete the sign-in process in the browser. The plan status updates automatically.",
        typeIt: "If the browser does not open, run this on the computer hosting the provider.",
        copy: "Copy",
        copied: "Copied",
        limitsHelp:
            "Antigravity reports the remaining quota for each model group in Limits. Models in the same group share their quota.",
        manage: "Manage usage",
        failed: "Not done:",
    },
    it: {
        title: "Piano Gemini (Antigravity)",
        help: "Accedi con il tuo account Google nel browser tramite Antigravity. Poi assegna i modelli ai ruoli.",
        checking: "Controllo Antigravity\u2026",
        missing: "La CLI di Antigravity (agy) non \u00e8 installata su questo computer.",
        install: "Come installarla",
        installed: (version: string) =>
            `Antigravity ${version} \u00e8 installata, ma non ha un accesso memorizzato per rispondere.`,
        connected: (version: string) => `Piano Gemini in uso \u00b7 Antigravity ${version}`,
        error: (code: string) => `Antigravity non ha risposto (${code}).`,
        signIn: "Continua con Google",
        recheck: "Ricontrolla",
        opened: "Completa l'accesso nel browser. Lo stato del piano si aggiorna automaticamente.",
        typeIt: "Se il browser non si apre, esegui il comando sul computer del provider.",
        copy: "Copia",
        copied: "Copiato",
        limitsHelp:
            "Antigravity riporta in Limiti la quota residua per gruppo. I modelli dello stesso gruppo condividono la quota.",
        manage: "Gestisci l'uso",
        failed: "Non fatto:",
    },
});

export default function GeminiPlanCard({ onChange }: { onChange?: () => void }) {
    const lang = useLanguage();
    const t = TEXT[lang];
    return <CliPlanCard provider={provider} text={t} onChange={onChange} />;
}
