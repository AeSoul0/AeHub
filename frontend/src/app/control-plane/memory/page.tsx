/**
 * @file frontend/src/app/control-plane/memory/page.tsx
 * @description Memory (M11, rewritten in F6, ADR-027): what the assistant
 * remembers across sessions, and how it remembers.
 *
 * - Settings (PUT /api/settings, no restart): memory on or off, the
 *   similarity threshold of recall, the embedder and its model. After an
 *   embedder change, POST /api/memory/reembed recomputes the old vectors.
 * - Add a fact, preference or rule (POST /api/memory): it is the user's, so
 *   trusted; preferences and rules reach every run.
 * - Browse and search (GET /api/memory with q: the engine's hybrid
 *   retrieval), filter by kind and trust, edit in place, vouch for an
 *   untrusted memory, forget one or all the untrusted ones.
 */
"use client";

import React, { useCallback, useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import MemorySettings from "@/components/control-plane/memory/MemorySettings";
import { TEXT } from "@/components/control-plane/memory/memoryText";
import MemoryList from "@/components/control-plane/MemoryList";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import { Field } from "@/components/ui/Field";
import { LoadError, Loading } from "@/components/ui/LoadState";
import { deleteJson, getJson, postJson, putJson } from "@/lib/api/client";
import {
    type Memory,
    type MemoryChanges,
    type MemoryKind,
    type MemoryView,
    type TrustFilter,
} from "@/lib/api/memory";
import { useLanguage } from "@/lib/i18n";
import { KIND_TEXT, USER_KINDS, errorText } from "@/lib/nucleo/memory";
import type { Schemas } from "@/lib/api/types";
import { useDeferredLoad } from "@/lib/useDeferredLoad";
import Select from "@/components/ui/Select";

export default function MemoryPage() {
    const lang = useLanguage();
    const t = TEXT[lang];
    const [data, setData] = useState<MemoryView | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [note, setNote] = useState<string | null>(null);
    const [busy, setBusy] = useState(false);
    const [kind, setKind] = useState<MemoryKind | "">("");
    const [trust, setTrust] = useState<TrustFilter>("all");
    const [query, setQuery] = useState("");
    const [search, setSearch] = useState("");
    const [draft, setDraft] = useState("");
    const [draftKind, setDraftKind] = useState<MemoryKind>("fact");
    const [confirmPurge, setConfirmPurge] = useState(false);

    const refresh = useCallback(async () => {
        const params: Record<string, string | number> = { limit: 500, trust };
        if (kind) {
            params.kind = kind;
        }
        if (search) {
            params.q = search;
            params.limit = 50;
        }
        try {
            setData(await getJson<MemoryView>("/api/memory", { params }));
            setError(null);
        } catch (err) {
            setError(errorText(err, lang));
        }
    }, [kind, trust, search, lang]);

    useDeferredLoad(refresh);

    const act = async (work: () => Promise<string>) => {
        setBusy(true);
        setNote(null);
        try {
            setNote(await work());
            await refresh();
            return true;
        } catch (err) {
            setNote(errorText(err, lang));
            return false;
        } finally {
            setBusy(false);
        }
    };

    const add = (event: React.FormEvent) => {
        event.preventDefault();
        void act(async () => {
            await postJson("/api/memory", { content: draft.trim(), kind: draftKind });
            setDraft("");
            return t.saved[draftKind] ?? t.memorySaved;
        });
    };

    const update = (memory: Memory, changes: MemoryChanges) =>
        act(async () => {
            await putJson(`/api/memory/${encodeURIComponent(memory.id)}`, changes);
            return changes.trusted ? t.nowYours : t.updated;
        });

    const forget = (memory: Memory) =>
        void act(async () => {
            await deleteJson(`/api/memory/${encodeURIComponent(memory.id)}`);
            return t.forgotten;
        });

    const purge = () =>
        void act(async () => {
            const result = await deleteJson<Schemas["MemoriesForgotten"]>("/api/memory", {
                params: { scope: "untrusted" },
            });
            setConfirmPurge(false);
            return t.purged(result.deleted);
        });

    const reembed = () =>
        void act(async () => {
            const result = await postJson<Schemas["Reembedded"]>("/api/memory/reembed", {});
            return t.reembedded(result.memories, result.documents);
        });

    const status = data?.status;

    return (
        <main className={styles.page}>
            <div className={styles.head}>
                <h1 className={styles.title}>{t.title}</h1>
                {status && (
                    <>
                        <Badge tone={status.enabled ? "ok" : undefined}>
                            {status.enabled ? t.on : t.off}
                        </Badge>
                        <Badge>{t.count(status.total)}</Badge>
                        {status.untrusted > 0 && (
                            <Badge tone="warn">{t.untrusted(status.untrusted)}</Badge>
                        )}
                    </>
                )}
                {note && (
                    <span className={styles.muted} role="status">
                        {note}
                    </span>
                )}
            </div>

            {error && (
                <LoadError error={error} onRetry={() => void refresh()}>
                    {t.unavailable}
                </LoadError>
            )}
            {!data && !error && <Loading />}

            <MemorySettings
                busy={busy}
                onBusy={setBusy}
                onNote={setNote}
                refresh={refresh}
                reembed={reembed}
                status={status}
            />

            <Card as="form" onSubmit={add} aria-label={t.add}>
                <h2 className={styles.h2}>{t.add}</h2>
                <div className={styles.filters}>
                    <Field>
                        {t.kind}
                        <Select
                            value={draftKind}
                            onChange={(event) => setDraftKind(event.target.value as MemoryKind)}
                        >
                            {USER_KINDS.map((item) => (
                                <option key={item} value={item}>
                                    {KIND_TEXT[lang][item].label}
                                </option>
                            ))}
                        </Select>
                    </Field>
                    <Field className={styles.grow}>
                        {t.text}
                        <input
                            value={draft}
                            maxLength={1200}
                            placeholder={draftKind === "fact" ? t.factExample : t.ruleExample}
                            onChange={(event) => setDraft(event.target.value)}
                        />
                    </Field>
                    <Button type="submit" variant="go" disabled={busy || !draft.trim()}>
                        {t.save}
                    </Button>
                </div>
                <p className={styles.help}>
                    {KIND_TEXT[lang][draftKind].help} {t.written}
                </p>
            </Card>

            <section className={styles.section} aria-label={t.memories}>
                <h2 className={styles.h2}>
                    {t.memories} <span>{data?.memories.length ?? 0}</span>
                </h2>
                <form
                    className={styles.filters}
                    onSubmit={(event) => {
                        event.preventDefault();
                        setSearch(query.trim());
                    }}
                >
                    <Field className={styles.grow}>
                        {t.search}
                        <input
                            type="search"
                            value={query}
                            placeholder={t.searchPlaceholder}
                            onChange={(event) => {
                                setQuery(event.target.value);
                                if (!event.target.value.trim()) {
                                    setSearch("");
                                }
                            }}
                        />
                    </Field>
                    <Field>
                        {t.kind}
                        <Select
                            value={kind}
                            onChange={(event) => setKind(event.target.value as MemoryKind | "")}
                        >
                            <option value="">{t.all}</option>
                            {(["fact", "preference", "rule", "episode"] as MemoryKind[]).map(
                                (item) => (
                                    <option key={item} value={item}>
                                        {KIND_TEXT[lang][item].label}
                                    </option>
                                )
                            )}
                        </Select>
                    </Field>
                    <Field>
                        {t.source}
                        <Select
                            value={trust}
                            onChange={(event) => setTrust(event.target.value as TrustFilter)}
                        >
                            <option value="all">{t.allSources}</option>
                            <option value="trusted">{t.trusted}</option>
                            <option value="untrusted">{t.untrustedOption}</option>
                        </Select>
                    </Field>
                    <Button type="submit">{t.search}</Button>
                </form>

                {status && status.untrusted > 0 && (
                    <div className={styles.issue} data-tone="warn">
                        <span>{t.untrustedHelp}</span>
                        {confirmPurge ? (
                            <>
                                <Button variant="danger" disabled={busy} onClick={purge}>
                                    {t.confirmPurge(status.untrusted)}
                                </Button>
                                <Button variant="link" onClick={() => setConfirmPurge(false)}>
                                    {t.cancel}
                                </Button>
                            </>
                        ) : (
                            <Button variant="link" onClick={() => setConfirmPurge(true)}>
                                {t.purge}
                            </Button>
                        )}
                    </div>
                )}

                {data && (
                    <MemoryList
                        memories={data.memories}
                        busy={busy}
                        onSave={update}
                        onForget={forget}
                    />
                )}
            </section>
        </main>
    );
}
