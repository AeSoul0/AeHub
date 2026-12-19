/**
 * @file frontend/src/components/control-plane/GoogleCard.tsx
 * @description The owner's Google account on STRUMENTI (N4, ADR-046): how
 * to create the OAuth client, Connect, the connected account, Disconnect.
 *
 * Connect asks the backend for Google's consent page and goes there; Google
 * comes back to the backend, which sends the browser here with ?google=…
 * Where no keyring keeps the token (Docker, a codespace) the page shows it
 * once, to be saved as the secret GOOGLE_REFRESH_TOKEN.
 */
"use client";

import { useCallback, useState } from "react";

import AccountButtons from "./AccountButtons";
import styles from "@/components/control-plane/control.module.css";
import forms from "@/components/control-plane/forms.module.css";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import { deleteJson, getJson, postJson } from "@/lib/api/client";
import { catalog, useLanguage } from "@/lib/i18n";
import type { Schemas } from "@/lib/api/types";
import { useAccountActions } from "@/lib/signInReturn";

export type GoogleStatus = Schemas["GoogleStatus"];

const TEXT = catalog("GoogleCard.TEXT", {
    en: {
        title: "Google",
        help: "Your Google Calendar and Gmail for the agents: reading events and mail is low risk, creating an event medium, sending an email always waits for your yes.",
        setupTitle: "To connect, once:",
        steps: [
            "In Google Cloud Console create a project and enable the Google Calendar API and the Gmail API.",
            "OAuth consent screen: External, add your own address as a test user.",
            "Credentials → Create OAuth client ID → Web application, with this authorized redirect URI:",
            "Save the client's id and secret as GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET (codespace secrets, or python scripts/aehub.py setup), then restart ÆHub.",
        ],
        testing:
            "While the app is in Testing at Google, Google ends the connection after 7 days: connect again, or publish the app.",
        copy: "Copy",
        copied: "Copied",
        connect: "Connect Google",
        reconnect: "Connect again",
        disconnect: "Disconnect",
        confirm: "Click again to disconnect",
        connected: (account: string) => `Connected: ${account}`,
        connectedNoName: "Connected",
        source: {
            keyring: "token in the keyring",
            environment: "token from GOOGLE_REFRESH_TOKEN",
            memory: "token kept until ÆHub restarts",
        },
        saveTitle: "Keep the connection after a restart",
        saveHelp:
            "There is no keyring here: save this value as the secret GOOGLE_REFRESH_TOKEN (codespace secret, or python scripts/aehub.py setup). It is shown only now.",
        removeSecret: (name: string) =>
            `Disconnected. Remove the secret ${name} too, or it comes back at the next start.`,
        disconnected: "Disconnected.",
        back: {
            connected: "Google connected.",
            refused: "Google: the connection was not allowed.",
            missing: "Google connected without every permission: connect again and tick every box.",
        },
        failed: "Not done:",
    },
    it: {
        title: "Google",
        help: "Il tuo Google Calendar e Gmail per gli agenti: leggere eventi e posta è a basso rischio, creare un evento medio, mandare una email aspetta sempre il tuo sì.",
        setupTitle: "Per collegarlo, una volta:",
        steps: [
            "In Google Cloud Console crea un progetto e attiva Google Calendar API e Gmail API.",
            "Schermata di consenso OAuth: Esterno, aggiungi il tuo indirizzo come utente di test.",
            "Credenziali → Crea ID client OAuth → Applicazione web, con questo URI di reindirizzamento autorizzato:",
            "Salva id e segreto del client come GOOGLE_CLIENT_ID e GOOGLE_CLIENT_SECRET (secret del Codespace, o python scripts/aehub.py setup), poi riavvia ÆHub.",
        ],
        testing:
            "Finché l'app è «In test» su Google, Google chiude il collegamento dopo 7 giorni: ricollegalo, o pubblica l'app.",
        copy: "Copia",
        copied: "Copiato",
        connect: "Collega Google",
        reconnect: "Ricollega",
        disconnect: "Scollega",
        confirm: "Clicca ancora per scollegare",
        connected: (account: string) => `Collegato: ${account}`,
        connectedNoName: "Collegato",
        source: {
            keyring: "token nel portachiavi",
            environment: "token da GOOGLE_REFRESH_TOKEN",
            memory: "token tenuto finché ÆHub non si riavvia",
        },
        saveTitle: "Tieni il collegamento dopo un riavvio",
        saveHelp:
            "Qui non c'è un portachiavi: salva questo valore come secret GOOGLE_REFRESH_TOKEN (secret del Codespace, o python scripts/aehub.py setup). Si vede solo ora.",
        removeSecret: (name: string) =>
            `Scollegato. Togli anche il secret ${name}, o torna al prossimo avvio.`,
        disconnected: "Scollegato.",
        back: {
            connected: "Google collegato.",
            refused: "Google: il collegamento non è stato permesso.",
            missing:
                "Google collegato senza tutti i permessi: ricollegalo e spunta tutte le caselle.",
        },
        failed: "Non fatto:",
    },
});

export default function GoogleCard() {
    const lang = useLanguage();
    const t = TEXT[lang];
    const [status, setStatus] = useState<GoogleStatus | null>(null);
    // The token to save, kept on screen after the status that brought it.
    const [toSave, setToSave] = useState<string | null>(null);
    const [copied, setCopied] = useState("");

    const actions = useAccountActions({
        provider: "google",
        failed: t.failed,
        load: useCallback(async () => {
            const next = await getJson<GoogleStatus>("/api/google");
            setStatus(next);
            if (next.token_to_save) {
                setToSave(next.token_to_save);
            }
        }, []),
        onReturn: useCallback(
            (back: string) => {
                const key = back.startsWith("missing")
                    ? "missing"
                    : back === "connected"
                      ? "connected"
                      : "refused";
                return t.back[key];
            },
            [t]
        ),
        signIn: (origin) => postJson<Schemas["GoogleSignIn"]>("/api/google/connect", { origin }),
        signOut: async () => {
            const done = await deleteJson<Schemas["GoogleDisconnected"]>("/api/google");
            const message = done.remove_secret
                ? t.removeSecret(done.remove_secret)
                : t.disconnected;
            setToSave(null);
            return message;
        },
    });
    const { note, busy, connect } = actions;

    const copy = async (what: string, value: string) => {
        try {
            await navigator.clipboard.writeText(value);
            setCopied(what);
        } catch {
            setCopied("");
        }
    };

    return (
        <Card as="section" aria-label={t.title}>
            <h2 className={styles.h2}>{t.title}</h2>
            <p className={styles.help}>{t.help}</p>
            {status && !status.client_configured && (
                <div className={styles.stack}>
                    <p className={styles.help}>{t.setupTitle}</p>
                    <ol className={styles.help}>
                        {t.steps.map((step, index) => (
                            <li key={index}>
                                {step}
                                {index === 2 && (
                                    <span className={styles.row}>
                                        <code className={styles.mono}>{status.redirect_uri}</code>
                                        <Button
                                            variant="link"
                                            onClick={() => void copy("uri", status.redirect_uri)}
                                        >
                                            {copied === "uri" ? t.copied : t.copy}
                                        </Button>
                                    </span>
                                )}
                            </li>
                        ))}
                    </ol>
                    <p className={styles.help}>{t.testing}</p>
                </div>
            )}
            {status?.client_configured && !status.connected && (
                <div className={styles.row}>
                    <Button variant="go" disabled={busy} onClick={connect}>
                        {t.connect}
                    </Button>
                    <span className={styles.help}>
                        <code className={styles.mono}>{status.redirect_uri}</code>
                    </span>
                </div>
            )}
            {status?.connected && (
                <div className={styles.stack}>
                    <p className={styles.muted}>
                        {status.account ? t.connected(status.account) : t.connectedNoName}
                        {status.token_source && ` · ${t.source[status.token_source]}`}
                    </p>
                    {status.problem && (
                        <p className={styles.warn} role="alert">
                            {status.problem}
                        </p>
                    )}
                    <AccountButtons actions={actions} text={t} reconnect={!!status.problem} />
                    <p className={styles.help}>{t.testing}</p>
                </div>
            )}
            {toSave && (
                <div className={styles.stack}>
                    <h3 className={styles.h2}>{t.saveTitle}</h3>
                    <p className={styles.help}>{t.saveHelp}</p>
                    <div className={styles.row}>
                        <input
                            className={forms.input}
                            readOnly
                            value={toSave}
                            aria-label="GOOGLE_REFRESH_TOKEN"
                            spellCheck={false}
                        />
                        <Button variant="link" onClick={() => void copy("token", toSave)}>
                            {copied === "token" ? t.copied : t.copy}
                        </Button>
                    </div>
                </div>
            )}
            {note && (
                <p className={styles.help} role="status">
                    {note}
                </p>
            )}
        </Card>
    );
}
