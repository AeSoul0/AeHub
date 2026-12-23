/**
 * @file frontend/src/components/control-plane/skills/SkillBrowser.tsx
 * @description Browse skills and plugins on the SKILL page (roadmap point
 * 10, ADR-110): a source (ÆHub's two GitHub marketplaces, or a repository
 * the owner adds), its plugins with a search, a plugin's details before
 * installing, the install window, uninstall. Installed skills arrive off in
 * the list below, to read before turning them on.
 *
 * GET /api/skill-hub, GET /api/skill-hub/plugin, DELETE /api/skill-hub/plugin,
 * the install routes (InstallDialog), PUT /api/settings for a new source.
 */
"use client";

import React, { useCallback, useMemo, useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import { FieldError } from "@/components/control-plane/FieldError";
import lists from "@/components/control-plane/lists.module.css";
import { HUB_TEXT } from "@/components/control-plane/skills/hubText";
import InstallDialog from "@/components/control-plane/skills/InstallDialog";
import PluginDetail from "@/components/control-plane/skills/PluginDetail";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import { Field } from "@/components/ui/Field";
import { LoadError, Loading } from "@/components/ui/LoadState";
import { ApiError, deleteJson, getJson, putJson } from "@/lib/api/client";
import type { Schemas } from "@/lib/api/types";
import { useText } from "@/lib/i18n";
import { errorMessage } from "@/lib/errors";
import { useDeferredLoad } from "@/lib/useDeferredLoad";
import Select from "@/components/ui/Select";

type Source = Schemas["HubSource"];
type Detail = Schemas["HubPluginDetail"];

const BUILT_IN = ["anthropics/skills", "anthropics/claude-plugins-official"];
const REPO = /^[A-Za-z0-9][A-Za-z0-9-]{0,38}\/[A-Za-z0-9._-]{1,100}$/;

function query(params: Record<string, string>): string {
    return new URLSearchParams(params).toString();
}

export default function SkillBrowser({ onChanged }: { onChanged: () => void }) {
    const t = useText(HUB_TEXT);
    const [repo, setRepo] = useState("");
    const [hub, setHub] = useState<Source | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [search, setSearch] = useState("");
    const [detail, setDetail] = useState<Detail | null>(null);
    const [reading, setReading] = useState<string | null>(null);
    const [installing, setInstalling] = useState(false);
    const [added, setAdded] = useState("");
    const [note, setNote] = useState<string | null>(null);
    const [busy, setBusy] = useState(false);
    // What the backend said about AEHUB_SKILL_SOURCES, beside the field.
    const [errors, setErrors] = useState<Record<string, string>>({});

    const load = useCallback(async (which: string) => {
        setError(null);
        setHub(null);
        setDetail(null);
        try {
            const found = await getJson<Source>(
                which ? `/api/skill-hub?${query({ repo: which })}` : "/api/skill-hub"
            );
            setHub(found);
            setRepo(found.repo);
        } catch (err) {
            setError(errorMessage(err));
        }
    }, []);

    useDeferredLoad(useCallback(() => load(""), [load]));

    // `again`: the same plugin read again after a change, its note kept.
    const open = async (name: string, again = false) => {
        setReading(name);
        if (!again) {
            setNote(null);
        }
        try {
            setDetail(await getJson<Detail>(`/api/skill-hub/plugin?${query({ repo, name })}`));
        } catch (err) {
            setNote(errorMessage(err));
        } finally {
            setReading(null);
        }
    };

    const refreshDetail = async () => {
        onChanged();
        if (detail) {
            await open(detail.name, true);
        }
        const found = await getJson<Source>(`/api/skill-hub?${query({ repo })}`).catch(() => null);
        if (found) {
            setHub(found);
        }
    };

    const uninstall = async () => {
        if (!detail) {
            return;
        }
        setBusy(true);
        try {
            const done = await deleteJson<Schemas["Uninstalled"]>(
                `/api/skill-hub/plugin?${query({ repo, name: detail.name })}`
            );
            setNote(t.uninstalled(done.removed));
            await refreshDetail();
        } catch (err) {
            setNote(errorMessage(err));
        } finally {
            setBusy(false);
        }
    };

    const addSource = async (event: React.FormEvent) => {
        event.preventDefault();
        const wanted = added.trim();
        if (!REPO.test(wanted) || !hub) {
            return;
        }
        const own = hub.sources.filter((item) => !BUILT_IN.includes(item));
        setErrors({});
        try {
            await putJson("/api/settings", {
                values: { AEHUB_SKILL_SOURCES: [...own, wanted].join(",") },
            });
            setAdded("");
            setNote(t.sourceAdded(wanted));
            await load(wanted);
        } catch (err) {
            if (err instanceof ApiError && Object.keys(err.errors).length) {
                setErrors(err.errors);
            } else {
                setNote(errorMessage(err));
            }
        }
    };

    const plugins = useMemo(() => {
        const words = search.trim().toLowerCase();
        const all = hub?.plugins ?? [];
        return words
            ? all.filter((plugin) =>
                  `${plugin.name} ${plugin.description} ${plugin.category ?? ""}`
                      .toLowerCase()
                      .includes(words)
              )
            : all;
    }, [hub, search]);

    const invalid = added.trim() !== "" && !REPO.test(added.trim());

    return (
        <Card as="section" aria-label={t.title}>
            <h2 className={styles.h2}>{t.title}</h2>
            <p className={styles.help}>{t.help}</p>
            <div className={styles.filters}>
                <Field>
                    {t.source}
                    <Select
                        value={repo}
                        disabled={!hub}
                        onChange={(event) => void load(event.target.value)}
                    >
                        {(hub?.sources ?? [repo]).map((item) => (
                            <option key={item} value={item}>
                                {item}
                            </option>
                        ))}
                    </Select>
                </Field>
                <Field className={styles.grow}>
                    {t.search}
                    <input
                        type="search"
                        value={search}
                        onChange={(event) => setSearch(event.target.value)}
                    />
                </Field>
            </div>
            <form className={styles.filters} onSubmit={addSource}>
                <Field className={styles.grow}>
                    {t.addSource}
                    <input
                        value={added}
                        placeholder={t.addSourcePlaceholder}
                        spellCheck={false}
                        onChange={(event) => setAdded(event.target.value)}
                    />
                    <FieldError errors={errors} name="AEHUB_SKILL_SOURCES" />
                </Field>
                <Button type="submit" disabled={!hub || invalid || added.trim() === ""}>
                    {t.add}
                </Button>
            </form>
            {invalid && <p className={styles.error}>{t.sourceInvalid}</p>}
            {note && (
                <p className={styles.muted} role="status">
                    {note}
                </p>
            )}

            {error && (
                <LoadError error={error} onRetry={() => void load(repo)}>
                    {t.unavailable}
                </LoadError>
            )}
            {!hub && !error && <Loading>{t.loading}</Loading>}
            {hub && (
                <>
                    {!hub.marketplace && <p className={styles.muted}>{t.collection}</p>}
                    <p className={styles.muted}>{t.plugins(plugins.length, hub.plugins.length)}</p>
                    <div className={lists.skills}>
                        <ul
                            className={styles.plain}
                            style={{ display: "grid", gap: 8, maxHeight: 520, overflowY: "auto" }}
                        >
                            {plugins.map((plugin) => (
                                <li key={plugin.name}>
                                    <button
                                        type="button"
                                        className={lists.skillItem}
                                        aria-label={t.details(plugin.name)}
                                        aria-current={
                                            detail?.name === plugin.name ? "true" : undefined
                                        }
                                        disabled={!plugin.available || reading !== null}
                                        onClick={() => void open(plugin.name)}
                                    >
                                        <span className={styles.row}>
                                            <span className={styles.mono}>{plugin.name}</span>
                                            {plugin.category && <Badge>{plugin.category}</Badge>}
                                            {plugin.listed_skills !== null && (
                                                <Badge>
                                                    {t.listedSkills(plugin.listed_skills)}
                                                </Badge>
                                            )}
                                            {plugin.installed > 0 && (
                                                <Badge tone="ok">
                                                    {t.installedCount(plugin.installed)}
                                                </Badge>
                                            )}
                                            {!plugin.available && (
                                                <Badge tone="warn">{t.notOnGitHub}</Badge>
                                            )}
                                        </span>
                                        <span className={styles.help}>{plugin.description}</span>
                                    </button>
                                </li>
                            ))}
                            {plugins.length === 0 && <li className={styles.muted}>{t.none}</li>}
                        </ul>
                        {reading ? (
                            <Loading>{t.readingPlugin}</Loading>
                        ) : (
                            detail && (
                                <PluginDetail
                                    detail={detail}
                                    busy={busy || installing}
                                    onInstall={() => setInstalling(true)}
                                    onUninstall={() => void uninstall()}
                                />
                            )
                        )}
                    </div>
                </>
            )}
            {installing && detail && (
                <InstallDialog
                    repo={repo}
                    plugin={detail.name}
                    skills={detail.skills.filter((skill) => !skill.error).length}
                    onFinished={() => void refreshDetail()}
                    onClose={() => setInstalling(false)}
                />
            )}
        </Card>
    );
}
