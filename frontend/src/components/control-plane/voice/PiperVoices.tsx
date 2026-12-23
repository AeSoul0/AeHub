/**
 * @file frontend/src/components/control-plane/voice/PiperVoices.tsx
 * @description The Piper voice browser on the VOCE page (roadmap point 11,
 * ADR-111): every voice of the catalogue, with search and filters by
 * language, quality and installed; each with its size, a download with
 * progress (PiperDownload) and, once on disk, Delete. "Use" only fills the
 * voice field: the page's Save makes it speak.
 *
 * Reads GET /api/voice/piper/voices; downloads through
 * POST/GET/DELETE /api/voice/piper/install; deletes through
 * DELETE /api/voice/piper/voices/{name}.
 */
"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import lists from "@/components/control-plane/lists.module.css";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import ConfirmDialog from "@/components/ui/ConfirmDialog";
import { Check, Field } from "@/components/ui/Field";
import { LoadError, Loading } from "@/components/ui/LoadState";
import { deleteJson, getJson, postJson } from "@/lib/api/client";
import type { Schemas } from "@/lib/api/types";
import { useJobProgress } from "@/lib/usePolling";
import { localeOf, useLanguage } from "@/lib/i18n";

import piper from "./piper.module.css";
import PiperDownload, { type DownloadJob } from "./PiperDownload";
import { countryName, megabytes, PIPER_TEXT } from "./piperText";
import { message } from "./voiceText";
import Select from "@/components/ui/Select";

type Catalogue = Schemas["PiperCatalog"];
type Voice = Schemas["PiperVoice"];

const QUALITIES = ["x_low", "low", "medium", "high"];

export default function PiperVoices({
    chosen,
    saved,
    onPick,
    onChanged,
}: {
    /** The voice in the form now (maybe not saved yet). */
    chosen: string;
    /** The saved voice, as the voice status says after each save. */
    saved?: string;
    onPick: (voice: string) => void;
    /** After a download or a delete: the voice status is read again. */
    onChanged: () => void;
}) {
    const lang = useLanguage();
    const t = PIPER_TEXT[lang];
    const [found, setFound] = useState<Catalogue | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [search, setSearch] = useState("");
    const [family, setFamily] = useState<string | null>(null);
    const [quality, setQuality] = useState("");
    const [onlyInstalled, setOnlyInstalled] = useState(false);
    const [note, setNote] = useState<string | null>(null);
    const [removing, setRemoving] = useState<Voice | null>(null);

    const load = useCallback(async (refresh = false) => {
        setError(null);
        try {
            const query = refresh ? "?refresh=true" : "";
            setFound(await getJson<Catalogue>(`/api/voice/piper/voices${query}`));
        } catch (err) {
            setError(message(err));
        }
    }, []);

    const { job, begin, follow, restore, dismiss } = useJobProgress<DownloadJob>((next) => {
        if (next.state === "done") {
            void load();
            onChanged();
        }
    });

    useEffect(() => {
        const first = setTimeout(() => {
            void load();
            getJson<DownloadJob>("/api/voice/piper/install")
                .then(restore)
                .catch(() => undefined);
        }, 0);
        return () => clearTimeout(first);
    }, [load, restore]);

    // The language shown first is the chosen voice's, until another is picked.
    const language = family ?? chosen.split("_")[0];
    const shownFamily = found?.languages.some((entry) => entry.family === language) ? language : "";

    const voices = useMemo(() => {
        const words = search.trim().toLowerCase();
        return (found?.voices ?? []).filter(
            (voice) =>
                (!shownFamily || voice.family === shownFamily) &&
                (!quality || voice.quality === quality) &&
                (!onlyInstalled || voice.installed) &&
                (!words ||
                    `${voice.key} ${voice.language_native} ${voice.language_english} ${voice.country} ${countryName(voice.language, "", lang)}`
                        .toLowerCase()
                        .includes(words))
        );
    }, [found, shownFamily, quality, onlyInstalled, search, lang]);

    const download = async (voice: string) => {
        setNote(null);
        try {
            begin(await postJson<DownloadJob>("/api/voice/piper/install", { voice }));
        } catch (err) {
            setNote(message(err));
        }
    };

    const cancel = async () => {
        try {
            follow(await deleteJson<DownloadJob>("/api/voice/piper/install"));
        } catch (err) {
            setNote(message(err));
        }
    };

    const remove = async (voice: Voice) => {
        setRemoving(null);
        try {
            await deleteJson(`/api/voice/piper/voices/${encodeURIComponent(voice.key)}`);
            setNote(t.removed(voice.key));
            void load();
            onChanged();
        } catch (err) {
            setNote(message(err));
        }
    };

    const running = job?.state === "running";
    const when = found ? new Date(found.fetched_at * 1000).toLocaleDateString(localeOf(lang)) : "";

    return (
        <Card as="section" aria-label={t.title}>
            <h2 className={styles.h2}>{t.title}</h2>
            <p className={styles.help}>{t.help}</p>

            {job && (
                <PiperDownload
                    job={job}
                    onJob={follow}
                    onCancel={() => void cancel()}
                    onRetry={(voice) => void download(voice)}
                    onDismiss={dismiss}
                />
            )}

            {error && (
                <LoadError error={error} onRetry={() => void load(true)}>
                    {t.unavailable}
                </LoadError>
            )}
            {!found && !error && <Loading>{t.loading}</Loading>}
            {found?.offline && (
                <p className={styles.warn}>
                    {t.offline(when, found.error ?? "")}{" "}
                    <Button onClick={() => void load(true)}>{t.reload}</Button>
                </p>
            )}

            {found && (
                <>
                    <div className={styles.filters}>
                        <Field className={styles.grow}>
                            {t.search}
                            <input
                                type="search"
                                value={search}
                                placeholder={t.searchPlaceholder}
                                onChange={(event) => setSearch(event.target.value)}
                            />
                        </Field>
                        <Field>
                            {t.language}
                            <Select
                                value={shownFamily}
                                onChange={(event) => setFamily(event.target.value)}
                            >
                                <option value="">{t.allLanguages}</option>
                                {found.languages.map((entry) => (
                                    <option key={entry.family} value={entry.family}>
                                        {entry.native && entry.native !== entry.english
                                            ? `${entry.native} (${entry.english})`
                                            : entry.english || entry.family}{" "}
                                        · {entry.voices}
                                    </option>
                                ))}
                            </Select>
                        </Field>
                        <Field>
                            {t.quality}
                            <Select
                                value={quality}
                                onChange={(event) => setQuality(event.target.value)}
                            >
                                <option value="">{t.allQualities}</option>
                                {QUALITIES.map((value) => (
                                    <option key={value} value={value}>
                                        {t.qualities[value]}
                                    </option>
                                ))}
                            </Select>
                        </Field>
                        <Check>
                            <input
                                type="checkbox"
                                checked={onlyInstalled}
                                onChange={(event) => setOnlyInstalled(event.target.checked)}
                            />
                            {t.onlyInstalled}
                        </Check>
                    </div>

                    {note && (
                        <p className={styles.muted} role="status">
                            {note}
                        </p>
                    )}
                    <p className={styles.muted}>{t.count(voices.length, found.voices.length)}</p>

                    <ul className={`${styles.plain} ${piper.list}`} aria-label={t.title}>
                        {voices.map((voice) => {
                            const size = megabytes(voice.bytes, lang);
                            const inUse = voice.key === (saved ?? found.selected);
                            return (
                                <li key={voice.key} className={lists.memory}>
                                    <span className={styles.row}>
                                        <span className={styles.mono}>{voice.key}</span>
                                        {inUse && <Badge tone="live">{t.inUse}</Badge>}
                                        {!inUse && voice.key === chosen && (
                                            <Badge tone="warn">{t.chosen}</Badge>
                                        )}
                                        {voice.installed && <Badge tone="ok">{t.installed}</Badge>}
                                    </span>
                                    <span className={styles.help}>
                                        {[
                                            voice.language_native || voice.language,
                                            countryName(voice.language, voice.country, lang),
                                            t.qualities[voice.quality] ?? voice.quality,
                                            `${size} MB`,
                                            voice.speakers > 1 ? t.speakers(voice.speakers) : null,
                                        ]
                                            .filter(Boolean)
                                            .join(" · ")}
                                    </span>
                                    <span className={styles.row}>
                                        <Button
                                            disabled={voice.key === chosen}
                                            aria-label={t.useLabel(voice.key)}
                                            onClick={() => {
                                                onPick(voice.key);
                                                setNote(t.picked(voice.key));
                                            }}
                                        >
                                            {t.use}
                                        </Button>
                                        {voice.installed ? (
                                            <Button
                                                variant="danger"
                                                disabled={inUse || running}
                                                aria-label={t.removeLabel(voice.key)}
                                                onClick={() => setRemoving(voice)}
                                            >
                                                {t.remove}
                                            </Button>
                                        ) : (
                                            <Button
                                                disabled={running}
                                                aria-label={t.downloadLabel(voice.key, size)}
                                                onClick={() => void download(voice.key)}
                                            >
                                                {t.download}
                                            </Button>
                                        )}
                                    </span>
                                </li>
                            );
                        })}
                        {voices.length === 0 && <li className={styles.muted}>{t.none}</li>}
                    </ul>
                </>
            )}

            {removing && (
                <ConfirmDialog
                    title={t.removeTitle(removing.key)}
                    confirm={t.remove}
                    tone="danger"
                    onConfirm={() => void remove(removing)}
                    onCancel={() => setRemoving(null)}
                >
                    <p>{t.removeBody(megabytes(removing.bytes, lang))}</p>
                </ConfirmDialog>
            )}
        </Card>
    );
}
