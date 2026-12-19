/**
 * @file frontend/src/components/nucleo/useCommandAttachments.ts
 * @description Keep picker, paste and drag input on the same per-command attachment limits.
 */
"use client";

import { useEffect, useEffectEvent, useState, type ClipboardEvent } from "react";

import { useInterface } from "@/lib/i18n";
import {
    filesOf,
    intake,
    pastedTextBecomesFile,
    pastedTextFile,
    type Refusal,
} from "@/lib/nucleo/attachmentIntake";
import type { CommandAttachment } from "@/lib/nucleo/attachments";

const DEFAULT_LIMITS = { max_files: 4, max_file_mb: 5, max_total_mb: 10 };

function useFileDrop(busy: boolean, addAttachments: (files: File[]) => void) {
    const [dragging, setDragging] = useState(false);
    // A drop anywhere on the page must see the latest selection and limits.
    const dropFiles = useEffectEvent(addAttachments);
    useEffect(() => {
        if (busy) return;
        // A drag crosses nested children before leaving the document.
        let depth = 0;
        const handle = (event: DragEvent) => {
            if (!Array.from(event.dataTransfer?.types ?? []).includes("Files")) return;
            if (event.type !== "dragleave") event.preventDefault();
            switch (event.type) {
                case "dragenter":
                    depth++;
                    setDragging(true);
                    break;
                case "dragover":
                    if (event.dataTransfer) event.dataTransfer.dropEffect = "copy";
                    break;
                case "dragleave":
                    depth = Math.max(0, depth - 1);
                    if (!depth) setDragging(false);
                    break;
                case "drop":
                    depth = 0;
                    setDragging(false);
                    dropFiles(filesOf(event.dataTransfer));
            }
        };
        const events = ["dragenter", "dragover", "dragleave", "drop"] as const;
        for (const event of events) document.addEventListener(event, handle);
        return () => {
            for (const event of events) document.removeEventListener(event, handle);
            setDragging(false);
        };
    }, [busy]);
    return dragging;
}

export function useCommandAttachments(busy: boolean) {
    const limits = useInterface()?.attachments ?? DEFAULT_LIMITS;
    const [attachments, setAttachments] = useState<CommandAttachment[]>([]);
    const [refused, setRefused] = useState<Refusal[]>([]);
    const [pasted, setPasted] = useState<string | null>(null);
    // Indexed and picked files alike, so the popup greys out what is already attached.
    const chosenPaths = new Set(
        attachments.flatMap((file) => (file instanceof File ? [] : [file.path]))
    );

    // Keep the picker open when any file was rejected.
    const addAttachments = (added: CommandAttachment[]) => {
        const { accepted, refused: rejected } = intake(attachments, added, limits);
        setAttachments([...attachments, ...accepted]);
        setRefused(rejected);
        setPasted(null);
        return rejected.length === 0;
    };

    const onPaste = (event: ClipboardEvent<HTMLInputElement>) => {
        const files = filesOf(event.clipboardData);
        if (files.length > 0) {
            event.preventDefault();
            addAttachments(files);
            return;
        }
        const pastedText = event.clipboardData.getData("text/plain");
        if (pastedTextBecomesFile(pastedText)) {
            event.preventDefault();
            const file = pastedTextFile(pastedText, attachments);
            if (addAttachments([file])) setPasted(file.name);
        }
    };

    const replace = (next: CommandAttachment[]) => {
        setAttachments(next);
        setRefused([]);
        setPasted(null);
    };

    const dragging = useFileDrop(busy, addAttachments);
    return {
        attachments,
        chosenPaths,
        refused,
        pasted,
        dragging,
        addAttachments,
        onPaste,
        remove: (index: number) => replace(attachments.filter((_, position) => position !== index)),
        clear: () => replace([]),
        dismiss: () => setRefused([]),
    };
}
