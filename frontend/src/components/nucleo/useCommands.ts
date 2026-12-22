/**
 * @file frontend/src/components/nucleo/useCommands.ts
 * @description The commands of the Nucleo. Text goes to
 * /api/orchestrator/ask, voice to /api/orchestrator/listen (transcribed
 * locally, ADR-021), both with delivery=live (N1, ADR-040) and their own id.
 * More can be sent while others run.
 *
 * With the voice off (ADR-087) a typed command goes with output=text: the
 * same engine loop, the whole answer comes back written in markdown and is
 * never spoken.
 *
 * A command ends with the reply of its request, or with its answer.final
 * (or answer.failed) event when the request no longer brings it: a proxy
 * cut it (502/504), it took longer than the request waits (Z1), or the page
 * was left (the reply then goes to the memory, for when you come back).
 * While it runs, its draft (answer.delta) and what it looks like
 * (answer.class, Z1-B) show in the conversation. A request lost on the
 * network waits for the stream to come back: after a restart of ÆHub the
 * command ends saying so (Z4). Files large enough to take a moment go up
 * with their progress on show (roadmap point 4).
 */
import { useCallback, useEffect, useRef, useState } from "react";

import { fetchApi } from "@/lib/api/client";
import {
    postWithProgress,
    UPLOAD_PROGRESS_BYTES,
    uploadBytes,
    type UploadProgress,
} from "@/lib/api/upload";
import { attachmentName, isDiskAttachment, type CommandAttachment } from "@/lib/nucleo/attachments";
import {
    commandInterrupted,
    finishCommand,
    keepLine,
    keepReply,
    liveCommands,
    newCommandId,
    onCommandEnded,
    rememberConversation,
} from "@/lib/nucleo/keep";
import { askNotifyPermissionOnce } from "@/lib/notify";
import { useText } from "@/lib/i18n";

import {
    detailOf,
    errorOf,
    TEXT,
    type Announced,
    type DraftState,
    type Reply,
    type Say,
} from "./nucleoText";
import type { AgentSwitch } from "./AgentSwitch";

interface Options {
    say: Say;
    /** The conversation the command goes on in (N6), and the model chosen for it (point 6). */
    conversation: string;
    model?: string;
    /** Chat or the agents (ADR-117); a Chat reply may propose the agents. */
    agent?: Pick<AgentSwitch, "on" | "setProposal">;
    /** The answers are also spoken; false: written only (ADR-087). */
    voiceOn: boolean;
    playAudio: (audioBase64: string) => Promise<void>;
    speakText: (reply: string) => Promise<void>;
}

function without<T>(current: Record<string, T>, id: string) {
    if (!Object.hasOwn(current, id)) return current;
    const rest = { ...current };
    delete rest[id];
    return rest;
}

/** Command state belongs to this page. The live command IDs survive navigation. */
function useCommandProgress() {
    const [inFlight, setInFlight] = useState(() => liveCommands.size);
    const [drafts, setDrafts] = useState<Record<string, string>>({});
    const [draftStates, setDraftStates] = useState<Record<string, DraftState>>({});
    const [announced, setAnnounced] = useState<Record<string, Announced>>({});
    const [uploads, setUploads] = useState<Record<string, UploadProgress>>({});
    const mounted = useRef(false);

    useEffect(() => {
        mounted.current = true;
        return () => {
            mounted.current = false;
            // Their requests answer to a page that is gone: the ends come as events.
            for (const command of liveCommands.values()) command.adrift = true;
        };
    }, []);

    // A command ended, here or in the Nucleo that was left: its draft goes,
    // and the sphere stops thinking when it was the last.
    useEffect(
        () =>
            onCommandEnded((id) => {
                setInFlight(liveCommands.size);
                setDrafts((current) => without(current, id));
                setDraftStates((current) => without(current, id));
                setAnnounced((current) => without(current, id));
            }),
        []
    );

    /** What a command looks like when it arrives (answer.class). */
    const announce = useCallback((id: string, item: Announced) => {
        if (liveCommands.has(id)) {
            setAnnounced((current) => ({ ...current, [id]: item }));
        }
    }, []);

    /** The draft of a command's answer (answer.delta), or none (answer.reset). */
    const draft = useCallback((id: string, text: string | null) => {
        if (text === null) {
            setDrafts((current) => without(current, id));
            setDraftStates((current) => without(current, id));
        } else if (liveCommands.has(id)) {
            setDrafts((current) => ({ ...current, [id]: text }));
        }
    }, []);

    /** The state of a command's draft (ADR-079). */
    const draftState = useCallback((id: string, state: DraftState) => {
        if (liveCommands.has(id)) {
            setDraftStates((current) => ({ ...current, [id]: state }));
        }
    }, []);

    /** A new command, answered by its request or, when that is cut, by its events. */
    const startCommand = () => {
        const id = newCommandId();
        liveCommands.set(id, { adrift: false });
        setInFlight(liveCommands.size);
        return id;
    };

    /** POST the form, with its progress when its files are large. */
    const upload = async (id: string, path: string, form: FormData): Promise<Response> => {
        const total = uploadBytes(form);
        if (total < UPLOAD_PROGRESS_BYTES || typeof XMLHttpRequest === "undefined") {
            return fetchApi(path, { method: "POST", body: form });
        }
        setUploads((now) => ({ ...now, [id]: { loaded: 0, total } }));
        try {
            return await postWithProgress(path, form, (progress) => {
                if (mounted.current) setUploads((now) => ({ ...now, [id]: progress }));
            });
        } finally {
            if (mounted.current) setUploads((now) => without(now, id));
        }
    };

    const going = Object.values(uploads);
    const progress = {
        sending: inFlight > 0,
        upload: going.length
            ? going.reduce((sum, one) => ({
                  loaded: sum.loaded + one.loaded,
                  total: sum.total + one.total,
              }))
            : null,
        drafts,
        draft,
        draftStates,
        draftState,
        announced,
        announce,
    };
    return { progress, mounted, startCommand, upload };
}

function useCommandReply({ say, agent, playAudio, speakText }: Options) {
    const setProposal = agent?.setProposal;
    const t = useText(TEXT);
    return useCallback(
        async (reply: Reply) => {
            if (reply.stopped) {
                say("system", reply.stopped);
                commandInterrupted();
                return;
            }
            setProposal?.(reply.agent_proposal ?? null);
            if (reply.transcription) {
                const note = reply.instant ? `${t.instant} · ${reply.instant.ms} ms` : undefined;
                say(
                    "aehub",
                    reply.transcription,
                    undefined,
                    note,
                    reply.full_in_run && reply.run_id ? reply.run_id : undefined,
                    reply.written ?? undefined
                );
            }
            // Written replies stay silent. Streaming may already have played the audio.
            if (reply.written || reply.spoken_live) return;
            if (reply.speak === "sentences" && reply.transcription) {
                await speakText(reply.transcription);
            } else if (reply.audio_base64) {
                await playAudio(reply.audio_base64);
            }
        },
        [say, setProposal, playAudio, speakText, t.instant]
    );
}

export function useCommands(options: Options) {
    const { say, conversation, model, agent, voiceOn } = options;
    const t = useText(TEXT);
    const { progress, mounted, startCommand, upload } = useCommandProgress();
    const handleReply = useCommandReply(options);

    const systemLine = useCallback(
        (line: string) => {
            if (mounted.current) say("system", line);
            else keepLine({ who: "system", text: line });
        },
        [mounted, say]
    );

    // After a restart all commands have stopped. Otherwise only requests lost
    // on the network need closing when the stream reconnects.
    const streamBack = useCallback(
        (restarted: boolean) => {
            if (restarted) commandInterrupted();
            for (const [id, command] of [...liveCommands]) {
                if ((restarted || command.lost) && finishCommand(id)) {
                    systemLine(restarted ? t.restarted : t.connectionBack);
                }
            }
        },
        [systemLine, t.restarted, t.connectionBack]
    );

    const failed = (id: string, line: string) => {
        if (!finishCommand(id)) return;
        commandInterrupted();
        systemLine(line);
    };

    /** The command goes on without its request: its answer.final (or answer.failed) ends it. */
    const adrift = (id: string, line: string) => {
        const command = liveCommands.get(id);
        if (command) {
            command.adrift = true;
            say("system", line);
        }
    };

    const requestError = (id: string, error: unknown, label: string) => {
        const command = liveCommands.get(id);
        if (error instanceof TypeError && command) {
            command.lost = true;
            adrift(id, t.connectionLost);
            return;
        }
        failed(id, `${label} ${errorOf(error)}`);
    };

    /** The form of a command, on its conversation. */
    const commandForm = (id: string) => {
        const form = new FormData();
        form.append("delivery", "live");
        form.append("command_id", id);
        form.append("conversation", conversation);
        if (model) form.append("model", model);
        form.append("mode", agent?.on ? "agent" : "chat");
        rememberConversation(conversation);
        return form;
    };

    /** A gateway timeout leaves the command running. Its reply will come through the stream. */
    const post = async (id: string, path: string, form: FormData): Promise<Reply | null> => {
        const response = await upload(id, path, form);
        if (response.status === 502 || response.status === 504) {
            adrift(id, t.stillWorking);
            return null;
        }
        if (!response.ok) throw new Error(await detailOf(response));
        return response.json();
    };

    const deliver = async (id: string, reply: Reply | null, channel: "text" | "voice") => {
        if (!reply) return;
        const heard = channel === "voice" ? (reply.heard ?? undefined) : undefined;
        if (channel === "voice" && !heard) return failed(id, t.nothingHeard);
        if (reply.working) {
            if (heard) {
                say("me", heard, "voice");
                const command = liveCommands.get(id);
                if (command) command.heardShown = true;
            }
            return adrift(id, t.longTask);
        }

        if (!finishCommand(id)) return;
        if (!mounted.current) return keepReply(reply, heard);
        if (heard) say("me", heard, "voice");
        await handleReply(reply);
    };

    const send = async (command: string, attachments: CommandAttachment[] = []) => {
        // The first command is a click: the moment to ask for notifications (ADR-037).
        askNotifyPermissionOnce();
        say("me", command, "text", attachments.map(attachmentName).join(", ") || undefined);
        const id = startCommand();
        const form = commandForm(id);
        form.append("text", command);
        for (const file of attachments) {
            if (file instanceof File) form.append("attachments", file);
            else if (isDiskAttachment(file)) form.append("file_paths", file.path);
            else form.append("document_paths", file.path);
        }
        if (!voiceOn) {
            form.append("output", "text");
        }
        try {
            const reply = await post(id, "/api/orchestrator/ask", form);
            await deliver(id, reply, "text");
        } catch (error) {
            requestError(id, error, t.commandFailed);
        }
    };

    /** A spoken command: `record` ends the recording and gives its audio. */
    const sendVoice = async (record: () => Promise<Blob>) => {
        const id = startCommand();
        try {
            const audio = await record();
            const form = commandForm(id);
            form.append("file", audio, "voice.webm");
            const reply = await post(id, "/api/orchestrator/listen", form);
            await deliver(id, reply, "voice");
        } catch (error) {
            requestError(id, error, t.voiceFailed);
        }
    };

    return { ...progress, finish: finishCommand, streamBack, handleReply, send, sendVoice };
}
