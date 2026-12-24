/**
 * @file frontend/src/components/control-plane/AccountButtons.tsx
 * @description Shared reconnect and two-step disconnect controls for browser accounts.
 */
import Button from "@/components/ui/Button";
import type { useAccountActions } from "@/lib/signInReturn";

import styles from "./control.module.css";

interface Props {
    actions: ReturnType<typeof useAccountActions>;
    text: { reconnect: string; confirm: string; disconnect: string };
    reconnect: boolean;
    className?: string;
}

export default function AccountButtons({ actions, text, reconnect, className }: Props) {
    const { busy, connect, disconnect, confirm } = actions;
    return (
        <div className={className ? `${styles.row} ${className}` : styles.row}>
            {reconnect && (
                <Button variant="go" disabled={busy} onClick={connect}>
                    {text.reconnect}
                </Button>
            )}
            <Button disabled={busy} onClick={disconnect}>
                {confirm ? text.confirm : text.disconnect}
            </Button>
        </div>
    );
}
