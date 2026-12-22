/**
 * @file frontend/src/components/control-plane/RunMeters.tsx
 * @description A run's totals against the per-run limits (F2).
 */

import type { Meter } from "@/lib/nucleo/runMeters";

import styles from "./runs.module.css";

type RowProps = {
    label: string;
    width: string;
    level: Meter["level"];
    children: React.ReactNode;
    "data-testid"?: string;
};

export function MeterRow({ label, width, level, children, ...props }: RowProps) {
    return (
        <li data-level={level} {...props}>
            <span>{label}</span>
            <span className={styles.bar} aria-hidden="true">
                <i style={{ width }} />
            </span>
            <span className={styles.meterText}>{children}</span>
        </li>
    );
}

export default function RunMeters({
    items,
    label,
    compact = false,
}: {
    items: Meter[];
    label: string;
    compact?: boolean;
}) {
    return (
        <ul className={compact ? styles.compact : styles.meters} aria-label={label}>
            {items.map((item) => (
                <MeterRow
                    key={item.key}
                    label={item.label}
                    level={item.level}
                    width={`${item.ratio * 100}%`}
                >
                    {item.text}
                </MeterRow>
            ))}
        </ul>
    );
}
