/**
 * @file frontend/src/components/nucleo/useConversation.ts
 * @description The conversation of the Nucleo: its lines (at most the last
 * CHAT_LIMIT), the conversation the next command goes on in, and (N6) the
 * tab on the left, the conversation or the past ones. A past conversation
 * opens with its turns back on screen; a new one starts empty.
 */
import { useCallback, useEffect, useRef, useState } from "react";

import { getJson } from "@/lib/api/client";
import {
    currentConversation,
    newCommandId,
    recallNucleo,
    receiveLines,
    rememberConversation,
    type ChatLine,
} from "@/lib/nucleo/keep";
import { useText } from "@/lib/i18n";

import { conversationSegment } from "@/lib/nucleo/conversationPath";
import { MODEL_TEXT } from "./modelText";
import { CHAT_LIMIT, errorOf, TEXT, type Say } from "./nucleoText";
import type { Schemas } from "@/lib/api/types";

export function useConversation() {
    const t = useText(TEXT);
    const m = useText(MODEL_TEXT);
    // Back from another page: what was here is here again (keep.ts).
    const [chat, setChat] = useState<ChatLine[]>(() => recallNucleo()?.chat ?? []);
    const chatId = useRef(chat.reduce((top, entry) => Math.max(top, entry.id), 0));
    const [conversation, setConversation] = useState(currentConversation);
    const [leftTab, setLeftTab] = useState<"chat" | "history" | "files">(
        () => recallNucleo()?.leftTab ?? "chat"
    );

    const say: Say = useCallback((who, line, channel, note, runId, written) => {
        chatId.current += 1;
        const entry = { id: chatId.current, who, text: line, channel, note, runId, written };
        setChat((current) => [...current.slice(-(CHAT_LIMIT - 1)), entry]);
    }, []);

    /** The model changed here (point 6): a line of its own, drawn as the switch. */
    const noteSwitch = useCallback((from: string, to: string, line: string) => {
        chatId.current += 1;
        const entry: ChatLine = {
            id: chatId.current,
            who: "system",
            text: line,
            switched: { from, to },
        };
        setChat((current) => [...current.slice(-(CHAT_LIMIT - 1)), entry]);
    }, []);

    // An answer to the page that was left, arriving after coming back.
    useEffect(
        () =>
            receiveLines((line) =>
                say(line.who, line.text, line.channel, line.note, line.runId, line.written)
            ),
        [say]
    );

    /** Go on in a past conversation: its turns come back on screen (N6). */
    const openConversation = async (id: string) => {
        try {
            const view = await getJson<Schemas["Conversation"]>(
                `/api/conversations/${conversationSegment(id)}`
            );
            const lines: ChatLine[] = [];
            let answeredBy: string | null = null;
            for (const turn of view.turns) {
                // Where another model wrote the answers (point 6), as it was.
                if (turn.model && answeredBy && turn.model !== answeredBy) {
                    lines.push({
                        id: lines.length + 1,
                        who: "system",
                        text: m.switchedBefore(answeredBy, turn.model),
                        switched: { from: answeredBy, to: turn.model },
                    });
                }
                answeredBy = turn.model ?? answeredBy;
                lines.push({
                    id: lines.length + 1,
                    who: "me",
                    text: turn.task,
                    channel: turn.channel,
                });
                if (turn.answer) {
                    lines.push({
                        id: lines.length + 1,
                        who: turn.status === "completed" ? "aehub" : "system",
                        text: turn.answer,
                        runId: turn.full_in_run ? turn.run_id : undefined,
                    });
                }
            }
            const kept = lines.slice(-CHAT_LIMIT);
            chatId.current = lines.length;
            setChat(kept);
            setConversation(id);
            rememberConversation(id);
            setLeftTab("chat");
        } catch (error) {
            say("system", `${t.openFailed} ${errorOf(error)}`);
            setLeftTab("chat");
        }
    };

    const newConversation = () => {
        const id = newCommandId();
        setChat([]);
        setConversation(id);
        rememberConversation(id);
        setLeftTab("chat");
    };

    /**
     * A conversation was deleted (its id), or the whole history (null): when
     * it was the one on screen, its lines go and the next command starts a
     * new one. The tab stays where it is.
     */
    const forgotten = (id: string | null) => {
        if (id !== null && id !== conversation) {
            return;
        }
        const fresh = newCommandId();
        chatId.current = 0;
        setChat([]);
        setConversation(fresh);
        rememberConversation(fresh);
    };

    return {
        chat,
        say,
        noteSwitch,
        conversation,
        leftTab,
        setLeftTab,
        openConversation,
        newConversation,
        forgotten,
    };
}
