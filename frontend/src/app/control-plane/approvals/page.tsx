/**
 * @file frontend/src/app/control-plane/approvals/page.tsx
 * @description Human-in-the-loop approval queue (spec 3.4).
 *
 * Lists the pending approval requests of the caller's workspace from
 * GET /api/approvals and decides them with POST /api/approvals/{id}.
 * Each decision covers one exact tool call, whose arguments are shown:
 * there is no "always allow". Requests left undecided past their TTL are
 * denied by the backend. The list is re-read on live workspace events
 * (approval requested or decided), not on a timer.
 */
"use client";

import { useEffect, useState } from "react";

import ApprovalCard, {
    type ApprovalRequest,
    type Decision,
} from "@/components/control-plane/ApprovalCard";
import styles from "@/components/control-plane/control.module.css";
import LiveBadge from "@/components/control-plane/LiveBadge";
import Button from "@/components/ui/Button";
import { Empty, Loading, LoadError } from "@/components/ui/LoadState";
import { postJson } from "@/lib/api/client";
import { useLiveRefresh } from "@/lib/api/events";
import { catalog, useText } from "@/lib/i18n";
import { askNotifyPermission, notifyState, type NotifyState } from "@/lib/notify";
import { errorMessage } from "@/lib/errors";
import { useClock } from "@/lib/useClock";
import { useJsonView } from "@/lib/api/useJsonView";

const TEXT = catalog("control-plane.approvals.page.TEXT", {
    en: {
        title: "APPROVALS",
        intro: "Each decision covers one call only, with the arguments shown: there is no permanent consent. Without an answer, the call is denied when it expires.",
        none: "No approval waiting.",
        notify: {
            granted: "System notifications are on: a request reaches you even with ÆHub minimized.",
            default: "Turn on the system notifications to see a request even with ÆHub minimized.",
            denied: "The browser blocks the notifications of ÆHub: allow them in the site settings (the icon left of the address).",
            unsupported:
                "This window cannot show system notifications: the tab title counts the requests.",
        },
        enable: "Turn on notifications",
        voice: 'You can also answer Aurora in a word: "yes", "go ahead", "no", "cancel".',
    },
    it: {
        title: "APPROVAZIONI",
        intro: "Ogni decisione vale per una sola chiamata, con gli argomenti mostrati: non esiste un consenso permanente. Senza risposta, alla scadenza la chiamata viene negata.",
        none: "Nessuna approvazione in attesa.",
        notify: {
            granted:
                "Le notifiche del sistema sono attive: una richiesta ti arriva anche con ÆHub ridotto a icona.",
            default:
                "Attiva le notifiche del sistema per vedere una richiesta anche con ÆHub ridotto a icona.",
            denied: "Il browser blocca le notifiche di ÆHub: consentile dalle impostazioni del sito (l'icona a sinistra dell'indirizzo).",
            unsupported:
                "Questa finestra non può mostrare notifiche del sistema: il titolo della scheda conta le richieste.",
        },
        enable: "Attiva le notifiche",
        voice: 'Puoi anche rispondere ad Aurora con una parola: "sì", "vai pure", "no", "annulla".',
    },
});

// Renders the approvals interface where users can decide pending tool calls
export default function ApprovalsPage() {
    const t = useText(TEXT);
    const pending = useJsonView<ApprovalRequest[]>("/api/approvals");
    const { view: approvals, error, refresh } = pending;
    const [busyId, setBusyId] = useState<string | null>(null);
    const [now] = useClock(true);
    const [notify, setNotify] = useState<NotifyState>("unsupported");

    useEffect(() => {
        const read = setTimeout(() => setNotify(notifyState()), 0);
        return () => clearTimeout(read);
    }, []);

    const live = useLiveRefresh(refresh, ["approval.requested", "approval.decided"]);

    const decide = async (id: string, decision: Decision) => {
        setBusyId(id);
        try {
            await postJson(`/api/approvals/${encodeURIComponent(id)}`, { decision });
            pending.setView((current) => current?.filter((item) => item.id !== id) ?? null);
            pending.setError(null);
        } catch (err) {
            pending.setError(errorMessage(err));
            await refresh();
        } finally {
            setBusyId(null);
        }
    };

    return (
        <div className={styles.page}>
            <div className={styles.head}>
                <h1 className={styles.title}>{t.title}</h1>
                <LiveBadge state={live} />
            </div>

            <p className={styles.muted}>{t.intro}</p>
            <p className={styles.help}>{t.voice}</p>
            <div className={styles.row}>
                <p className={styles.help}>{t.notify[notify]}</p>
                {notify === "default" && (
                    <Button onClick={async () => setNotify(await askNotifyPermission())}>
                        {t.enable}
                    </Button>
                )}
            </div>

            {error && <LoadError error={error} onRetry={() => void refresh()} />}

            {approvals === null ? (
                !error && <Loading />
            ) : approvals.length === 0 ? (
                <Empty>{t.none}</Empty>
            ) : (
                <div className={styles.stack}>
                    {approvals.map((item) => (
                        <ApprovalCard
                            key={item.id}
                            item={item}
                            now={now}
                            busy={busyId === item.id}
                            onDecide={decide}
                        />
                    ))}
                </div>
            )}
        </div>
    );
}
