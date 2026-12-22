/**
 * @file frontend/src/components/control-plane/skills/PluginDetail.tsx
 * @description A plugin before it is installed (ADR-110): each skill it
 * brings with its description, size and warnings, the ones that cannot be
 * imported and why, and what ÆHub leaves out (commands, agents, hooks, MCP
 * servers, bundled files). Install opens the install window; Uninstall
 * asks in the app's own dialog.
 */
"use client";

import { useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import { HUB_TEXT } from "@/components/control-plane/skills/hubText";
import { TEXT } from "@/components/control-plane/skills/skillsText";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import ConfirmDialog from "@/components/ui/ConfirmDialog";
import type { Schemas } from "@/lib/api/types";
import { useLanguage } from "@/lib/i18n";
import { WARNING_TEXT } from "@/lib/nucleo/tools";

type Detail = Schemas["HubPluginDetail"];

export default function PluginDetail({
    detail,
    busy,
    onInstall,
    onUninstall,
}: {
    detail: Detail;
    busy: boolean;
    onInstall: () => void;
    onUninstall: () => void;
}) {
    const lang = useLanguage();
    const t = HUB_TEXT[lang];
    const skillsText = TEXT[lang];
    const [asking, setAsking] = useState(false);
    const installable = detail.skills.filter((skill) => !skill.error).length;
    const installed = detail.skills.filter((skill) => skill.installed).length;
    const out = detail.left_out;
    const parts = [
        out.commands > 0 && t.commands(out.commands),
        out.agents > 0 && t.agents(out.agents),
        out.hooks && t.hooks,
        out.mcp_servers && t.mcpServers,
        out.bundled_files > 0 && t.bundled(out.bundled_files),
    ].filter((part): part is string => Boolean(part));

    return (
        <Card as="section" aria-label={t.details(detail.name)}>
            <div className={styles.head}>
                <h3 className={styles.runTitle}>{detail.name}</h3>
                {installed > 0 && <Badge tone="ok">{t.installedCount(installed)}</Badge>}
                <div className={styles.headEnd}>
                    <Button variant="go" disabled={busy || installable === 0} onClick={onInstall}>
                        {installed > 0 ? t.reinstall : t.install}
                    </Button>
                    {installed > 0 && (
                        <Button variant="danger" disabled={busy} onClick={() => setAsking(true)}>
                            {t.uninstall}
                        </Button>
                    )}
                </div>
            </div>
            <p className={styles.help}>{detail.description}</p>
            {detail.origin && <p className={styles.muted}>{t.from(detail.origin)}</p>}

            <h4 className={styles.h2}>{t.skillsTitle}</h4>
            {detail.skills.length === 0 ? (
                <p className={styles.muted}>{t.noSkills}</p>
            ) : (
                <ul className={styles.plain} style={{ display: "grid", gap: 8 }}>
                    {detail.skills.map((skill) => (
                        <li key={skill.path} className={styles.stack} style={{ gap: 2 }}>
                            <span className={styles.row}>
                                <span className={styles.mono}>{skill.name ?? skill.folder}</span>
                                {skill.installed && <Badge tone="ok">{t.installedSkill}</Badge>}
                                {skill.error && <Badge tone="warn">{t.cannotImport}</Badge>}
                                {skill.chars !== null && (
                                    <span className={styles.muted}>{t.chars(skill.chars)}</span>
                                )}
                            </span>
                            {skill.description && (
                                <span className={styles.help}>{skill.description}</span>
                            )}
                            {skill.error && <span className={styles.warn}>{skill.error}</span>}
                            {skill.warnings.map((code) => (
                                <span key={code} className={styles.issue} data-tone="warn">
                                    <span className={styles.warn}>{skillsText.toCheck}</span>
                                    <span>
                                        {WARNING_TEXT[lang][
                                            code as keyof (typeof WARNING_TEXT)["en"]
                                        ] ?? code}
                                    </span>
                                </span>
                            ))}
                        </li>
                    ))}
                </ul>
            )}

            <h4 className={styles.h2}>{t.leftOutTitle}</h4>
            {parts.length ? (
                <ul aria-label={t.leftOutTitle}>
                    {parts.map((part) => (
                        <li key={part}>{part}</li>
                    ))}
                </ul>
            ) : (
                <p className={styles.muted}>{t.nothingLeftOut}</p>
            )}
            {detail.truncated && <p className={styles.warn}>{t.truncated}</p>}

            {asking && (
                <ConfirmDialog
                    title={t.uninstallTitle(detail.name)}
                    confirm={t.uninstall}
                    tone="danger"
                    onCancel={() => setAsking(false)}
                    onConfirm={() => {
                        setAsking(false);
                        onUninstall();
                    }}
                >
                    <p>{t.uninstallBody(installed)}</p>
                </ConfirmDialog>
            )}
        </Card>
    );
}
