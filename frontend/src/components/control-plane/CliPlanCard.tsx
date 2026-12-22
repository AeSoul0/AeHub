/**
 * @file frontend/src/components/control-plane/CliPlanCard.tsx
 * @description Sign-in lifecycle and shared controls for locally installed model providers.
 */
"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";

import styles from "@/components/control-plane/control.module.css";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import type { Schemas } from "@/lib/api/types";
import { errorMessage } from "@/lib/errors";
import { useSignInReturn } from "@/lib/signInReturn";

const POLL_MS = 4000;
const POLL_TRIES = 75;
const FALLBACK_AFTER = 3;

type PlanStatus = Schemas["ClaudeCodeStatus"] | Schemas["GeminiPlanStatus"] | Schemas["VibeStatus"];
type Login = Schemas["ClaudeCodeLogin"] | Schemas["GeminiPlanLogin"] | Schemas["VibeLogin"];

interface PlanText {
    title: string;
    help: string;
    checking: string;
    missing: string;
    install: string;
    installed: (version: string) => string;
    otherMethod?: (method: string) => string;
    connected: (version: string) => string;
    error: (code: string) => string;
    signIn: string;
    recheck: string;
    opened: string;
    typeIt: string;
    copy: string;
    copied: string;
    manage: string;
    limitsHelp: string;
    failed: string;
}

interface Props<Status extends PlanStatus> {
    provider: {
        read: (refresh: boolean) => Promise<Status>;
        signIn: () => Promise<Login>;
    };
    text: PlanText;
    onChange?: () => void;
    renderLimits?: (status: Status, manage: ReactNode) => ReactNode;
}

function isConnected(check: PlanStatus["check"]): boolean | null {
    return "plan" in check ? check.plan : check.signed_in;
}

export default function CliPlanCard<Status extends PlanStatus>({
    provider,
    text: t,
    onChange,
    renderLimits,
}: Props<Status>) {
    const [status, setStatus] = useState<Status | null>(null);
    const [note, setNote] = useState("");
    const [busy, setBusy] = useState(false);
    const [command, setCommand] = useState("");
    const [copied, setCopied] = useState(false);
    const [polls, setPolls] = useState(0);
    const wasPlan = useRef<boolean | null | undefined>(undefined);
    const reading = useRef(false);

    const load = useCallback(
        async (refresh: boolean) => {
            if (reading.current) return;
            reading.current = true;
            try {
                const next = await provider.read(refresh);
                const connected = isConnected(next.check);
                // Signed in or out since the last look: the roles may offer it now.
                if (wasPlan.current !== undefined && wasPlan.current !== connected) onChange?.();
                wasPlan.current = connected;
                setStatus(next);
                if (connected) {
                    // Signed in: the sign-in's instructions are done with.
                    setPolls(0);
                    setCommand("");
                    setNote("");
                }
            } catch (error) {
                setNote(`${t.failed} ${errorMessage(error)}`);
            } finally {
                reading.current = false;
            }
        },
        [provider, t, onChange]
    );

    useEffect(() => {
        const first = setTimeout(() => void load(false), 0);
        return () => clearTimeout(first);
    }, [load]);

    // Poll only after a sign-in attempt, until connected or the retry limit.
    useEffect(() => {
        if (polls <= 0) return;
        const next = setTimeout(() => {
            setPolls((left) => left - 1);
            void load(true);
        }, POLL_MS);
        return () => clearTimeout(next);
    }, [polls, load]);

    const probeOnReturn = useCallback(() => {
        if (polls > 0) void load(true);
    }, [load, polls]);
    const signInLeft = useSignInReturn(probeOnReturn);

    const signIn = async () => {
        setBusy(true);
        setNote("");
        try {
            const done = await provider.signIn();
            setCommand(done.command);
            setNote(done.opened ? t.opened : "");
            setCopied(false);
            signInLeft();
            setPolls(POLL_TRIES);
        } catch (error) {
            setNote(`${t.failed} ${errorMessage(error)}`);
        } finally {
            setBusy(false);
        }
    };

    const recheck = async () => {
        setBusy(true);
        await load(true);
        setBusy(false);
    };

    const copy = async () => {
        try {
            await navigator.clipboard.writeText(command);
            setCopied(true);
        } catch {
            setCopied(false);
        }
    };

    const check = status?.check;
    const connected = check && isConnected(check);
    const manage = status && (
        <Link className={styles.link} href="/control-plane/usage#provider-limits">
            {t.manage}
        </Link>
    );
    const version = check?.version ?? "";

    return (
        <Card as="section" aria-label={t.title}>
            <h2 className={styles.h2}>{t.title}</h2>
            <p className={styles.help}>{t.help}</p>
            {!status && (
                <p className={styles.skeleton}>
                    <span className="visuallyHidden">{t.checking}</span>
                </p>
            )}
            {status && check && !check.installed && (
                <p className={styles.warn}>
                    {check.error ? t.error(check.error) : t.missing}{" "}
                    <a
                        className={styles.link}
                        href={status.install_page}
                        target="_blank"
                        rel="noreferrer"
                    >
                        {t.install}
                    </a>
                </p>
            )}
            {check?.installed && !connected && (
                <p className={styles.warn}>
                    {"auth_method" in check && check.signed_in && check.auth_method && t.otherMethod
                        ? t.otherMethod(check.auth_method)
                        : check.error
                          ? t.error(check.error)
                          : t.installed(version)}
                </p>
            )}
            {status && connected && (
                <div className={styles.stack}>
                    <p className={styles.muted}>
                        <Badge tone="ok">{t.connected(version)}</Badge>
                    </p>
                    {renderLimits ? (
                        renderLimits(status, manage)
                    ) : (
                        <p className={styles.help}>
                            {t.limitsHelp} {manage}
                        </p>
                    )}
                </div>
            )}
            {command && (note !== t.opened || polls <= POLL_TRIES - FALLBACK_AFTER) && (
                <div className={styles.stack}>
                    <span className={styles.help}>{t.typeIt}</span>
                    <div className={styles.row}>
                        <code className={styles.mono}>{command}</code>
                        <Button onClick={() => void copy()}>{copied ? t.copied : t.copy}</Button>
                    </div>
                </div>
            )}
            {status && (
                <div className={styles.row}>
                    {check?.installed && !connected && (
                        <Button variant="go" disabled={busy} onClick={() => void signIn()}>
                            {t.signIn}
                        </Button>
                    )}
                    <Button disabled={busy} onClick={() => void recheck()}>
                        {t.recheck}
                    </Button>
                </div>
            )}
            {note && (note !== t.opened || polls > 0) && (
                <p className={styles.help} role="status">
                    {note}
                </p>
            )}
        </Card>
    );
}
