/**
 * @file frontend/tests/restart.test.tsx
 * @description Z4 (ADR-053): a command whose request is lost on the network
 * waits for ÆHub; when the event stream comes back the Nucleo says whether
 * ÆHub restarted (the command stopped with it) or the connection just came
 * back (its answer is in the history).
 */
import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import Nucleo from "@/components/nucleo/Nucleo";
import { chooseLanguage } from "@/lib/i18n";
import { liveCommands, streamOpened } from "@/lib/nucleo/keep";

import { FakeEventSource, installEventSource } from "./helpers";
import { jsonReply, stubNucleoRoutes } from "./runFixtures";

/** The backend: /ask answers with what the test sets, the rest stays quiet. */
function backend(ask: () => Promise<Response>) {
    stubNucleoRoutes({ "/api/orchestrator/ask": ask });
}

/** A line of the conversation (also read out by the live region). */
async function shown(text: RegExp) {
    return (await screen.findAllByText(text))[0];
}

async function sendCommand(text: string) {
    fireEvent.change(screen.getByRole("textbox", { name: "Comando" }), {
        target: { value: text },
    });
    fireEvent.click(screen.getByRole("button", { name: "INVIA" }));
}

describe("a restart of ÆHub", () => {
    beforeEach(() => chooseLanguage("it"));

    it("knows the first start, the same one again and a new one", () => {
        expect(streamOpened("a")).toBe("first");
        expect(streamOpened("a")).toBe("same");
        expect(streamOpened("b")).toBe("restarted");
    });

    it("ends the command it interrupted, saying why", async () => {
        installEventSource();
        backend(async () => {
            throw new TypeError("Failed to fetch");
        });
        render(<Nucleo />);
        const stream = FakeEventSource.instances[0];
        act(() => stream.open());
        act(() => stream.emit("stream.open", { boot: "first-start" }));

        await sendCommand("riassumi i documenti");
        // Not «Failed to fetch»: the command waits for ÆHub to come back.
        expect(await shown(/La connessione con ÆHub si è interrotta/)).toBeVisible();
        expect(screen.queryAllByText(/Failed to fetch/)).toHaveLength(0);
        expect(screen.queryAllByText(/Comando fallito/)).toHaveLength(0);

        expect(liveCommands.size).toBe(1);

        act(() => stream.fail());
        act(() => stream.open());
        act(() => stream.emit("stream.open", { boot: "second-start" }));

        expect(await shown(/ÆHub si è riavviato mentre lavorava a questo comando/)).toBeVisible();
        // The command is over: nothing is waiting any more.
        expect(liveCommands.size).toBe(0);
    });

    it("on the same start, points to the history for a request lost on the way", async () => {
        installEventSource();
        backend(async () => {
            throw new TypeError("Failed to fetch");
        });
        render(<Nucleo />);
        const stream = FakeEventSource.instances[0];
        act(() => stream.open());
        act(() => stream.emit("stream.open", { boot: "one-start" }));

        await sendCommand("che ore sono?");
        await shown(/La connessione con ÆHub si è interrotta/);

        act(() => stream.fail());
        act(() => stream.open());
        act(() => stream.emit("stream.open", { boot: "one-start" }));

        expect(await shown(/La connessione è tornata/)).toBeVisible();
        expect(screen.queryAllByText(/si è riavviato/)).toHaveLength(0);
    });

    it("leaves alone, on the same start, a long command that is still working", async () => {
        installEventSource();
        backend(async () =>
            jsonReply({ transcription: "", audio_base64: "", audio_mime: "", working: true })
        );
        render(<Nucleo />);
        const stream = FakeEventSource.instances[0];
        act(() => stream.open());
        act(() => stream.emit("stream.open", { boot: "one-start" }));

        await sendCommand("prepara il riepilogo della settimana");
        await shown(/Ci vuole più tempo/);

        act(() => stream.fail());
        act(() => stream.open());
        act(() => stream.emit("stream.open", { boot: "one-start" }));

        // Its answer still comes as an event.
        expect(liveCommands.size).toBe(1);
        expect(screen.queryAllByText(/La connessione è tornata/)).toHaveLength(0);
        expect(screen.queryAllByText(/si è riavviato/)).toHaveLength(0);
    });

    it("an error the backend answers is still shown as it is", async () => {
        installEventSource();
        backend(
            async () =>
                new Response(JSON.stringify({ detail: "Le run sono ferme." }), { status: 503 })
        );
        render(<Nucleo />);
        act(() => FakeEventSource.instances[0].open());

        await sendCommand("accendi la luce");
        expect(await shown(/Comando fallito: Le run sono ferme/)).toBeVisible();
    });
});
