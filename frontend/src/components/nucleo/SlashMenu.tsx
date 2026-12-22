/**
 * @file frontend/src/components/nucleo/SlashMenu.tsx
 * @description The slash commands' menu of the command field (roadmap point
 * 13, ADR-113), after T3 Code's composer menu (MIT): typing "/" at the start
 * of the field lists the commands whose name starts with what follows, in
 * either language. ↑ ↓ choose, Enter or Tab use, Esc closes. Each command
 * says what it does, whether it uses the model and whether it acts on the
 * computer; one that cannot run here is shown, disabled, with why.
 */
"use client";

import { useEffect, useState } from "react";

import { getJson } from "@/lib/api/client";
import type { Schemas } from "@/lib/api/types";
import { useLanguage, useText } from "@/lib/i18n";

import styles from "./slash.module.css";
import { SLASH_TEXT } from "./slashText";

export type SlashCommand = Schemas["SlashCommand"];
type SlashCommands = Schemas["SlashCommands"];

/** A command as the menu shows it: the name typed (or the one in the interface's language). */
export interface SlashChoice {
    command: SlashCommand;
    name: string;
    disabled: boolean;
}

function plain(text: string): string {
    return text.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
}

/** The commands the menu offers, read once; null until they arrive or when they cannot be read. */
export function useSlashCommands(): SlashCommands | null {
    const [found, setFound] = useState<SlashCommands | null>(null);
    useEffect(() => {
        let active = true;
        getJson<SlashCommands>("/api/instant/commands")
            .then((body) => active && setFound(body))
            .catch(() => undefined);
        return () => {
            active = false;
        };
    }, []);
    return found;
}

/**
 * The query of the menu: the word after a "/" at the start of the field,
 * while no space follows it; null when the field is not a command name.
 */
export function slashQuery(text: string): string | null {
    const found = /^\/([^\s/]*)$/u.exec(text);
    return found ? plain(found[1]) : null;
}

/** The commands whose name starts with the query, in the order of the list. */
export function slashChoices(
    found: SlashCommands | null,
    query: string,
    language: "en" | "it"
): SlashChoice[] {
    if (!found || !Array.isArray(found.commands)) return [];
    const other = language === "it" ? "en" : "it";
    const choices: SlashChoice[] = [];
    for (const command of found.commands) {
        const name = plain(command[language]).startsWith(query)
            ? command[language]
            : plain(command[other]).startsWith(query)
              ? command[other]
              : null;
        if (name === null) continue;
        choices.push({ command, name, disabled: command.where === "computer" && !found.computer });
    }
    return choices;
}

export default function SlashMenu({
    id,
    choices,
    active,
    modelProblem,
    onPick,
    onHover,
}: {
    id: string;
    choices: SlashChoice[];
    active: number;
    modelProblem: string | null | undefined;
    onPick: (choice: SlashChoice) => void;
    onHover: (index: number) => void;
}) {
    const t = useText(SLASH_TEXT);
    const language = useLanguage();
    const anyModel = choices.some((choice) => choice.command.kind === "model");
    return (
        <div className={styles.menu} data-testid="slash-menu">
            <p className={styles.label} id={`${id}-label`}>
                {t.label}
            </p>
            {choices.length === 0 ? (
                <p className={styles.none} role="status">
                    {t.none(language === "it" ? "/aiuto" : "/help")}
                </p>
            ) : (
                <ul id={id} role="listbox" aria-labelledby={`${id}-label`}>
                    {choices.map((choice, index) => (
                        <li
                            key={choice.command.id}
                            id={`${id}-${choice.command.id}`}
                            role="option"
                            aria-selected={index === active}
                            aria-disabled={choice.disabled || undefined}
                            className={styles.option}
                            onMouseDown={(event) => {
                                // The field keeps the focus: the choice is made with it.
                                event.preventDefault();
                                if (!choice.disabled) onPick(choice);
                            }}
                            onMouseEnter={() => onHover(index)}
                        >
                            <span className={styles.name}>
                                /{choice.name}
                                {t.usage[choice.command.id] && choice.command.args !== "none" && (
                                    <em> {t.usage[choice.command.id]}</em>
                                )}
                            </span>
                            <span className={styles.what}>
                                {choice.disabled ? t.notHere : t.what[choice.command.id]}
                            </span>
                            {choice.command.kind === "model" && (
                                <small className={styles.tag}>{t.uses}</small>
                            )}
                            {choice.command.where === "computer" && !choice.disabled && (
                                <small className={styles.tag}>{t.computer}</small>
                            )}
                        </li>
                    ))}
                </ul>
            )}
            {anyModel && modelProblem && (
                <p className={styles.warning} role="note">
                    {t.modelProblem(modelProblem)}
                </p>
            )}
            <p className={styles.hint} aria-hidden="true">
                {t.hint}
            </p>
        </div>
    );
}
