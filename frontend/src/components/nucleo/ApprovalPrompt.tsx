/**
 * @file frontend/src/components/nucleo/ApprovalPrompt.tsx
 * @description The oldest pending approval, decided from the Nucleo: the
 * exact call, its arguments and the time left. The others wait their turn
 * (the Approvals page lists them all).
 */
"use client";

import Link from "next/link";

import {
    type ApprovalRequest,
    type Decision,
    approvalConsequence,
    secondsLeft,
} from "@/components/control-plane/ApprovalCard";

import styles from "./nucleo.module.css";
import runs from "./runs.module.css";
import { catalog, useLanguage } from "@/lib/i18n";
import { useClock } from "@/lib/useClock";

const TEXT = catalog("ApprovalPrompt.TEXT", {
    en: {
        approvalFor: (tool: string) => `Approval for ${tool}`,
        announce: (tool: string, risk: string) =>
            `Approval requested: ${tool}, risk ${risk}. Allow or Deny are below the sphere.`,
        title: "APPROVAL REQUESTED",
        noArguments: "Arguments not available: open the run before allowing.",
        waiting: (seconds: number) =>
            `The engine is waiting for your decision · expires in ${seconds}s`,
        expired: "Expired",
        allow: "Allow",
        deny: "Deny",
        more: (count: number) => `+${count} waiting`,
    },
    it: {
        approvalFor: (tool: string) => `Approvazione per ${tool}`,
        announce: (tool: string, risk: string) =>
            `Approvazione richiesta: ${tool}, rischio ${risk}. Consenti o Nega sono sotto la sfera.`,
        title: "APPROVAZIONE RICHIESTA",
        noArguments: "Argomenti non disponibili: apri la run prima di consentire.",
        waiting: (seconds: number) => `Il motore aspetta la tua decisione · scade tra ${seconds}s`,
        expired: "Scaduta",
        allow: "Consenti",
        deny: "Nega",
        more: (count: number) => `+${count} in attesa`,
    },
});

/** `key: value` per line; nested values stay JSON. Short enough to read at a glance. */
export function formatArguments(args: Record<string, unknown>): string {
    return Object.entries(args)
        .map(
            ([key, value]) => `${key}: ${typeof value === "string" ? value : JSON.stringify(value)}`
        )
        .join("\n");
}

export default function ApprovalPrompt({
    pending,
    busy,
    onDecide,
}: {
    pending: ApprovalRequest[];
    busy: boolean;
    onDecide: (id: string, decision: Decision) => void;
}) {
    const lang = useLanguage();
    const [now] = useClock(true);

    const item = pending[0];
    const t = TEXT[lang];
    // Always in the page, so a screen reader hears a request the moment it comes.
    const announcement = (
        <p className="sr-only" aria-live="assertive" data-testid="approval-announcement">
            {item ? t.announce(item.tool, item.risk.toUpperCase()) : ""}
        </p>
    );
    if (!item) {
        return announcement;
    }

    const remaining = secondsLeft(item.expires_at, now);
    const disabled = busy || remaining === 0;
    const consequence = approvalConsequence(item.tool, lang);

    return (
        <>
            {announcement}
            <div
                className={`${styles.approval} rise`}
                role="dialog"
                aria-label={t.approvalFor(item.tool)}
            >
                <div className={styles.approvalTitle}>
                    {t.title} · {item.risk.toUpperCase()}
                </div>
                <div className={styles.approvalWhat}>{item.tool}</div>
                {item.arguments ? (
                    <pre>{formatArguments(item.arguments)}</pre>
                ) : (
                    <div className={styles.approvalWhy}>{t.noArguments}</div>
                )}
                <div className={styles.approvalWhy}>
                    {remaining > 0 ? t.waiting(remaining) : t.expired}
                </div>
                {consequence && <div className={styles.approvalWhy}>{consequence}</div>}
                <div className={runs.row}>
                    <button
                        type="button"
                        className={`${runs.btn} ${runs.go}`}
                        disabled={disabled || (item.requires_screen && !item.arguments)}
                        onClick={() => onDecide(item.id, "allow")}
                    >
                        {t.allow}
                    </button>
                    <button
                        type="button"
                        className={runs.btn}
                        disabled={disabled}
                        onClick={() => onDecide(item.id, "deny")}
                    >
                        {t.deny}
                    </button>
                    {pending.length > 1 && (
                        <Link className={runs.more} href="/control-plane/approvals">
                            {t.more(pending.length - 1)}
                        </Link>
                    )}
                </div>
            </div>
        </>
    );
}
