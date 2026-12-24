/**
 * @file frontend/src/components/nucleo/useChosenModel.ts
 * @description The model for the next messages of the Nucleo's conversation
 * (roadmap point 6): kept per conversation, and where it changes while the
 * conversation has lines, the switch is noted in it (ModelSwitchRow).
 */
import { useState } from "react";

import { useText } from "@/lib/i18n";
import { chosenModel, saveChosenModel } from "@/lib/nucleo/modelChoice";

import { MODEL_TEXT } from "./modelText";

type NoteSwitch = (from: string, to: string, line: string) => void;

export function useChosenModel(conversation: string, lines: number, noteSwitch: NoteSwitch) {
    const [models, setModels] = useState<Record<string, string>>({});
    const model = models[conversation] ?? chosenModel(conversation);
    const t = useText(MODEL_TEXT);
    const chooseModel = (next: string) => {
        saveChosenModel(conversation, next);
        setModels((current) => ({ ...current, [conversation]: next }));
        // Where the conversation changes hands, and what goes with it.
        if (lines && next !== model)
            noteSwitch(model, next, t.switched(model || t.automatic, next || t.automatic));
    };
    return { model, chooseModel };
}
