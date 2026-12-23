/**
 * @file frontend/src/components/nucleo/ProviderLogo.tsx
 * @description The provider's mark of a model ("provider:model"), small, as
 * T3 Code draws it beside a model's name: in the model picker by the command
 * bar and in the line where the model changed (roadmap point 6). Decorative:
 * the name next to it says which model it is.
 */
import { markOf } from "./providerMarks";
import styles from "./modelSwitch.module.css";

export default function ProviderLogo({ model }: { model: string }) {
    const mark = markOf(model);
    return (
        <svg
            className={styles.logo}
            viewBox={mark.viewBox}
            aria-hidden="true"
            focusable="false"
            data-provider={model ? model.split(":")[0] : "automatic"}
            style={mark.color ? { color: mark.color } : undefined}
        >
            {mark.stroke ? (
                <path
                    d={mark.path}
                    fill="none"
                    stroke="currentColor"
                    strokeWidth={1.8}
                    strokeLinecap="round"
                    strokeLinejoin="round"
                />
            ) : (
                <path
                    d={mark.path}
                    fill="currentColor"
                    fillRule={mark.evenOdd ? "evenodd" : undefined}
                />
            )}
        </svg>
    );
}
