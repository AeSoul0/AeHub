/**
 * @file frontend/tests/agentSwitch.test.tsx
 * @description ADR-117: the agent switch next to "+" in the Nucleo's dock.
 * Off (Chat, the default) every command goes with mode=chat; on, with
 * mode=agent, remembered in this browser; Ctrl+Shift+A (Cmd on a Mac)
 * switches it from anywhere. A Chat reply that proposes the agents shows
 * its two answers above the bar; one click sends the words the engine
 * waits for, and the card goes.
 */
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import Nucleo from "@/components/nucleo/Nucleo";
import { chooseLanguage } from "@/lib/i18n";
import { isAgentShortcut, readAgentOn, saveAgentOn } from "@/lib/nucleo/agentSwitch";

import { FakeEventSource, installEventSource } from "./helpers";
import { jsonReply, stubNucleoRoutes } from "./runFixtures";

const QUESTION =
    "Per questa richiesta servono gli agenti: ha più passi. Li attivo solo per questa? Rispondi sì o no.";

function stubEngine() {
    const asked: FormData[] = [];
    const answers: ((body: unknown) => void)[] = [];
    stubNucleoRoutes({
        "/api/orchestrator/ask": (requestBody) => {
            asked.push(requestBody as FormData);
            return new Promise<Response>((resolve) =>
                answers.push((body) => resolve(jsonReply(body)))
            );
        },
    });
    return { asked, answers };
}

function type(text: string) {
    fireEvent.change(screen.getByRole("textbox", { name: "Comando" }), {
        target: { value: text },
    });
    fireEvent.click(screen.getByRole("button", { name: "INVIA" }));
}

const written = (transcription: string, extra: Record<string, unknown> = {}) => ({
    transcription,
    audio_base64: "",
    audio_mime: "",
    written: true,
    ...extra,
});

describe("the agent switch", () => {
    beforeEach(() => {
        chooseLanguage("it");
        window.localStorage.clear();
        saveAgentOn(false);
        window.localStorage.setItem("aehub.nucleo.voice", "off");
    });

    it("starts in Chat, sends the mode, and is switched by click and by keyboard", async () => {
        window.localStorage.removeItem("aehub.nucleo.agent");
        installEventSource();
        const { asked, answers } = stubEngine();
        render(<Nucleo />);
        act(() => FakeEventSource.instances[0].open());

        const toggle = screen.getByTestId("agent-switch");
        // Nothing remembered yet: Chat.
        expect(toggle).toHaveAttribute("aria-pressed", "false");
        expect(toggle).toHaveAttribute("aria-keyshortcuts", "Control+Shift+A");
        type("ciao");
        await waitFor(() => expect(asked).toHaveLength(1));
        expect(asked[0].get("mode")).toBe("chat");
        await act(async () => answers[0](written("Ciao!")));

        fireEvent.click(toggle);
        expect(toggle).toHaveAttribute("aria-pressed", "true");
        expect(readAgentOn()).toBe(true);
        type("sistema il file");
        await waitFor(() => expect(asked).toHaveLength(2));
        expect(asked[1].get("mode")).toBe("agent");
        await act(async () => answers[1](written("Fatto.")));

        // Ctrl+Shift+A from anywhere, Cmd+Shift+A on a Mac: back and forth.
        act(() => {
            fireEvent.keyDown(document, { key: "A", ctrlKey: true, shiftKey: true });
        });
        expect(toggle).toHaveAttribute("aria-pressed", "false");
        expect(readAgentOn()).toBe(false);
        act(() => {
            fireEvent.keyDown(document.body, { key: "a", metaKey: true, shiftKey: true });
        });
        expect(toggle).toHaveAttribute("aria-pressed", "true");
        // Other combinations leave it alone.
        act(() => {
            fireEvent.keyDown(document, { key: "a", ctrlKey: true });
            fireEvent.keyDown(document, { key: "a", ctrlKey: true, shiftKey: true, altKey: true });
            fireEvent.keyDown(document, { key: "A", shiftKey: true });
        });
        expect(toggle).toHaveAttribute("aria-pressed", "true");
    });

    it("shows Chat's proposal of the agents, and one click answers it", async () => {
        installEventSource();
        const { asked, answers } = stubEngine();
        render(<Nucleo />);
        act(() => FakeEventSource.instances[0].open());

        type("1. cerca i voli 2. scrivi la mail");
        await waitFor(() => expect(asked).toHaveLength(1));
        await act(async () => answers[0](written(QUESTION, { agent_proposal: "ha più passi" })));
        const card = await screen.findByTestId("agent-proposal");
        expect(card).toHaveTextContent("Aurora propone gli agenti");
        expect(card).toHaveTextContent("ha più passi");
        expect(screen.getAllByText(QUESTION).length).toBeGreaterThan(0);

        fireEvent.click(screen.getByRole("button", { name: "Usa gli agenti" }));
        expect(screen.queryByTestId("agent-proposal")).not.toBeInTheDocument();
        await waitFor(() => expect(asked).toHaveLength(2));
        // The words the engine waits for, in the mode of the switch (still Chat).
        expect(asked[1].get("text")).toBe("Usa gli agenti");
        expect(asked[1].get("mode")).toBe("chat");
        await act(async () => answers[1](written("Fatto con gli agenti.")));
        expect(screen.queryByTestId("agent-proposal")).not.toBeInTheDocument();

        // Proposed again, then answered by typing: the card goes as the message leaves.
        type("prepara la presentazione e mandala");
        await waitFor(() => expect(asked).toHaveLength(3));
        await act(async () => answers[2](written(QUESTION, { agent_proposal: "ha più passi" })));
        await screen.findByTestId("agent-proposal");
        type("no");
        expect(screen.queryByTestId("agent-proposal")).not.toBeInTheDocument();
        await waitFor(() => expect(asked).toHaveLength(4));
        // A reply with no proposal keeps the card away.
        await act(async () => answers[3](written("Ecco la risposta.")));
        expect(screen.queryByTestId("agent-proposal")).not.toBeInTheDocument();
    });

    it("offers Just answer in English too", async () => {
        chooseLanguage("en");
        installEventSource();
        const { asked, answers } = stubEngine();
        render(<Nucleo />);
        act(() => FakeEventSource.instances[0].open());
        fireEvent.change(screen.getByRole("textbox", { name: "Command" }), {
            target: { value: "write the report and email it" },
        });
        fireEvent.click(screen.getByRole("button", { name: "SEND" }));
        await waitFor(() => expect(asked).toHaveLength(1));
        await act(async () =>
            answers[0](written("Shall I use the agents?", { agent_proposal: "it has steps" }))
        );
        fireEvent.click(await screen.findByRole("button", { name: "Just answer" }));
        await waitFor(() => expect(asked).toHaveLength(2));
        expect(asked[1].get("text")).toBe("Just answer");
    });

    it("recognises the shortcut only with Ctrl or Cmd and Shift", () => {
        const key = (
            key: string,
            mods: Partial<Record<"ctrlKey" | "metaKey" | "shiftKey" | "altKey", boolean>>
        ) => ({
            key,
            ctrlKey: false,
            metaKey: false,
            shiftKey: false,
            altKey: false,
            ...mods,
        });
        expect(isAgentShortcut(key("A", { ctrlKey: true, shiftKey: true }))).toBe(true);
        expect(isAgentShortcut(key("a", { metaKey: true, shiftKey: true }))).toBe(true);
        expect(isAgentShortcut(key("a", { ctrlKey: true }))).toBe(false);
        expect(isAgentShortcut(key("a", { shiftKey: true }))).toBe(false);
        expect(isAgentShortcut(key("a", { ctrlKey: true, shiftKey: true, altKey: true }))).toBe(
            false
        );
        expect(isAgentShortcut(key("b", { ctrlKey: true, shiftKey: true }))).toBe(false);
    });

    it("stays in Chat when the storage is blocked", () => {
        const getItem = vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
            throw new Error("blocked");
        });
        const setItem = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
            throw new Error("blocked");
        });
        expect(readAgentOn()).toBe(false);
        expect(() => saveAgentOn(true)).not.toThrow();
        getItem.mockRestore();
        setItem.mockRestore();
    });
});
