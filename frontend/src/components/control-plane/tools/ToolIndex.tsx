/**
 * @file frontend/src/components/control-plane/tools/ToolIndex.tsx
 * @description The skill index on the STRUMENTI page: on, each run gets only
 * the tools most related to its request (AEHUB_TOOL_SELECTION), at most
 * AEHUB_TOOL_TOP_K of them; off, every tool.
 */
"use client";

import styles from "@/components/control-plane/control.module.css";
import { FieldError } from "@/components/control-plane/FieldError";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import { Check, Field } from "@/components/ui/Field";
import type { SettingChanges } from "@/lib/api/settings";
import type { ToolsView } from "@/lib/api/tools";
import { useText } from "@/lib/i18n";

import { TEXT } from "./toolsText";

export interface Selection {
    enabled: boolean;
    topK: string;
}

interface Props {
    view: ToolsView;
    selection: Selection;
    onSelection: (selection: Selection) => void;
    busy: boolean;
    /** What the backend said about each setting. */
    errors: Record<string, string>;
    apply: (changes: SettingChanges, done: string) => void;
}

export default function ToolIndex({ view, selection, onSelection, busy, errors, apply }: Props) {
    const t = useText(TEXT);
    const topK = Number(selection.topK);
    const dirty =
        selection.enabled !== view.selection.enabled ||
        selection.topK !== String(view.selection.top_k);
    const topKValid = Number.isInteger(topK) && topK >= 1 && topK <= 50;
    return (
        <Card as="section" aria-label={t.index}>
            <h2 className={styles.h2}>{t.index}</h2>
            <p className={styles.help}>{t.indexHelp}</p>
            <div className={styles.filters}>
                <div className={styles.row} role="radiogroup" aria-label={t.index}>
                    <Check>
                        <input
                            type="radio"
                            name="selection"
                            checked={selection.enabled}
                            onChange={() => onSelection({ ...selection, enabled: true })}
                        />
                        {t.on}
                    </Check>
                    <Check>
                        <input
                            type="radio"
                            name="selection"
                            checked={!selection.enabled}
                            onChange={() => onSelection({ ...selection, enabled: false })}
                        />
                        {t.off}
                    </Check>
                    <FieldError errors={errors} name="AEHUB_TOOL_SELECTION" />
                </div>
                <Field>
                    {t.perRun}
                    <input
                        type="number"
                        min={1}
                        max={50}
                        className={styles.narrow}
                        value={selection.topK}
                        aria-invalid={!topKValid || Boolean(errors.AEHUB_TOOL_TOP_K)}
                        onChange={(event) =>
                            onSelection({ ...selection, topK: event.target.value })
                        }
                    />
                    <FieldError errors={errors} name="AEHUB_TOOL_TOP_K" />
                </Field>
                <Button
                    variant="go"
                    disabled={busy || !dirty || !topKValid}
                    onClick={() =>
                        apply(
                            {
                                AEHUB_TOOL_SELECTION: selection.enabled ? "on" : "off",
                                AEHUB_TOOL_TOP_K: String(topK),
                            },
                            t.indexSaved
                        )
                    }
                >
                    {t.save}
                </Button>
            </div>
            <p className={styles.muted}>
                {!view.selection.enabled
                    ? t.indexOff
                    : view.selection.active
                      ? t.indexActive(view.selection.top_k, view.selection.tools)
                      : t.indexAll(view.selection.tools, view.selection.top_k)}
            </p>
        </Card>
    );
}
