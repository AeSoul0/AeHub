/**
 * @file frontend/tests/webaudio.test.ts
 * @description The microphone, the tone, the spoken reply and the wake-word
 * listener (Z10) on a fake Web Audio: what each opens is closed, the level
 * follows the microphone, a command ends by itself, the reply can be cut,
 * and the wake word wakes once, pauses, resumes and stops.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { stubFetch } from "./helpers";

// The wake word's models: onnxruntime-web is replaced by sessions that
// record what they run; the pipeline's scores are set by each test.
const onnx = vi.hoisted(() => ({ created: [] as string[], released: 0 }));
const scores = vi.hoisted(() => ({ next: [] as number[], fail: null as Error | null }));

vi.mock("onnxruntime-web/wasm", () => ({
    env: { wasm: { numThreads: 4 } },
    Tensor: class {
        constructor(
            public type: string,
            public data: Float32Array,
            public dims: number[]
        ) {}
    },
    InferenceSession: {
        create: async (bytes: Uint8Array) => {
            onnx.created.push(new TextDecoder().decode(bytes));
            return {
                inputNames: ["input"],
                outputNames: ["output"],
                run: async () => ({ output: { data: new Float32Array([0.1]) } }),
                release: async () => {
                    onnx.released += 1;
                },
            };
        },
    },
}));

vi.mock("@/lib/nucleo/wake", async (importOriginal) => {
    const original = await importOriginal<typeof import("@/lib/nucleo/wake")>();
    return {
        ...original,
        WakePipeline: class {
            async push(): Promise<number[]> {
                if (scores.fail) {
                    throw scores.fail;
                }
                return scores.next.splice(0);
            }
        },
    };
});

import { chime, levelMeter, playReply, rms, startRecording } from "@/lib/nucleo/audio";
import { startWakeListener, type ListenerStatus } from "@/lib/nucleo/wakeListener";

// ---------------------------------------------------------------------------
// A fake Web Audio, MediaRecorder and microphone
// ---------------------------------------------------------------------------

interface Audio {
    contexts: FakeContext[];
    level: number;
    tracksStopped: number;
    resume: () => Promise<void>;
}

let audio: Audio;

class FakeNode {
    connect() {}
    disconnect() {}
}

class FakeAnalyser extends FakeNode {
    fftSize = 2048;
    getFloatTimeDomainData(samples: Float32Array) {
        samples.fill(audio.level);
    }
}

class FakeEnding extends FakeNode {
    onended: (() => void) | null = null;
    started = false;
    stopped = false;
    buffer: unknown = null;
    frequency = { value: 0 };
    start() {
        this.started = true;
    }
    stop() {
        this.stopped = true;
        this.onended?.();
    }
}

class FakeContext {
    state = "running";
    sampleRate = 48000;
    currentTime = 0;
    destination = new FakeNode();
    closed = false;
    analyser = new FakeAnalyser();
    processor: (FakeNode & { onaudioprocess: ((event: unknown) => void) | null }) | null = null;
    source: FakeEnding | null = null;
    constructor() {
        audio.contexts.push(this);
    }
    createAnalyser() {
        return this.analyser;
    }
    createMediaStreamSource() {
        return new FakeNode();
    }
    createScriptProcessor() {
        this.processor = Object.assign(new FakeNode(), { onaudioprocess: null });
        return this.processor;
    }
    createGain() {
        return Object.assign(new FakeNode(), {
            gain: { value: 1, setValueAtTime() {}, exponentialRampToValueAtTime() {} },
        });
    }
    createOscillator() {
        return new FakeEnding();
    }
    createBufferSource() {
        this.source = new FakeEnding();
        return this.source;
    }
    async decodeAudioData() {
        return { duration: 1 };
    }
    resume() {
        return audio.resume().then(() => {
            this.state = "running";
        });
    }
    async close() {
        this.closed = true;
    }
}

class FakeRecorder {
    state = "inactive";
    mimeType = "audio/ogg";
    ondataavailable: ((event: { data: Blob }) => void) | null = null;
    onstop: (() => void) | null = null;
    start() {
        this.state = "recording";
    }
    stop() {
        this.state = "inactive";
        this.ondataavailable?.({ data: new Blob(["voice"]) });
        this.onstop?.();
    }
}

function microphone(refused = false) {
    const getUserMedia = vi.fn(async () => {
        if (refused) {
            throw new Error("Permission denied");
        }
        return {
            getTracks: () => [
                {
                    stop: () => {
                        audio.tracksStopped += 1;
                    },
                },
            ],
        };
    });
    vi.stubGlobal("navigator", { mediaDevices: { getUserMedia } });
    return getUserMedia;
}

beforeEach(() => {
    audio = { contexts: [], level: 0, tracksStopped: 0, resume: async () => undefined };
    onnx.created = [];
    onnx.released = 0;
    scores.next = [];
    scores.fail = null;
    vi.stubGlobal("AudioContext", FakeContext);
    vi.stubGlobal("MediaRecorder", FakeRecorder);
});

afterEach(() => {
    vi.useRealTimers();
});

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

// ---------------------------------------------------------------------------
// audio.ts
// ---------------------------------------------------------------------------

describe("the microphone", () => {
    it("measures the level of the voice", () => {
        expect(rms(new Float32Array([]))).toBe(0);
        expect(rms(new Float32Array([0.5, -0.5]))).toBeCloseTo(0.5);
        audio.level = 0.05;
        expect(levelMeter(new FakeAnalyser() as unknown as AnalyserNode)()).toBeCloseTo(0.4);
        audio.level = 0.9;
        expect(levelMeter(new FakeAnalyser() as unknown as AnalyserNode)()).toBe(1);
    });

    it("says so when the browser has no microphone", async () => {
        vi.stubGlobal("navigator", {});
        await expect(startRecording("No microphone here.")).rejects.toThrow("No microphone here.");
    });

    it("records, then closes the microphone and the audio", async () => {
        microphone();
        const recording = await startRecording();
        audio.level = 0.05;
        expect(recording.level()).toBeCloseTo(0.4);

        const blob = await recording.stop();

        expect(blob.type).toBe("audio/ogg");
        expect(blob.size).toBe("voice".length);
        expect(audio.tracksStopped).toBe(1);
        expect(audio.contexts[0].closed).toBe(true);
    });

    it("ends the command by itself after the silence that follows it", async () => {
        vi.useFakeTimers();
        microphone();
        const onEnd = vi.fn();
        const recording = await startRecording(undefined, { onEnd });

        audio.level = 0.05; // speaking
        vi.advanceTimersByTime(1000);
        expect(onEnd).not.toHaveBeenCalled();
        audio.level = 0; // silence
        vi.advanceTimersByTime(1500);
        expect(onEnd).toHaveBeenCalledTimes(1);
        vi.advanceTimersByTime(5000);
        expect(onEnd).toHaveBeenCalledTimes(1);

        recording.cancel();
        expect(audio.tracksStopped).toBe(1);
    });

    it("throws the recording away on cancel, even when already stopped", async () => {
        microphone();
        const recording = await startRecording(undefined, { onEnd: () => undefined });
        recording.cancel();
        expect(audio.tracksStopped).toBe(1);
        expect(audio.contexts[0].closed).toBe(true);

        const again = await startRecording();
        await again.stop();
        again.cancel();
        expect(audio.tracksStopped).toBe(3);
    });
});

describe("the tone and the spoken reply", () => {
    it("plays a short tone and closes its audio", async () => {
        vi.useFakeTimers();
        const done = chime();
        await vi.advanceTimersByTimeAsync(300);
        await done;
        expect(audio.contexts[0].closed).toBe(true);

        vi.stubGlobal("AudioContext", undefined);
        await expect(chime()).resolves.toBeUndefined();
    });

    it("moves the sphere with the reply, then leaves it silent", async () => {
        const levels: (() => number)[] = [];
        const playing = playReply(btoa("RIFF"), (level) => levels.push(level));
        await flush();
        const context = audio.contexts[0];
        expect(context.source?.started).toBe(true);
        audio.level = 0.05;
        expect(levels[0]()).toBeCloseTo(0.4);

        context.source?.onended?.();
        await playing;
        expect(levels).toHaveLength(2);
        expect(levels[1]()).toBe(0);
        expect(context.closed).toBe(true);
    });

    it("stops the reply at once when the speaker talks over it", async () => {
        const stop = new AbortController();
        const levels: (() => number)[] = [];
        const playing = playReply(btoa("RIFF"), (level) => levels.push(level), stop.signal);
        await flush();
        stop.abort();
        await playing;
        expect(audio.contexts[0].source?.stopped).toBe(true);
        expect(levels.at(-1)?.()).toBe(0);

        const before = new AbortController();
        before.abort();
        await playReply(btoa("RIFF"), (level) => levels.push(level), before.signal);
        expect(audio.contexts[1].source?.started).toBe(false);
    });
});

// ---------------------------------------------------------------------------
// wakeListener.ts
// ---------------------------------------------------------------------------

function models(status = 200) {
    return stubFetch({
        "GET /api/voice/wake/melspectrogram": () => ({ body: "mel" }),
        "GET /api/voice/wake/embedding_model": () => ({ body: "embed" }),
        "GET /api/voice/wake/aurora": () =>
            status === 200
                ? { status, body: "aurora" }
                : { status, body: { detail: "The model aurora is not downloaded." } },
    });
}

function hear(context: FakeContext) {
    context.processor?.onaudioprocess?.({
        inputBuffer: { getChannelData: () => new Float32Array(4096).fill(0.01) },
    });
}

describe("the wake word", () => {
    it("loads the models, wakes once, pauses, resumes and stops", async () => {
        models();
        microphone();
        const statuses: ListenerStatus[] = [];
        const onWake = vi.fn();

        const listener = await startWakeListener({
            word: "aurora",
            threshold: 0.5,
            onWake,
            onStatus: (status) => statuses.push(status),
        });
        expect(onnx.created).toEqual(['"mel"', '"embed"', '"aurora"']);
        expect(statuses).toEqual(["loading", "listening"]);
        const context = audio.contexts[0];

        scores.next = [0.2];
        hear(context);
        await flush();
        expect(onWake).not.toHaveBeenCalled();

        scores.next = [0.9, 0.95];
        hear(context);
        await flush();
        expect(onWake).toHaveBeenCalledTimes(1);
        expect(statuses.at(-1)).toBe("paused");

        // Paused: the audio is not even scored.
        scores.next = [0.9];
        hear(context);
        await flush();
        expect(onWake).toHaveBeenCalledTimes(1);

        listener.resume();
        expect(statuses.at(-1)).toBe("listening");
        listener.pause();
        expect(statuses.at(-1)).toBe("paused");
        listener.resume();

        const removed = vi.spyOn(window, "removeEventListener");
        listener.stop();
        listener.stop();
        expect(audio.tracksStopped).toBe(1);
        expect(context.closed).toBe(true);
        expect(onnx.released).toBe(3);
        expect(removed.mock.calls.map(([name]) => name)).toEqual(["pointerdown", "keydown"]);
        // Stopped: nothing comes back to life.
        listener.pause();
        listener.resume();
        expect(statuses.at(-1)).toBe("listening");
    });

    it("says why a model cannot be loaded", async () => {
        models(404);
        microphone();
        await expect(
            startWakeListener({
                word: "aurora",
                threshold: 0.5,
                onWake: () => undefined,
                onStatus: () => undefined,
            })
        ).rejects.toThrow("The model aurora is not downloaded.");
        // The two models that did load are freed.
        expect(onnx.created).toEqual(['"mel"', '"embed"']);
        expect(onnx.released).toBe(2);
    });

    it("frees the models when the microphone is refused", async () => {
        models();
        microphone(true);
        await expect(
            startWakeListener({
                word: "aurora",
                threshold: 0.5,
                onWake: () => undefined,
                onStatus: () => undefined,
            })
        ).rejects.toThrow("Permission denied");
        expect(onnx.released).toBe(3);

        vi.stubGlobal("navigator", {});
        await expect(
            startWakeListener({
                word: "aurora",
                threshold: 0.5,
                onWake: () => undefined,
                onStatus: () => undefined,
            })
        ).rejects.toThrow("The microphone is not available");
    });

    it("waits for the first touch when the browser keeps the audio suspended", async () => {
        models();
        microphone();
        let allow = false;
        audio.resume = async () => {
            if (!allow) {
                throw new Error("not allowed to start");
            }
        };
        const statuses: ListenerStatus[] = [];
        const original = FakeContext;
        vi.stubGlobal(
            "AudioContext",
            class extends original {
                state = "suspended";
            }
        );

        const listener = await startWakeListener({
            word: "aurora",
            threshold: 0.5,
            onWake: () => undefined,
            onStatus: (status) => statuses.push(status),
        });
        expect(statuses.at(-1)).toBe("blocked");

        allow = true;
        window.dispatchEvent(new Event("pointerdown"));
        await flush();
        expect(statuses.at(-1)).toBe("listening");
        listener.stop();
    });

    it("reports a model that fails while listening", async () => {
        models();
        microphone();
        const statuses: [ListenerStatus, string | undefined][] = [];
        const listener = await startWakeListener({
            word: "aurora",
            threshold: 0.5,
            onWake: () => undefined,
            onStatus: (status, detail) => statuses.push([status, detail]),
        });
        scores.fail = new Error("the model broke");
        hear(audio.contexts[0]);
        await flush();
        expect(statuses.at(-1)).toEqual(["error", "the model broke"]);
        listener.stop();
    });
});
