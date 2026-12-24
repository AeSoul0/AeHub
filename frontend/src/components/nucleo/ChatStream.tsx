/**
 * @file frontend/src/components/nucleo/ChatStream.tsx
 * @description The conversation of the Nucleo, kept scrolled to its newest
 * line: your commands and the answers, then the commands being worked on
 * (what they look like and how long they usually take, Z1-B) and the drafts
 * of the answers being written (N1).
 *
 * With the voice off (ADR-087) an answer is written, not said: it shows as
 * the model formatted it (Markdown), and its draft grows a few characters
 * at a time with a cursor, as it is written.
 *
 * With the voice on the draft's text never shows: Aurora says the answer,
 * and the text arrives with it. While the Critic checks an answer
 * (`refining`, ADR-079) the Nucleo shows only that word; otherwise the
 * "working" line of the command stays.
 */
"use client";

import { Suspense, lazy } from "react";

import Link from "next/link";

import { seconds } from "@/lib/duration";
import type { ChatLine } from "@/lib/nucleo/keep";
import { useText } from "@/lib/i18n";
import { runHref } from "@/lib/routes";

import LinkedText from "./LinkedText";
import ModelSwitchRow from "./ModelSwitchRow";
import { TEXT, showsDraft, type Announced, type DraftState } from "./nucleoText";
import { useSmoothText } from "./useSmoothText";
import { useStickToBottom } from "./useStickToBottom";
import styles from "./stream.module.css";

interface Props {
    chat: ChatLine[];
    announced: Record<string, Announced>;
    drafts: Record<string, string>;
    /** The state of each draft (ADR-079); a draft without one is being worked on. */
    states?: Record<string, DraftState>;
    now: number;
    /** The voice is off: the drafts are written answers, shown formatted (ADR-087). */
    written?: boolean;
}

// The Markdown renderer loads only when a written answer shows (ADR-087):
// the Nucleo's first load stays inside its JavaScript budget (Z9).
const Markdown = lazy(() => import("./Markdown"));

/** A written answer; until the renderer has loaded, its plain text. */
function Written({ text, writing = false }: { text: string; writing?: boolean }) {
    return (
        <Suspense fallback={<p>{text}</p>}>
            <Markdown text={text} writing={writing} />
        </Suspense>
    );
}

/** The draft of a written answer: formatted, growing as it is written, with a cursor. */
function WrittenDraft({ text }: { text: string }) {
    return <Written text={useSmoothText(text)} writing />;
}

export default function ChatStream({
    chat,
    announced,
    drafts,
    states = {},
    now,
    written = false,
}: Props) {
    const t = useText(TEXT);
    // The drafts with a line of their own, by command id; spoken, a refining
    // command may have a state and no text yet.
    const shown = [...new Set([...Object.keys(drafts), ...Object.keys(states)])]
        .filter((id) => showsDraft(drafts[id], states[id], written))
        .map((id) => [id, drafts[id] ?? ""] as const);
    const draftLength = Object.values(drafts).reduce((total, text) => total + text.length, 0);
    const list = useStickToBottom(`${chat.length}:${draftLength}:${shown.length}`);
    // A screen reader hears each answer once, when it is complete: the drafts
    // and the "working" line change every second and would be read over and over.
    const lastAnswer = [...chat].reverse().find((line) => line.who !== "me");
    return (
        <>
            <p className="sr-only" aria-live="polite" data-testid="answer-announcement">
                {lastAnswer ? `ÆHub: ${lastAnswer.text}` : ""}
            </p>
            <ol className={styles.stream} ref={list}>
                {chat.length === 0 && shown.length === 0 ? (
                    <li className={styles.empty}>{t.emptyChat}</li>
                ) : (
                    chat.map((line) =>
                        line.switched ? (
                            <ModelSwitchRow
                                key={line.id}
                                from={line.switched.from}
                                to={line.switched.to}
                                text={line.text}
                            />
                        ) : (
                            <li
                                key={line.id}
                                className={`${styles.msg} ${line.who === "me" ? styles.me : line.who === "system" ? styles.system : ""} rise`}
                            >
                                <span className={styles.who}>
                                    {line.who === "me"
                                        ? t.me
                                        : line.who === "system"
                                          ? t.system
                                          : "ÆHub"}
                                    {line.channel ? ` · ${t.channels[line.channel]}` : ""}
                                    {line.note ? ` · ${line.note}` : ""}
                                </span>
                                {line.who === "aehub" && line.written ? (
                                    <Written text={line.text} />
                                ) : (
                                    <p>
                                        {line.who === "aehub" ? (
                                            <LinkedText text={line.text} />
                                        ) : (
                                            line.text
                                        )}
                                    </p>
                                )}
                                {line.runId && (
                                    <Link className={styles.fullAnswer} href={runHref(line.runId)}>
                                        {t.fullInRun}
                                    </Link>
                                )}
                            </li>
                        )
                    )
                )}
                {Object.entries(announced)
                    .filter(([id]) => !showsDraft(drafts[id], states[id], written))
                    .map(([id, item]) => (
                        <li
                            key={`class-${id}`}
                            className={`${styles.msg} ${styles.draft}`}
                            data-testid="command-working"
                        >
                            <span className={styles.who}>ÆHub · {t.working[item.guess]}</span>
                            <p>
                                {[
                                    item.estimate === null
                                        ? null
                                        : t.usually.replace("{s}", seconds(item.estimate, "")),
                                    t.soFar.replace(
                                        "{s}",
                                        seconds(Math.max(0, (now - item.since) / 1000), "")
                                    ),
                                ]
                                    .filter(Boolean)
                                    .join(" · ")}
                            </p>
                        </li>
                    ))}
                {shown.map(([id, text]) => (
                    <li
                        key={id}
                        className={`${styles.msg} ${styles.draft}`}
                        data-testid="answer-draft"
                    >
                        {written ? (
                            <>
                                <span className={styles.who}>
                                    ÆHub · {t.draft} ·{" "}
                                    <span data-testid="draft-state">
                                        {states[id] ?? "processing"}
                                    </span>
                                </span>
                                <WrittenDraft text={text} />
                            </>
                        ) : (
                            // Spoken: only the word (refining), never the draft.
                            <span className={styles.who}>
                                ÆHub · <span data-testid="draft-state">{states[id]}</span>
                            </span>
                        )}
                    </li>
                ))}
            </ol>
        </>
    );
}
