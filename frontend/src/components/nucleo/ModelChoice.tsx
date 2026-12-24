/**
 * @file frontend/src/components/nucleo/ModelChoice.tsx
 * @description The model for the next messages of the conversation
 * (roadmap point 6): automatic (each role's chain, as configured) or one of
 * the models of the chains, which then answers first. The list is the
 * implementers' chains of SETTINGS → Which model does what; without them only
 * automatic is offered. It sits under the command bar, the provider's logo
 * before the model's name, as in T3 Code's composer.
 */
"use client";

import { useEffect, useState } from "react";

import { getJson } from "@/lib/api/client";
import type { Schemas } from "@/lib/api/types";
import { modelOptions, shortName } from "@/lib/nucleo/modelChoice";
import { useText } from "@/lib/i18n";

import { MODEL_TEXT } from "./modelText";
import ProviderLogo from "./ProviderLogo";
import switchStyles from "./modelSwitch.module.css";
import styles from "./nucleo.module.css";
import Select from "@/components/ui/Select";

interface Props {
    value: string;
    onChange: (model: string) => void;
}

export default function ModelChoice({ value, onChange }: Props) {
    const t = useText(MODEL_TEXT);
    const [options, setOptions] = useState<string[]>([]);

    useEffect(() => {
        let current = true;
        getJson<Schemas["SettingsView"]>("/api/settings")
            .then((view) => {
                if (current) setOptions(modelOptions(view));
            })
            .catch(() => {
                // Automatic only: the engine routes by role as configured.
            });
        return () => {
            current = false;
        };
    }, []);

    // A model chosen before and no longer in the chains stays visible, so the
    // choice on screen is always the one that is sent.
    const shown = value && !options.includes(value) ? [value, ...options] : options;
    return (
        <span className={switchStyles.pick}>
            <ProviderLogo model={value} />
            <Select
                className={styles.modelChoice}
                aria-label={t.label}
                title={`${t.label}: ${value || t.automatic}`}
                value={value}
                onChange={(event) => onChange(event.target.value)}
            >
                <option value="">{t.automatic}</option>
                {shown.map((model) => (
                    <option key={model} value={model} title={model}>
                        {shortName(model, shown)}
                    </option>
                ))}
            </Select>
        </span>
    );
}
