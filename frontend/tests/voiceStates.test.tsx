/**
 * @file frontend/tests/voiceStates.test.tsx
 * @description ADR-079: the state of a draft (processing, refining, final)
 * shown as a tag, the sentences of a final answer said while the rest is
 * written, the live voice stopped by answer.hush or answer.reset, and a reply
 * already said live not said again.
 */
import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const audio = vi.hoisted(() => ({ played: [] as string[], aborted: 0 }));

vi.mock("@/lib/nucleo/audio", async (original) => {
    const real = await original<typeof import("@/lib/nucleo/audio")>();
    return {
        ...real,
        playReply: (sound: string, _onLevel: unknown, signal?: AbortSignal) => {
            audio.played.push(sound);
            signal?.addEventListener("abort", () => {
                audio.aborted += 1;
            });
            return Promise.resolve();
        },
    };
});

import { chooseLanguage, resetInterface } from "@/lib/i18n";
import { liveCommands } from "@/lib/nucleo/keep";

import { jsonReply } from "./runFixtures";
import { configureVoice, renderPendingCommand } from "./voiceFixtures";

function nucleo() {
    const spoken: string[] = [];
    const command = renderPendingCommand((body) => {
        const text = String(JSON.parse(String(body)).text);
        spoken.push(text);
        return jsonReply({ audio_base64: `audio:${text}`, audio_mime: "audio/wav" });
    });
    return { ...command, spoken };
}

async function send(asked: FormData[], text: string) {
    fireEvent.change(screen.getByRole("textbox", { name: "Comando" }), { target: { value: text } });
    fireEvent.click(screen.getByRole("button", { name: "INVIA" }));
    await waitFor(() => expect(asked).toHaveLength(1));
    return String(asked[0].get("command_id"));
}

describe("the states of the answer and the live voice (ADR-079)", () => {
    beforeEach(() => {
        chooseLanguage("it");
        audio.played = [];
        audio.aborted = 0;
    });
    afterEach(() => {
        liveCommands.clear();
        resetInterface();
    });

    it("written (voice off): shows the draft with its state as a tag", async () => {
        window.localStorage.setItem("aehub.nucleo.voice", "off");
        const { stream, asked } = nucleo();
        const id = await send(asked, "fai un piano");

        act(() =>
            stream.emit("answer.delta", { text: "Penso", command_id: id, state: "processing" })
        );
        const tag = await screen.findByTestId("draft-state");
        expect(tag).toHaveTextContent("processing");

        act(() => stream.emit("answer.state", { state: "refining", command_id: id }));
        await waitFor(() =>
            expect(screen.getByTestId("draft-state")).toHaveTextContent("refining")
        );
        act(() => stream.emit("answer.state", { state: "final", command_id: id }));
        await waitFor(() => expect(screen.getByTestId("draft-state")).toHaveTextContent("final"));

        // A state that is not one of the three is ignored.
        act(() => stream.emit("answer.state", { state: "other", command_id: id }));
        expect(screen.getByTestId("draft-state")).toHaveTextContent("final");
        expect(screen.getByTestId("answer-draft")).toHaveTextContent("Penso");
    });

    it("spoken (voice on): never shows the draft, only refining while the Critic checks", async () => {
        configureVoice();
        const { stream, asked } = nucleo();
        const id = await send(asked, "fai un piano");

        // processing: no draft, the text nowhere.
        act(() =>
            stream.emit("answer.delta", { text: "Penso", command_id: id, state: "processing" })
        );
        await new Promise((resolve) => setTimeout(resolve, 20));
        expect(screen.queryByTestId("answer-draft")).not.toBeInTheDocument();
        expect(screen.queryByText(/Penso/)).not.toBeInTheDocument();

        // refining: only the word.
        act(() => stream.emit("answer.state", { state: "refining", command_id: id }));
        const line = await screen.findByTestId("answer-draft");
        expect(line).toHaveTextContent("ÆHub · refining");
        expect(line).not.toHaveTextContent("Penso");
        expect(line).not.toHaveTextContent("bozza");
        // More text while refining: still only the word.
        act(() =>
            stream.emit("answer.delta", {
                text: "Penso a un piano",
                command_id: id,
                state: "refining",
            })
        );
        expect(screen.queryByText(/Penso/)).not.toBeInTheDocument();
        // A state that is not one of the three leaves "refining" where it is.
        act(() => stream.emit("answer.state", { state: "other", command_id: id }));
        expect(screen.getByTestId("draft-state")).toHaveTextContent("refining");

        // final: Aurora says it; no draft line, no text.
        act(() => stream.emit("answer.state", { state: "final", command_id: id }));
        await waitFor(() => expect(screen.queryByTestId("answer-draft")).not.toBeInTheDocument());
        expect(screen.queryByText(/Penso/)).not.toBeInTheDocument();
    });

    it("spoken: refining shows even before any text, and leaves with a reset", async () => {
        configureVoice();
        const { stream, asked } = nucleo();
        const id = await send(asked, "fai un piano");

        act(() => stream.emit("answer.state", { state: "refining", command_id: id }));
        expect(await screen.findByTestId("answer-draft")).toHaveTextContent("refining");
        // Another page's command shows nothing here.
        act(() => stream.emit("answer.state", { state: "refining", command_id: "other" }));
        expect(screen.getAllByTestId("answer-draft")).toHaveLength(1);

        act(() => stream.emit("answer.reset", { command_id: id }));
        await waitFor(() => expect(screen.queryByTestId("answer-draft")).not.toBeInTheDocument());
    });

    it("says each final sentence as it comes, in order, and not again at the end", async () => {
        configureVoice();
        const { stream, spoken, asked, answer } = nucleo();
        const id = await send(asked, "chi sei?");

        act(() => stream.emit("answer.speak", { text: "Sono ÆHub.", index: 0, command_id: id }));
        act(() => stream.emit("answer.speak", { text: "Ti aiuto io.", index: 1, command_id: id }));
        // A sentence of a command this page did not send is not said.
        act(() => stream.emit("answer.speak", { text: "estranea.", command_id: "other" }));

        await waitFor(() =>
            expect(audio.played).toEqual(["audio:Sono ÆHub.", "audio:Ti aiuto io."])
        );
        expect(spoken).toEqual(["Sono ÆHub.", "Ti aiuto io."]);

        await act(async () =>
            answer({
                transcription: "Sono ÆHub. Ti aiuto io.",
                audio_base64: "",
                audio_mime: "",
                speak: "sentences",
                spoken_live: true,
            })
        );
        expect(await screen.findByText("Sono ÆHub. Ti aiuto io.")).toBeInTheDocument();
        // Already said: no second synthesis of the answer.
        expect(spoken).toEqual(["Sono ÆHub.", "Ti aiuto io."]);
    });

    it("stops the live voice on answer.hush, then says the spoken version at the end", async () => {
        configureVoice();
        const { stream, spoken, asked, answer } = nucleo();
        const id = await send(asked, "scrivi il codice");

        act(() => stream.emit("answer.speak", { text: "Ecco il codice.", command_id: id }));
        await waitFor(() => expect(audio.played).toEqual(["audio:Ecco il codice."]));
        act(() => stream.emit("answer.hush", { command_id: id }));
        // The reply, not said live, speaks its spoken version.
        await act(async () =>
            answer({
                transcription: "Ho scritto la funzione. Il resto è nello storico.",
                audio_base64: "",
                audio_mime: "",
                speak: "sentences",
            })
        );
        await waitFor(() =>
            expect(spoken).toEqual([
                "Ecco il codice.",
                "Ho scritto la funzione. Il resto è nello storico.",
            ])
        );
    });

    it("stops the live voice when the draft was not the answer", async () => {
        configureVoice();
        const { stream, asked } = nucleo();
        const id = await send(asked, "accendi la luce");

        act(() => stream.emit("answer.speak", { text: "Accendo.", command_id: id }));
        await waitFor(() => expect(audio.played).toHaveLength(1));
        // The model turned to a tool: the sound of that sentence stops.
        act(() => stream.emit("answer.reset", { command_id: id }));
        await waitFor(() => expect(audio.aborted).toBe(1));
    });

    it("says nothing live with the voice off", async () => {
        const { stream, spoken, asked } = nucleo();
        const id = await send(asked, "chi sei?");
        act(() => stream.emit("answer.speak", { text: "Sono ÆHub.", command_id: id }));
        await new Promise((resolve) => setTimeout(resolve, 20));
        expect(spoken).toEqual([]);
    });
});
