/**
 * @file frontend/src/components/control-plane/documents/DocumentSearch.tsx
 * @description Search the indexed documents on the DOCUMENTI page (GET
 * /api/documents/search): the ten pieces closest to the words, each with its
 * file and where in it.
 */
"use client";

import React, { useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import lists from "@/components/control-plane/lists.module.css";
import { TEXT } from "@/components/control-plane/documents/documentsText";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import { Field } from "@/components/ui/Field";
import { getJson } from "@/lib/api/client";
import { locatorLabel, type DocumentHit } from "@/lib/api/memory";
import { useLanguage } from "@/lib/i18n";
import { errorText } from "@/lib/nucleo/memory";
import type { Schemas } from "@/lib/api/types";

export default function DocumentSearch() {
    const lang = useLanguage();
    const t = TEXT[lang];
    const [query, setQuery] = useState("");
    const [hits, setHits] = useState<DocumentHit[] | null>(null);
    const [searchError, setSearchError] = useState<string | null>(null);

    const searchIndex = async (event: React.FormEvent) => {
        event.preventDefault();
        if (!query.trim()) {
            return;
        }
        setSearchError(null);
        try {
            const result = await getJson<Schemas["DocumentHits"]>("/api/documents/search", {
                params: { q: query.trim(), limit: 10 },
            });
            setHits(result.hits);
        } catch (err) {
            setHits(null);
            setSearchError(errorText(err, lang));
        }
    };

    return (
        <Card as="section" aria-label={t.searchTitle}>
            <h2 className={styles.h2}>{t.searchTitle}</h2>
            <form className={styles.filters} onSubmit={searchIndex}>
                <Field className={styles.grow}>
                    {t.search}
                    <input
                        type="search"
                        value={query}
                        placeholder={t.searchPlaceholder}
                        onChange={(event) => setQuery(event.target.value)}
                    />
                </Field>
                <Button type="submit" disabled={!query.trim()}>
                    {t.search}
                </Button>
            </form>
            {searchError && <p className={styles.error}>{searchError}</p>}
            {hits &&
                (hits.length ? (
                    <ul className={styles.plain} style={{ display: "grid", gap: 10 }}>
                        {hits.map((hit) => (
                            <li key={hit.citation} className={lists.memory}>
                                <span className={styles.row}>
                                    <span className={styles.mono}>{hit.path}</span>
                                    <Badge>{locatorLabel(hit.locator, lang)}</Badge>
                                </span>
                                <pre className={styles.pre}>{hit.content}</pre>
                            </li>
                        ))}
                    </ul>
                ) : (
                    <p className={styles.muted}>{t.noHits}</p>
                ))}
        </Card>
    );
}
