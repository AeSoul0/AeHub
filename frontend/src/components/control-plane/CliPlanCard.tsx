/**
 * @file frontend/src/components/control-plane/CliPlanCard.tsx
 * @description Sign-in lifecycle and shared controls for locally installed model providers.
 *
 * Disconnect works as on the ChatGPT plan (two clicks): ÆHub stops using the
 * plan and the roles skip it. The provider's program keeps its own sign-in,
 * which the owner may use in other apps; Continue uses the plan again.
 */
"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";

import styles from "@/components/control-plane/control.module.css";
import providerStyles from "@/components/control-plane/providers.module.css";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import type { Schemas } from "@/lib/api/types";
import { catalog, useText } from "@/lib/i18n";
import { useSignInReturn } from "@/lib/signInReturn";
import { errorMessage } from "@/lib/errors";
import { useDeferredLoad } from "@/lib/useDeferredLoad";

const POLL_MS = 4000;
const POLL_TRIES = 75;
const FALLBACK_AFTER = 3;

type PlanStatus = Schemas["ClaudeCodeStatus"] | Schemas["GeminiPlanStatus"] | Schemas["VibeStatus"];
type Login = Schemas["ClaudeCodeLogin"] | Schemas["GeminiPlanLogin"] | Schemas["VibeLogin"];

const SHARED = catalog("CliPlanCard.SHARED", {
    en: {
        recheck: "Check again",
        typeIt: "If the browser does not open, run this on the computer hosting the provider.",
        copy: "Copy",
        copied: "Copied",
        manage: "Manage usage",
        failed: "Not done:",
        disconnect: "Disconnect",
        confirm: "Click again to disconnect",
        disconnected: "Disconnected.",
        paused: "Disconnected: ÆHub does not use this plan. The program stays signed in on this computer for your other apps.",
    },
    it: {
        recheck: "Ricontrolla",
        typeIt: "Se il browser non si apre, esegui il comando sul computer del provider.",
        copy: "Copia",
        copied: "Copiato",
        manage: "Gestisci l'uso",
        failed: "Non fatto:",
        disconnect: "Scollega",
        confirm: "Clicca di nuovo per scollegare",
        disconnected: "Scollegato.",
        paused: "Scollegato: ÆHub non usa questo piano. Il programma resta collegato su questo computer per le altre app.",
    },
});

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
    opened: string;
    limitsHelp: string;
}

interface Props<Status extends PlanStatus> {
    provider: {
        read: (refresh: boolean) => Promise<Status>;
        signIn: () => Promise<Login>;
        disconnect: () => Promise<{ disconnected: boolean }>;
    };
    text: PlanText;
    onChange?: () => void;
    renderLimits?: (status: Status, manage: ReactNode) => ReactNode;
}

function isSignedIn(check: PlanStatus["check"]): boolean | null {
    return "plan" in check ? check.plan : check.signed_in;
}

/** In use by ÆHub: signed in with the plan, and not disconnected here. */
function isConnected(status: PlanStatus): boolean | null {
    return !status.disconnected && isSignedIn(status.check);
}

export default function CliPlanCard<Status extends PlanStatus>({
    provider,
    text: t,
    onChange,
    renderLimits,
}: Props<Status>) {
    const common = useText(SHARED);
    const [status, setStatus] = useState<Status | null>(null);
    const [note, setNote] = useState("");
    const [busy, setBusy] = useState(false);
    const [command, setCommand] = useState("");
    const [copied, setCopied] = useState(false);
    const [polls, setPolls] = useState(0);
    const [confirm, setConfirm] = useState(false);
    const wasPlan = useRef<boolean | null | undefined>(undefined);
    const reading = useRef(false);
    const opening = useRef<{ returned: boolean } | null>(null);

    const load = useCallback(
        async (refresh: boolean) => {
            if (reading.current) return;
            reading.current = true;
            try {
                const next = await provider.read(refresh);
                const connected = isConnected(next);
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
                setNote(`${common.failed} ${errorMessage(error)}`);
            } finally {
                reading.current = false;
            }
        },
        [provider, common, onChange]
    );

    useDeferredLoad(useCallback(() => load(false), [load]));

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
        // The system browser can return while the login request is still in flight.
        if (opening.current) opening.current.returned = true;
        else if (polls > 0) void load(true);
    }, [load, polls]);
    const signInLeft = useSignInReturn(probeOnReturn);

    const signIn = async () => {
        setBusy(true);
        setNote("");
        opening.current = { returned: false };
        signInLeft();
        try {
            const done = await provider.signIn();
            setCommand(done.command);
            setNote(done.opened ? t.opened : "");
            setCopied(false);
            if (!done.opened && !done.command) {
                // Continue after Disconnect, still signed in: nothing to wait for.
                await load(true);
            } else {
                setPolls(POLL_TRIES);
                if (opening.current.returned) void load(true);
            }
        } catch (error) {
            setNote(`${common.failed} ${errorMessage(error)}`);
        } finally {
            opening.current = null;
            setBusy(false);
        }
    };

    const recheck = async () => {
        setBusy(true);
        await load(true);
        setBusy(false);
    };

    const disconnect = async () => {
        if (!confirm) {
            setConfirm(true);
            return;
        }
        setBusy(true);
        setNote("");
        try {
            await provider.disconnect();
            await load(false);
            setNote(common.disconnected);
        } catch (error) {
            setNote(`${common.failed} ${errorMessage(error)}`);
        } finally {
            setConfirm(false);
            setBusy(false);
        }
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
    const connected = status && isConnected(status);
    const paused = Boolean(status?.disconnected && check && isSignedIn(check));
    const manage = status && (
        <Link className={styles.link} href="/control-plane/usage#provider-limits">
            {common.manage}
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
            {paused && <p className={styles.warn}>{common.paused}</p>}
            {check?.installed && !connected && !paused && (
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
                    <span className={styles.help}>{common.typeIt}</span>
                    <div className={styles.row}>
                        <code className={styles.mono}>{command}</code>
                        <Button onClick={() => void copy()}>
                            {copied ? common.copied : common.copy}
                        </Button>
                    </div>
                </div>
            )}
            {/* Above the buttons, so they stay at the foot of the card. */}
            {note && (note !== t.opened || polls > 0) && (
                <p className={styles.help} role="status">
                    {note}
                </p>
            )}
            {status && (
                <div className={`${styles.row} ${providerStyles.actions}`}>
                    {check?.installed && !connected && (
                        <Button variant="go" disabled={busy} onClick={() => void signIn()}>
                            {t.signIn}
                        </Button>
                    )}
                    <Button disabled={busy} onClick={() => void recheck()}>
                        {common.recheck}
                    </Button>
                    {connected && (
                        <Button disabled={busy} onClick={() => void disconnect()}>
                            {confirm ? common.confirm : common.disconnect}
                        </Button>
                    )}
                </div>
            )}
        </Card>
    );
}
