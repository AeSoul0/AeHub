/**
 * @file frontend/src/lib/nucleo/memory.ts
 * @description Text of the Memory and Documents pages (F6) in each interface
 * language: kinds and sources of a memory, the embedders, and the backend's
 * errors.
 */

import type { MemoryKind } from "@/lib/api/memory";
import { catalog, type Lang } from "@/lib/i18n";
import { errorMessage } from "@/lib/errors";

export const KIND_TEXT = catalog<Record<MemoryKind, { label: string; help: string }>>(
    "memory.KIND_TEXT",
    {
        en: {
            fact: { label: "fact", help: "Recalled when the task resembles it." },
            preference: { label: "preference", help: "Goes into every run, if it is trusted." },
            rule: { label: "rule", help: "Goes into every run, if it is trusted." },
            episode: { label: "episode", help: "The summary of an accepted run." },
        },
        it: {
            fact: { label: "fatto", help: "Si ricorda quando il compito gli somiglia." },
            preference: { label: "preferenza", help: "Entra in ogni run, se è affidabile." },
            rule: { label: "regola", help: "Entra in ogni run, se è affidabile." },
            episode: { label: "episodio", help: "Il riassunto di una run accettata." },
        },
    }
);

export const USER_KINDS: MemoryKind[] = ["fact", "preference", "rule"];

export function kindLabel(kind: string, lang: Lang = "en"): string {
    return KIND_TEXT[lang][kind as MemoryKind]?.label ?? kind;
}

const SOURCES = catalog<Record<string, string>>("memory.SOURCES", {
    en: { user: "written by you", "user-edit": "edited by you", agent: "saved by the agent" },
    it: { user: "scritto da te", "user-edit": "modificato da te", agent: "salvato dall'agente" },
});

export function sourceText(source: string | null | undefined, lang: Lang = "en"): string {
    return (source && SOURCES[lang][source]) || (source ?? "");
}

export const EMBEDDERS = catalog<Record<string, { label: string; help: string }>>(
    "memory.EMBEDDERS",
    {
        en: {
            "sentence-transformers": {
                label: "Local model",
                help: "Finds memories by meaning. The model (~90 MB) is downloaded the first time, checked, and runs on this computer. Another model is named with its commit: owner/name@commit.",
            },
            hash: {
                label: "Hash, without a model",
                help: "No download, but it finds almost only the same words.",
            },
        },
        it: {
            "sentence-transformers": {
                label: "Modello locale",
                help: "Trova i ricordi per significato. Il modello (~90 MB) si scarica al primo uso, viene controllato e gira su questo computer. Un altro modello si indica con il suo commit: owner/nome@commit.",
            },
            hash: {
                label: "Hash, senza modello",
                help: "Niente download, ma trova quasi solo le parole uguali.",
            },
        },
    }
);

/** Italian text of the memory and documents errors the backend returns (in English). */
const GUARDRAIL = catalog("memory.GUARDRAIL", {
    en: "The text looks like an attempt to change the agent's instructions: it is not saved.",
    it: "Il testo sembra un tentativo di cambiare le istruzioni dell'agente: non viene salvato.",
});

/**
 * A memory or documents error: the backend's own text, already in the
 * language of the interface (Z2). A guardrail refusal gets a plain sentence.
 */
export function errorText(error: unknown, lang: Lang = "en"): string {
    const message = errorMessage(error);
    const refused = /Input rejected|respinto da una protezione|jailbreak|injection/i.test(message);
    return refused ? GUARDRAIL[lang] : message;
}
