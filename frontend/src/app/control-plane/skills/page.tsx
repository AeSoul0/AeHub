/**
 * @file frontend/src/app/control-plane/skills/page.tsx
 * @description Skills (F5, ADR-026): import a skill in the SKILL.md format
 * (Claude Code, Codex, OpenClaw) from a link or a file, read it, turn it on
 * or off, remove it.
 *
 * A skill is imported off, and the page shows its whole text and the
 * warnings found in it before it can be turned on. Only the text is
 * imported: files the skill bundles are not, and nothing runs. The agent
 * reads an enabled skill through the use_skill tool as untrusted content,
 * so after reading it every high-risk action waits for an approval.
 *
 * Skills and plugins can also be browsed and installed from GitHub
 * marketplaces (SkillBrowser, ADR-110): they arrive off in the same list.
 *
 * GET /api/skills, GET /api/skills/{id}, POST /api/skills/import,
 * PUT /api/skills/{id}, DELETE /api/skills/{id}; every change is audited.
 */
"use client";

import React, { useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import lists from "@/components/control-plane/lists.module.css";
import SkillBrowser from "@/components/control-plane/skills/SkillBrowser";
import SkillDetail, { StateBadge } from "@/components/control-plane/skills/SkillDetail";
import { TEXT } from "@/components/control-plane/skills/skillsText";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import { Check, Field } from "@/components/ui/Field";
import { LoadError, Loading } from "@/components/ui/LoadState";
import { deleteJson, getJson, postJson, putJson } from "@/lib/api/client";
import type { Schemas } from "@/lib/api/types";
import type { ImportedSkill, ImportedSkillDetail } from "@/lib/api/tools";
import { useLanguage } from "@/lib/i18n";
import { errorMessage } from "@/lib/errors";
import { useJsonView } from "@/lib/api/useJsonView";

/** The text of a chosen file (FileReader where File.text is missing). */
function readText(file: File): Promise<string> {
    if (typeof file.text === "function") {
        return file.text();
    }
    return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result ?? ""));
        reader.onerror = () => reject(reader.error);
        reader.readAsText(file);
    });
}

export default function SkillsPage() {
    const lang = useLanguage();
    const t = TEXT[lang];
    const { view, error, refresh } = useJsonView<Schemas["ImportedSkills"]>("/api/skills");
    const skills = view?.skills ?? null;
    const [selected, setSelected] = useState<ImportedSkillDetail | null>(null);
    const [mode, setMode] = useState<"url" | "file">("url");
    const [url, setUrl] = useState("");
    const [file, setFile] = useState<File | null>(null);
    const [busy, setBusy] = useState(false);
    const [note, setNote] = useState<string | null>(null);
    const [importError, setImportError] = useState<string | null>(null);

    const open = async (id: string) => {
        try {
            setSelected(
                await getJson<ImportedSkillDetail>(`/api/skills/${encodeURIComponent(id)}`)
            );
            setNote(null);
        } catch (err) {
            setNote(errorMessage(err));
        }
    };

    const submit = async (event: React.FormEvent) => {
        event.preventDefault();
        setBusy(true);
        setImportError(null);
        setNote(null);
        try {
            const body =
                mode === "url"
                    ? { url: url.trim() }
                    : {
                          content: file ? await readText(file) : "",
                          filename: file?.name ?? "SKILL.md",
                      };
            const imported = await postJson<Schemas["SkillImported"]>("/api/skills/import", body);
            setSelected(imported);
            setUrl("");
            setFile(null);
            setNote(
                !imported.replaced
                    ? t.imported(imported.name)
                    : imported.changed
                      ? t.updated(imported.name)
                      : t.same(imported.name)
            );
            await refresh();
        } catch (err) {
            setImportError(errorMessage(err));
        } finally {
            setBusy(false);
        }
    };

    const toggle = async (enabled: boolean) => {
        if (!selected) {
            return;
        }
        setBusy(true);
        try {
            const updated = await putJson<ImportedSkill>(
                `/api/skills/${encodeURIComponent(selected.id)}`,
                { enabled }
            );
            setSelected({ ...selected, ...updated });
            setNote(enabled ? t.turnedOn(updated.name) : t.turnedOff(updated.name));
            await refresh();
        } catch (err) {
            setNote(errorMessage(err));
        } finally {
            setBusy(false);
        }
    };

    const remove = async () => {
        if (!selected) {
            return;
        }
        setBusy(true);
        try {
            await deleteJson(`/api/skills/${encodeURIComponent(selected.id)}`);
            setNote(t.deleted(selected.name));
            setSelected(null);
            await refresh();
        } catch (err) {
            setNote(errorMessage(err));
        } finally {
            setBusy(false);
        }
    };

    const ready = mode === "url" ? url.trim().startsWith("https://") : file !== null;
    const enabled = skills?.filter((skill) => skill.enabled).length ?? 0;

    return (
        <main className={styles.page}>
            <div className={styles.head}>
                <h1 className={styles.title}>{t.title}</h1>
                {skills && (
                    <Badge tone={enabled ? "ok" : undefined}>
                        {t.count(enabled, skills.length)}
                    </Badge>
                )}
                {note && (
                    <span className={styles.muted} role="status">
                        {note}
                    </span>
                )}
            </div>

            <Card as="form" onSubmit={submit} aria-label={t.importSkill}>
                <h2 className={styles.h2}>{t.importSkill}</h2>
                <p className={styles.help}>{t.importHelp}</p>
                <div className={styles.row} role="radiogroup" aria-label={t.from}>
                    <Check>
                        <input
                            type="radio"
                            name="mode"
                            checked={mode === "url"}
                            onChange={() => setMode("url")}
                        />
                        {t.fromLink}
                    </Check>
                    <Check>
                        <input
                            type="radio"
                            name="mode"
                            checked={mode === "file"}
                            onChange={() => setMode("file")}
                        />
                        {t.fromFile}
                    </Check>
                </div>
                <div className={styles.filters}>
                    {mode === "url" ? (
                        // A key per field: the link's text input and the file input
                        // are two elements, not one changed from controlled to not.
                        <Field key="url" className={styles.grow}>
                            {t.link}
                            <input
                                value={url}
                                placeholder="https://github.com/…/skills/name/SKILL.md"
                                spellCheck={false}
                                onChange={(event) => setUrl(event.target.value)}
                            />
                        </Field>
                    ) : (
                        <Field key="file" className={styles.grow}>
                            {t.file}
                            <input
                                type="file"
                                accept=".md,text/markdown,text/plain"
                                onChange={(event) => setFile(event.target.files?.[0] ?? null)}
                            />
                        </Field>
                    )}
                    <Button type="submit" variant="go" disabled={busy || !ready}>
                        {busy ? t.importing : t.import}
                    </Button>
                </div>
                {importError && (
                    <p className={styles.error} role="alert">
                        {importError}
                    </p>
                )}
            </Card>

            <SkillBrowser onChanged={() => void refresh()} />

            {error && (
                <LoadError error={error} onRetry={() => void refresh()}>
                    {t.unavailable}
                </LoadError>
            )}
            {!skills && !error && <Loading />}

            {skills && (
                <div className={lists.skills}>
                    <section className={styles.section} aria-label={t.importedSkills}>
                        <h2 className={styles.h2}>
                            {t.importedTitle} <span>{skills.length}</span>
                        </h2>
                        {skills.length ? (
                            <ul className={styles.plain} style={{ display: "grid", gap: 8 }}>
                                {skills.map((skill) => (
                                    <li key={skill.id}>
                                        <button
                                            type="button"
                                            className={lists.skillItem}
                                            aria-current={
                                                selected?.id === skill.id ? "true" : undefined
                                            }
                                            onClick={() => open(skill.id)}
                                        >
                                            <span className={styles.row}>
                                                <span className={styles.mono}>{skill.name}</span>
                                                <StateBadge skill={skill} />
                                                {skill.warnings.length > 0 && (
                                                    <Badge tone="warn">
                                                        {t.warnings(skill.warnings.length)}
                                                    </Badge>
                                                )}
                                            </span>
                                            <span className={styles.help}>{skill.description}</span>
                                        </button>
                                    </li>
                                ))}
                            </ul>
                        ) : (
                            <p className={styles.muted}>{t.none}</p>
                        )}
                    </section>

                    {selected ? (
                        <SkillDetail
                            key={selected.id}
                            skill={selected}
                            busy={busy}
                            onToggle={toggle}
                            onDelete={remove}
                        />
                    ) : (
                        skills.length > 0 && <p className={styles.muted}>{t.choose}</p>
                    )}
                </div>
            )}
        </main>
    );
}
