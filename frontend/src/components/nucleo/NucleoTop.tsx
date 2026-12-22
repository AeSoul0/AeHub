/**
 * @file frontend/src/components/nucleo/NucleoTop.tsx
 * @description The top bar of the Nucleo: the panels shown, the engine's
 * state (its dot is green while the event stream is open, red when it
 * drops), the runs and their stop (after a second click) or the restart of a
 * stopped engine, the plan window that ends soonest among the models in use
 * (LimitsChip), and the way to the Control Plane.
 */
"use client";

import Link from "next/link";
import { forwardRef } from "react";

import type { ConnectionState } from "@/lib/api/events";
import { useText } from "@/lib/i18n";

import LimitsChip from "./LimitsChip";
import { TEXT } from "./nucleoText";
import runs from "./runs.module.css";
import styles from "./top.module.css";

interface Props {
    showChat: boolean;
    showEvents: boolean;
    onToggleChat: () => void;
    onToggleEvents: () => void;
    connection: ConnectionState;
    running: number;
    halted: boolean;
    confirmStop: boolean;
    onStopAll: () => void;
    onResume: () => void;
}

const NucleoTop = forwardRef<HTMLElement, Props>(function NucleoTop(props, ref) {
    const t = useText(TEXT);
    const { running, connection } = props;
    return (
        <header ref={ref} className={styles.top}>
            <div className={styles.mark}>
                ÆHUB<small>NUCLEO</small>
            </div>
            <div className={styles.toggles} role="group" aria-label={t.panels}>
                <button
                    type="button"
                    className={styles.toggle}
                    aria-pressed={props.showChat}
                    aria-controls="nucleo-chat"
                    onClick={props.onToggleChat}
                >
                    {t.conversation}
                </button>
                <button
                    type="button"
                    className={styles.toggle}
                    aria-pressed={props.showEvents}
                    aria-controls="nucleo-events"
                    onClick={props.onToggleEvents}
                >
                    {t.engine}
                </button>
            </div>
            <div className={styles.chips}>
                <span className={styles.chip} role="status" data-testid="engine-state">
                    <span className={styles.dot} data-state={connection} aria-hidden="true" />
                    <b>{t.engineChip}</b>
                </span>
                <span className={styles.chip}>
                    {t.runsChip} <b>{running}</b>
                </span>
                {props.halted ? (
                    <button
                        type="button"
                        className={`${styles.toggle} ${styles.halted}`}
                        onClick={props.onResume}
                    >
                        {t.haltedButton}
                    </button>
                ) : (
                    running > 0 && (
                        <button
                            type="button"
                            className={`${styles.toggle} ${styles.danger}`}
                            onClick={props.onStopAll}
                        >
                            {props.confirmStop ? t.confirmStop : t.stopAll}
                        </button>
                    )
                )}
                <LimitsChip />
                <Link className={`${styles.chip} ${runs.link}`} href="/control-plane">
                    Control Plane
                </Link>
            </div>
        </header>
    );
});

export default NucleoTop;
