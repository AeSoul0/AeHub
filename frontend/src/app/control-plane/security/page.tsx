/**
 * @file frontend/src/app/control-plane/security/page.tsx
 * @description Security (M11, restyled in F5): the audit trail of the
 * workspace, the integrity of its hash chain, and the provenance of what
 * the tools returned.
 *
 * GET /api/audit returns the latest tool calls recorded by the Tool Gateway
 * (who, which tool, risk, policy decision, outcome) and the Control Plane
 * changes (settings, imported skills), re-verifies the append-only hash
 * chain (a deleted or modified row shows up here) and says for each tool
 * whether its output is untrusted content. The list follows live run
 * events.
 */
"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import DataTable from "@/components/control-plane/DataTable";
import LiveBadge from "@/components/control-plane/LiveBadge";
import Badge from "@/components/ui/Badge";
import Card from "@/components/ui/Card";
import { Check, Field } from "@/components/ui/Field";
import { LoadError, Loading } from "@/components/ui/LoadState";
import { getJson } from "@/lib/api/client";
import { useLiveRefresh } from "@/lib/api/events";
import { catalog, localeOf, useLanguage, type Lang } from "@/lib/i18n";
import { ACTION_TEXT, DECISION_TEXT, RISK_LABELS } from "@/lib/nucleo/tools";
import { runHref } from "@/lib/routes";
import type { Schemas } from "@/lib/api/types";
import { formatTime } from "@/lib/time";
import { errorMessage } from "@/lib/errors";
import { useDeferredLoad } from "@/lib/useDeferredLoad";
import Select from "@/components/ui/Select";

type AuditView = Schemas["AuditView"];

// Decisions the Tool Gateway records (EXECUTING is written before the tool
// runs: audit is fail-closed).
const DECISIONS = ["", "ALLOW", "DENY", "EXECUTING", "CACHED", "ERROR", "CANCELLED"] as const;

const TEXT = catalog("control-plane.security.page.TEXT", {
    en: {
        title: "SECURITY",
        unavailable: "Audit not available:",
        chain: "Audit chain",
        intact: "intact",
        broken: "broken",
        verified: (count: number) => `${count} records verified: none was removed or changed.`,
        signed: (seq: number) =>
            `Signed with a key that is not in the database up to record ${seq}: a rewritten chain would not pass.`,
        unsigned: `No signed checkpoint yet: the first comes at record 100.`,
        brokenAt: (seq: number | null, reason: string | null) =>
            `Broken at record ${seq}: ${reason}. Someone removed or changed a row.`,
        chainHelp:
            "Every tool call and every change from the Control Plane (settings, skills) is written before it happens, linked to the previous one by a hash. No audit record, no action.",
        provenance: "Provenance",
        untrusted: "Untrusted content",
        untrustedHelp:
            "Web pages, files, MCP servers and imported skills are external content: they can hide instructions. After reading one, the run is marked and every high-risk action waits for your approval; the same goes for commands given by voice. Each run's view says whether it read external content and which tools it could use. Which tools return external content is shown in",
        tools: "Tools",
        log: "Log",
        decision: "Decision",
        all: "all",
        tool: "Tool",
        allTools: "all",
        externalOnly: "external content only",
        empty: "No entries in the audit.",
        time: "Time",
        risk: "Risk",
        outcome: "Outcome",
        run: "Run",
        returnsExternal: "returns external content",
        short: { low: "low", medium: "medium", high: "high" } as Record<string, string>,
        writtenBefore: "written before running",
        failed: "failed",
    },
    it: {
        title: "SICUREZZA",
        unavailable: "Audit non disponibile:",
        chain: "Catena dell'audit",
        intact: "integra",
        broken: "rotta",
        verified: (count: number) =>
            `${count} record verificati: nessuno è stato tolto o cambiato.`,
        signed: (seq: number) =>
            `Firmata con una chiave che non sta nel database fino al record ${seq}: una catena riscritta non passerebbe.`,
        unsigned: `Ancora nessun punto firmato: il primo arriva al record 100.`,
        brokenAt: (seq: number | null, reason: string | null) =>
            `Rotta al record ${seq}: ${reason}. Qualcuno ha tolto o cambiato una riga.`,
        chainHelp:
            "Ogni chiamata a un tool e ogni cambio dal Control Plane (impostazioni, skill) viene scritto prima di avvenire, legato al precedente con un hash. Senza scrittura nell'audit, niente azione.",
        provenance: "Provenienza",
        untrusted: "Contenuti non affidabili",
        untrustedHelp:
            "Pagine web, file, server MCP e skill importate sono contenuto esterno: possono contenere istruzioni nascoste. Dopo averne letto uno, la run è segnata e ogni azione a rischio alto aspetta la tua approvazione; lo stesso vale per i comandi dati a voce. La vista di ogni run dice se ha letto contenuti esterni e quali tool ha potuto usare. Quali tool restituiscono contenuto esterno lo vedi in",
        tools: "Strumenti",
        log: "Registro",
        decision: "Decisione",
        all: "tutte",
        tool: "Tool",
        allTools: "tutti",
        externalOnly: "solo contenuto esterno",
        empty: "Nessuna voce nell'audit.",
        time: "Ora",
        risk: "Rischio",
        outcome: "Esito",
        run: "Run",
        returnsExternal: "restituisce contenuto esterno",
        short: { low: "basso", medium: "medio", high: "alto" } as Record<string, string>,
        writtenBefore: "scritto prima di eseguire",
        failed: "non riuscito",
    },
});

export default function SecurityPage() {
    const lang = useLanguage();
    const t = TEXT[lang];
    const [view, setView] = useState<AuditView | null>(null);
    const [decision, setDecision] = useState<(typeof DECISIONS)[number]>("");
    const [tool, setTool] = useState("");
    const [externalOnly, setExternalOnly] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const refresh = useCallback(async () => {
        const params: Record<string, string | number> = { limit: 200 };
        if (decision) {
            params.decision = decision;
        }
        if (tool) {
            params.tool = tool;
        }
        try {
            setView(await getJson<AuditView>("/api/audit", { params }));
            setError(null);
        } catch (err) {
            setError(errorMessage(err));
        }
    }, [decision, tool]);

    const live = useLiveRefresh(refresh, ["run.state", "run.resumed", "approval.decided"]);

    useDeferredLoad(refresh);

    // The tool filter offers what the unfiltered list has shown so far.
    const [seenTools, setSeenTools] = useState<string[]>([]);
    useEffect(() => {
        if (view) {
            const update = setTimeout(
                () =>
                    setSeenTools((current) =>
                        [
                            ...new Set([
                                ...current,
                                ...view.entries.map((entry) => entry.tool_name),
                            ]),
                        ].sort()
                    ),
                0
            );
            return () => clearTimeout(update);
        }
    }, [view]);

    const entries = useMemo(
        () =>
            (view?.entries ?? []).filter(
                (entry) => !externalOnly || entry.untrusted_output === true
            ),
        [view, externalOnly]
    );
    const chain = view?.chain;

    return (
        <main className={styles.page}>
            <div className={styles.head}>
                <h1 className={styles.title}>{t.title}</h1>
                <LiveBadge state={live} />
            </div>

            {error && (
                <LoadError error={error} onRetry={() => void refresh()}>
                    {t.unavailable}
                </LoadError>
            )}
            {!view && !error && <Loading />}

            {chain && (
                <Card as="section" amber={!chain.valid} aria-label={t.chain}>
                    <h2 className={styles.h2}>{t.chain}</h2>
                    <p role="status" className={styles.row}>
                        <Badge tone={chain.valid ? "ok" : "bad"}>
                            {chain.valid ? t.intact : t.broken}
                        </Badge>
                        <span className={chain.valid ? styles.muted : styles.error}>
                            {chain.valid
                                ? t.verified(chain.checked)
                                : t.brokenAt(chain.broken_at_seq, chain.reason)}
                        </span>
                    </p>
                    {chain.valid && (
                        <p className={styles.muted}>
                            {chain.signed_through ? t.signed(chain.signed_through) : t.unsigned}
                        </p>
                    )}
                    <p className={styles.help}>{t.chainHelp}</p>
                </Card>
            )}

            <Card as="section" aria-label={t.provenance}>
                <h2 className={styles.h2}>{t.untrusted}</h2>
                <p className={styles.help}>
                    {t.untrustedHelp}{" "}
                    <Link href="/control-plane/tools" className={styles.link}>
                        {t.tools}
                    </Link>
                    .
                </p>
            </Card>

            <section className={styles.section} aria-label={t.log}>
                <h2 className={styles.h2}>
                    {t.log} <span>{entries.length}</span>
                </h2>
                <div className={styles.filters}>
                    <Field>
                        {t.decision}
                        <Select
                            value={decision}
                            onChange={(event) =>
                                setDecision(event.target.value as (typeof DECISIONS)[number])
                            }
                        >
                            {DECISIONS.map((item) => (
                                <option key={item} value={item}>
                                    {item ? (DECISION_TEXT[lang][item]?.label ?? item) : t.all}
                                </option>
                            ))}
                        </Select>
                    </Field>
                    <Field>
                        {t.tool}
                        <Select value={tool} onChange={(event) => setTool(event.target.value)}>
                            <option value="">{t.allTools}</option>
                            {[...new Set([...seenTools, ...(tool ? [tool] : [])])].map((name) => (
                                <option key={name} value={name}>
                                    {ACTION_TEXT[lang][name] ?? name}
                                </option>
                            ))}
                        </Select>
                    </Field>
                    <Check>
                        <input
                            type="checkbox"
                            checked={externalOnly}
                            onChange={(event) => setExternalOnly(event.target.checked)}
                        />
                        {t.externalOnly}
                    </Check>
                </div>

                {view && entries.length === 0 ? (
                    <p className={styles.muted}>{t.empty}</p>
                ) : (
                    <DataTable headings={[t.time, t.tool, t.risk, t.decision, t.outcome, t.run]}>
                        <tbody>
                            {entries.map((entry) => {
                                const level = entry.risk?.toLowerCase() ?? "";
                                const risk =
                                    RISK_LABELS[lang][level as keyof (typeof RISK_LABELS)[Lang]];
                                const verdict = entry.decision
                                    ? DECISION_TEXT[lang][entry.decision]
                                    : undefined;
                                return (
                                    <tr key={entry.id}>
                                        <td className={styles.num}>
                                            {formatTime(entry.timestamp, localeOf(lang), {
                                                second: "2-digit",
                                            })}
                                        </td>
                                        <td>
                                            <span className={styles.mono}>
                                                {ACTION_TEXT[lang][entry.tool_name] ??
                                                    entry.tool_name}
                                            </span>
                                            {entry.untrusted_output && (
                                                <span className={styles.sub}>
                                                    {t.returnsExternal}
                                                </span>
                                            )}
                                        </td>
                                        <td>
                                            {risk ? (
                                                <Badge tone={risk.tone}>
                                                    {t.short[level] ?? level}
                                                </Badge>
                                            ) : (
                                                entry.risk
                                            )}
                                        </td>
                                        <td>
                                            <Badge tone={verdict?.tone}>
                                                {verdict?.label ?? entry.decision ?? "-"}
                                            </Badge>
                                        </td>
                                        <td className={`${styles.task} ${styles.outcome}`}>
                                            {entry.success ? (
                                                <span className={styles.muted}>ok</span>
                                            ) : entry.decision === "EXECUTING" ? (
                                                <span className={styles.muted}>
                                                    {t.writtenBefore}
                                                </span>
                                            ) : (
                                                <span className={styles.error}>
                                                    {entry.error ?? t.failed}
                                                </span>
                                            )}
                                        </td>
                                        <td className={styles.mono}>
                                            {entry.run_id ? (
                                                <Link
                                                    href={runHref(entry.run_id)}
                                                    className={styles.link}
                                                >
                                                    {entry.run_id.slice(0, 16)}
                                                </Link>
                                            ) : (
                                                <span className={styles.faint}>Control Plane</span>
                                            )}
                                        </td>
                                    </tr>
                                );
                            })}
                        </tbody>
                    </DataTable>
                )}
            </section>
        </main>
    );
}
