/**
 * @file frontend/src/components/nucleo/ModelSwitchRow.tsx
 * @description Where the model of the conversation changed (roadmap point 6),
 * drawn as T3 Code draws its context handoff: one quiet line across the
 * conversation, the switch's mark, then the provider's logo and the name of
 * the model before and after; no words of its own. The whole sentence (what goes over to the new
 * model, what does not) is the line's accessible name and its tooltip.
 */
import { shortName } from "@/lib/nucleo/modelChoice";
import { useText } from "@/lib/i18n";

import { MODEL_TEXT } from "./modelText";
import ProviderLogo from "./ProviderLogo";
import styles from "./modelSwitch.module.css";

interface Props {
    from: string;
    to: string;
    /** The whole sentence: read by screen readers, shown on hover. */
    text: string;
}

export default function ModelSwitchRow({ from, to, text }: Props) {
    const t = useText(MODEL_TEXT);
    const name = (entry: string) => (entry ? shortName(entry, [from, to]) : t.automatic);
    const end = (entry: string) => (
        <span className={styles.end} title={entry || t.automatic}>
            <ProviderLogo model={entry} />
            <span className={styles.name}>{name(entry)}</span>
        </span>
    );
    return (
        <li
            className={`${styles.row} rise`}
            role="note"
            aria-label={text}
            title={text}
            data-testid="model-switch"
        >
            <span className={styles.rule} aria-hidden="true" />
            <span className={styles.detail} aria-hidden="true">
                <svg className={styles.icon} viewBox="0 0 24 24" focusable="false">
                    <path d="M4 8h15M15 4l4 4-4 4M20 16H5M9 12l-4 4 4 4" />
                </svg>
                {end(from)}
                <svg className={styles.arrow} viewBox="0 0 24 24" focusable="false">
                    <path d="M4 12h15M14 7l5 5-5 5" />
                </svg>
                {end(to)}
            </span>
            <span className={styles.rule} aria-hidden="true" />
        </li>
    );
}
