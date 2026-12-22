/**
 * @file frontend/src/components/nucleo/DraftPreview.tsx
 * @description The preview of a draft (ADR-112): a text draft as text (a
 * Markdown one formatted, the rest as its source, never rendered as a page),
 * an image as an image, anything else not opened. Read through the API
 * with the session, at most PREVIEW_CHARS of a text.
 */
"use client";

import { Suspense, lazy, useEffect, useState } from "react";

import { fetchApi } from "@/lib/api/client";
import { useText } from "@/lib/i18n";
import { errorMessage } from "@/lib/errors";

import styles from "./drafts.module.css";
import { DRAFTS_TEXT } from "./draftsText";

// The Markdown renderer loads only when a Markdown draft is previewed: the
// Nucleo's first load stays inside its JavaScript budget (Z9, ADR-087).
const Markdown = lazy(() => import("./Markdown"));

const PREVIEW_CHARS = 200_000;

/** The conversation part of a drafts address: "_" for the principal's own session. */
export function draftScope(conversation: string): string {
    return conversation ? encodeURIComponent(conversation) : "_";
}

export default function DraftPreview({
    conversation,
    name,
    kind,
}: {
    conversation: string;
    name: string;
    kind: string;
}) {
    const t = useText(DRAFTS_TEXT);
    const [text, setText] = useState<string | null>(null);
    const [image, setImage] = useState<string | null>(null);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        if (kind !== "text" && kind !== "image") {
            return;
        }
        let gone = false;
        let url: string | null = null;
        const id = draftScope(conversation);
        fetchApi(`/api/conversations/${id}/drafts/${encodeURIComponent(name)}`)
            .then(async (response) => {
                if (!response.ok) {
                    throw new Error(`HTTP ${response.status}`);
                }
                if (kind === "image") {
                    url = URL.createObjectURL(await response.blob());
                    if (!gone) {
                        setImage(url);
                    }
                } else {
                    const body = await response.text();
                    if (!gone) {
                        setText(body);
                    }
                }
            })
            .catch((failure) => {
                if (!gone) {
                    setError(errorMessage(failure));
                }
            });
        return () => {
            gone = true;
            if (url) {
                URL.revokeObjectURL(url);
            }
        };
    }, [conversation, name, kind]);

    if (kind !== "text" && kind !== "image") {
        return <p className={styles.note}>{t.noPreview}</p>;
    }
    if (error) {
        return (
            <p className={styles.error} role="alert">
                {t.previewFailed} {error}
            </p>
        );
    }
    if (kind === "image") {
        return image ? (
            // A blob: URL of the draft, already in memory: nothing for next/image to optimise.
            // eslint-disable-next-line @next/next/no-img-element
            <img className={styles.image} src={image} alt={name} />
        ) : null;
    }
    if (text === null) {
        return null;
    }
    const cut = text.length > PREVIEW_CHARS;
    const shown = cut ? text.slice(0, PREVIEW_CHARS) : text;
    return (
        <>
            {/\.(md|markdown)$/i.test(name) ? (
                <div className={`${styles.preview} ${styles.rendered}`} aria-label={t.preview}>
                    <Suspense fallback={<pre>{shown}</pre>}>
                        <Markdown text={shown} />
                    </Suspense>
                </div>
            ) : (
                <pre className={styles.preview} aria-label={t.preview}>
                    {shown}
                </pre>
            )}
            {cut && <p className={styles.note}>{t.cut}</p>}
        </>
    );
}
