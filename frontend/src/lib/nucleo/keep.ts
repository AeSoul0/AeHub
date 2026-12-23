/**
 * @file frontend/src/lib/nucleo/keep.ts
 * @description What the Nucleo shows, kept while you visit the other pages
 * of this tab: the conversation, the events, the runs and the commands
 * still running.
 *
 * Without it, going to a run's details and back emptied the conversation,
 * the runs and the events until the next run. It lives in memory only
 * (this tab, until it is reloaded), like the page itself.
 *
 * Commands are kept by the id the page gives each one, sent with it and
 * carried by its drafts and its end (answer.delta, answer.final): several
 * can run together, and the answer of one that ends while you are on
 * another page is waiting in the conversation when you come back.
 *
 * The conversation the next command goes on in (N6) is also kept in the
 * browser (localStorage), so a reload goes on in the same one: an id the
 * page makes, sent with each command; "_" stands for the principal's own
 * session, the id "". Only its id is kept, never what was said.
 */

import { readLocal, writeLocal } from "@/lib/storage";
import type { NucleoState } from "./engine";
import type { RunsState } from "./runTypes";
import type { Schemas } from "@/lib/api/types";

export interface ChatLine {
    id: number;
    who: "me" | "aehub" | "system";
    text: string;
    channel?: "voice" | "text";
    // "instant · 8 ms" when the reply came without the model (ADR-035).
    note?: string;
    // The run whose history has the full answer, when it says more (Z2b).
    runId?: string;
    // The whole answer in markdown, shown formatted: the voice was off (ADR-087).
    written?: boolean;
    // Where the model changed (point 6): the entries before and after, "" automatic.
    switched?: { from: string; to: string };
}

export interface NucleoSnapshot {
    nucleo: NucleoState;
    chat: ChatLine[];
    runs: RunsState;
    /** The tab on the right (events or runs): back from a run's details, on runs. */
    tab: "events" | "runs";
    /** The tab on the left: the conversation, or the past conversations (N6). */
    leftTab?: "chat" | "history" | "files";
}

export interface LiveCommand {
    /**
     * Its request no longer brings the answer: a proxy cut it (502/504), it
     * took longer than the request waits (Z1), or the page that sent it was
     * left. The end comes as an event instead.
     */
    adrift: boolean;
    /** What was heard is already on screen: the end does not repeat it. */
    heardShown?: boolean;
    /** Its request failed on the network: ÆHub may have stopped (Z4). */
    lost?: boolean;
}

let snapshot: NucleoSnapshot | null = null;

const CONVERSATION_KEY = "aehub.nucleo.conversation";
const OWN_SESSION = "_";
const CONVERSATION_ID = /^[A-Za-z0-9-]{1,64}$/;
let conversation: string | null = null;

/** The commands sent and not answered yet, by id. */
export const liveCommands = new Map<string, LiveCommand>();

const endListeners = new Set<(id: string) => void>();

/**
 * A command ended: every Nucleo on screen hears it, whichever one's request
 * or stream brought the end (the page that sent it may have been left).
 */
export function commandEnded(id: string): void {
    for (const listener of endListeners) {
        listener(id);
    }
}

/** Only the first reply (HTTP, live stream or background stream) can finish a command. */
export function finishCommand(id: string): boolean {
    if (!liveCommands.delete(id)) return false;
    commandEnded(id);
    return true;
}

export function onCommandEnded(listener: (id: string) => void): () => void {
    endListeners.add(listener);
    return () => {
        endListeners.delete(listener);
    };
}

const interruptListeners = new Set<() => void>();

/** A command was stopped or failed, or ÆHub restarted: the queue pauses (point 5). */
export function commandInterrupted(): void {
    for (const listener of interruptListeners) {
        listener();
    }
}

export function onCommandInterrupted(listener: () => void): () => void {
    interruptListeners.add(listener);
    return () => {
        interruptListeners.delete(listener);
    };
}

// The id of the start of the backend the event stream last named (Z4).
let boot: string | null = null;

/**
 * The stream opened on this start of the backend: "restarted" when it is
 * not the one seen before (the commands waiting stopped with it), "same"
 * when it is, "first" the first time.
 */
export function streamOpened(next: string): "first" | "same" | "restarted" {
    const before = boot;
    boot = next;
    if (before === null) {
        return "first";
    }
    return before === next ? "same" : "restarted";
}

export function recallNucleo(): NucleoSnapshot | null {
    return snapshot;
}

export function keepNucleo(next: NucleoSnapshot): void {
    snapshot = next;
}

// The conversation on screen now, if any: a Nucleo mounted again.
let receiver: ((line: Omit<ChatLine, "id">) => void) | null = null;

/**
 * The conversation on screen takes the lines that arrive for a Nucleo no
 * longer there: a command sent before going to another page may answer
 * after coming back, to the request of the page that was left. Returns the
 * way to stop.
 */
export function receiveLines(listener: (line: Omit<ChatLine, "id">) => void): () => void {
    receiver = listener;
    return () => {
        if (receiver === listener) {
            receiver = null;
        }
    };
}

/**
 * A line that came while the Nucleo was not on screen: it is there on
 * return, or on screen at once when the Nucleo is back already.
 */
export function keepLine(line: Omit<ChatLine, "id">): void {
    if (receiver) {
        receiver(line);
        return;
    }
    if (!snapshot) {
        return;
    }
    const id = snapshot.chat.reduce((top, entry) => Math.max(top, entry.id), 0) + 1;
    snapshot = { ...snapshot, chat: [...snapshot.chat, { ...line, id }] };
}

export function keepReply(reply: Schemas["CommandReply"], heard?: string): void {
    if (heard) keepLine({ who: "me", text: heard, channel: "voice" });
    if (reply.stopped) {
        keepLine({ who: "system", text: reply.stopped });
    } else if (reply.transcription) {
        keepLine({
            who: "aehub",
            text: reply.transcription,
            runId: reply.full_in_run ? (reply.run_id ?? undefined) : undefined,
            written: reply.written ?? undefined,
        });
    }
}

/** The app-wide stream stays connected when the Nucleo is off screen. */
export function keepBackgroundOutcome(
    type: "answer.final" | "answer.failed",
    data: Record<string, unknown>,
    failureLabel: string
): void {
    const id = String(data.command_id ?? "");
    const command = liveCommands.get(id);
    if (receiver || !command || !finishCommand(id)) return;
    if (type === "answer.failed") {
        keepLine({ who: "system", text: `${failureLabel} ${String(data.detail ?? "")}`.trim() });
    } else if (data.reply && typeof data.reply === "object") {
        const heard =
            !command.heardShown && typeof data.heard === "string" ? data.heard : undefined;
        keepReply(data.reply as Schemas["CommandReply"], heard);
    }
}

/** A new command's id (letters, digits and dashes, as the backend accepts). */
export function newCommandId(): string {
    if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
        return crypto.randomUUID();
    }
    return `c-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

/**
 * The conversation the next command goes on in: the one kept in this
 * browser, else a new one ("" is the principal's own session).
 */
export function currentConversation(): string {
    if (conversation !== null) {
        return conversation;
    }
    const stored = readLocal(CONVERSATION_KEY) ?? "";
    conversation =
        stored === OWN_SESSION ? "" : CONVERSATION_ID.test(stored) ? stored : newCommandId();
    return conversation;
}

/** Go on in this conversation from now on, here and after a reload. */
export function rememberConversation(id: string): void {
    conversation = id;
    writeLocal(CONVERSATION_KEY, id || OWN_SESSION);
}

/** Start again from nothing (the tests, between cases). */
export function forgetNucleo(): void {
    snapshot = null;
    conversation = null;
    boot = null;
    liveCommands.clear();
}
