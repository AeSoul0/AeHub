/**
 * @file frontend/src/components/control-plane/LiveBadge.tsx
 * @description Shows whether the page receives live events.
 */

import Badge from "@/components/ui/Badge";
import type { ConnectionState } from "@/lib/api/events";
import { catalog, useText } from "@/lib/i18n";

const TONES: Record<ConnectionState, string> = { connecting: "", live: "ok", offline: "bad" };

const LABELS = catalog<Record<ConnectionState, string>>("LiveBadge.LABELS", {
    en: { connecting: "connecting…", live: "online", offline: "offline, reconnecting" },
    it: { connecting: "connessione…", live: "in linea", offline: "offline, riconnessione" },
});

export default function LiveBadge({ state }: { state: ConnectionState }) {
    const labels = useText(LABELS);

    return (
        <Badge tone={TONES[state] || undefined} role="status">
            {labels[state]}
        </Badge>
    );
}
