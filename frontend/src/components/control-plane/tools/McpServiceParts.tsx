/**
 * @file frontend/src/components/control-plane/tools/McpServiceParts.tsx
 * @description The parts of the Connections card (ADR-097): one service
 * with its state and buttons, the sign-in waiting in the browser (with the
 * link, for when no browser opened), and the guide to the owner's Google
 * client.
 */
"use client";

import { useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import forms from "@/components/control-plane/forms.module.css";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import { Field } from "@/components/ui/Field";
import type { Schemas } from "@/lib/api/types";
import { useText } from "@/lib/i18n";

import { SERVICE_TONES, SERVICES_TEXT } from "./mcpServicesText";

type Service = Schemas["McpService"];

function when(seconds: number): string {
    return new Date(seconds * 1000).toLocaleString();
}

interface RowProps {
    service: Service;
    busy: boolean;
    onConnect: () => void;
    onDisconnect: () => void;
}

export function ServiceRow({ service, busy, onConnect, onDisconnect }: RowProps) {
    const t = useText(SERVICES_TEXT);
    const details: string[] = [];
    if (service.status === "connected") {
        details.push(t.tools(service.tools));
        // The MCP version agreed with the server (2026-07-28, or older).
        if (service.protocol) {
            details.push(t.protocol(service.protocol));
        }
    }
    if (service.token) {
        details.push(t.tokenSet);
    } else if (service.signed_in && service.renews) {
        details.push(t.renews);
    } else if (service.expires_at) {
        details.push(t.endsAt(when(service.expires_at)));
    }
    if (service.signed_in_at) {
        details.push(t.since(when(service.signed_in_at)));
    }
    if (service.error && service.status === "error") {
        details.push(service.error);
    }
    return (
        <li>
            <span>
                <b>{service.name}</b>
                {details.length > 0 && (
                    <span className={styles.help}> · {details.join(" · ")}</span>
                )}
            </span>
            <span className={styles.row}>
                {service.status !== "off" && (
                    <Badge tone={SERVICE_TONES[service.status]}>{t.states[service.status]}</Badge>
                )}
                {(service.status === "off" || service.status === "login") && (
                    <Button
                        disabled={busy}
                        aria-label={t.connectName(service.name)}
                        onClick={onConnect}
                    >
                        {t.connect}
                    </Button>
                )}
                {service.status === "expired" && (
                    <Button
                        disabled={busy}
                        aria-label={t.reconnectName(service.name)}
                        onClick={onConnect}
                    >
                        {t.reconnect}
                    </Button>
                )}
                {service.status === "error" && (
                    <Button
                        disabled={busy}
                        aria-label={t.retryName(service.name)}
                        onClick={onConnect}
                    >
                        {t.retry}
                    </Button>
                )}
                {service.status !== "off" && service.status !== "pending" && (
                    <Button
                        variant="link"
                        disabled={busy}
                        aria-label={t.disconnectName(service.name)}
                        onClick={onDisconnect}
                    >
                        {t.disconnect}
                    </Button>
                )}
            </span>
        </li>
    );
}

interface WaitingProps {
    name: string;
    link: string;
    busy: boolean;
    onCopy: () => void;
    onCancel: () => void;
}

export function SignInWaiting({ name, link, busy, onCopy, onCancel }: WaitingProps) {
    const t = useText(SERVICES_TEXT);
    return (
        <div className={forms.setting} role="group" aria-label={t.waitingTitle(name)}>
            <span className={forms.settingLabel}>{t.waitingTitle(name)}</span>
            <p className={styles.help}>{t.waitingHelp}</p>
            <p className={styles.help}>{t.noBrowser}</p>
            <p className={styles.mono} style={{ wordBreak: "break-all" }}>
                {link}
            </p>
            <div className={styles.row}>
                <a href={link} target="_blank" rel="noopener noreferrer">
                    {t.openAgain}
                </a>
                <Button onClick={onCopy}>{t.copyLink}</Button>
                <Button variant="link" disabled={busy} onClick={onCancel}>
                    {t.cancel}
                </Button>
            </div>
        </div>
    );
}

interface GuideProps {
    setupUrl: string;
    /** The address to register in a web client; null for a desktop client (any loopback port). */
    redirectUri: string | null;
    busy: boolean;
    onCopy: (text: string) => void;
    onSave: (clientId: string, clientSecret: string) => void;
    onClose: () => void;
}

export function GoogleClientGuide({
    setupUrl,
    redirectUri,
    busy,
    onCopy,
    onSave,
    onClose,
}: GuideProps) {
    const t = useText(SERVICES_TEXT);
    const [clientId, setClientId] = useState("");
    const [clientSecret, setClientSecret] = useState("");
    return (
        <div className={forms.setting} role="group" aria-label={t.googleTitle}>
            <span className={forms.settingLabel}>{t.googleTitle}</span>
            <ol className={styles.help}>
                <li>
                    {t.googleStep1}{" "}
                    <a href={setupUrl} target="_blank" rel="noopener noreferrer">
                        {t.googleOpen}
                    </a>
                </li>
                <li>{t.googleStep2}</li>
                <li>{t.googleStep3}</li>
                <li>{t.googleStep4}</li>
            </ol>
            {redirectUri && (
                <p className={styles.help}>
                    {t.googleRedirect} <code className={styles.mono}>{redirectUri}</code>{" "}
                    <Button variant="link" onClick={() => onCopy(redirectUri)}>
                        {t.copy}
                    </Button>
                </p>
            )}
            <Field>
                {t.googleId}
                <input
                    className={forms.input}
                    value={clientId}
                    autoComplete="off"
                    onChange={(event) => setClientId(event.target.value)}
                />
            </Field>
            <Field>
                {t.googleSecret}
                <input
                    className={forms.input}
                    type="password"
                    value={clientSecret}
                    autoComplete="off"
                    onChange={(event) => setClientSecret(event.target.value)}
                />
            </Field>
            <div className={styles.row}>
                <Button
                    variant="go"
                    disabled={busy || !clientId.trim() || !clientSecret.trim()}
                    onClick={() => onSave(clientId.trim(), clientSecret.trim())}
                >
                    {t.googleSave}
                </Button>
                <Button variant="link" onClick={onClose}>
                    {t.cancel}
                </Button>
            </div>
        </div>
    );
}
