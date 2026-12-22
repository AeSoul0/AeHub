/**
 * @file frontend/src/components/control-plane/tools/ToolCatalog.tsx
 * @description The skills and their tools on the STRUMENTI page, switched on
 * and off (AEHUB_DISABLED_TOOLS), with the risk of the MCP tools
 * (AEHUB_MCP_TOOL_RISK); and the switched-off names no tool has any more,
 * to remove from the list. Then the sandbox the code runs in, and what
 * happens without Docker (ADR-094).
 */
"use client";

import { useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import { FieldError } from "@/components/control-plane/FieldError";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import ConfirmDialog from "@/components/ui/ConfirmDialog";
import type { SettingChanges } from "@/lib/api/settings";
import {
    disabledValue,
    riskValue,
    type Risk,
    type ToolInfo,
    type ToolsView,
} from "@/lib/api/tools";
import { useText } from "@/lib/i18n";

import SkillCard from "./SkillCard";
import { SANDBOX_TONES, TEXT } from "./toolsText";

interface Props {
    view: ToolsView;
    busy: boolean;
    /** What the backend said about each setting. */
    errors: Record<string, string>;
    apply: (changes: SettingChanges, done: string, confirmMcpDowngrade?: boolean) => void;
}

export default function ToolCatalog({ view, busy, errors, apply }: Props) {
    const t = useText(TEXT);
    // A lower risk waiting for the owner's yes, in the app's own dialog.
    const [lowering, setLowering] = useState<{ tool: ToolInfo; risk: Risk } | null>(null);
    const known = new Set(view.skills.flatMap((skill) => skill.tools).map((tool) => tool.name));
    const stale = view.disabled.filter((name) => !known.has(name));

    const toggle = (tool: ToolInfo, enabled: boolean) =>
        apply(
            { AEHUB_DISABLED_TOOLS: disabledValue(view.disabled, tool.name, enabled) },
            enabled ? t.toolOn(tool.name) : t.toolOff(tool.name)
        );

    const saveRisk = (tool: ToolInfo, risk: Risk, lower: boolean) =>
        apply(
            { AEHUB_MCP_TOOL_RISK: riskValue(view.mcp.risk, tool.name, risk) },
            risk === "high" ? t.riskHigh(tool.name) : t.riskLowered(tool.name, risk),
            lower
        );

    const setRisk = (tool: ToolInfo, risk: Risk) => {
        const order: Record<Risk, number> = { low: 0, medium: 1, high: 2 };
        if (order[risk] < order[tool.risk]) {
            setLowering({ tool, risk });
            return;
        }
        saveRisk(tool, risk, false);
    };

    return (
        <section className={styles.section} aria-label={t.catalog}>
            <h2 className={styles.h2}>
                {t.catalog} <span>{t.skills(view.skills.length)}</span>
            </h2>
            <FieldError errors={errors} name="AEHUB_DISABLED_TOOLS" />
            <FieldError errors={errors} name="AEHUB_MCP_TOOL_RISK" />
            <div className={styles.grid}>
                {view.skills.map((skill) => (
                    <SkillCard
                        key={skill.name}
                        skill={skill}
                        busy={busy}
                        onToggle={toggle}
                        onRisk={setRisk}
                    />
                ))}
            </div>
            {lowering && (
                <ConfirmDialog
                    title={t.lowerTitle(lowering.tool.name)}
                    confirm={t.lowerConfirm}
                    tone="danger"
                    onCancel={() => setLowering(null)}
                    onConfirm={() => {
                        setLowering(null);
                        saveRisk(lowering.tool, lowering.risk, true);
                    }}
                >
                    <p>{t.lowerBody}</p>
                </ConfirmDialog>
            )}
            {stale.length > 0 && (
                <div className={styles.issue} data-tone="warn">
                    <span>
                        {t.stale} <span className={styles.mono}>{stale.join(", ")}</span>
                    </span>
                    <Button
                        variant="link"
                        disabled={busy}
                        onClick={() =>
                            apply(
                                {
                                    AEHUB_DISABLED_TOOLS:
                                        view.disabled.filter((name) => known.has(name)).join(",") ||
                                        null,
                                },
                                t.cleaned
                            )
                        }
                    >
                        {t.removeFromList}
                    </Button>
                </div>
            )}
        </section>
    );
}

/** The sandbox the code runs in: Docker, its image, memory and network; Python without Docker (ADR-095). */
export function SandboxCard({ view }: { view: ToolsView }) {
    const t = useText(TEXT);
    const wasi = view.sandbox.python_without_docker;
    const noDocker = view.sandbox.state === "not_installed" || view.sandbox.state === "not_running";
    const help =
        noDocker && wasi.available
            ? t.wasiHelp[view.sandbox.state]
            : t.dockerHelp[view.sandbox.state];
    return (
        <Card as="section" aria-label={t.sandbox}>
            <h2 className={styles.h2}>{t.sandbox}</h2>
            <dl className={styles.facts}>
                <dt>Docker</dt>
                <dd>
                    <Badge tone={SANDBOX_TONES[view.sandbox.state]}>
                        {t.dockerState[view.sandbox.state]}
                    </Badge>
                </dd>
                <dt>{t.image}</dt>
                <dd className={styles.mono}>{view.sandbox.image}</dd>
                <dt>{t.memory}</dt>
                <dd className={styles.mono}>{view.sandbox.memory_limit}</dd>
                <dt>{t.net}</dt>
                <dd>{view.sandbox.network ? t.netOn : t.netOff}</dd>
                <dt>{t.wasi}</dt>
                <dd>
                    <Badge tone={wasi.available ? "ok" : undefined}>
                        {wasi.available ? t.wasiOn : t.wasiOff}
                    </Badge>
                    {/* Outside the badge: a badge does not wrap, and a phone is 375 px wide. */}
                    {wasi.available && !wasi.downloaded && <span> {t.wasiFirstUse}</span>}
                </dd>
            </dl>
            {help && (
                <p className={styles.help} role="note">
                    {help}
                </p>
            )}
        </Card>
    );
}
