/**
 * @file frontend/src/components/control-plane/tools/SkillCard.tsx
 * @description A skill on the STRUMENTI page with its tools: each one with
 * its switch, what it does, its risk and what it touches; the risk of an MCP
 * tool is the owner's to set (ADR-033).
 */
"use client";

import Link from "next/link";

import common from "@/components/control-plane/control.module.css";
import styles from "@/components/control-plane/forms.module.css";
import Badge from "@/components/ui/Badge";
import Card from "@/components/ui/Card";
import { Field } from "@/components/ui/Field";
import { Toggle } from "@/components/ui/Field";
import type { Risk, SkillGroup, ToolInfo } from "@/lib/api/tools";
import { useLanguage } from "@/lib/i18n";
import { RISK_LABELS, SKILL_TEXT, SOURCE_TEXT, TOOL_TEXT, skillTitle } from "@/lib/nucleo/tools";

import { RISKS, TEXT } from "./toolsText";
import Select from "@/components/ui/Select";

function ToolRow({
    tool,
    busy,
    onToggle,
    onRisk,
}: {
    tool: ToolInfo;
    busy: boolean;
    onToggle: (tool: ToolInfo, enabled: boolean) => void;
    /** Only MCP tools: their risk is the owner's to set. */
    onRisk?: (tool: ToolInfo, risk: Risk) => void;
}) {
    const lang = useLanguage();
    const t = TEXT[lang];
    const risk = RISK_LABELS[lang][tool.risk] ?? RISK_LABELS[lang].medium;

    return (
        <li className={styles.tool} data-enabled={tool.enabled}>
            <Toggle
                checked={tool.enabled}
                disabled={busy}
                onChange={(event) => onToggle(tool, event.target.checked)}
                aria-label={t.toolState(tool.name, tool.enabled)}
            />
            <div className={styles.toolBody}>
                <span className={styles.toolName}>{tool.name}</span>
                <span className={common.help}>
                    {TOOL_TEXT[lang][tool.name] ?? tool.description}
                </span>
                <span className={common.row}>
                    <Badge tone={risk.tone}>{risk.label}</Badge>
                    {tool.requires_approval && <Badge tone="warn">{t.alwaysAsks}</Badge>}
                    {tool.network && <Badge>{t.network}</Badge>}
                    {tool.filesystem && <Badge>{t.file}</Badge>}
                    {tool.modifies_files && <Badge>{t.modifiesFiles}</Badge>}
                    {tool.untrusted_output && <Badge tone="live">{t.external}</Badge>}
                </span>
                {onRisk && (
                    <Field>
                        {t.risk}
                        <Select
                            value={tool.risk}
                            disabled={busy}
                            aria-label={t.riskOf(tool.name)}
                            onChange={(event) => onRisk(tool, event.target.value as Risk)}
                        >
                            {RISKS.map((value) => (
                                <option key={value} value={value}>
                                    {t.riskChoices[value]}
                                </option>
                            ))}
                        </Select>
                    </Field>
                )}
            </div>
        </li>
    );
}

export default function SkillCard({
    skill,
    busy,
    onToggle,
    onRisk,
}: {
    skill: SkillGroup;
    busy: boolean;
    onToggle: (tool: ToolInfo, enabled: boolean) => void;
    onRisk: (tool: ToolInfo, risk: Risk) => void;
}) {
    const lang = useLanguage();
    const t = TEXT[lang];
    const mcp = skill.source === "mcp";
    const title = skillTitle(skill.name, lang);

    return (
        <Card as="section" aria-label={title}>
            <div className={styles.settingHead}>
                <h3 className={styles.settingLabel}>{title}</h3>
                <span className={styles.source}>
                    {SOURCE_TEXT[lang][skill.source]} · {skill.name}
                </span>
            </div>
            <p className={common.help}>
                {SKILL_TEXT[lang][skill.name]?.description ?? skill.description}
            </p>
            {skill.tools.length ? (
                <ul className={common.plain}>
                    {skill.tools.map((tool) => (
                        <ToolRow
                            key={tool.name}
                            tool={tool}
                            busy={busy}
                            onToggle={onToggle}
                            onRisk={mcp ? onRisk : undefined}
                        />
                    ))}
                </ul>
            ) : (
                <p className={common.muted}>
                    {skill.source === "imported" ? (
                        <>
                            {t.noSkill}{" "}
                            <Link href="/control-plane/skills" className={common.link}>
                                {t.importThem}
                            </Link>
                            .
                        </>
                    ) : mcp ? (
                        t.noMcp
                    ) : (
                        t.noTools
                    )}
                </p>
            )}
        </Card>
    );
}
