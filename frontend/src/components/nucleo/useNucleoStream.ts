/**
 * @file frontend/src/components/nucleo/useNucleoStream.ts
 * @description Route workspace events to live commands, run timelines and approvals.
 * Reconnects also check for missed reminders and an engine restart.
 */
import { useEffect, useRef, useState, type Dispatch } from "react";

import { getJson, putJson } from "@/lib/api/client";
import { useWorkspaceEvents, type ControlEvent, type ControlEventType } from "@/lib/api/events";
import type { Schemas } from "@/lib/api/types";
import { chime } from "@/lib/nucleo/audio";
import {
    resumedReply,
    toEngineEvent,
    type EngineEvent,
    type NucleoAction,
} from "@/lib/nucleo/engine";
import { liveCommands, streamOpened } from "@/lib/nucleo/keep";
import { startLine, stepToSay } from "@/lib/nucleo/progressVoice";
import type { RunsAction } from "@/lib/nucleo/runs";
import { toPlan } from "@/lib/nucleo/runTypes";
import { resumedByVoice } from "@/lib/nucleo/voice";
import { notifyNow } from "@/lib/notify";
import { useInterface, useLanguage, type Lang } from "@/lib/i18n";

import {
    TEXT,
    isDraftState,
    type Announced,
    type DraftState,
    type Reply,
    type Say,
} from "./nucleoText";

export const NUCLEO_EVENTS: readonly ControlEventType[] = [
    "engine.event",
    "run.state",
    "approval.requested",
    "approval.decided",
    "run.resumed",
    "answer.class",
    "answer.delta",
    "answer.reset",
    "answer.state",
    "answer.speak",
    "answer.hush",
    "answer.final",
    "answer.failed",
    "answer.steered",
    "answer.steer_unread",
    "reminder.due",
    "stream.open",
];

interface Handlers {
    say: Say;
    dispatch: Dispatch<NucleoAction>;
    runsDispatch: Dispatch<RunsAction>;
    /** Time moved: the sphere and the "so far" follow. */
    setNow: (now: number) => void;
    finish: (commandId: string) => boolean;
    /** The stream is back: after a restart of ÆHub, or on the same start (Z4). */
    streamBack: (restarted: boolean) => void;
    handleReply: (reply: Reply) => Promise<void>;
    announce: (commandId: string, item: Announced) => void;
    draft: (commandId: string, text: string | null) => void;
    /** Messages sent to a running answer: read by it, or back unread (point 5). */
    steered: (kind: "read" | "unread", notes: string[]) => void;
    /** The state of a command's draft: processing, refining or final (ADR-079). */
    draftState: (commandId: string, state: DraftState) => void;
    /** A sentence of a final answer, said while the rest is written (ADR-079). */
    speakLive: (commandId: string, sentence: string) => void;
    /** Stop the live voice of a command: the rest is said at the end, or not at all. */
    hushLive: (commandId: string) => void;
    speakText: (reply: string) => Promise<void>;
    /** A line of progress (Z2b), said only when nothing else is being said. */
    announceAloud: (line: string) => Promise<void>;
    refreshApprovals: () => Promise<void>;
    refreshLive: () => Promise<void>;
    refreshLiveSoon: () => void;
}

// A receipt prevents the same reminder from sounding in multiple windows (ADR-037).
function useReminders(say: Say, label: string) {
    const receiving = useRef(false);
    const latest = useRef({ say, label });
    useEffect(() => {
        latest.current = { say, label };
    }, [say, label]);

    async function readReminders() {
        if (receiving.current) return;
        receiving.current = true;
        try {
            const notices = await getJson<Schemas["Notice"][]>("/api/v1/notifications", {
                params: { kind: "reminder" },
            });
            for (const notice of notices) {
                const receipt = await putJson<Schemas["NoticeReceipt"]>(
                    `/api/v1/notifications/${encodeURIComponent(notice.id)}/receipt`,
                    {}
                );
                if (receipt.accepted) {
                    latest.current.say("system", `${latest.current.label} ${notice.text}`);
                    notifyNow("ÆHub", notice.text);
                    void chime();
                }
            }
        } catch {
            // An unanswered inbox stays durable and is read again on reconnect.
        } finally {
            receiving.current = false;
        }
    }

    useEffect(() => {
        const poll = window.setInterval(() => void readReminders(), 30_000);
        return () => window.clearInterval(poll);
    }, []);

    return readReminders;
}

// A command can finish over HTTP or the stream. Only a lost request needs
// its final answer here, but either transport can report the failure.
function finishAnswer({ type, data }: ControlEvent, id: string, handlers: Handlers, lang: Lang) {
    const command = liveCommands.get(id);
    if (!command || (!command.adrift && type !== "answer.failed") || !handlers.finish(id)) return;
    if (type === "answer.failed") {
        handlers.hushLive(id);
        handlers.refreshLiveSoon();
        handlers.say("system", `${TEXT[lang].commandFailed} ${String(data.detail ?? "")}`);
        return;
    }
    if (typeof data.heard === "string" && data.heard && !command.heardShown) {
        handlers.say("me", data.heard, "voice");
    }
    void handlers.handleReply(data.reply as Reply);
}

function applyAnswer(event: ControlEvent, handlers: Handlers, lang: Lang, voiceOn: boolean) {
    const { type, data } = event;
    const id = String(data.command_id ?? "");
    switch (type) {
        case "answer.final":
        case "answer.failed":
            return finishAnswer(event, id, handlers, lang);
        case "answer.steered":
        case "answer.steer_unread": {
            const notes = Array.isArray(data.notes) ? data.notes : [];
            handlers.steered(
                type === "answer.steered" ? "read" : "unread",
                notes.map((note) => String((note as { text?: unknown }).text ?? ""))
            );
            return;
        }
        case "answer.class": {
            const guess = data.guess === "simple" ? "simple" : "long";
            handlers.announce(id, {
                guess,
                estimate: typeof data.estimate === "number" ? data.estimate : null,
                since: Date.now(),
            });
            const line = voiceOn && liveCommands.has(id) ? startLine(guess, lang) : null;
            if (line) void handlers.announceAloud(line);
            return;
        }
        case "answer.delta":
        case "answer.state":
            if (type === "answer.delta") handlers.draft(id, String(data.text ?? ""));
            if (isDraftState(data.state)) handlers.draftState(id, data.state);
            return;
        case "answer.speak": {
            const sentence = String(data.text ?? "");
            if (voiceOn && sentence && liveCommands.has(id)) handlers.speakLive(id, sentence);
            return;
        }
        case "answer.hush":
        case "answer.reset":
            if (type === "answer.reset") handlers.draft(id, null);
            handlers.hushLive(id);
    }
}

const REFRESH_RUNS = new Set([
    "run.started",
    "subagent.spawned",
    "run.completed",
    "run.cancelled",
    "checker.failed",
]);

export function useNucleoStream(handlers: Handlers) {
    const lang = useLanguage();
    const voiceOn = useInterface()?.voice.enabled ?? false;
    const t = TEXT[lang];
    const { say, dispatch, runsDispatch, setNow } = handlers;
    // A flash of the sphere for each engine event, amber for an approval.
    const [spark, setSpark] = useState({ count: 0, amber: false });
    // The step of each run's plan said last (Z2b), so a step is said once.
    const saidSteps = useRef(new Map<string, number>());
    const readReminders = useReminders(say, t.reminder);

    function applyEngineEvent(event: EngineEvent) {
        const now = Date.now();
        dispatch({ type: "engine", event, now, lang });
        runsDispatch({ type: "event", event, now, lang });
        setNow(now);
        setSpark((current) => ({
            count: current.count + 1,
            amber: event.event_type === "tool.approval_required",
        }));
        if (REFRESH_RUNS.has(event.event_type)) handlers.refreshLiveSoon();

        if (!voiceOn || event.event_type !== "plan.updated" || event.parent_run_id) return;
        const said = saidSteps.current.get(event.run_id) ?? -1;
        const next = stepToSay(toPlan(event.details?.steps) ?? [], said, lang);
        if (next) {
            saidSteps.current.set(event.run_id, next.index);
            void handlers.announceAloud(next.line);
        }
    }

    function onEvent(event: ControlEvent) {
        const { type, data } = event;
        if (type.startsWith("answer.")) return applyAnswer(event, handlers, lang, voiceOn);
        const engineEvent = toEngineEvent(event);
        if (engineEvent) return applyEngineEvent(engineEvent);
        switch (type) {
            case "stream.open": {
                const opened = streamOpened(String(data.boot ?? ""));
                if (opened !== "first") handlers.streamBack(opened === "restarted");
                return;
            }
            case "reminder.due":
                void readReminders();
                return;
            case "run.state": {
                const runId = String(data.run_id ?? "");
                const state = String(data.state ?? "");
                dispatch({ type: "runState", runId, state });
                runsDispatch({ type: "runState", runId, state, now: Date.now() });
                handlers.refreshLiveSoon();
                return;
            }
            case "approval.decided": {
                const denied = data.decision === "deny";
                dispatch({
                    type: "note",
                    line: {
                        at: new Date().toTimeString().slice(0, 8),
                        name: "approval.decided",
                        detail: denied ? t.denied : t.allowed,
                        kind: denied ? "deny" : "approval",
                    },
                });
                break;
            }
            case "run.resumed": {
                // Voice requests keep their spoken answer after approval (F3).
                const reply = resumedReply(data);
                if (reply) {
                    say("aehub", reply);
                    if (resumedByVoice(data)) void handlers.speakText(reply);
                } else if (typeof data.error === "string") {
                    say("system", data.error);
                }
            }
        }
        void handlers.refreshApprovals();
    }

    const connection = useWorkspaceEvents(NUCLEO_EVENTS, onEvent, () => {
        void readReminders();
        void handlers.refreshApprovals();
        void handlers.refreshLive();
    });
    return { connection, spark };
}
