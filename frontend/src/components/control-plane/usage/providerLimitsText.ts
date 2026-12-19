/**
 * @file frontend/src/components/control-plane/usage/providerLimitsText.ts
 * @description Names, remaining credit and reset times for the two views of provider limits.
 */
import { catalog } from "@/lib/i18n";

function windowLabel(fiveHours: string, week: string, rates: Record<string, string>) {
    return (name: string, minutes: number | null) => {
        if (minutes === 300) return fiveHours;
        if (minutes === 10080) return week;
        if (minutes) return `${Math.round(minutes / 60)} h`;
        return Object.hasOwn(rates, name) ? rates[name] : name;
    };
}

function resetDelay(seconds: number, day: string) {
    if (seconds < 3600) return `${Math.max(1, Math.round(seconds / 60))} min`;
    if (seconds >= 86400) return `${Math.round(seconds / 86400)} ${day}`;
    return `${Math.max(1, Math.round(seconds / 3600))} h`;
}

export const LIMIT_TEXT = catalog("ProviderLimitsCard.TEXT", {
    en: {
        title: "Limits per provider",
        help: "What is left of each provider you use, from each provider's official endpoint. When a provider does not tell apps, it says so: check its own site.",
        none: "No provider in use yet: add a key, or connect a ChatGPT, Claude, Gemini or Mistral plan.",
        refresh: "Check again",
        kind: { plan: "Subscription", credit: "API key" },
        state: {
            ok: "ok",
            unavailable: "not available",
            offline: "offline",
            unauthorized: "key refused",
            signed_out: "signed out",
            limited: "limit reached",
            unexpected: "unexpected answer",
        },
        reason: {
            no_official_endpoint:
                "OpenAI gives apps no endpoint for the five-hour and weekly limits: they appear here only when OpenAI's answers carry them. ChatGPT's usage page always has them.",
            vibe_no_key: "Complete setup in Vibe.",
            vibe_limited: "Vibe reported a usage limit.",
            vibe_windows_unreported: "See the allowance in Mistral’s usage dashboard.",
            gemini_plan_signed_out: "Connect Antigravity to check the plan.",
            gemini_plan_limited: "Antigravity reported a quota limit.",
            gemini_plan_unreported: "The Antigravity CLI returned no quota windows.",
            no_balance_endpoint: "This provider has no official endpoint for the credit left.",
            no_key_limit:
                "This key has no spending limit: the account's credit needs a management key, which ÆHub does not keep.",
            plan_use_not_allowed: "Plan use was not allowed: continue with ChatGPT again.",
            offline: "Not reachable now: checked again later.",
            unauthorized: "The key was refused or has expired: change it under Keys.",
            signed_out: "OpenAI ended the sign-in: continue with ChatGPT again.",
            limited: "The plan refused a request: runs moved to the next model.",
            unexpected: "The provider answered in a way ÆHub cannot read.",
            claude_windows_unreported:
                "Anthropic gives apps no endpoint for the plan's usage: the five-hour and weekly windows appear here once Claude Code reports them during a run. Claude's usage page always has them.",
            claude_signed_out:
                "Claude Code is no longer signed in: sign in again under Claude plan.",
            claude_limited:
                "The Claude plan's limit was reached: runs moved to the next model until it resets.",
        },
        apiRates: "Rate limits reported in API responses",
        window: windowLabel("5 hours", "Week", {
            requests: "Requests per minute",
            tokens: "Tokens per minute",
            "input-tokens": "Input tokens per minute",
            "output-tokens": "Output tokens per minute",
        }),
        used: (percent: number) => `${Math.round(percent)}% left`,
        left: (remaining: string, limit: string) => `${remaining} of ${limit} left`,
        resetsIn: (seconds: number) => `resets in ${resetDelay(seconds, "d")}`,
        resetsAt: (at: string) => `resets at ${at}`,
        credit: (remaining: string, limit: string) => `${remaining} left of ${limit}`,
        creditUsed: (used: string) => `${used} used`,
        creditMonth: (used: string) => `${used} this month`,
        checkedAt: (at: string) => `as of ${at}`,
        manage: "Manage usage",
        failed: "Not loaded:",
    },
    it: {
        title: "Limiti per provider",
        help: "Quanto resta di ogni provider che usi, dall'endpoint ufficiale di ciascuno. Quando un provider non lo dice alle app, lo trovi scritto: controlla il suo sito.",
        none: "Nessun provider in uso: aggiungi una chiave, o collega un piano ChatGPT, Claude, Gemini o Mistral.",
        refresh: "Controlla di nuovo",
        kind: { plan: "Abbonamento", credit: "Chiave API" },
        state: {
            ok: "ok",
            unavailable: "non disponibile",
            offline: "offline",
            unauthorized: "chiave rifiutata",
            signed_out: "accesso chiuso",
            limited: "limite raggiunto",
            unexpected: "risposta inattesa",
        },
        reason: {
            no_official_endpoint:
                "OpenAI non dà alle app un endpoint per i limiti di cinque ore e settimanali: compaiono qui solo quando le risposte di OpenAI li riportano. La pagina d'uso di ChatGPT li ha sempre.",
            vibe_no_key: "Completa la configurazione in Vibe.",
            vibe_limited: "Vibe ha segnalato un limite.",
            vibe_windows_unreported: "Controlla il residuo nella pagina di utilizzo di Mistral.",
            gemini_plan_signed_out: "Collega Antigravity per leggere il piano.",
            gemini_plan_limited: "Antigravity ha segnalato un limite.",
            gemini_plan_unreported: "La CLI Antigravity non ha restituito le finestre di quota.",
            no_balance_endpoint:
                "Questo provider non ha un endpoint ufficiale per il credito residuo.",
            no_key_limit:
                "Questa chiave non ha un limite di spesa: il credito dell'account richiede una chiave di gestione, che ÆHub non tiene.",
            plan_use_not_allowed:
                "L'uso del piano non è stato consentito: continua di nuovo con ChatGPT.",
            offline: "Non raggiungibile ora: riprova più tardi.",
            unauthorized: "La chiave è stata rifiutata o è scaduta: cambiala in Chiavi.",
            signed_out: "OpenAI ha chiuso l'accesso: continua di nuovo con ChatGPT.",
            limited:
                "Il piano ha rifiutato una richiesta: le run sono passate al modello successivo.",
            unexpected: "Il provider ha risposto in un modo che ÆHub non sa leggere.",
            claude_windows_unreported:
                "Anthropic non dà alle app un endpoint per l'uso del piano: le finestre di cinque ore e settimanali compaiono qui quando Claude Code le riporta durante una run. La pagina d'uso di Claude le ha sempre.",
            claude_signed_out: "Claude Code non ha più l'accesso: rifallo in Piano Claude.",
            claude_limited:
                "Il limite del piano Claude è stato raggiunto: le run passano al modello successivo finché non si azzera.",
        },
        apiRates: "Limiti di frequenza riportati nelle risposte API",
        window: windowLabel("5 ore", "Settimana", {
            requests: "Richieste al minuto",
            tokens: "Token al minuto",
            "input-tokens": "Token in ingresso al minuto",
            "output-tokens": "Token in uscita al minuto",
        }),
        used: (percent: number) => `${Math.round(percent)}% residuo`,
        left: (remaining: string, limit: string) => `restano ${remaining} su ${limit}`,
        resetsIn: (seconds: number) => `si azzera tra ${resetDelay(seconds, "g")}`,
        resetsAt: (at: string) => `si azzera alle ${at}`,
        credit: (remaining: string, limit: string) => `restano ${remaining} su ${limit}`,
        creditUsed: (used: string) => `${used} usati`,
        creditMonth: (used: string) => `${used} questo mese`,
        checkedAt: (at: string) => `aggiornato alle ${at}`,
        manage: "Gestisci l'uso",
        failed: "Non caricato:",
    },
});
