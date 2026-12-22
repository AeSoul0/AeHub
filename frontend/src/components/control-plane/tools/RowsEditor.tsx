/**
 * @file frontend/src/components/control-plane/tools/RowsEditor.tsx
 * @description A list of values edited one row each, as the agent folders
 * and the allowed MCP servers of the STRUMENTI page: add a row, remove one
 * (an empty row stays when the last goes), save once every filled row is
 * valid and something changed.
 */
"use client";

import common from "@/components/control-plane/control.module.css";
import styles from "@/components/control-plane/forms.module.css";
import Button from "@/components/ui/Button";

interface Props {
    rows: string[];
    onRows: (rows: string[]) => void;
    /** Whether a filled row is valid; an empty one always is. */
    valid: (row: string) => boolean;
    placeholder: string;
    rowLabel: (n: number) => string;
    removeLabel: (n: number) => string;
    addLabel: string;
    saveLabel: string;
    invalidText: string;
    busy: boolean;
    /** The rows differ from what is saved. */
    dirty: boolean;
    onSave: () => void;
}

export default function RowsEditor(props: Props) {
    const { rows, onRows, valid } = props;
    const allValid = rows.every((row) => !row.trim() || valid(row));
    return (
        <>
            <ul className={styles.servers}>
                {rows.map((row, index) => (
                    <li key={index} data-invalid={Boolean(row.trim()) && !valid(row)}>
                        <input
                            className={styles.input}
                            value={row}
                            placeholder={props.placeholder}
                            aria-label={props.rowLabel(index + 1)}
                            spellCheck={false}
                            onChange={(event) =>
                                onRows(
                                    rows.map((item, at) =>
                                        at === index ? event.target.value : item
                                    )
                                )
                            }
                        />
                        <span className={styles.icons}>
                            <button
                                type="button"
                                className={styles.icon}
                                aria-label={props.removeLabel(index + 1)}
                                onClick={() => {
                                    const next = rows.filter((_, at) => at !== index);
                                    onRows(next.length ? next : [""]);
                                }}
                            >
                                ×
                            </button>
                        </span>
                    </li>
                ))}
            </ul>
            <div className={common.row}>
                <Button variant="link" onClick={() => onRows([...rows, ""])}>
                    {props.addLabel}
                </Button>
                <Button
                    variant="go"
                    disabled={props.busy || !props.dirty || !allValid}
                    onClick={props.onSave}
                >
                    {props.saveLabel}
                </Button>
                {!allValid && (
                    <span className={common.error} role="alert">
                        {props.invalidText}
                    </span>
                )}
            </div>
        </>
    );
}
