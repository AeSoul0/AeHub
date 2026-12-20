/**
 * @file frontend/tests/imageReader.test.tsx
 * @description Roadmap point 4b: the dock warns before an image goes to a
 * model that cannot read it, only when the engine says so.
 */
import { act, createEvent, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import CommandDock from "@/components/nucleo/CommandDock";
import { ROUTE_DEBOUNCE_MS } from "@/components/nucleo/useImageReader";
import { chooseLanguage } from "@/lib/i18n";

import { stubFetch } from "./helpers";

const IMAGE_WARNING_IT =
    "Questo messaggio va a vibe:default, che non legge le immagini: ne riceve solo il nome. In Impostazioni → Quale modello fa cosa puoi dare a questo ruolo un modello che le legge.";

function dock() {
    render(
        <CommandDock
            listening={false}
            busy={false}
            onMic={vi.fn()}
            voiceOn={false}
            onVoice={vi.fn()}
            onSend={vi.fn()}
            wake={null}
            wakeStatus={null}
        />
    );
    return screen.getByRole("textbox", { name: /Comando|Command/ });
}

function attach(field: HTMLElement, name: string) {
    const file = new File(["x"], name, {
        type: name.endsWith(".png") ? "image/png" : "text/plain",
    });
    const clipboardData = {
        files: [file],
        items: [{ kind: "file", getAsFile: () => file }],
        types: ["Files"],
        getData: () => "",
        dropEffect: "none",
    };
    fireEvent(field, createEvent.paste(field, { clipboardData }));
}

async function settle() {
    await act(async () => {
        await vi.advanceTimersByTimeAsync(ROUTE_DEBOUNCE_MS + 50);
    });
}

describe("the warning for an image the model cannot read", () => {
    let images: boolean | null;
    let fetch: ReturnType<typeof stubFetch>;

    beforeEach(() => {
        vi.useFakeTimers({ shouldAdvanceTime: true });
        chooseLanguage("it");
        images = false;
        fetch = stubFetch({
            "POST /api/orchestrator/route": () => ({
                body: { role: "triage", model: "vibe:default", images },
            }),
        });
    });
    afterEach(() => {
        vi.useRealTimers();
        vi.unstubAllGlobals();
    });

    const routeCalls = () =>
        fetch.mock.calls.filter(([url]) => String(url).endsWith("/api/orchestrator/route"));

    it("says which model gets the image and that it cannot read it", async () => {
        const field = dock();
        attach(field, "photo.png");
        await settle();
        expect(await screen.findByText(IMAGE_WARNING_IT)).toBeInTheDocument();
        expect(screen.getByText(IMAGE_WARNING_IT)).toHaveAttribute("role", "status");
    });

    it("asks again for the text typed, once it settles", async () => {
        const field = dock();
        attach(field, "photo.png");
        await settle();
        fireEvent.change(field, { target: { value: "c" } });
        fireEvent.change(field, { target: { value: "ci" } });
        fireEvent.change(field, { target: { value: "ciao" } });
        await settle();
        const bodies = routeCalls().map(([, init]) => JSON.parse(String(init?.body)));
        expect(bodies[bodies.length - 1]).toEqual({ text: "ciao", role: "" });
        // One request per pause in the typing, not one per key.
        expect(bodies.length).toBe(2);
    });

    it("says nothing when the model reads images or nobody knows", async () => {
        images = true;
        const field = dock();
        attach(field, "photo.png");
        await settle();
        expect(routeCalls()).toHaveLength(1);
        expect(screen.queryByText(/non legge le immagini/)).not.toBeInTheDocument();

        images = null;
        fireEvent.change(field, { target: { value: "altro" } });
        await settle();
        expect(routeCalls()).toHaveLength(2);
        expect(screen.queryByText(/non legge le immagini/)).not.toBeInTheDocument();
    });

    it("asks nothing without an image, and nothing stays once it is removed", async () => {
        const field = dock();
        attach(field, "notes.txt");
        await settle();
        expect(routeCalls()).toHaveLength(0);

        attach(field, "photo.png");
        await settle();
        expect(await screen.findByText(IMAGE_WARNING_IT)).toBeInTheDocument();
        fireEvent.click(screen.getByRole("button", { name: /Rimuovi photo\.png|photo\.png/ }));
        await settle();
        expect(screen.queryByText(IMAGE_WARNING_IT)).not.toBeInTheDocument();
    });

    it("says nothing when the engine does not answer", async () => {
        stubFetch({
            "POST /api/orchestrator/route": () => ({ status: 503, body: { detail: "down" } }),
        });
        const field = dock();
        attach(field, "photo.png");
        await settle();
        expect(screen.queryByText(/non legge le immagini/)).not.toBeInTheDocument();
    });

    it("speaks English too", async () => {
        chooseLanguage("en");
        const field = dock();
        attach(field, "photo.png");
        await settle();
        expect(
            await screen.findByText(
                "This message goes to vibe:default, which cannot read images: it gets only their names. Settings → Which model does what can give this role a model that reads them."
            )
        ).toBeInTheDocument();
    });
});
