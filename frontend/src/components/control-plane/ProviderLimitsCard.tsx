/**
 * @file frontend/src/components/control-plane/ProviderLimitsCard.tsx
 * @description What is left of each model provider in use (ADR-099), on
 * USAGE and in the Nucleo: the ChatGPT plan's five-hour and weekly windows, OpenRouter's
 * key credit, Anthropic's rate limits, or "not available" when the
 * provider has no official way to tell an app. Never a guessed number.
 *
 * The backend asks only official endpoints, with the keys in the keyring;
 * "Check again" asks them again instead of the minute-old answer.
 */
"use client";

import { useCallback, useEffect, useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import providerStyles from "./providers.module.css";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import { getJson } from "@/lib/api/client";
import type { Schemas } from "@/lib/api/types";
import { catalog, useLanguage } from "@/lib/i18n";
import { PROVIDER_LABELS } from "@/lib/nucleo/models";
import { errorMessage } from "@/lib/errors";

export type ProviderLimits = Schemas["ProviderLimits"];
type Limit = ProviderLimits["providers"][number];
type LimitWindow = Limit["windows"][number];

const TEXT = catalog("ProviderLimitsCard.TEXT", {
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
        window: (name: string, minutes: number | null) =>
            minutes === 300
                ? "5 hours"
                : minutes === 10080
                  ? "Week"
                  : minutes
                    ? `${Math.round(minutes / 60)} h`
                    : name === "requests"
                      ? "Requests per minute"
                      : name === "tokens"
                        ? "Tokens per minute"
                        : name === "input-tokens"
                          ? "Input tokens per minute"
                          : name === "output-tokens"
                            ? "Output tokens per minute"
                            : name,
        used: (percent: number) => `${Math.round(percent)}% left`,
        left: (remaining: string, limit: string) => `${remaining} of ${limit} left`,
        resetsIn: (seconds: number) =>
            seconds < 3600
                ? `resets in ${Math.max(1, Math.round(seconds / 60))} min`
                : seconds >= 86400
                  ? `resets in ${Math.round(seconds / 86400)} d`
                  : `resets in ${Math.max(1, Math.round(seconds / 3600))} h`,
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
        window: (name: string, minutes: number | null) =>
            minutes === 300
                ? "5 ore"
                : minutes === 10080
                  ? "Settimana"
                  : minutes
                    ? `${Math.round(minutes / 60)} h`
                    : name === "requests"
                      ? "Richieste al minuto"
                      : name === "tokens"
                        ? "Token al minuto"
                        : name === "input-tokens"
                          ? "Token in ingresso al minuto"
                          : name === "output-tokens"
                            ? "Token in uscita al minuto"
                            : name,
        used: (percent: number) => `${Math.round(percent)}% residuo`,
        left: (remaining: string, limit: string) => `restano ${remaining} su ${limit}`,
        resetsIn: (seconds: number) =>
            seconds < 3600
                ? `si azzera tra ${Math.max(1, Math.round(seconds / 60))} min`
                : seconds >= 86400
                  ? `si azzera tra ${Math.round(seconds / 86400)} g`
                  : `si azzera tra ${Math.max(1, Math.round(seconds / 3600))} h`,
        resetsAt: (at: string) => `si azzera alle ${at}`,
        credit: (remaining: string, limit: string) => `restano ${remaining} su ${limit}`,
        creditUsed: (used: string) => `${used} usati`,
        creditMonth: (used: string) => `${used} questo mese`,
        checkedAt: (at: string) => `aggiornato alle ${at}`,
        manage: "Gestisci l'uso",
        failed: "Non caricato:",
    },
});

const TONE: Record<string, string> = {
    ok: "ok",
    unavailable: "",
    offline: "warn",
    limited: "warn",
    unexpected: "warn",
    unauthorized: "bad",
    signed_out: "bad",
};

function clock(at: number | string, lang: string): string {
    const date = typeof at === "number" ? new Date(at * 1000) : new Date(at);
    return Number.isNaN(date.getTime())
        ? ""
        : date.toLocaleTimeString(lang, { hour: "2-digit", minute: "2-digit" });
}

function money(value: number, currency: string, lang: string): string {
    return new Intl.NumberFormat(lang, { style: "currency", currency }).format(value);
}

function count(value: number, lang: string): string {
    return new Intl.NumberFormat(lang).format(value);
}

function WindowLine({
    window,
    lang,
    named,
}: {
    window: LimitWindow;
    lang: "en" | "it";
    named: boolean;
}) {
    const t = TEXT[lang];
    const windowName =
        named || window.model ? window.name : t.window(window.name, window.window_minutes);
    const label = window.model ? `${window.model} · ${windowName}` : windowName;
    const percent =
        window.used_percent == null ? null : Math.min(100, Math.max(0, 100 - window.used_percent));
    const parts = [label];
    if (window.remaining != null && window.limit != null) {
        parts.push(t.left(count(window.remaining, lang), count(window.limit, lang)));
    } else if (percent != null) {
        parts.push(t.used(percent));
    }
    if (window.resets_in_seconds != null) {
        parts.push(t.resetsIn(window.resets_in_seconds));
    } else if (window.resets_at && clock(window.resets_at, lang)) {
        parts.push(t.resetsAt(clock(window.resets_at, lang)));
    }
    return (
        <div className={styles.stack} style={{ gap: 4 }}>
            <span className={styles.muted}>{parts.join(" · ")}</span>
            {percent != null && (
                <progress max={100} value={percent} aria-label={`${label}: ${t.used(percent)}`} />
            )}
        </div>
    );
}

function reasonText(limit: Limit, lang: "en" | "it"): string {
    const reasons = TEXT[lang].reason as Record<string, string>;
    return reasons[limit.reason] ?? reasons[limit.state] ?? "";
}

export function ProviderLine({
    limit,
    lang,
    models,
}: {
    limit: Limit;
    lang: "en" | "it";
    models?: string[];
}) {
    const t = TEXT[lang];
    const name =
        (PROVIDER_LABELS[lang] as Record<string, string>)[limit.provider] ?? limit.provider;
    const state = (t.state as Record<string, string>)[limit.state] ?? limit.state;
    const balance = limit.balance;
    const reason = models ? "" : reasonText(limit, lang);
    const checked = limit.at == null ? "" : clock(limit.at, lang);
    return (
        <div className={providerStyles.details} aria-label={name} role="group">
            <div className={providerStyles.line}>
                <strong>{name}</strong>
                <Badge tone={TONE[limit.state]}>{state}</Badge>
            </div>
            <span className={styles.help}>
                {[limit.kind === "plan" ? t.kind.plan : t.kind.credit, ...(models ?? [])].join(
                    " · "
                )}
            </span>
            {balance && (
                <p className={styles.muted}>
                    {[
                        balance.remaining != null && balance.limit != null
                            ? t.credit(
                                  money(balance.remaining, balance.currency, lang),
                                  money(balance.limit, balance.currency, lang)
                              )
                            : null,
                        balance.used != null
                            ? t.creditUsed(money(balance.used, balance.currency, lang))
                            : null,
                        balance.used_month != null
                            ? t.creditMonth(money(balance.used_month, balance.currency, lang))
                            : null,
                    ]
                        .filter(Boolean)
                        .join(" · ")}
                </p>
            )}
            {limit.kind !== "plan" && limit.windows.length > 0 && (
                <span className={styles.help}>{t.apiRates}</span>
            )}
            {limit.windows.map((window) => (
                <WindowLine
                    key={`${window.model ?? ""}:${window.name}`}
                    window={window}
                    lang={lang}
                    named={limit.provider === "gemini_plan"}
                />
            ))}
            {reason && <p className={limit.state === "ok" ? styles.help : styles.warn}>{reason}</p>}
            {(checked || limit.manage_url) && (
                <p className={providerStyles.line}>
                    {checked && <span className={styles.help}>{t.checkedAt(checked)}</span>}
                    {limit.manage_url && (
                        <a
                            className={styles.link}
                            href={limit.manage_url}
                            target="_blank"
                            rel="noreferrer"
                        >
                            {t.manage}
                        </a>
                    )}
                </p>
            )}
        </div>
    );
}

export function readProviderLimits(refresh = false) {
    return refresh
        ? getJson<ProviderLimits>("/api/settings/provider-limits?refresh=true")
        : getJson<ProviderLimits>("/api/settings/provider-limits");
}

export default function ProviderLimitsCard({ revision = 0 }: { revision?: number }) {
    const lang = useLanguage();
    const t = TEXT[lang];
    const [limits, setLimits] = useState<Limit[] | null>(null);
    const [note, setNote] = useState("");
    const [busy, setBusy] = useState(false);

    const load = useCallback(
        async (refresh: boolean) => {
            setBusy(true);
            try {
                const answer = await readProviderLimits(refresh);
                setLimits(answer.providers);
                setNote("");
            } catch (error) {
                const text = errorMessage(error);
                setNote(`${TEXT[lang].failed} ${text}`);
            } finally {
                setBusy(false);
            }
        },
        [lang]
    );

    useEffect(() => {
        const first = setTimeout(
            () => void load(revision > 0 || window.location.hash === "#provider-limits"),
            0
        );
        return () => clearTimeout(first);
    }, [load, revision]);

    return (
        <Card as="section" id="provider-limits" aria-label={t.title}>
            <h2 className={styles.h2}>{t.title}</h2>
            <p className={styles.help}>{t.help}</p>
            {limits && limits.length === 0 && <p className={styles.muted}>{t.none}</p>}
            <div className={providerStyles.list}>
                {limits?.map((limit) => (
                    <ProviderLine key={limit.provider} limit={limit} lang={lang} />
                ))}
            </div>
            {note && (
                <p className={styles.warn} role="alert">
                    {note}
                </p>
            )}
            <div className={styles.row}>
                <Button disabled={busy} onClick={() => void load(true)}>
                    {t.refresh}
                </Button>
            </div>
        </Card>
    );
}
