/**
 * @file frontend/src/components/control-plane/ChatGPTPlanCard.tsx
 * @description The owner's ChatGPT plan as a model provider (ADR-092), on
 * SETTINGS: "Continue with ChatGPT", the connected account, the plan's
 * limits as far as OpenAI tells them, "Manage usage", Disconnect.
 *
 * Continue asks the backend for OpenAI's page and goes there; OpenAI comes
 * back to the backend on 127.0.0.1, which sends the browser here with
 * ?chatgpt=… The first time the plan is connected, a short dialog says that
 * eligible requests now use it (OpenAI's guidelines).
 *
 * OpenAI documents no way for an app to read what is left of the five-hour
 * and weekly limits: the card shows when the plan refused a request, the
 * usage windows only if an answer carried them, and always the link to
 * ChatGPT's own usage page.
 */
"use client";

import PlanLimits from "@/components/control-plane/PlanLimits";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import Dialog from "@/components/ui/Dialog";
import { deleteJson, getJson, postJson } from "@/lib/api/client";
import type { Schemas } from "@/lib/api/types";
import { catalog, useLanguage } from "@/lib/i18n";
import { useSignInReturn } from "@/lib/signInReturn";
import { errorMessage } from "@/lib/errors";

export type ChatGPTPlan = Schemas["ChatGPTPlan"];

const TEXT = catalog("ChatGPTPlanCard.TEXT", {
    en: {
        title: "ChatGPT plan",
        help: "Use your ChatGPT plan for the models instead of an API key: requests count toward your plan's limits, not toward a bill. Add chatgpt models to the roles below once connected.",
        continue: "Continue with ChatGPT",
        reconnect: "Allow plan use",
        noPlanUse:
            "Signed in, but plan use was not allowed: continue again and allow ÆHub to use your ChatGPT plan.",
        connected: (email: string) => `Using ChatGPT plan · ${email}`,
        connectedNoName: "Using ChatGPT plan",
        storage: {
            keyring: "token in the keyring",
            vault: "token in the encrypted vault",
            memory: "token kept until ÆHub restarts",
        },
        manage: "Manage usage",
        disconnect: "Disconnect",
        confirm: "Click again to disconnect",
        limits: "Limits",
        limitsHelp:
            "The plan's five-hour and weekly limits apply. OpenAI does not tell apps how much is left: ChatGPT's usage page does.",
        limit: {
            limit: (at: string) =>
                `Plan limit reached at ${at}: runs moved to the next model of each chain.`,
            not_eligible: (at: string) =>
                `At ${at} OpenAI said this account cannot use its plan in apps.`,
            unavailable: (at: string) =>
                `At ${at} plan use was unavailable for a moment: runs moved to the next model.`,
            signed_out: (at: string) => `At ${at} OpenAI ended the sign-in: continue again.`,
        },
        window: (minutes: number | null) =>
            minutes === 300
                ? "5 hours"
                : minutes === 10080
                  ? "Week"
                  : minutes
                    ? `${Math.round(minutes / 60)} h`
                    : "Window",
        used: (percent: number) => `${Math.round(percent)}% used`,
        resets: (seconds: number) =>
            seconds >= 86400
                ? `resets in ${Math.round(seconds / 86400)} d`
                : `resets in ${Math.max(1, Math.round(seconds / 3600))} h`,
        reportedAt: (at: string) => `as reported at ${at}`,
        welcomeTitle: "You're using your ChatGPT plan",
        welcome:
            "Eligible requests in ÆHub use your ChatGPT plan, within its limits. Manage usage in your ChatGPT settings.",
        gotIt: "Got it",
        back: {
            connected: "ChatGPT plan connected.",
            no_plan_usage: "Signed in to ChatGPT, but plan use was not allowed.",
            refused: "ChatGPT: the sign-in was not allowed.",
        },
        disconnected: "Disconnected.",
        disconnectedLocal:
            "Disconnected here. OpenAI did not confirm: you can also disconnect ÆHub in ChatGPT's settings.",
        failed: "Not done:",
    },
    it: {
        title: "Piano ChatGPT",
        help: "Usa il tuo piano ChatGPT per i modelli invece di una chiave API: le richieste contano sui limiti del piano, non su una fattura. Una volta collegato, aggiungi i modelli chatgpt ai ruoli qui sotto.",
        continue: "Continua con ChatGPT",
        reconnect: "Consenti l'uso del piano",
        noPlanUse:
            "Accesso fatto, ma l'uso del piano non è stato consentito: continua di nuovo e consenti a ÆHub di usare il tuo piano ChatGPT.",
        connected: (email: string) => `Piano ChatGPT in uso · ${email}`,
        connectedNoName: "Piano ChatGPT in uso",
        storage: {
            keyring: "token nel keyring",
            vault: "token nel vault cifrato",
            memory: "token tenuto finché ÆHub non riparte",
        },
        manage: "Gestisci l'uso",
        disconnect: "Scollega",
        confirm: "Clicca di nuovo per scollegare",
        limits: "Limiti",
        limitsHelp:
            "Valgono i limiti di cinque ore e settimanali del piano. OpenAI non dice alle app quanto resta: lo dice la pagina d'uso di ChatGPT.",
        limit: {
            limit: (at: string) =>
                `Limite del piano raggiunto alle ${at}: le run sono passate al modello successivo di ogni catena.`,
            not_eligible: (at: string) =>
                `Alle ${at} OpenAI ha detto che questo account non può usare il piano nelle app.`,
            unavailable: (at: string) =>
                `Alle ${at} l'uso del piano non era disponibile per un momento: le run sono passate al modello successivo.`,
            signed_out: (at: string) => `Alle ${at} OpenAI ha chiuso l'accesso: continua di nuovo.`,
        },
        window: (minutes: number | null) =>
            minutes === 300
                ? "5 ore"
                : minutes === 10080
                  ? "Settimana"
                  : minutes
                    ? `${Math.round(minutes / 60)} h`
                    : "Finestra",
        used: (percent: number) => `${Math.round(percent)}% usato`,
        resets: (seconds: number) =>
            seconds >= 86400
                ? `si azzera tra ${Math.round(seconds / 86400)} g`
                : `si azzera tra ${Math.max(1, Math.round(seconds / 3600))} h`,
        reportedAt: (at: string) => `come riportato alle ${at}`,
        welcomeTitle: "Stai usando il tuo piano ChatGPT",
        welcome:
            "Le richieste idonee in ÆHub usano il tuo piano ChatGPT, nei suoi limiti. Gestisci l'uso nelle impostazioni di ChatGPT.",
        gotIt: "Ho capito",
        back: {
            connected: "Piano ChatGPT collegato.",
            no_plan_usage: "Accesso a ChatGPT fatto, ma l'uso del piano non è stato consentito.",
            refused: "ChatGPT: l'accesso non è stato consentito.",
        },
        disconnected: "Scollegato.",
        disconnectedLocal:
            "Scollegato qui. OpenAI non ha confermato: puoi scollegare ÆHub anche nelle impostazioni di ChatGPT.",
        failed: "Non fatto:",
    },
});

export default function ChatGPTPlanCard({ onChange }: { onChange?: () => void }) {
    const lang = useLanguage();
    const t = TEXT[lang];
    const [status, setStatus] = useState<ChatGPTPlan | null>(null);
    const [note, setNote] = useState("");
    const [busy, setBusy] = useState(false);
    const [confirm, setConfirm] = useState(false);
    const [welcome, setWelcome] = useState(false);

    // Connected while this page stayed open (the desktop app signs in from
    // the system browser): the welcome is shown here, as after a redirect.
    const wasConnected = useRef<boolean | null>(null);

    const load = useCallback(async () => {
        try {
            const next = await getJson<ChatGPTPlan>("/api/models/chatgpt");
            if (wasConnected.current === false && next.connected) {
                setWelcome(next.plan_usage);
                onChange?.();
            }
            wasConnected.current = next.connected;
            setStatus(next);
        } catch (error) {
            setNote(`${TEXT[lang].failed} ${errorMessage(error)}`);
        }
    }, [lang, onChange]);

    const signInLeft = useSignInReturn(
        useCallback(() => {
            setBusy(false);
            void load();
        }, [load])
    );

    useEffect(() => {
        const first = setTimeout(() => {
            // Back from OpenAI: ?chatgpt=connected | no_plan_usage | refused
            const back = new URLSearchParams(window.location.search).get("chatgpt") ?? "";
            if (back) {
                const key =
                    back === "connected" || back === "no_plan_usage" ? back : ("refused" as const);
                setNote(TEXT[lang].back[key]);
                if (key === "connected") {
                    setWelcome(true);
                    onChange?.();
                }
                const url = new URL(window.location.href);
                url.searchParams.delete("chatgpt");
                window.history.replaceState(null, "", url.toString());
            }
            void load();
        }, 0);
        return () => clearTimeout(first);
    }, [load, lang, onChange]);

    const connect = async () => {
        setBusy(true);
        try {
            const { url } = await postJson<Schemas["ChatGPTConnect"]>(
                "/api/models/chatgpt/connect",
                {
                    origin: window.location.origin,
                }
            );
            signInLeft();
            window.location.assign(url);
        } catch (error) {
            setNote(`${t.failed} ${errorMessage(error)}`);
            setBusy(false);
        }
    };

    const disconnect = async () => {
        if (!confirm) {
            setConfirm(true);
            return;
        }
        setBusy(true);
        try {
            const done = await deleteJson<Schemas["ChatGPTDisconnected"]>("/api/models/chatgpt");
            setNote(done.revoked ? t.disconnected : t.disconnectedLocal);
            onChange?.();
        } catch (error) {
            setNote(`${t.failed} ${errorMessage(error)}`);
        } finally {
            setBusy(false);
            setConfirm(false);
            void load();
        }
    };

    const manage = status && (
        <Link className={styles.link} href="/control-plane/usage#provider-limits">
            {t.manage}
        </Link>
    );

    return (
        <Card as="section" aria-label={t.title}>
            <h2 className={styles.h2}>{t.title}</h2>
            <p className={styles.help}>{t.help}</p>
            {status && !status.connected && (
                <div className={styles.row}>
                    <Button variant="go" disabled={busy} onClick={() => void connect()}>
                        {t.continue}
                    </Button>
                </div>
            )}
            {status?.connected && (
                <div className={styles.stack}>
                    <p className={styles.muted}>
                        <Badge tone={status.plan_usage ? "ok" : "bad"}>
                            {status.email ? t.connected(status.email) : t.connectedNoName}
                        </Badge>{" "}
                        · {t.storage[status.storage as keyof typeof t.storage] ?? status.storage}
                    </p>
                    {!status.plan_usage && (
                        <p className={styles.warn} role="alert">
                            {t.noPlanUse}
                        </p>
                    )}
                    <PlanLimits
                        provider="chatgpt"
                        status={status}
                        lang={lang}
                        text={t}
                        manage={manage}
                    />
                    <div className={styles.row}>
                        {!status.plan_usage && (
                            <Button variant="go" disabled={busy} onClick={() => void connect()}>
                                {t.reconnect}
                            </Button>
                        )}
                        <Button disabled={busy} onClick={() => void disconnect()}>
                            {confirm ? t.confirm : t.disconnect}
                        </Button>
                    </div>
                </div>
            )}
            {note && (
                <p className={styles.help} role="status">
                    {note}
                </p>
            )}
            {welcome && (
                <Dialog aria-labelledby="chatgpt-welcome">
                    <h2 id="chatgpt-welcome" className={styles.h2}>
                        {t.welcomeTitle}
                    </h2>
                    <p className={styles.help}>
                        {t.welcome} {manage}
                    </p>
                    <div className={styles.row}>
                        <Button variant="go" autoFocus onClick={() => setWelcome(false)}>
                            {t.gotIt}
                        </Button>
                    </div>
                </Dialog>
            )}
        </Card>
    );
}
