/**
 * @file frontend/src/components/control-plane/RunDetailView.tsx
 * @description Presentation of one run as returned by GET /api/runs/{id},
 * in the Nucleo's style (F2).
 *
 * Z2: its types are in runDetailTypes.ts, its texts in runDetailText.ts.
 */
import Link from "next/link";
import React from "react";

import { TEXT } from "@/components/control-plane/runDetailText";
import { type RunDetail } from "@/components/control-plane/runDetailTypes";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import { useLanguage, useText } from "@/lib/i18n";
import { roleName } from "@/lib/nucleo/engineLog";
import { savedStatus } from "@/lib/nucleo/runHistory";
import { estimateLine } from "@/lib/nucleo/estimate";
import { localTime, meters, usd } from "@/lib/nucleo/runMeters";
import {
    EMPTY_USAGE,
    type RunLimits,
    toPlan,
    toUsage,
    type TrackedRun,
} from "@/lib/nucleo/runTypes";
import { runHref } from "@/lib/routes";

import CitedText from "./CitedText";
import styles from "./control.module.css";
import DataTable from "./DataTable";
import runsStyles from "./runs.module.css";
import RunMeters from "./RunMeters";

/** The worker role chosen for the command or by the parent (F8), from the task. */
function chosenRole(task: unknown): string | null {
    if (task && typeof task === "object" && typeof (task as { role?: unknown }).role === "string") {
        return (task as { role: string }).role;
    }
    return null;
}

// Statuses a run can still be cancelled from.
const CANCELLABLE = new Set(["queued", "running", "waiting_approval", "waiting_tool", "retrying"]);

function text(value: unknown): string {
    if (value === null || value === undefined) {
        return "-";
    }
    if (typeof value === "string") {
        return value;
    }
    if (typeof value === "object" && value !== null && "description" in value) {
        return String((value as { description: unknown }).description);
    }
    return JSON.stringify(value, null, 2);
}

export function TrustBadge({ trusted }: { trusted: boolean }) {
    const t = useText(TEXT);
    return trusted ? (
        <Badge tone="ok">{t.trusted}</Badge>
    ) : (
        <Badge tone="warn" title={t.untrustedTitle}>
            {t.untrusted}
        </Badge>
    );
}

function Section({
    title,
    count,
    children,
}: {
    title: string;
    count?: number;
    children: React.ReactNode;
}) {
    return (
        <section className={styles.section}>
            <h2 className={styles.h2}>
                {title.toUpperCase()} {count !== undefined && <span>{count}</span>}
            </h2>
            {children}
        </section>
    );
}

export default function RunDetailView({
    run,
    limits = null,
    timeline,
    onCancel,
}: {
    run: RunDetail;
    limits?: RunLimits | null;
    /** Shown after the task and the parked call (F2). */
    timeline?: React.ReactNode;
    onCancel?: () => void;
}) {
    const lang = useLanguage();
    const t = TEXT[lang];
    const usage = toUsage(run.usage) ?? EMPTY_USAGE;
    const status = savedStatus(run.status, lang);
    const role = chosenRole(run.task);
    const sourceRun =
        run.task &&
        typeof run.task === "object" &&
        "retry_of" in run.task &&
        typeof run.task.retry_of === "string"
            ? run.task.retry_of
            : null;
    const subagents = run.subagents ?? [];
    const plan = toPlan(run.plan) ?? [];
    const tracked: TrackedRun = {
        id: run.run_id,
        parentId: run.parent_run_id,
        task: null,
        status: "finished",
        usage,
        usageAt: 0,
        startedAt: 0,
        endedAt: null,
        steps: [],
    };

    return (
        <div className={styles.stack}>
            <Section title={t.overview}>
                <Card>
                    <dl className={styles.facts}>
                        <dt>{t.status}</dt>
                        <dd data-testid="run-status" className={styles.row}>
                            <Badge tone={status.tone || undefined}>{status.label}</Badge>
                            {onCancel && CANCELLABLE.has(run.status) && (
                                <Button onClick={onCancel} variant="danger">
                                    {t.stop}
                                </Button>
                            )}
                        </dd>
                        <dt>{t.created}</dt>
                        <dd className={styles.mono}>{localTime(run.created_at, lang)}</dd>
                        <dt>{t.attempts}</dt>
                        <dd className={styles.mono}>
                            {run.attempts} / {run.turn ?? "-"}
                        </dd>
                        {sourceRun && (
                            <>
                                <dt>{t.sourceRun}</dt>
                                <dd>
                                    <Link
                                        href={runHref(sourceRun)}
                                        className={`${styles.link} ${styles.mono}`}
                                    >
                                        {sourceRun}
                                    </Link>
                                </dd>
                            </>
                        )}
                        {run.parent_run_id && (
                            <>
                                <dt>{t.parent}</dt>
                                <dd>
                                    <Link
                                        href={runHref(run.parent_run_id)}
                                        className={`${styles.link} ${styles.mono}`}
                                    >
                                        {run.parent_run_id}
                                    </Link>
                                </dd>
                            </>
                        )}
                        <dt>{t.role}</dt>
                        <dd>
                            {role
                                ? t.chosenBy(roleName(role), Boolean(run.parent_run_id))
                                : t.byTriage}
                        </dd>
                        <dt>{t.usage}</dt>
                        <dd className={styles.mono}>
                            {t.usageText(usage.model_calls, usage.tool_calls, usage.total_tokens)}
                            {usage.subagents > 0 &&
                                t.subagentsCost(usage.subagents, usd(usage.subagent_cost))}
                        </dd>
                        <dt>{t.context}</dt>
                        <dd>{run.untrusted_context ? t.readUntrusted : t.onlyTrusted}</dd>
                        <dt>{t.chosenTools}</dt>
                        <dd className={run.exposed_tools ? styles.mono : undefined}>
                            {run.exposed_tools
                                ? run.exposed_tools.join(", ") || t.none
                                : t.allTools}
                        </dd>
                    </dl>
                    <RunMeters items={meters(tracked, limits, 0, lang)} label={t.limits} />
                </Card>
            </Section>

            <Section title={t.task}>
                <pre className={styles.pre}>{text(run.task)}</pre>
            </Section>

            {plan.length > 0 && (
                <Section title={t.plan} count={plan.length}>
                    {run.estimate && (
                        <p className={styles.muted}>{estimateLine(run.estimate, lang)}</p>
                    )}
                    <Card as="ol" aria-label={t.plan}>
                        {plan.map((step, number) => (
                            <li key={number} data-status={step.status}>
                                {step.text} · <b>{t.stepStatus[step.status]}</b>
                                {step.note ? ` — ${step.note}` : ""}
                            </li>
                        ))}
                    </Card>
                </Section>
            )}

            {subagents.length > 0 && (
                <Section title={t.subagents} count={subagents.length}>
                    <Card>
                        <ul className={runsStyles.subagents} aria-label={t.subagentsOf}>
                            {subagents.map((child) => {
                                const childStatus = savedStatus(child.status, lang);
                                return (
                                    <li key={child.run_id}>
                                        <Link
                                            href={runHref(child.run_id)}
                                            className={`${styles.link} ${styles.mono}`}
                                        >
                                            {child.run_id.slice(0, 8)}
                                        </Link>
                                        <Badge>{roleName(child.role) || t.subagent}</Badge>
                                        <Badge tone={childStatus.tone || undefined}>
                                            {childStatus.label}
                                        </Badge>
                                        <span className={styles.mono}>{usd(child.cost)}</span>
                                        {child.task && (
                                            <span className={styles.muted}>{child.task}</span>
                                        )}
                                    </li>
                                );
                            })}
                        </ul>
                    </Card>
                </Section>
            )}

            {run.pending_tool_call && (
                <Section title={t.waiting}>
                    <Card amber>
                        <p className={styles.mono}>{run.pending_tool_call.tool_name}</p>
                        <pre className={styles.pre}>
                            {JSON.stringify(run.pending_tool_call.arguments, null, 2)}
                        </pre>
                        {run.queued_tool_calls.length > 0 && (
                            <p className={styles.muted}>
                                {t.then}{" "}
                                {run.queued_tool_calls.map((call) => call.tool_name).join(", ")}
                            </p>
                        )}
                        <Link href="/control-plane/approvals" className={styles.link}>
                            {t.decide}
                        </Link>
                    </Card>
                </Section>
            )}

            {timeline}

            {(run.result !== null || run.error || run.errors.length > 0) && (
                <Section title={t.outcome}>
                    {run.result !== null && (
                        <pre className={styles.pre}>
                            <CitedText text={text(run.result)} />
                        </pre>
                    )}
                    {run.error && <p className={styles.error}>{run.error}</p>}
                    {run.errors.length > 0 && (
                        <ul className={styles.lines}>
                            {run.errors.map((item, index) => (
                                <li key={index} className={styles.error}>
                                    {item}
                                </li>
                            ))}
                        </ul>
                    )}
                    {run.last_feedback && (
                        <p className={styles.muted}>
                            {t.criticNote} {run.last_feedback}
                        </p>
                    )}
                </Section>
            )}

            <Section title={t.toolResults} count={run.observations.length}>
                {run.observations.length === 0 ? (
                    <p className={styles.muted}>{t.noResults}</p>
                ) : (
                    <ol className={`${styles.section} ${styles.plain}`}>
                        {run.observations.map((observation, index) => (
                            <Card key={observation.tool_call_id ?? index} as="li">
                                <div className={styles.row}>
                                    <span className={styles.mono}>{observation.tool_name}</span>
                                    <TrustBadge trusted={observation.trusted} />
                                    {!observation.succeeded && <Badge tone="bad">{t.failed}</Badge>}
                                    {observation.modified_file && (
                                        <span className={`${styles.muted} ${styles.mono}`}>
                                            {t.wrote(observation.modified_file)}
                                        </span>
                                    )}
                                </div>
                                <pre className={styles.pre}>{observation.content}</pre>
                            </Card>
                        ))}
                    </ol>
                )}
            </Section>

            <Section title={t.audit} count={run.audit.length}>
                {run.audit.length === 0 ? (
                    <p className={styles.muted}>{t.noAudit}</p>
                ) : (
                    <DataTable headings={[t.time, t.tool, t.risk, t.decision, t.result]}>
                        <tbody>
                            {run.audit.map((entry) => (
                                <tr key={entry.id}>
                                    <td className={styles.mono}>{entry.timestamp}</td>
                                    <td className={styles.mono}>{entry.tool_name}</td>
                                    <td className={styles.mono}>{entry.risk.toUpperCase()}</td>
                                    <td className={styles.mono}>{entry.decision ?? "-"}</td>
                                    <td>
                                        {entry.decision === "EXECUTING" ? (
                                            <Badge>{t.toolStarted}</Badge>
                                        ) : (
                                            <Badge tone={entry.success ? "ok" : "bad"}>
                                                {entry.success ? "ok" : (entry.error ?? t.failed)}
                                            </Badge>
                                        )}
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </DataTable>
                )}
            </Section>
        </div>
    );
}
