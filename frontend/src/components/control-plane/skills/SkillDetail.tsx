/**
 * @file frontend/src/components/control-plane/skills/SkillDetail.tsx
 * @description An imported skill on the SKILL page: its state, its whole text
 * and the warnings found in it, turned on or off, and removed.
 */
"use client";

import { useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import { TEXT } from "@/components/control-plane/skills/skillsText";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import type { ImportedSkill, ImportedSkillDetail } from "@/lib/api/tools";
import { useLanguage, useText } from "@/lib/i18n";
import { WARNING_TEXT, sourceLabel } from "@/lib/nucleo/tools";

export function StateBadge({ skill }: { skill: ImportedSkill }) {
    const t = useText(TEXT);
    return skill.enabled ? <Badge tone="ok">{t.on}</Badge> : <Badge>{t.off}</Badge>;
}

export default function SkillDetail({
    skill,
    busy,
    onToggle,
    onDelete,
}: {
    skill: ImportedSkillDetail;
    busy: boolean;
    onToggle: (enabled: boolean) => void;
    onDelete: () => void;
}) {
    const lang = useLanguage();
    const t = TEXT[lang];
    const [confirming, setConfirming] = useState(false);

    return (
        <Card as="section" aria-label={`Skill ${skill.name}`}>
            <div className={styles.head}>
                <h2 className={styles.runTitle}>{skill.name}</h2>
                <StateBadge skill={skill} />
                <div className={styles.headEnd}>
                    {skill.enabled ? (
                        <Button disabled={busy} onClick={() => onToggle(false)}>
                            {t.turnOff}
                        </Button>
                    ) : (
                        <Button variant="go" disabled={busy} onClick={() => onToggle(true)}>
                            {t.turnOn}
                        </Button>
                    )}
                    {confirming ? (
                        <>
                            <Button variant="danger" disabled={busy} onClick={onDelete}>
                                {t.confirmDelete}
                            </Button>
                            <Button onClick={() => setConfirming(false)}>{t.cancel}</Button>
                        </>
                    ) : (
                        <Button
                            variant="danger"
                            disabled={busy}
                            onClick={() => setConfirming(true)}
                        >
                            {t.delete}
                        </Button>
                    )}
                </div>
            </div>

            <p className={styles.help}>{skill.description}</p>

            <dl className={styles.facts}>
                <dt>{t.source}</dt>
                <dd className={styles.mono}>{sourceLabel(skill.source)}</dd>
                <dt>{t.fingerprint}</dt>
                <dd className={styles.mono}>{skill.sha256.slice(0, 16)}…</dd>
                <dt>{t.size}</dt>
                <dd className={styles.mono}>{t.chars(skill.chars)}</dd>
            </dl>

            {skill.warnings.length > 0 ? (
                <div
                    className={styles.stack}
                    style={{ gap: 6 }}
                    role="list"
                    aria-label={t.toCheckList}
                >
                    {skill.warnings.map((code) => (
                        <div key={code} role="listitem" className={styles.issue} data-tone="warn">
                            <span className={styles.warn}>{t.toCheck}</span>
                            <span>{WARNING_TEXT[lang][code] ?? code}</span>
                        </div>
                    ))}
                </div>
            ) : (
                <p className={styles.muted}>{t.clean}</p>
            )}

            {!skill.enabled && <p className={styles.warn}>{t.readFirst}</p>}

            <pre className={styles.pre} aria-label={t.skillText}>
                {skill.content}
            </pre>
        </Card>
    );
}
