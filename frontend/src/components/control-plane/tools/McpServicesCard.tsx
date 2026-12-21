/**
 * @file frontend/src/components/control-plane/tools/McpServicesCard.tsx
 * @description Connections (ADR-097), on the STRUMENTI page: the MCP
 * services ÆHub can connect with one click, Google's included, and the
 * servers already connected, each with its state, how long its access
 * lasts, and Connect, Reconnect or Disconnect.
 *
 * GET /api/tools/mcp/services reads them. Connect (POST …/connect) adds the
 * server to the allowlist and opens the service's sign-in page in the
 * browser (the system browser in the desktop app); the card keeps the link,
 * to open again or copy when no browser opened, and Cancel
 * (POST …/cancel). Google registers no client by itself: the first Google
 * service asks for the owner's client (PUT …/google-client), with a guide.
 */
"use client";

import { useCallback, useRef, useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import forms from "@/components/control-plane/forms.module.css";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import { Field } from "@/components/ui/Field";
import { ApiError, deleteJson, postJson, putJson } from "@/lib/api/client";
import type { Schemas } from "@/lib/api/types";
import { useText } from "@/lib/i18n";
import { useSignInReturn } from "@/lib/signInReturn";

import { GoogleClientGuide, ServiceRow, SignInWaiting } from "./McpServiceParts";
import { SERVICES_TEXT } from "./mcpServicesText";
import { errorMessage } from "@/lib/errors";
import { useJsonView } from "@/lib/api/useJsonView";

type Services = Schemas["McpServices"];
type Service = Schemas["McpService"];

interface Waiting {
    url: string;
    name: string;
    link: string;
}

/** An address the backend will take for a server of its own. */
export function validServiceUrl(url: string): boolean {
    return /^https:\/\/[^\s,@/]+(\/[^\s,@]*)?$/.test(url.trim());
}

interface Props {
    /** Called after a connection changed, so the rest of the page reads the tools again. */
    onChange?: () => void;
}

function useServices({ onChange }: Props) {
    const t = useText(SERVICES_TEXT);
    const { view, error, refresh } = useJsonView<Services>("/api/tools/mcp/services");
    const [busy, setBusy] = useState(false);
    const [note, setNote] = useState<string | null>(null);
    const [waiting, setWaiting] = useState<Waiting | null>(null);
    const activeSignIn = useRef<Waiting | null>(null);
    // The Google service waiting for the owner's client, shown with the guide.
    const [googleFor, setGoogleFor] = useState<Service | null>(null);
    const [googleOpen, setGoogleOpen] = useState(false);

    const updateWaiting = useCallback((value: Waiting | null) => {
        // The system browser can return focus before React renders the waiting panel.
        activeSignIn.current = value;
        setWaiting(value);
    }, []);

    const back = useCallback(async () => {
        const attempt = activeSignIn.current;
        const next = await refresh();
        onChange?.();
        if (!next || !attempt || activeSignIn.current !== attempt) {
            return;
        }
        const now = next.services.find((service) => service.url === attempt.url);
        if (now && now.status !== "pending") {
            updateWaiting(null);
            setNote(now.status === "connected" ? t.connectedNote(attempt.name) : null);
        }
    }, [refresh, onChange, updateWaiting, t]);

    const signInLeft = useSignInReturn(back);

    const connect = async (service: Pick<Service, "id" | "url" | "name" | "client">) => {
        setBusy(true);
        setNote(null);
        try {
            const started = await postJson<Schemas["McpConnect"]>(
                "/api/tools/mcp/services/connect",
                service.id
                    ? { id: service.id, origin: window.location.origin }
                    : { url: service.url, origin: window.location.origin }
            );
            if (started.sign_in) {
                updateWaiting({ url: started.url, name: service.name, link: started.sign_in });
                signInLeft();
                // A new window: the system browser in the desktop app, a tab
                // in a browser. The card keeps the link if none opened.
                window.open(started.sign_in, "_blank", "noopener");
            } else {
                setNote(t.connectedNote(service.name));
                onChange?.();
            }
            await refresh();
        } catch (err) {
            // Google needs the owner's client before the first sign-in.
            if (err instanceof ApiError && err.status === 428) {
                setGoogleFor(service as Service);
                setGoogleOpen(true);
            } else {
                setNote(`${t.failed} ${errorMessage(err)}`);
            }
        } finally {
            setBusy(false);
        }
    };

    // Keep cancellation and Google setup notices visible until the request succeeds.
    const change = async (action: () => Promise<unknown>, afterRefresh?: () => void) => {
        setBusy(true);
        try {
            await action();
            await refresh();
            afterRefresh?.();
            return true;
        } catch (err) {
            setNote(`${t.failed} ${errorMessage(err)}`);
            return false;
        } finally {
            setBusy(false);
        }
    };

    const cancel = async () => {
        if (!waiting) return;
        await change(async () => {
            await postJson("/api/tools/mcp/services/cancel", { url: waiting.url });
            updateWaiting(null);
            setNote(t.cancelled);
        });
    };

    const disconnect = async (service: Service) => {
        setNote(null);
        await change(async () => {
            await deleteJson(`/api/tools/mcp/services?url=${encodeURIComponent(service.url)}`);
            setNote(t.disconnectedNote(service.name));
        }, onChange);
    };

    const saveGoogle = async (clientId: string, clientSecret: string) => {
        setNote(null);
        const saved = await change(async () => {
            await putJson("/api/tools/mcp/services/google-client", {
                client_id: clientId.trim(),
                client_secret: clientSecret.trim(),
            });
            setGoogleOpen(false);
            setNote(t.googleSaved);
        });
        if (!saved) return;
        const next = googleFor;
        setGoogleFor(null);
        if (next) await connect(next);
    };

    const forgetGoogle = () => change(() => deleteJson("/api/tools/mcp/services/google-client"));

    const copy = async (text: string) => {
        try {
            await navigator.clipboard.writeText(text);
            setNote(t.copied);
        } catch {
            // No clipboard (an old WebView): the link is on screen to select.
        }
    };

    const actions = { connect, disconnect, cancel, saveGoogle, forgetGoogle, copy, setGoogleOpen };
    return { t, view, error, busy, note, waiting, googleOpen, actions };
}

export default function McpServicesCard(props: Props) {
    const { t, view, error, busy, note, waiting, googleOpen, actions } = useServices(props);
    const [custom, setCustom] = useState("");
    if (!view) {
        return (
            <Card as="section" aria-label={t.title}>
                <h2 className={styles.h2}>{t.title}</h2>
                <p className={styles.muted}>{error ? `${t.unavailable} ${error}` : t.loading}</p>
            </Card>
        );
    }

    const isOn = (service: Service) => service.status !== "off";
    const connected = view.services.filter(isOn);
    const others = view.services.filter((service) => !isOn(service));
    const google = others.filter((service) => service.client === "google");
    const plain = others.filter((service) => service.client !== "google");

    const row = (service: Service) => (
        <ServiceRow
            key={service.url}
            service={service}
            busy={busy}
            onConnect={() => void actions.connect(service)}
            onDisconnect={() => void actions.disconnect(service)}
        />
    );

    return (
        <Card as="section" aria-label={t.title}>
            <div className={styles.head}>
                <h2 className={styles.h2}>{t.title}</h2>
                {note && (
                    <span className={styles.muted} role="status">
                        {note}
                    </span>
                )}
            </div>
            <p className={styles.help}>{t.intro}</p>
            {view.storage === "memory" && (
                <p className={styles.muted} role="note">
                    {t.memoryOnly}
                </p>
            )}

            {waiting && (
                <SignInWaiting
                    name={waiting.name}
                    link={waiting.link}
                    busy={busy}
                    onCopy={() => void actions.copy(waiting.link)}
                    onCancel={() => void actions.cancel()}
                />
            )}

            {connected.length > 0 && (
                <div className={forms.setting}>
                    <span className={forms.settingLabel}>{t.connected}</span>
                    <ul className={styles.lines} aria-label={t.connected}>
                        {connected.map(row)}
                    </ul>
                </div>
            )}

            <div className={forms.setting}>
                <span className={forms.settingLabel}>{t.available}</span>
                <ul className={styles.lines} aria-label={t.available}>
                    {plain.map(row)}
                </ul>
            </div>

            {google.length > 0 && (
                <div className={forms.setting}>
                    <span className={forms.settingLabel}>{t.google}</span>
                    <p className={styles.help}>
                        {view.google_client === "none" ? t.googleNote : t.googleSet}{" "}
                        {view.google_client !== "none" && (
                            <Button
                                variant="link"
                                disabled={busy}
                                onClick={() => actions.setGoogleOpen(!googleOpen)}
                            >
                                {t.googleChange}
                            </Button>
                        )}
                        {view.google_client === "stored" && (
                            <Button
                                variant="link"
                                disabled={busy}
                                onClick={() => void actions.forgetGoogle()}
                            >
                                {t.googleForget}
                            </Button>
                        )}
                    </p>
                    <ul className={styles.lines} aria-label={t.google}>
                        {google.map(row)}
                    </ul>
                </div>
            )}

            {googleOpen && (
                <GoogleClientGuide
                    setupUrl={view.google_setup}
                    redirectUri={
                        view.google_setup.includes("clientType=web") ? view.redirect_uri : null
                    }
                    busy={busy}
                    onCopy={(text) => void actions.copy(text)}
                    onSave={(id, secret) => void actions.saveGoogle(id, secret)}
                    onClose={() => actions.setGoogleOpen(false)}
                />
            )}

            <div className={forms.setting}>
                <span className={forms.settingLabel}>{t.custom}</span>
                <p className={styles.help}>{t.customHelp}</p>
                <div className={forms.inlineAddress}>
                    <Field>
                        {t.customLabel}
                        <input
                            className={forms.input}
                            value={custom}
                            placeholder="https://mcp.example.com/mcp"
                            onChange={(event) => setCustom(event.target.value)}
                        />
                    </Field>
                    <Button
                        disabled={busy || !validServiceUrl(custom)}
                        onClick={() =>
                            void actions
                                .connect({
                                    id: null,
                                    url: custom.trim(),
                                    name: custom.trim(),
                                    client: "",
                                })
                                .then(() => setCustom(""))
                        }
                    >
                        {t.connect}
                    </Button>
                </div>
                {custom.trim() !== "" && !validServiceUrl(custom) && (
                    <p className={styles.help} role="alert">
                        {t.customInvalid}
                    </p>
                )}
            </div>
        </Card>
    );
}
