/**
 * @file frontend/src/components/nucleo/AttachmentStrip.tsx
 * @description The files attached to the next command (roadmap point 4): a
 * preview for an image from this device, an icon for the rest, the name,
 * the size and a way to remove each; then, when some file was refused, why.
 */
"use client";

import { useEffect, useState } from "react";

import { formatSize } from "@/lib/api/memory";
import { useText } from "@/lib/i18n";
import { attachmentKind, type Refusal } from "@/lib/nucleo/attachmentIntake";
import { attachmentName, type CommandAttachment } from "@/lib/nucleo/attachments";

import { ATTACH_TEXT } from "./attachText";
import styles from "./attachments.module.css";
import { TEXT } from "./nucleoText";

interface Props {
    attachments: readonly CommandAttachment[];
    refused: readonly Refusal[];
    onRemove: (index: number) => void;
    onDismiss: () => void;
}

const IMAGE_ICON = "M4 5h16v14H4zM4 16l5-5 4 4 2-2 5 5M15 9.5a1 1 0 1 0 0 .01";
const DOCUMENT_ICON = "M6 3h8l4 4v14H6zM14 3v4h4M9 12h6M9 16h6";

export default function AttachmentStrip({ attachments, refused, onRemove, onDismiss }: Props) {
    const t = useText(TEXT);
    const a = useText(ATTACH_TEXT);
    const previews = usePreviews(attachments);

    return (
        <>
            {attachments.length > 0 && (
                <ul className={styles.strip} aria-label={t.attachments}>
                    {attachments.map((file, index) => {
                        const name = attachmentName(file);
                        const image = attachmentKind(name) === "image";
                        const preview = file instanceof File ? previews.get(file) : undefined;
                        return (
                            <li key={`${name}:${index}`} className={styles.chip}>
                                <span className={styles.thumb}>
                                    {preview ? (
                                        // An object URL of a local file: next/image cannot load it.
                                        // eslint-disable-next-line @next/next/no-img-element
                                        <img src={preview} alt={a.preview(name)} />
                                    ) : (
                                        <svg
                                            viewBox="0 0 24 24"
                                            role="img"
                                            aria-label={image ? a.image : a.document}
                                        >
                                            <path d={image ? IMAGE_ICON : DOCUMENT_ICON} />
                                        </svg>
                                    )}
                                </span>
                                <span className={styles.label}>
                                    <span title={name}>{name}</span>
                                    <small>{formatSize(file.size)}</small>
                                </span>
                                <button
                                    type="button"
                                    aria-label={t.removeAttachment(name)}
                                    title={t.removeAttachment(name)}
                                    onClick={() => onRemove(index)}
                                >
                                    ×
                                </button>
                            </li>
                        );
                    })}
                </ul>
            )}
            {refused.length > 0 && (
                <div className={styles.refusals} role="alert">
                    <ul>
                        {refused.map((refusal, index) => (
                            <li key={`${refusal.name}:${index}`}>{refusalText(a, refusal)}</li>
                        ))}
                    </ul>
                    <button
                        type="button"
                        aria-label={a.dismiss}
                        title={a.dismiss}
                        onClick={onDismiss}
                    >
                        ×
                    </button>
                </div>
            )}
        </>
    );
}

export function refusalText(a: (typeof ATTACH_TEXT)["en"], refusal: Refusal): string {
    switch (refusal.reason) {
        case "size":
            return a.refused.size(refusal.name, refusal.limitMb);
        case "count":
            return a.refused.count(refusal.name, refusal.limit);
        case "total":
            return a.refused.total(refusal.name, refusal.limitMb);
        default:
            return a.refused[refusal.reason](refusal.name);
    }
}

/**
 * A preview of each image uploaded from this device, read once as a data
 * URL; the previews of the files no longer attached go at the next one.
 */
function usePreviews(attachments: readonly CommandAttachment[]): Map<File, string> {
    const [previews, setPreviews] = useState<Map<File, string>>(() => new Map());

    useEffect(() => {
        if (typeof FileReader === "undefined") return;
        let current = true;
        for (const file of attachments) {
            if (!(file instanceof File) || attachmentKind(file.name) !== "image") continue;
            if (previews.has(file)) continue;
            const reader = new FileReader();
            reader.onload = () => {
                if (current && typeof reader.result === "string") {
                    const url = reader.result;
                    // What left the list goes with it.
                    setPreviews((now) =>
                        new Map([...now].filter(([kept]) => attachments.includes(kept))).set(
                            file,
                            url
                        )
                    );
                }
            };
            reader.readAsDataURL(file);
        }
        return () => {
            current = false;
        };
    }, [attachments, previews]);

    return previews;
}
