/**
 * @file frontend/src/components/nucleo/useSpeech.ts
 * @description The voice of the Nucleo's answers: a whole reply played at
 * once, or (N1) the answer spoken sentence by sentence, the next one
 * synthesized while one plays. A newer answer stops the voice of the older
 * one. `level` is the loudness the sphere follows, set by the playback here
 * and by the microphone while it records.
 *
 * Z2b: `announce` says a short line of progress ("Ci lavoro.", "Passo 2 di
 * 4") only when nothing is being said: it never cuts an answer, and the
 * answer cuts it.
 *
 * Z6 (ADR-066): `interrupt` stops what is being said at once, the sentence
 * playing and the ones after it (the speaker talked over the answer).
 *
 * ADR-079: `speakLive` says the sentences of a final answer as the backend
 * sends them, while the rest is still being written: each one is synthesized
 * as soon as it arrives and played after the one before. `hushLive` stops
 * that voice (the answer turned into code or a list, or was not the answer).
 *
 * `voiceOn` is the Nucleo's voice switch (ADR-087): off, nothing is said,
 * whatever the reply asks for. That covers the short replies the backend
 * builds without the engine (an approval's question, "Ok, procedo." after a
 * "sì", an instant command) and a reply to a command sent while the switch
 * was still on: what is checked is the switch when the sound would start.
 */
import { useCallback, useEffect, useRef, useState } from "react";

import { postJson } from "@/lib/api/client";
import { playReply } from "@/lib/nucleo/audio";
import { withoutLinks } from "@/lib/nucleo/links";
import { speakInSentences, splitSentences, type SpokenPiece } from "@/lib/nucleo/voice";
import { reportFirstSound } from "@/lib/nucleo/voiceClock";

import { silence } from "./nucleoText";

export function useSpeech(voiceOn = true) {
    const [speaking, setSpeaking] = useState(false);
    // The switch now, also for a callback made before it changed.
    const voiceNow = useRef(voiceOn);
    useEffect(() => {
        voiceNow.current = voiceOn;
    }, [voiceOn]);
    const level = useRef<() => number>(silence);
    // A newer answer stops the voice of the older one.
    const voiceTurn = useRef(0);
    // Whether something is being said right now (the state lags a render).
    const busy = useRef(false);
    // Stops the sound playing now (Z6).
    const playing = useRef<AbortController | null>(null);
    // The command whose answer is being said live, its turn, and the sentences queued.
    const live = useRef<{ id: string; turn: number; queue: Promise<void> } | null>(null);

    const play = useCallback(async (audio: string) => {
        // Voice off: no sound starts, even one asked for while it was on.
        if (!voiceNow.current) {
            return;
        }
        const controller = new AbortController();
        playing.current = controller;
        // The first word read back after a spoken command (Z6).
        reportFirstSound();
        return playReply(
            audio,
            (meter) => {
                level.current = meter;
            },
            controller.signal
        );
    }, []);

    const playAudio = useCallback(
        async (audioBase64: string) => {
            if (!voiceNow.current) {
                return;
            }
            setSpeaking(true);
            busy.current = true;
            try {
                await play(audioBase64);
            } catch {
                // The written reply is already there.
            } finally {
                setSpeaking(false);
                busy.current = false;
            }
        },
        [play]
    );

    // The answer spoken sentence by sentence (N1): the first sound comes after
    // one sentence, not the whole reply.
    const speakText = useCallback(
        async (reply: string) => {
            if (!voiceNow.current) {
                return;
            }
            const turn = ++voiceTurn.current;
            // Links are never said (1.0.3): the conversation shows them.
            const pieces = splitSentences(withoutLinks(reply));
            if (!pieces.length) {
                return;
            }
            setSpeaking(true);
            busy.current = true;
            try {
                await speakInSentences(
                    pieces,
                    (piece) =>
                        postJson<SpokenPiece>("/api/voice/speak", {
                            text: piece,
                            reply_chars: reply.length,
                        }).catch(() => null),
                    (audio) => play(audio).catch(() => undefined),
                    () => voiceTurn.current === turn
                );
            } finally {
                if (voiceTurn.current === turn) {
                    setSpeaking(false);
                    busy.current = false;
                }
            }
        },
        [play]
    );

    /** Stop what is being said now, and the sentences after it. */
    const interrupt = useCallback(() => {
        voiceTurn.current += 1;
        playing.current?.abort();
        playing.current = null;
        level.current = silence;
        setSpeaking(false);
        busy.current = false;
    }, []);

    /** A sentence of a final answer, said after the ones before it (ADR-079). */
    const speakLive = useCallback(
        (id: string, said: string) => {
            // A sentence that was only a link says nothing (1.0.3).
            const sentence = withoutLinks(said);
            if (!sentence || !voiceNow.current) {
                return;
            }
            let current = live.current;
            if (!current || current.id !== id || current.turn !== voiceTurn.current) {
                // A new answer: the voice of the older one stops.
                playing.current?.abort();
                current = { id, turn: ++voiceTurn.current, queue: Promise.resolve() };
                live.current = current;
            }
            const entry = current;
            // Synthesized now, while the sentence before plays.
            const audio = postJson<SpokenPiece>("/api/voice/speak", {
                text: sentence,
                reply_chars: sentence.length,
            }).catch(() => null);
            entry.queue = entry.queue.then(async () => {
                const piece = await audio;
                if (!piece?.audio_base64 || voiceTurn.current !== entry.turn) {
                    return;
                }
                setSpeaking(true);
                busy.current = true;
                try {
                    await play(piece.audio_base64);
                } catch {
                    // The written answer is on screen.
                } finally {
                    if (voiceTurn.current === entry.turn) {
                        setSpeaking(false);
                        busy.current = false;
                    }
                }
            });
        },
        [play]
    );

    /** Stop the live voice of this command, if it is the one speaking. */
    const hushLive = useCallback(
        (id: string) => {
            if (live.current?.id === id) {
                live.current = null;
                interrupt();
            }
        },
        [interrupt]
    );

    /** A line of progress, said only when nothing else is being said. */
    const announce = useCallback(
        async (line: string) => {
            if (!busy.current) {
                await speakText(line);
            }
        },
        [speakText]
    );

    /** The loudness to follow now (the microphone's, or silence). */
    const setLevel = useCallback((meter: () => number) => {
        level.current = meter;
    }, []);

    return {
        speaking,
        level,
        setLevel,
        playAudio,
        speakText,
        speakLive,
        hushLive,
        announce,
        interrupt,
    };
}
