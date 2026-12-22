/**
 * @file frontend/src/lib/nucleo/attachmentIntake.ts
 * @description What the Nucleo takes as an attachment, however it arrives
 * (the picker, a drag, a paste), and why it refuses one (roadmap point 4):
 * a type ÆHub cannot read, a file too large, too many files, too much in
 * total. Each refusal names the file. A long pasted text becomes a text file.
 *
 * The rule for pasted text (a byte threshold, and the name of the next
 * pasted file) is adapted from T3 Code, packages/client-runtime/src/
 * textPaste.ts: MIT License, Copyright (c) 2026 T3 Tools Inc.
 * Permission is hereby granted, free of charge, to any person obtaining a
 * copy of this software and associated documentation files, to deal in the
 * Software without restriction, subject to the condition that the copyright
 * notice and this permission notice are included in all copies or
 * substantial portions of the Software. THE SOFTWARE IS PROVIDED "AS IS",
 * WITHOUT WARRANTY OF ANY KIND.
 */
import { attachmentName, type CommandAttachment } from "./attachments";

export interface AttachmentLimits {
    max_files: number;
    max_file_mb: number;
    max_total_mb: number;
}

export const MEGABYTE = 1024 * 1024;

/** What the backend reads (backend/app/agents/command/attachments.py). */
export const IMAGE_EXTENSIONS = [".png", ".jpg", ".jpeg", ".webp"] as const;
export const DOCUMENT_EXTENSIONS = [
    ".txt",
    ".md",
    ".markdown",
    ".pdf",
    ".docx",
    ".xlsx",
    ".pptx",
    ".csv",
    ".tsv",
    ".json",
    ".log",
] as const;
export const ACCEPTED_TYPES = [...IMAGE_EXTENSIONS, ...DOCUMENT_EXTENSIONS].join(",");

export type AttachmentKind = "image" | "document" | "unsupported";

function extension(name: string): string {
    const dot = name.lastIndexOf(".");
    return dot < 0 ? "" : name.slice(dot).toLowerCase();
}

export function attachmentKind(name: string): AttachmentKind {
    const ext = extension(name);
    if ((IMAGE_EXTENSIONS as readonly string[]).includes(ext)) return "image";
    if ((DOCUMENT_EXTENSIONS as readonly string[]).includes(ext)) return "document";
    return "unsupported";
}

export type Refusal =
    | { name: string; reason: "type" }
    | { name: string; reason: "empty" }
    | { name: string; reason: "size"; limitMb: number }
    | { name: string; reason: "count"; limit: number }
    | { name: string; reason: "total"; limitMb: number }
    | { name: string; reason: "twice" };

/**
 * Take what can be taken of `added`, in order, next to what is attached:
 * each file is checked on its own, so one too large does not refuse the
 * others.
 */
export function intake(
    current: readonly CommandAttachment[],
    added: readonly CommandAttachment[],
    limits: AttachmentLimits
): { accepted: CommandAttachment[]; refused: Refusal[] } {
    const accepted: CommandAttachment[] = [];
    const refused: Refusal[] = [];
    let count = current.length;
    let total = current.reduce((sum, file) => sum + file.size, 0);
    const seen = new Set(current.map(key));

    for (const file of added) {
        const name = attachmentName(file);
        if (attachmentKind(name) === "unsupported") {
            refused.push({ name, reason: "type" });
        } else if (file instanceof File && file.size === 0) {
            refused.push({ name, reason: "empty" });
        } else if (seen.has(key(file))) {
            refused.push({ name, reason: "twice" });
        } else if (file.size > limits.max_file_mb * MEGABYTE) {
            refused.push({ name, reason: "size", limitMb: limits.max_file_mb });
        } else if (count + 1 > limits.max_files) {
            refused.push({ name, reason: "count", limit: limits.max_files });
        } else if (total + file.size > limits.max_total_mb * MEGABYTE) {
            refused.push({ name, reason: "total", limitMb: limits.max_total_mb });
        } else {
            accepted.push(file);
            seen.add(key(file));
            count += 1;
            total += file.size;
        }
    }
    return { accepted, refused };
}

function key(file: CommandAttachment): string {
    return file instanceof File
        ? `upload:${file.name}:${file.size}:${file.lastModified}`
        : `path:${file.path}`;
}

/** The files of a drop or a paste, in order. */
export function filesOf(data: DataTransfer | null): File[] {
    if (!data) return [];
    if (data.files && data.files.length > 0) return Array.from(data.files);
    return Array.from(data.items ?? [])
        .filter((item) => item.kind === "file")
        .map((item) => item.getAsFile())
        .filter((file): file is File => file !== null);
}

// PASTED TEXT (adapted from T3 Code, MIT: see the header)

/**
 * From this size a pasted text becomes a file: the command box is one line,
 * and a text this long is a document, not a command. Bytes count too:
 * characters understate the weight of some scripts.
 */
export const PASTED_TEXT_ATTACHMENT_CHARS = 2_000;
export const PASTED_TEXT_ATTACHMENT_BYTES = 32 * 1024;

const encoder = new TextEncoder();

export function pastedTextBecomesFile(text: string): boolean {
    if (text.length === 0) return false;
    return (
        text.length >= PASTED_TEXT_ATTACHMENT_CHARS ||
        encoder.encode(text).byteLength >= PASTED_TEXT_ATTACHMENT_BYTES
    );
}

export function nextPastedTextFileName(existingNames: readonly string[]): string {
    const names = new Set(existingNames.map((name) => name.toLowerCase()));
    if (!names.has("pasted-text.txt")) return "pasted-text.txt";
    for (let sequence = 2; ; sequence += 1) {
        const candidate = `pasted-text-${sequence}.txt`;
        if (!names.has(candidate)) return candidate;
    }
}

export function pastedTextFile(text: string, existing: readonly CommandAttachment[]): File {
    const name = nextPastedTextFileName(existing.map(attachmentName));
    return new File([text], name, { type: "text/plain", lastModified: Date.now() });
}
