/**
 * @file frontend/src/lib/nucleo/modelChoice.ts
 * @description The model chosen in the Nucleo for a conversation (roadmap
 * point 6): kept in the browser per conversation, sent with each command
 * ("provider:model", first in its role's chain), and the models it can be.
 */

import { readLocal, writeLocal } from "@/lib/storage";
import type { Schemas } from "@/lib/api/types";

type SettingsView = Schemas["SettingsView"];

const IMPLEMENTERS = ["architect", "research", "fast_worker", "triage"] as const;
const KEY = "aehub.model.";

/**
 * The models that can answer: every entry of the implementers' chains,
 * once, in the order they appear. A model the Critic reviews with is left
 * out: the Critic stays independent of the model that answers.
 */
export function modelOptions(view: Pick<SettingsView, "roles">): string[] {
    const critic = new Set(
        (view.roles.critic?.chain ?? []).map((entry) => entry.split(":").slice(1).join(":"))
    );
    const options: string[] = [];
    for (const role of IMPLEMENTERS) {
        for (const entry of view.roles[role]?.chain ?? []) {
            const model = entry.split(":").slice(1).join(":");
            if (model && !critic.has(model) && !options.includes(entry)) options.push(entry);
        }
    }
    return options;
}

/**
 * The name shown in the narrow conversation pane: the model's own, with its
 * provider only when another entry has the same model ("groq:llama" and
 * "local:llama").
 */
export function shortName(entry: string, entries: string[]): string {
    const model = entry.split(":").slice(1).join(":");
    if (!model) return entry;
    const same = entries.filter((other) => other.split(":").slice(1).join(":") === model);
    return same.length > 1 ? entry : model;
}

/** The model chosen for this conversation, "" for automatic (by role). */
export function chosenModel(conversation: string): string {
    return readLocal(KEY + (conversation || "_")) ?? "";
}

export function saveChosenModel(conversation: string, model: string): void {
    writeLocal(KEY + (conversation || "_"), model || null);
}
