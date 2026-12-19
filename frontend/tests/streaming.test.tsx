/**
 * @file frontend/tests/streaming.test.tsx
 * @description N1 (ADR-040): the draft of the answer in the Nucleo while the
 * model writes it, and the answer spoken sentence by sentence.
 */
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import Nucleo from "@/components/nucleo/Nucleo";
import { applyInterface, chooseLanguage, resetInterface } from "@/lib/i18n";
import { speakInSentences, splitSentences } from "@/lib/nucleo/voice";

import { FakeEventSource, installEventSource } from "./helpers";
import { jsonReply, stubNucleoRoutes } from "./runFixtures";
import { renderPendingCommand } from "./voiceFixtures";

function pendingAnswers() {
    const answers = new Map<string, (body: unknown) => void>();
    const ids: string[] = [];
    stubNucleoRoutes({
        "/api/orchestrator/ask": (requestBody) => {
            const id = String((requestBody as FormData).get("command_id"));
            ids.push(id);
            return new Promise<Response>((resolve) =>
                answers.set(id, (body) => resolve(jsonReply(body)))
            );
        },
    });

    return { answers, ids };
}

describe("the answer in pieces", () => {
    it("splits into whole sentences, joins the short ones and cuts the long ones", () => {
        expect(
            splitSentences(
                "Ciao! La luce della cucina è accesa. Vuoi altro? Dimmelo pure quando vuoi."
            )
        ).toEqual([
            // Under 40 characters a piece takes the next sentence too.
            "Ciao! La luce della cucina è accesa. Vuoi altro?",
            "Dimmelo pure quando vuoi.",
        ]);
        expect(splitSentences("  ")).toEqual([]);

        const long = `${"parola ".repeat(60)}fine.`;
        const pieces = splitSentences(long);
        expect(pieces.length).toBeGreaterThan(1);
        expect(pieces.every((piece) => piece.length <= 280)).toBe(true);
        expect(pieces.join(" ")).toBe(long.trim());
    });

    it("synthesizes the next piece while one plays, in order", async () => {
        const log: string[] = [];
        let release: () => void = () => undefined;
        const playing = new Promise<void>((resolve) => (release = resolve));

        const done = speakInSentences(
            ["uno.", "due.", "tre."],
            async (piece) => {
                log.push(`synth ${piece}`);
                return { audio_base64: piece, audio_mime: "audio/wav" };
            },
            async (audio) => {
                log.push(`play ${audio}`);
                if (audio === "uno.") {
                    await playing;
                }
            }
        );

        await waitFor(() => expect(log).toContain("synth due."));
        // The second piece is ready before the first has finished playing.
        expect(log).toEqual(["synth uno.", "synth due.", "play uno."]);
        release();
        expect(await done).toBe(3);
        expect(log).toEqual([
            "synth uno.",
            "synth due.",
            "play uno.",
            "synth tre.",
            "play due.",
            "play tre.",
        ]);
    });

    it("stops without audio, or when a newer answer takes over", async () => {
        const play = vi.fn(async () => undefined);
        expect(
            await speakInSentences(
                ["a.", "b."],
                async () => ({ audio_base64: "", audio_mime: "" }),
                play
            )
        ).toBe(0);
        expect(play).not.toHaveBeenCalled();

        let wanted = true;
        const count = await speakInSentences(
            ["a.", "b.", "c."],
            async (piece) => ({ audio_base64: piece, audio_mime: "audio/wav" }),
            async () => {
                wanted = false;
            },
            () => wanted
        );
        expect(count).toBe(1);
    });
});

describe("the draft in the Nucleo", () => {
    beforeEach(() => chooseLanguage("it"));
    afterEach(() => resetInterface());

    it("shows the answer while the model writes it, then the accepted one, spoken piece by piece", async () => {
        const spoken: unknown[] = [];
        const { stream, asked, answer } = renderPendingCommand((body) => {
            spoken.push(JSON.parse(String(body)));
            return jsonReply({ audio_base64: "", audio_mime: "" });
        });

        // A draft with no command waiting is ignored.
        act(() => stream.emit("answer.delta", { text: "altro" }));
        expect(screen.queryByTestId("answer-draft")).not.toBeInTheDocument();

        fireEvent.change(screen.getByRole("textbox", { name: "Comando" }), {
            target: { value: "com'è il tempo?" },
        });
        fireEvent.click(screen.getByRole("button", { name: "INVIA" }));
        await waitFor(() => expect(asked).toHaveLength(1));
        expect(asked[0].get("delivery")).toBe("live");

        const id = String(asked[0].get("command_id"));
        expect(id).toMatch(/^[A-Za-z0-9-]+$/);
        act(() => stream.emit("answer.delta", { text: "Domani", command_id: id }));
        act(() => stream.emit("answer.delta", { text: "Domani piove", command_id: id }));
        // The voice is on: the draft's text never shows (only "refining" would).
        expect(screen.queryByTestId("answer-draft")).not.toBeInTheDocument();
        expect(screen.queryByText(/Domani piove/)).not.toBeInTheDocument();

        // The Critic checks it: only the word, never the draft.
        act(() => stream.emit("answer.state", { state: "refining", command_id: id }));
        const draft = await screen.findByTestId("answer-draft");
        expect(draft).toHaveTextContent("ÆHub · refining");
        expect(draft).not.toHaveTextContent("Domani");
        expect(draft).not.toHaveTextContent("bozza");

        // The Critic sent it back: the line goes.
        act(() => stream.emit("answer.reset", { command_id: id }));
        expect(screen.queryByTestId("answer-draft")).not.toBeInTheDocument();
        act(() => stream.emit("answer.delta", { text: "Domani piove a Milano.", command_id: id }));
        expect(screen.queryByText(/Domani piove a Milano/)).not.toBeInTheDocument();

        await act(async () =>
            answer({
                transcription: "Domani piove a Milano. Prendi l'ombrello.",
                audio_base64: "",
                audio_mime: "",
                speak: "sentences",
            })
        );

        expect(
            await screen.findByText("Domani piove a Milano. Prendi l'ombrello.")
        ).toBeInTheDocument();
        expect(screen.queryByTestId("answer-draft")).not.toBeInTheDocument();
        await waitFor(() => expect(spoken).toHaveLength(1));
        // One piece at a time; the voice was off here (no audio), so it stopped after the first.
        expect(spoken[0]).toEqual({
            text: "Domani piove a Milano. Prendi l'ombrello.",
            reply_chars: 41,
        });
    });

    it("keeps waiting when a proxy cuts the request, and shows the answer that comes as an event", async () => {
        installEventSource();
        let status = 504;
        const ids: string[] = [];
        stubNucleoRoutes({
            "/api/orchestrator/ask": (requestBody) => {
                ids.push(String((requestBody as FormData).get("command_id")));
                // GitHub's port forwarding after about a minute.
                return new Response("Gateway Timeout", { status });
            },
        });
        const cut =
            "La connessione si è interrotta, ma ÆHub sta ancora lavorando: la risposta arriverà qui.";

        render(<Nucleo />);
        const stream = FakeEventSource.instances[0];
        act(() => stream.open());

        // The end of a command this page did not send is ignored.
        act(() =>
            stream.emit("answer.final", {
                command_id: "other",
                reply: { transcription: "estranea" },
            })
        );
        expect(screen.queryByText("estranea")).not.toBeInTheDocument();

        const command = screen.getByRole("textbox", { name: "Comando" });
        fireEvent.change(command, { target: { value: "presentati" } });
        fireEvent.click(screen.getByRole("button", { name: "INVIA" }));
        expect(await screen.findByText(cut)).toBeInTheDocument();
        expect(screen.queryByText(/Comando fallito/)).not.toBeInTheDocument();

        // The drafts still come (not shown: the voice is on), then the answer arrives on the stream.
        act(() => stream.emit("answer.delta", { text: "Sono Aurora", command_id: ids[0] }));
        act(() => stream.emit("answer.state", { state: "refining", command_id: ids[0] }));
        expect(await screen.findByTestId("answer-draft")).toHaveTextContent("refining");
        expect(screen.queryByText(/Sono Aurora/)).not.toBeInTheDocument();
        act(() =>
            stream.emit("answer.final", {
                command_id: ids[0],
                reply: { transcription: "Sono Aurora, il tuo assistente." },
            })
        );
        expect(await screen.findByText("Sono Aurora, il tuo assistente.")).toBeInTheDocument();
        expect(screen.queryByTestId("answer-draft")).not.toBeInTheDocument();

        // A failure that comes the same way is shown as one.
        status = 502;
        fireEvent.change(command, { target: { value: "ancora" } });
        fireEvent.click(screen.getByRole("button", { name: "INVIA" }));
        await waitFor(() => expect(screen.getAllByText(cut)).toHaveLength(2));
        act(() =>
            stream.emit("answer.failed", { command_id: ids[1], detail: "Worker failed: timeout" })
        );
        expect(
            await screen.findByText("Comando fallito: Worker failed: timeout")
        ).toBeInTheDocument();

        // A stopped run is a system line, not its raw state.
        fireEvent.change(command, { target: { value: "lungo" } });
        fireEvent.click(screen.getByRole("button", { name: "INVIA" }));
        await waitFor(() => expect(screen.getAllByText(cut)).toHaveLength(3));
        act(() =>
            stream.emit("answer.final", {
                command_id: ids[2],
                reply: { transcription: "", stopped: "Comando fermato dallo stop generale." },
            })
        );
        expect(await screen.findByText("Comando fermato dallo stop generale.")).toBeInTheDocument();
        expect(screen.queryByText(/CANCELLED/)).not.toBeInTheDocument();
    });

    it("keeps a long command going when its request stops waiting (Z1)", async () => {
        installEventSource();
        const ids: string[] = [];
        stubNucleoRoutes({
            "/api/orchestrator/ask": (requestBody) => {
                ids.push(String((requestBody as FormData).get("command_id")));
                return jsonReply({
                    transcription: "",
                    audio_base64: "",
                    audio_mime: "",
                    working: true,
                });
            },
        });

        render(<Nucleo />);
        const stream = FakeEventSource.instances[0];
        act(() => stream.open());

        const command = screen.getByRole("textbox", { name: "Comando" });
        fireEvent.change(command, { target: { value: "trova le fatture e scrivi un report" } });
        fireEvent.click(screen.getByRole("button", { name: "INVIA" }));
        expect(
            await screen.findByText(
                "Ci vuole più tempo: ÆHub continua a lavorare e la risposta arriverà qui."
            )
        ).toBeInTheDocument();
        expect(screen.queryByText(/Comando fallito/)).not.toBeInTheDocument();

        act(() =>
            stream.emit("answer.final", {
                command_id: ids[0],
                reply: { transcription: "Il report è pronto: 12 fatture." },
            })
        );
        expect(await screen.findByText("Il report è pronto: 12 fatture.")).toBeInTheDocument();
    });

    it("says at once what a command will do and how long such ones take (Z1-B)", async () => {
        installEventSource();
        const ids: string[] = [];
        let answer: (response: Response) => void = () => undefined;
        stubNucleoRoutes({
            "/api/orchestrator/ask": (requestBody) => {
                ids.push(String((requestBody as FormData).get("command_id")));
                return new Promise<Response>((resolve) => {
                    answer = resolve;
                });
            },
        });

        render(<Nucleo />);
        const stream = FakeEventSource.instances[0];
        act(() => stream.open());

        const command = screen.getByRole("textbox", { name: "Comando" });
        fireEvent.change(command, { target: { value: "trova le fatture e scrivi un report" } });
        fireEvent.click(screen.getByRole("button", { name: "INVIA" }));
        await waitFor(() => expect(ids).toHaveLength(1));

        // Another page's command is not shown here.
        act(() =>
            stream.emit("answer.class", { command_id: "other", guess: "simple", estimate: 2 })
        );
        expect(screen.queryByTestId("command-working")).not.toBeInTheDocument();

        act(() => stream.emit("answer.class", { command_id: ids[0], guess: "long", estimate: 80 }));
        const working = await screen.findByTestId("command-working");
        expect(working).toHaveTextContent("Ci lavoro: potrebbe richiedere più passi");
        expect(working).toHaveTextContent("di solito circa 1 min 20 s");
        expect(working).toHaveTextContent(/finora/);

        // Spoken, a draft being written leaves the working line where it is...
        act(() =>
            stream.emit("answer.delta", { text: "Ho trovato 12 fatture", command_id: ids[0] })
        );
        expect(screen.getByTestId("command-working")).toBeInTheDocument();
        expect(screen.queryByText(/Ho trovato 12 fatture/)).not.toBeInTheDocument();
        // ..."refining" takes its place, then the answer.
        act(() => stream.emit("answer.state", { state: "refining", command_id: ids[0] }));
        expect(await screen.findByTestId("answer-draft")).toHaveTextContent("refining");
        expect(screen.queryByTestId("command-working")).not.toBeInTheDocument();
        await act(async () => {
            answer(
                new Response(JSON.stringify({ transcription: "Report pronto: 12 fatture." }), {
                    status: 200,
                })
            );
        });
        expect(await screen.findByText("Report pronto: 12 fatture.")).toBeInTheDocument();
        expect(screen.queryByTestId("command-working")).not.toBeInTheDocument();
        expect(screen.queryByTestId("answer-draft")).not.toBeInTheDocument();

        // The first time there is no estimate: only the time so far.
        fireEvent.change(command, { target: { value: "che ore sono?" } });
        fireEvent.click(screen.getByRole("button", { name: "INVIA" }));
        await waitFor(() => expect(ids).toHaveLength(2));
        act(() =>
            stream.emit("answer.class", { command_id: ids[1], guess: "simple", estimate: null })
        );
        const quick = await screen.findByTestId("command-working");
        expect(quick).toHaveTextContent("Sto rispondendo");
        expect(quick).not.toHaveTextContent("di solito");
    });

    it("recovers a due reminder when the stream connects", async () => {
        installEventSource();
        let received = false;
        stubNucleoRoutes({
            "/api/v1/notifications": () => {
                return jsonReply(received ? [] : [{ id: "reminder:r1", text: "chiamare Marco" }]);
            },
            "/api/v1/notifications/reminder%3Ar1/receipt": () => {
                const accepted = !received;
                received = true;
                return jsonReply({ accepted });
            },
        });
        render(<Nucleo />);
        const stream = FakeEventSource.instances.at(-1) as FakeEventSource;
        act(() => stream.open());
        act(() =>
            stream.emit("reminder.due", {
                id: "r1",
                text: "chiamare Marco",
                due: "2026-11-27T18:30",
            })
        );
        expect(await screen.findByText("⏰ Promemoria: chiamare Marco")).toBeInTheDocument();
        expect(received).toBe(true);
    });

    it("sends more commands while others run, each answer to its own, and keeps it all across pages", async () => {
        installEventSource();
        // Parallel: each message starts its own answer at once (roadmap point 5).
        applyInterface({
            language: "it",
            languages: ["en", "it"],
            voice_language_warning: false,
            busy_messages: "parallel",
            voice: { enabled: false, engine: "piper", name: "", language: "it", barge_in: false },
            wake: { word: "off", label: "", threshold: 0.5 },
        });
        const { answers, ids } = pendingAnswers();

        const first = render(<Nucleo />);
        let stream = FakeEventSource.instances.at(-1) as FakeEventSource;
        act(() => stream.open());
        const ask = (text: string) => {
            fireEvent.change(screen.getByRole("textbox", { name: "Comando" }), {
                target: { value: text },
            });
            fireEvent.click(screen.getByRole("button", { name: "INVIA" }));
        };

        // Two commands, the second sent while the first runs.
        ask("uno");
        await waitFor(() => expect(ids).toHaveLength(1));
        ask("due");
        await waitFor(() => expect(ids).toHaveLength(2));
        expect(ids[0]).not.toBe(ids[1]);

        // Each draft goes to its own command.
        act(() => stream.emit("answer.delta", { text: "bozza uno", command_id: ids[0] }));
        act(() => stream.emit("answer.delta", { text: "bozza due", command_id: ids[1] }));
        act(() => stream.emit("answer.state", { state: "refining", command_id: ids[0] }));
        act(() => stream.emit("answer.state", { state: "refining", command_id: ids[1] }));
        expect(await screen.findAllByTestId("answer-draft")).toHaveLength(2);
        expect(screen.queryByText(/bozza/)).not.toBeInTheDocument();

        await act(async () => answers.get(ids[1])?.({ transcription: "risposta due" }));
        expect(await screen.findByText("risposta due")).toBeInTheDocument();
        expect(screen.getAllByTestId("answer-draft")).toHaveLength(1);
        expect(screen.getByTestId("answer-draft")).toHaveTextContent("refining");

        // An engine event in the panel, to see it again after the round trip.
        act(() =>
            stream.emit("engine.event", {
                event_type: "model.called",
                run_id: "run-1",
                model: "qwen2.5:3b",
                role: "triage",
            })
        );
        expect((await screen.findAllByText(/qwen2.5:3b/)).length).toBeGreaterThan(0);

        // To a run's details and back: the conversation and the events are still there.
        first.unmount();
        // The first command ends while the Nucleo is not on screen.
        await act(async () => answers.get(ids[0])?.({ transcription: "risposta uno" }));
        render(<Nucleo />);
        stream = FakeEventSource.instances.at(-1) as FakeEventSource;
        act(() => stream.open());
        for (const line of ["uno", "due", "risposta due", "risposta uno"]) {
            expect(screen.getByText(line)).toBeInTheDocument();
        }
        expect(screen.getAllByText(/qwen2.5:3b/).length).toBeGreaterThan(0);
        expect(screen.queryByTestId("answer-draft")).not.toBeInTheDocument();
    });

    it("shows an answer that reaches the page that was left after coming back (Windows timing)", async () => {
        installEventSource();
        const { answers, ids } = pendingAnswers();

        const first = render(<Nucleo />);
        act(() => (FakeEventSource.instances.at(-1) as FakeEventSource).open());
        fireEvent.change(screen.getByRole("textbox", { name: "Comando" }), {
            target: { value: "Perché il cielo è blu?" },
        });
        fireEvent.click(screen.getByRole("button", { name: "INVIA" }));
        await waitFor(() => expect(ids).toHaveLength(1));

        // To the Control Plane and back while the model thinks.
        first.unmount();
        const second = render(<Nucleo />);
        const stream = FakeEventSource.instances.at(-1) as FakeEventSource;
        act(() => stream.open());
        expect(screen.getByText("Perché il cielo è blu?")).toBeInTheDocument();
        expect(screen.getByText("STA RAGIONANDO")).toBeInTheDocument();

        // The answer reaches the request of the page that was left, now that
        // this one is on screen: it shows here, once, and the end event that
        // follows repeats nothing.
        await act(async () =>
            answers.get(ids[0])?.({ transcription: "Per la diffusione di Rayleigh." })
        );
        expect(await screen.findByText("Per la diffusione di Rayleigh.")).toBeInTheDocument();
        act(() =>
            stream.emit("answer.final", {
                command_id: ids[0],
                transcription: "Per la diffusione di Rayleigh.",
            })
        );
        expect(screen.getAllByText("Per la diffusione di Rayleigh.")).toHaveLength(1);
        // The sphere stops thinking: the command ended, whichever page heard it.
        expect(screen.queryByText("STA RAGIONANDO")).not.toBeInTheDocument();
        expect(screen.getByRole("button", { name: "INVIA" })).toBeInTheDocument();

        // And it is kept for the next visit too.
        second.unmount();
        render(<Nucleo />);
        expect(screen.getByText("Per la diffusione di Rayleigh.")).toBeInTheDocument();
    });
});
