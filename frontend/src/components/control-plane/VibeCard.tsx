/**
 * @file frontend/src/components/control-plane/VibeCard.tsx
 * @description Provider-owned browser access and plan status in AI subscriptions.
 */
"use client";

import CliPlanCard from "@/components/control-plane/CliPlanCard";
import { getJson, postJson } from "@/lib/api/client";
import type { Schemas } from "@/lib/api/types";
import { catalog, useLanguage } from "@/lib/i18n";

export type VibeStatus = Schemas["VibeStatus"];
const provider = {
    read: (refresh: boolean) =>
        refresh
            ? getJson<VibeStatus>("/api/models/vibe?refresh=true")
            : getJson<VibeStatus>("/api/models/vibe"),
    signIn: () => postJson<Schemas["VibeLogin"]>("/api/models/vibe/login", {}),
};

const TEXT = catalog("VibeCard.TEXT", {
    en: {
        title: "Mistral plan (Vibe)",
        help: "Sign in with your Mistral account in the browser through Vibe. Then assign models to your roles.",
        checking: "Checking Vibe…",
        missing: "Vibe is not installed on this computer.",
        install: "How to install it",
        installed: (version: string) => `Vibe ${version} is installed. Sign in with Mistral.`,
        connected: (version: string) => `Vibe is configured · ${version}`,
        error: (code: string) => `Vibe did not answer (${code}).`,
        signIn: "Continue with Mistral",
        recheck: "Check again",
        opened: "Complete the sign-in process in the browser. The plan status updates automatically. If Vibe shows its setup wizard, select Launch browser.",
        typeIt: "If the browser does not open, run this on the computer hosting the provider.",
        copy: "Copy",
        copied: "Copied",
        limitsHelp:
            "Check the remaining allowance and pay-as-you-go settings in your Mistral dashboard.",
        manage: "Manage usage",
        failed: "Not done:",
    },
    it: {
        title: "Piano Mistral (Vibe)",
        help: "Accedi con il tuo account Mistral nel browser tramite Vibe. Poi assegna i modelli ai ruoli.",
        checking: "Controllo Vibe…",
        missing: "Vibe non è installato su questo computer.",
        install: "Come installarlo",
        installed: (version: string) => `Vibe ${version} è installato. Accedi con Mistral.`,
        connected: (version: string) => `Vibe configurato · ${version}`,
        error: (code: string) => `Vibe non ha risposto (${code}).`,
        signIn: "Continua con Mistral",
        recheck: "Ricontrolla",
        opened: "Completa l'accesso nel browser. Lo stato del piano si aggiorna automaticamente. Se Vibe mostra la configurazione guidata, scegli Launch browser.",
        typeIt: "Se il browser non si apre, esegui il comando sul computer del provider.",
        copy: "Copia",
        copied: "Copiato",
        limitsHelp:
            "Controlla la quota residua e le impostazioni del consumo a pagamento nel pannello Mistral.",
        manage: "Gestisci l'uso",
        failed: "Non fatto:",
    },
});

export default function VibeCard({ onChange }: { onChange?: () => void }) {
    const lang = useLanguage();
    const t = TEXT[lang];
    return <CliPlanCard provider={provider} text={t} onChange={onChange} />;
}
