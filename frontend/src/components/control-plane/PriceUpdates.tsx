/**
 * @file frontend/src/components/control-plane/PriceUpdates.tsx
 * @description Where the prices come from (roadmap point 8, ADR-107): the
 * providers' published prices from LiteLLM's public table, read once a day,
 * when the copy was taken and how many models it prices, and Update now.
 * A failed download keeps the last good copy, and says so.
 */
"use client";

import { useCallback, useEffect, useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import Button from "@/components/ui/Button";
import { getJson, postJson } from "@/lib/api/client";
import type { Schemas } from "@/lib/api/types";
import { catalog, useLanguage, useText } from "@/lib/i18n";
import { errorMessage } from "@/lib/errors";

type PriceCatalog = Schemas["PriceCatalog"];

const TEXT = catalog("PriceUpdates.TEXT", {
    en: {
        label: "Prices from LiteLLM",
        updated: (when: string, models: number) =>
            `Prices from LiteLLM: updated ${when}, ${models} models. A price of yours wins.`,
        never: "Prices from LiteLLM: not downloaded yet.",
        offline: "LiteLLM could not be reached: the last prices downloaded stay in use.",
        unexpected: "LiteLLM's table did not look right: the last prices downloaded stay in use.",
        off: "Prices from LiteLLM are off (Prices from LiteLLM below).",
        update: "Update now",
        updating: "Updating…",
        failed: "The prices could not be updated:",
        source: "source",
    },
    it: {
        label: "Prezzi da LiteLLM",
        updated: (when: string, models: number) =>
            `Prezzi da LiteLLM: aggiornati ${when}, ${models} modelli. Un tuo prezzo vince.`,
        never: "Prezzi da LiteLLM: non ancora scaricati.",
        offline: "LiteLLM non è raggiungibile: restano in uso gli ultimi prezzi scaricati.",
        unexpected:
            "La tabella di LiteLLM non sembrava giusta: restano in uso gli ultimi prezzi scaricati.",
        off: "I prezzi da LiteLLM sono spenti (Prezzi da LiteLLM qui sotto).",
        update: "Aggiorna ora",
        updating: "Aggiorno…",
        failed: "Non è stato possibile aggiornare i prezzi:",
        source: "fonte",
    },
});

function when(at: number, lang: string): string {
    const date = new Date(at * 1000);
    return Number.isNaN(date.getTime())
        ? ""
        : date.toLocaleString(lang, {
              day: "2-digit",
              month: "2-digit",
              hour: "2-digit",
              minute: "2-digit",
          });
}

export default function PriceUpdates({ onUpdated }: { onUpdated: () => void }) {
    const t = useText(TEXT);
    const lang = useLanguage();
    const [state, setState] = useState<PriceCatalog | null>(null);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState("");

    useEffect(() => {
        let current = true;
        getJson<PriceCatalog>("/api/settings/prices")
            .then((answer) => current && setState(answer))
            .catch(() => {
                // The line stays empty: the table below still says each price.
            });
        return () => {
            current = false;
        };
    }, []);

    const update = useCallback(async () => {
        setBusy(true);
        try {
            setState(await postJson<PriceCatalog>("/api/settings/prices/refresh", {}));
            setError("");
            onUpdated();
        } catch (err) {
            setError(`${t.failed} ${errorMessage(err)}`);
        } finally {
            setBusy(false);
        }
    }, [onUpdated, t.failed]);

    if (!state) return null;
    const line =
        state.state === "off"
            ? t.off
            : state.state === "offline"
              ? t.offline
              : state.state === "unexpected"
                ? t.unexpected
                : state.updated_at != null
                  ? t.updated(when(state.updated_at, lang), state.models)
                  : t.never;
    return (
        <div className={styles.row} role="group" aria-label={t.label}>
            <span className={styles.help}>
                {line}{" "}
                <a className={styles.link} href={state.source_url} target="_blank" rel="noreferrer">
                    {t.source}
                </a>
            </span>
            {state.enabled && (
                <Button disabled={busy} onClick={() => void update()}>
                    {busy ? t.updating : t.update}
                </Button>
            )}
            {error && (
                <p className={styles.warn} role="alert">
                    {error}
                </p>
            )}
        </div>
    );
}
