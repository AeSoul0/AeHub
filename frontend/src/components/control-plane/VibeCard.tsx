/**
 * @file frontend/src/components/control-plane/VibeCard.tsx
 * @description Provider-owned browser access and plan status in AI subscriptions.
 */
"use client";

import CliPlanCard from "@/components/control-plane/CliPlanCard";
import { cliPlanApi } from "@/lib/api/settings";
import type { Schemas } from "@/lib/api/types";
import { catalog, useLanguage } from "@/lib/i18n";

export type VibeStatus = Schemas["VibeStatus"];
const provider = cliPlanApi("vibe");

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
        opened: "Complete the sign-in process in the browser. The plan status updates automatically. If Vibe shows its setup wizard, select Launch browser.",
        limitsHelp:
            "Check the remaining allowance and pay-as-you-go settings in your Mistral dashboard.",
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
        opened: "Completa l'accesso nel browser. Lo stato del piano si aggiorna automaticamente. Se Vibe mostra la configurazione guidata, scegli Launch browser.",
        limitsHelp:
            "Controlla la quota residua e le impostazioni del consumo a pagamento nel pannello Mistral.",
    },
});

export default function VibeCard({ onChange }: { onChange?: () => void }) {
    const lang = useLanguage();
    const t = TEXT[lang];
    return <CliPlanCard provider={provider} text={t} onChange={onChange} />;
}
