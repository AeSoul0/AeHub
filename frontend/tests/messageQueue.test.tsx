/**
 * @file frontend/tests/messageQueue.test.tsx
 * @description Messages written while Aurora works (roadmap point 5): the
 * queue (edit, reorder, remove, send all at once, attachments kept), paused
 * after a stop and when the page opens on a queue left from before; steering
 * the answer being written, with its fallbacks to the queue; the notes the
 * answer read, and those it never read coming back.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import Nucleo from "@/components/nucleo/Nucleo";
import { applyInterface, chooseLanguage, resetInterface } from "@/lib/i18n";
import {
    dispatchMode,
    merged,
    moved,
    resetQueueMemory,
    type QueuedMessage,
} from "@/lib/nucleo/queue";

import { FakeEventSource, installEventSource } from "./helpers";
import { jsonReply, stubNucleoRoutes } from "./runFixtures";

function mode(busy: "queue" | "steer" | "parallel") {
    applyInterface({
        language: "it",
        languages: ["en", "it"],
        voice_language_warning: false,
        busy_messages: busy,
        voice: { enabled: false, engine: "piper", name: "", language: "it", barge_in: false },
        wake: { word: "off", label: "", threshold: 0.5 },
    });
}

interface Sent {
    id: string;
    text: string;
    files: string[];
}

/** The backend: each command waits for its answer; steering answers `steer`. */
function backend(steer: () => string = () => "accepted") {
    const sent: Sent[] = [];
    const notes: { command_id: string; text: string }[] = [];
    const answers = new Map<string, (body: unknown) => void>();
    stubNucleoRoutes({
        "/api/orchestrator/ask": (requestBody) => {
            const form = requestBody as FormData;
            const id = String(form.get("command_id"));
            sent.push({
                id,
                text: String(form.get("text")),
                files: form.getAll("attachments").map((file) => (file as File).name),
            });
            return new Promise<Response>((resolve) =>
                answers.set(id, (body) => resolve(jsonReply(body)))
            );
        },
        "/api/orchestrator/steer": (requestBody) => {
            notes.push(JSON.parse(String(requestBody)));
            return jsonReply({ status: steer() });
        },
    });
    const answer = async (index: number, body: unknown = { transcription: `risposta ${index}` }) =>
        act(async () => answers.get(sent[index].id)?.(body));
    return { sent, notes, answer };
}

function ask(text: string, alt = false) {
    const box = screen.getByRole("textbox", { name: "Comando" });
    fireEvent.change(box, { target: { value: text } });
    if (alt) {
        fireEvent.keyDown(box, { key: "Enter", altKey: true });
    }
    fireEvent.click(screen.getByRole("button", { name: "INVIA" }));
}

function open() {
    render(<Nucleo />);
    const stream = FakeEventSource.instances.at(-1) as FakeEventSource;
    act(() => stream.open());
    return stream;
}

const tray = () => screen.getByRole("region", { name: "Messaggi in coda" });

beforeEach(() => {
    chooseLanguage("it");
    installEventSource();
    resetQueueMemory();
});
afterEach(() => resetInterface());

describe("the rules", () => {
    const item = (
        id: string,
        text: string,
        files: (File | { path: string })[] = []
    ): QueuedMessage => ({
        id,
        text,
        attachments: files as QueuedMessage["attachments"],
    });

    it("chooses the way as T3 Code does: the default, the other with Alt, files never steer", () => {
        const base = { running: true, alternate: false, hasAttachments: false };
        expect(dispatchMode({ ...base, running: false, preferred: "queue" })).toBe("now");
        expect(dispatchMode({ ...base, preferred: "queue" })).toBe("queue");
        expect(dispatchMode({ ...base, preferred: "steer" })).toBe("steer");
        expect(dispatchMode({ ...base, preferred: "parallel" })).toBe("parallel");
        expect(dispatchMode({ ...base, preferred: "queue", alternate: true })).toBe("steer");
        expect(dispatchMode({ ...base, preferred: "steer", alternate: true })).toBe("queue");
        expect(dispatchMode({ ...base, preferred: "parallel", alternate: true })).toBe("steer");
        expect(dispatchMode({ ...base, preferred: "steer", hasAttachments: true })).toBe("queue");
    });

    it("moves within the queue and merges it, each file once", () => {
        const photo = new File(["x"], "foto.png", { type: "image/png" });
        const items = [
            item("a", "uno", [photo]),
            item("b", " due "),
            item("c", "", [photo, { path: "doc.md" }]),
        ];
        expect(moved(items, "b", -1).map((one) => one.id)).toEqual(["b", "a", "c"]);
        expect(moved(items, "a", -1)).toBe(items);
        expect(moved(items, "c", 1)).toBe(items);
        const all = merged(items);
        expect(all.text).toBe("uno\n\ndue");
        expect(all.attachments).toEqual([photo, { path: "doc.md" }]);
    });
});

describe("the queue (default)", () => {
    it("waits, can be edited, reordered and sent all at once with its files", async () => {
        const { sent, answer } = backend();
        open();

        ask("uno");
        await waitFor(() => expect(sent).toHaveLength(1));
        ask("due");
        ask("tre");
        expect(await screen.findByText("In coda · 2")).toBeInTheDocument();
        expect(sent).toHaveLength(1);

        // Edit the first, move the second up.
        fireEvent.click(within(tray()).getAllByRole("button", { name: "Modifica" })[0]);
        fireEvent.change(screen.getByRole("textbox", { name: "Messaggio in coda 1" }), {
            target: { value: "due, più corto" },
        });
        fireEvent.click(within(tray()).getByRole("button", { name: "Salva" }));
        fireEvent.click(within(tray()).getByRole("button", { name: "Sposta su: 2" }));
        const lines = within(tray())
            .getAllByRole("listitem")
            .map((line) => line.textContent ?? "");
        expect(lines[0]).toContain("tre");
        expect(lines[1]).toContain("due, più corto");

        fireEvent.click(within(tray()).getByRole("button", { name: "Invia tutto insieme" }));
        expect(await screen.findByText("In coda · 1")).toBeInTheDocument();

        // The answer ends: the merged message goes, once.
        await answer(0);
        await waitFor(() => expect(sent).toHaveLength(2));
        expect(sent[1].text).toBe("tre\n\ndue, più corto");
        expect(screen.queryByRole("region", { name: "Messaggi in coda" })).not.toBeInTheDocument();
    });

    it("removes a message, and keeps the order of the rest", async () => {
        const { sent, answer } = backend();
        open();
        ask("uno");
        await waitFor(() => expect(sent).toHaveLength(1));
        ask("due");
        ask("tre");
        fireEvent.click(await screen.findByRole("button", { name: "Rimuovi: 1" }));
        await answer(0);
        await waitFor(() => expect(sent).toHaveLength(2));
        expect(sent[1].text).toBe("tre");
    });

    it("pauses after a stop, and goes on with Resume", async () => {
        const { sent, answer } = backend();
        open();
        ask("uno");
        await waitFor(() => expect(sent).toHaveLength(1));
        ask("due");
        await answer(0, { stopped: "Run annullata." });
        expect(
            await screen.findByText("In pausa: non parte niente finché non riprendi.")
        ).toBeInTheDocument();
        expect(sent).toHaveLength(1);

        fireEvent.click(within(tray()).getByRole("button", { name: "Riprendi" }));
        await waitFor(() => expect(sent).toHaveLength(2));
        expect(sent[1].text).toBe("due");
    });

    it("is still there, paused, when the page opens again", async () => {
        const { sent } = backend();
        const first = render(<Nucleo />);
        act(() => (FakeEventSource.instances.at(-1) as FakeEventSource).open());
        ask("uno");
        await waitFor(() => expect(sent).toHaveLength(1));
        ask("due");
        expect(await screen.findByText("In coda · 1")).toBeInTheDocument();
        first.unmount();

        open();
        expect(await screen.findByText("In coda · 1")).toBeInTheDocument();
        expect(
            screen.getByText("In pausa: non parte niente finché non riprendi.")
        ).toBeInTheDocument();
        expect(within(tray()).getByText("due")).toBeInTheDocument();
    });

    it("sends at once when nothing is being answered, and in parallel when chosen", async () => {
        mode("parallel");
        const { sent } = backend();
        open();
        ask("uno");
        ask("due");
        await waitFor(() => expect(sent).toHaveLength(2));
        expect(screen.queryByRole("region", { name: "Messaggi in coda" })).not.toBeInTheDocument();
    });
});

describe("steering", () => {
    it("sends the message to the answer being written, and says when it was read", async () => {
        mode("steer");
        const { sent, notes } = backend();
        const stream = open();
        ask("uno");
        await waitFor(() => expect(sent).toHaveLength(1));
        ask("più breve");
        await waitFor(() => expect(notes).toHaveLength(1));
        expect(notes[0]).toMatchObject({ command_id: sent[0].id, text: "più breve" });
        expect(
            (await screen.findAllByText(/Inviato alla risposta in corso/)).length
        ).toBeGreaterThan(0);
        expect(sent).toHaveLength(1);

        act(() =>
            stream.emit("answer.steered", {
                command_id: sent[0].id,
                notes: [{ id: "n1", text: "più breve" }],
            })
        );
        expect(
            (await screen.findAllByText("Aurora ha letto il tuo messaggio e ne tiene conto."))
                .length
        ).toBeGreaterThan(0);
    });

    it("queues it when the answer has just ended, or with Alt+Enter", async () => {
        mode("steer");
        const { sent, notes } = backend(() => "not_running");
        open();
        ask("uno");
        await waitFor(() => expect(sent).toHaveLength(1));
        ask("tardi");
        expect(
            (await screen.findAllByText(/La risposta era appena finita/)).length
        ).toBeGreaterThan(0);
        expect(within(tray()).getByText("tardi")).toBeInTheDocument();
        ask("in coda", true);
        expect(await screen.findByText("In coda · 2")).toBeInTheDocument();
        expect(notes).toHaveLength(1);
    });

    it("sends back the notes the answer never read, first", async () => {
        mode("steer");
        const { sent, answer } = backend();
        const stream = open();
        ask("uno");
        await waitFor(() => expect(sent).toHaveLength(1));
        act(() =>
            stream.emit("answer.steer_unread", {
                command_id: sent[0].id,
                notes: [{ id: "n1", text: "anche in inglese" }],
            })
        );
        expect(
            (await screen.findAllByText(/Aurora ha finito prima di leggere/)).length
        ).toBeGreaterThan(0);
        await answer(0);
        await waitFor(() => expect(sent).toHaveLength(2));
        expect(sent[1].text).toBe("anche in inglese");
    });

    it("sends one queued message now as a note (queue mode)", async () => {
        const { sent, notes } = backend();
        open();
        ask("uno");
        await waitFor(() => expect(sent).toHaveLength(1));
        ask("aggiungi le fonti");
        fireEvent.click(await screen.findByRole("button", { name: "Invia ora come nota" }));
        await waitFor(() => expect(notes).toHaveLength(1));
        expect(notes[0].text).toBe("aggiungi le fonti");
        expect(screen.queryByRole("region", { name: "Messaggi in coda" })).not.toBeInTheDocument();
    });
});
