/**
 * @file frontend/src/components/control-plane/guide/GuideSidebar.tsx
 * @description The left column of the GUIDE page (ADR-115): the search
 * field and, while it is empty, the pages by group; with words in it, the
 * sections that hold them (GET /api/manual/search), best first, each with
 * its page, heading and a passage.
 */
"use client";

import { useEffect, useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import { Field } from "@/components/ui/Field";
import { Loading } from "@/components/ui/LoadState";
import { getJson } from "@/lib/api/client";
import type { Schemas } from "@/lib/api/types";
import { useText } from "@/lib/i18n";
import { errorMessage } from "@/lib/errors";

import guide from "./guide.module.css";
import { GUIDE_TEXT } from "./guideText";

type ManualIndex = Schemas["ManualIndex"];
type ManualSearch = Schemas["ManualSearch"];

const WAIT_MS = 250;

export default function GuideSidebar({
    index,
    current,
    onOpen,
}: {
    index: ManualIndex;
    current: string;
    onOpen: (path: string, anchor: string) => void;
}) {
    const t = useText(GUIDE_TEXT);
    const [query, setQuery] = useState("");
    const [found, setFound] = useState<ManualSearch | null>(null);
    const [error, setError] = useState<string | null>(null);
    const words = query.trim();

    useEffect(() => {
        if (!words) {
            return;
        }
        let alive = true;
        const timer = setTimeout(() => {
            getJson<ManualSearch>(`/api/manual/search?q=${encodeURIComponent(words)}&limit=30`)
                .then((answer) => {
                    if (alive) {
                        setFound(answer);
                        setError(null);
                    }
                })
                .catch((failure) => alive && setError(errorMessage(failure)));
        }, WAIT_MS);
        return () => {
            alive = false;
            clearTimeout(timer);
        };
    }, [words]);

    const currentGroup = index.pages.find((page) => page.path === current)?.group;
    const shown = found && found.query === words ? found : null;

    return (
        <nav className={guide.side} aria-label={t.pages}>
            <Field>
                {t.search}
                <input
                    type="search"
                    value={query}
                    placeholder={t.searchPlaceholder}
                    maxLength={200}
                    onChange={(event) => setQuery(event.target.value)}
                />
            </Field>
            {words ? (
                <section className={guide.list} aria-label={t.hits}>
                    {error ? (
                        <p className={styles.error} role="alert">
                            {error}
                        </p>
                    ) : !shown ? (
                        <Loading>{t.searching}</Loading>
                    ) : shown.hits.length === 0 ? (
                        <p className={styles.muted}>{t.noHits}</p>
                    ) : (
                        <ul className={styles.plain}>
                            {shown.hits.map((hit) => (
                                <li key={`${hit.path}#${hit.anchor}`}>
                                    <button
                                        type="button"
                                        className={guide.hit}
                                        onClick={() => onOpen(hit.path, hit.anchor)}
                                    >
                                        <b>{hit.heading.replace(/`/g, "")}</b>
                                        <span className={styles.sub}>{hit.path}</span>
                                        <span className={guide.snippet}>{hit.snippet}</span>
                                    </button>
                                </li>
                            ))}
                        </ul>
                    )}
                </section>
            ) : (
                <div className={guide.list}>
                    {index.groups.map((group) => {
                        const pages = index.pages.filter((page) => page.group === group);
                        if (pages.length === 0) {
                            return null;
                        }
                        return (
                            <details
                                key={group}
                                className={guide.group}
                                open={group === (currentGroup ?? "user")}
                            >
                                <summary>
                                    {t.groups[group] ?? group} <span>{pages.length}</span>
                                </summary>
                                <ul className={styles.plain}>
                                    {pages.map((page) => (
                                        <li key={page.path}>
                                            <button
                                                type="button"
                                                className={guide.pageLink}
                                                aria-current={
                                                    page.path === current ? "page" : undefined
                                                }
                                                onClick={() => onOpen(page.path, "")}
                                            >
                                                {page.title}
                                            </button>
                                        </li>
                                    ))}
                                </ul>
                            </details>
                        );
                    })}
                </div>
            )}
        </nav>
    );
}
