/**
 * @file frontend/src/components/control-plane/InstalledAppPicker.tsx
 * @description "Find my apps" in SETTINGS → Apps (ADR-093): the apps installed on this computer, to add to the list the agent may open.
 *
 * The owner's own "apri <app>" already opens any installed app. The agent
 * opens only the listed ones: this picker adds an installed app to that list
 * with one click, its Start menu shortcut or .desktop entry as the program.
 */
"use client";

import { useMemo, useState } from "react";

import Button from "@/components/ui/Button";
import { Field } from "@/components/ui/Field";
import { getJson } from "@/lib/api/client";
import type { Schemas } from "@/lib/api/types";
import { catalog, useText } from "@/lib/i18n";

import type { AppRow } from "./AppListEditor";
import styles from "./control.module.css";
import { errorMessage } from "@/lib/errors";

type InstalledApps = Schemas["InstalledApps"];

const SHOWN = 30;

const TEXT = catalog("InstalledAppPicker.TEXT", {
    en: {
        find: "Find my apps",
        again: "Look again",
        loading: "Looking at the apps on this computer…",
        help: "You can already say “open <app>” for any of these. Add one here to let the agent open it too.",
        search: "Search the installed apps",
        add: "Add",
        added: "Added",
        none: "No installed app has that name.",
        unavailable: "ÆHub runs in a container here: it cannot see the computer's apps.",
        more: (count: number) => `And ${count} more: search to narrow the list.`,
        failed: "The apps could not be read:",
        list: "Installed apps",
    },
    it: {
        find: "Trova le mie app",
        again: "Cerca di nuovo",
        loading: "Guardo le app di questo computer…",
        help: "Puoi già dire “apri <app>” per ognuna di queste. Aggiungine una qui per farla aprire anche all'agente.",
        search: "Cerca tra le app installate",
        add: "Aggiungi",
        added: "Aggiunta",
        none: "Nessuna app installata ha quel nome.",
        unavailable: "Qui ÆHub gira in un container: non vede le app del computer.",
        more: (count: number) => `E altre ${count}: cerca per restringere l'elenco.`,
        failed: "Non riesco a leggere le app:",
        list: "App installate",
    },
});

/** The name the owner says for an app, as the backend accepts it: "Visual Studio Code" -> "visual studio code". */
export function spokenName(name: string): string {
    const plain = name
        .replace(/\p{So}/gu, " ")
        .normalize("NFKD")
        .replace(/\p{M}/gu, "")
        .toLowerCase()
        .replace(/[^\p{L}\p{N} .'+-]+/gu, " ")
        .replace(/\s+/g, " ")
        .trim()
        .replace(/^[^\p{L}\p{N}]+/u, "");
    return plain.slice(0, 40).trim();
}

export default function InstalledAppPicker({
    taken,
    onPick,
}: {
    /** The names already in the list. */
    taken: string[];
    onPick: (row: AppRow) => void;
}) {
    const t = useText(TEXT);
    const [found, setFound] = useState<InstalledApps | null>(null);
    const [busy, setBusy] = useState(false);
    const [query, setQuery] = useState("");
    const [problem, setProblem] = useState<string | null>(null);

    const look = async (fresh: boolean) => {
        setBusy(true);
        setProblem(null);
        try {
            setFound(
                await getJson<InstalledApps>(
                    fresh ? "/api/tools/installed-apps?fresh=true" : "/api/tools/installed-apps"
                )
            );
        } catch (error) {
            setProblem(`${t.failed} ${errorMessage(error)}`);
        }
        setBusy(false);
    };

    const matching = useMemo(() => {
        const words = spokenName(query);
        return (found?.apps ?? []).filter((app) => spokenName(app.name).includes(words));
    }, [found, query]);
    const names = new Set(taken.map((name) => name.trim().toLowerCase()));

    return (
        <div className={styles.stack}>
            <div className={styles.row}>
                <Button onClick={() => void look(found !== null)} disabled={busy}>
                    {found ? t.again : t.find}
                </Button>
                {busy && <span className={styles.muted}>{t.loading}</span>}
            </div>
            {problem && (
                <p role="alert" className={styles.error}>
                    {problem}
                </p>
            )}
            {found && !found.available && <p className={styles.muted}>{t.unavailable}</p>}
            {found?.available && (
                <>
                    <p className={styles.help}>{t.help}</p>
                    <Field>
                        {t.search}
                        <input
                            type="search"
                            value={query}
                            onChange={(event) => setQuery(event.target.value)}
                        />
                    </Field>
                    {matching.length === 0 && <p className={styles.muted}>{t.none}</p>}
                    <ul className={styles.lines} aria-label={t.list}>
                        {matching.slice(0, SHOWN).map((app) => {
                            const name = spokenName(app.name);
                            const added = names.has(name);
                            return (
                                <li key={app.target} className={styles.row}>
                                    <span className={styles.grow}>{app.name}</span>
                                    <Button
                                        disabled={added || !name}
                                        onClick={() =>
                                            onPick({ name, program: app.target, args: "" })
                                        }
                                    >
                                        {added ? t.added : t.add}
                                    </Button>
                                </li>
                            );
                        })}
                    </ul>
                    {matching.length > SHOWN && (
                        <p className={styles.muted}>{t.more(matching.length - SHOWN)}</p>
                    )}
                </>
            )}
        </div>
    );
}
