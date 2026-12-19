/**
 * @file frontend/tests/bargeIn.test.tsx
 * @description Z6 (ADR-066): speaking over a spoken answer stops it and the
 * Nucleo listens. The watch tells speech from the answer's own echo, a cough
 * or a click; in the Nucleo the microphone listens only while an answer is
 * read and only with the setting on.
 */
import { act, render, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { BARGE_IN, BargeInWatch } from "@/lib/nucleo/bargeIn";

const heard = vi.hoisted(() => ({
    onSpeech: null as null | (() => void),
    stopped: 0,
    started: 0,
}));
const audio = vi.hoisted(() => ({ aborted: 0, recordings: 0 }));

vi.mock("@/lib/nucleo/bargeIn", async (original) => {
    const real = await original<typeof import("@/lib/nucleo/bargeIn")>();
    return {
        ...real,
        listenForBargeIn: async (_playback: () => number, onSpeech: () => void) => {
            heard.started += 1;
            heard.onSpeech = onSpeech;
            return { stop: () => (heard.stopped += 1) };
        },
    };
});

vi.mock("@/lib/nucleo/audio", async (original) => {
    const real = await original<typeof import("@/lib/nucleo/audio")>();
    return {
        ...real,
        // The answer plays until it is stopped.
        playReply: (_audio: string, _onLevel: unknown, signal?: AbortSignal) =>
            new Promise<void>((resolve) => {
                signal?.addEventListener("abort", () => {
                    audio.aborted += 1;
                    resolve();
                });
            }),
        startRecording: async () => {
            audio.recordings += 1;
            return { level: () => 0, stop: async () => new Blob(), cancel: () => undefined };
        },
    };
});

import Nucleo from "@/components/nucleo/Nucleo";
import { chooseLanguage, resetInterface } from "@/lib/i18n";
import { liveCommands } from "@/lib/nucleo/keep";

import { installEventSource, stubFetch } from "./helpers";
import { configureVoice } from "./voiceFixtures";

describe("the watch for speech over the answer", () => {
    function run(watch: BargeInWatch, mic: number, playback: number, from: number, to: number) {
        let fired = false;
        for (let now = from; now <= to; now += 50) {
            fired = watch.update(mic, playback, now) || fired;
        }
        return fired;
    }

    it("stops the answer after a moment of real speech", () => {
        const watch = new BargeInWatch(0);
        expect(run(watch, 0.5, 0.3, 450, 700)).toBe(false);
        expect(run(watch, 0.5, 0.3, 750, 900)).toBe(true);
    });

    it("ignores the start of the answer, while the echo canceller adapts", () => {
        const watch = new BargeInWatch(0);
        expect(run(watch, 0.9, 0.2, 0, BARGE_IN.settleMs - 50)).toBe(false);
    });

    it("never takes the answer's own echo for speech", () => {
        const watch = new BargeInWatch(0);
        // Loud playback, the microphone hears a share of it: never enough.
        expect(run(watch, 0.4, 0.9, 400, 5000)).toBe(false);
    });

    it("needs more than a cough or a click", () => {
        const watch = new BargeInWatch(0);
        expect(run(watch, 0.8, 0, 400, 550)).toBe(false);
        // A pause longer than the gap: the count starts again.
        expect(run(watch, 0, 0, 600, 1000)).toBe(false);
        expect(run(watch, 0.8, 0, 1050, 1200)).toBe(false);
    });
});

describe("speaking over the answer in the Nucleo", () => {
    beforeEach(() => {
        chooseLanguage("it");
        heard.onSpeech = null;
        heard.started = 0;
        heard.stopped = 0;
        audio.aborted = 0;
        audio.recordings = 0;
    });
    afterEach(() => {
        liveCommands.clear();
        resetInterface();
    });

    function speakSomething() {
        const Source = installEventSource();
        stubFetch({
            "GET /api/approvals": () => ({ status: 200, body: [] }),
            "GET /api/runs/stats": () => ({ status: 200, body: { budget: null } }),
            "GET /api/runs/live": () => ({
                status: 200,
                body: { halted: false, halt_reason: null, runs: [], limits: null },
            }),
            "POST /api/voice/speak": () => ({
                status: 200,
                body: { audio_base64: "AAAA", mime: "audio/wav" },
            }),
        });
        render(<Nucleo />);
        const source = Source.instances[0];
        act(() => source.open());
        liveCommands.set("cmd-1", { adrift: false });
        // A long command is acknowledged aloud: "Ci lavoro."
        act(() => source.emit("answer.class", { command_id: "cmd-1", guess: "long" }));
    }

    it("stops the answer and records the new command", async () => {
        configureVoice({ bargeIn: true });
        speakSomething();
        await waitFor(() => expect(heard.onSpeech).not.toBeNull());

        await act(async () => heard.onSpeech?.());

        await waitFor(() => expect(audio.aborted).toBe(1));
        await waitFor(() => expect(audio.recordings).toBe(1));
    });

    it("does not open the microphone with the setting off", async () => {
        configureVoice({ bargeIn: false });
        speakSomething();
        await new Promise((resolve) => setTimeout(resolve, 50));
        expect(heard.started).toBe(0);
        expect(audio.recordings).toBe(0);
    });
});
