/**
 * @file frontend/src/components/control-plane/DataTable.tsx
 * @description Shared scroll container and column headers for Control Plane tables.
 */
import type { ReactNode } from "react";

import styles from "./control.module.css";

type Props = {
    headings: string[];
    numericHeadings?: string[];
    label?: string;
    caption?: string;
    scope?: "col";
    // Callers own the table bodies because startup parameters use one per group.
    children: ReactNode;
};

export default function DataTable({
    headings,
    numericHeadings = [],
    label,
    caption,
    scope,
    children,
}: Props) {
    return (
        <div className={styles.tableWrap}>
            <table className={styles.table} aria-label={label}>
                {caption !== undefined && <caption className={styles.muted}>{caption}</caption>}
                <thead>
                    <tr>
                        {[...headings, ...numericHeadings].map((heading, index) => (
                            <th
                                key={index}
                                scope={scope}
                                className={index >= headings.length ? styles.num : undefined}
                            >
                                {heading}
                            </th>
                        ))}
                    </tr>
                </thead>
                {children}
            </table>
        </div>
    );
}
