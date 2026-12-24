/**
 * @file frontend/tests/modelChoice.test.tsx
 * @description The model chosen in the Nucleo mid-conversation (roadmap
 * point 6): the models offered (the implementers' chains, never the
 * Critic's), the choice sent with each command and kept per conversation,
 * the note in the conversation when it changes, and where it changed in a
 * past conversation. Edge cases: no settings (automatic only), a stale
 * choice still shown, back to automatic, private mode.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import ModelSwitchRow from "@/components/nucleo/ModelSwitchRow";
import Nucleo from "@/components/nucleo/Nucleo";
import { BRANDS } from "@/components/nucleo/brandMarks";
import ProviderLogo from "@/components/nucleo/ProviderLogo";
import {
    AUTOMATIC,
    CHIP,
    brandOf,
    plainMarkOf,
    providerOf,
} from "@/components/nucleo/providerMarks";
import { chooseLanguage } from "@/lib/i18n";
import { forgetNucleo } from "@/lib/nucleo/keep";
import { chosenModel, modelOptions, saveChosenModel, shortName } from "@/lib/nucleo/modelChoice";

import { installEventSource, stubFetch, type StubRoutes } from "./helpers";
import { idleRoutes } from "./runFixtures";

const ROLES = {
    architect: { chain: ["openai:gpt-5.5", "mistral:mistral-large-latest"], custom: true },
    research: { chain: ["openrouter:qwen/qwen3", "openai:gpt-5.5"], custom: true },
    critic: { chain: ["anthropic:claude-critic"], custom: false },
    fast_worker: { chain: ["groq:llama", "anthropic:claude-critic"], custom: true },
    triage: { chain: [], custom: false },
};

function routes(extra: StubRoutes = {}) {
    return stubFetch({
        ...idleRoutes(null),
        "GET /api/settings": () => ({ body: { settings: [], roles: ROLES } }),
        "POST /api/orchestrator/ask": () => ({
            body: { transcription: "Fatto.", audio_base64: "", run_id: "r1" },
        }),
        ...extra,
    });
}

const picker = () => screen.getByRole("combobox", { name: "Modello per i prossimi messaggi" });
const asks = (fetch: ReturnType<typeof stubFetch>) =>
    fetch.mock.calls
        .filter(([url]) => String(url).endsWith("/api/orchestrator/ask"))
        .map(([, init]) => init?.body as FormData);

function send(text: string) {
    fireEvent.change(screen.getByRole("textbox", { name: "Comando" }), {
        target: { value: text },
    });
    fireEvent.click(screen.getByRole("button", { name: "INVIA" }));
}

beforeEach(() => {
    chooseLanguage("it");
    installEventSource();
    window.localStorage.clear();
    forgetNucleo();
});
afterEach(() => vi.unstubAllGlobals());

describe("the models offered", () => {
    it("are the implementers' chains, once each, without the Critic's models", () => {
        expect(modelOptions({ roles: ROLES })).toEqual([
            "openai:gpt-5.5",
            "mistral:mistral-large-latest",
            "openrouter:qwen/qwen3",
            "groq:llama",
        ]);
    });

    it("show the model's own name, and the provider only where two share it", () => {
        const entries = ["groq:llama", "local:llama", "openrouter:qwen/qwen3", "mistral"];
        expect(entries.map((entry) => shortName(entry, entries))).toEqual([
            "groq:llama",
            "local:llama",
            "qwen/qwen3",
            "mistral",
        ]);
    });

    it("are none without chains", () => {
        expect(modelOptions({ roles: {} as never })).toEqual([]);
    });

    it("are kept per conversation, and automatic forgets the choice", () => {
        saveChosenModel("trip", "groq:llama");
        expect(chosenModel("trip")).toBe("groq:llama");
        expect(chosenModel("")).toBe("");
        saveChosenModel("", "openai:gpt-5.5");
        expect(window.localStorage.getItem("aehub.model._")).toBe("openai:gpt-5.5");
        saveChosenModel("trip", "");
        expect(chosenModel("trip")).toBe("");
    });

    it("last as long as the page where the browser keeps nothing (private mode)", () => {
        const refuse = () => {
            throw new Error("QuotaExceededError");
        };
        const spies = [
            vi.spyOn(Storage.prototype, "getItem").mockImplementation(refuse),
            vi.spyOn(Storage.prototype, "setItem").mockImplementation(refuse),
        ];
        expect(() => saveChosenModel("trip", "groq:llama")).not.toThrow();
        expect(chosenModel("trip")).toBe("");
        spies.forEach((spy) => spy.mockRestore());
    });
});

describe("choosing in the Nucleo", () => {
    it("sends the chosen model with the next commands and notes the change", async () => {
        const fetch = routes();
        render(<Nucleo />);
        await waitFor(() => expect(screen.getAllByRole("option")).toHaveLength(5));
        expect(screen.queryByRole("option", { name: "claude-critic" })).toBeNull();
        expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual([
            "Automatico (per ruolo)",
            "gpt-5.5",
            "mistral-large-latest",
            "qwen/qwen3",
            "llama",
        ]);
        expect(picker()).toHaveValue("");

        // Automatic: the command carries no model, the roles decide.
        send("Ciao");
        expect(await screen.findByText("Fatto.")).toBeInTheDocument();
        expect(asks(fetch)[0].get("model")).toBeNull();

        fireEvent.change(picker(), { target: { value: "mistral:mistral-large-latest" } });
        // In the conversation, one quiet line with the two logos (as in T3 Code);
        // the whole sentence is its name for a screen reader, and its tooltip.
        const note = screen.getByRole("note", {
            name: /Modello cambiato: da Automatico \(per ruolo\) a mistral:mistral-large-latest/,
        });
        expect(note).toHaveAccessibleName(/I file allegati ai messaggi precedenti non passano/);
        expect(note).toHaveAttribute("title", note.getAttribute("aria-label"));
        expect(note).toHaveTextContent("Automatico (per ruolo)mistral-large-latest");
        expect(
            [...note.querySelectorAll("svg[data-provider]")].map((logo) =>
                logo.getAttribute("data-provider")
            )
        ).toEqual(["automatic", "mistral"]);

        send("E adesso?");
        await waitFor(() => expect(asks(fetch)).toHaveLength(2));
        expect(asks(fetch)[1].get("model")).toBe("mistral:mistral-large-latest");

        // Back to automatic: no model again.
        fireEvent.change(picker(), { target: { value: "" } });
        send("Grazie");
        await waitFor(() => expect(asks(fetch)).toHaveLength(3));
        expect(asks(fetch)[2].get("model")).toBeNull();
    });

    it("says nothing when the conversation is still empty", async () => {
        routes();
        render(<Nucleo />);
        await waitFor(() => expect(screen.getAllByRole("option")).toHaveLength(5));
        fireEvent.change(picker(), { target: { value: "groq:llama" } });
        expect(screen.queryByText(/Modello cambiato/)).toBeNull();
        expect(screen.queryByRole("note")).toBeNull();
        const kept = Object.keys(window.localStorage).filter((key) =>
            key.startsWith("aehub.model.")
        );
        expect(kept.map((key) => window.localStorage.getItem(key))).toEqual(["groq:llama"]);
    });

    it("offers only automatic when the settings cannot be read", async () => {
        const fetch = routes({
            "GET /api/settings": () => ({ status: 500, body: { detail: "no" } }),
        });
        render(<Nucleo />);
        await waitFor(() =>
            expect(fetch.mock.calls.some(([url]) => String(url).endsWith("/api/settings"))).toBe(
                true
            )
        );
        expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual([
            "Automatico (per ruolo)",
        ]);
    });

    it("keeps a model chosen before that is no longer in the chains", async () => {
        window.localStorage.setItem("aehub.nucleo.conversation", "_");
        saveChosenModel("_", "openai:gpt-4-old");
        const fetch = routes();
        render(<Nucleo />);
        await waitFor(() => expect(screen.getAllByRole("option")).toHaveLength(6));
        expect(picker()).toHaveValue("openai:gpt-4-old");
        send("Ciao");
        await waitFor(() => expect(asks(fetch)).toHaveLength(1));
        expect(asks(fetch)[0].get("model")).toBe("openai:gpt-4-old");
    });
});

describe("a past conversation", () => {
    it("shows where another model answered, and keeps its own choice", async () => {
        saveChosenModel("trip", "groq:llama");
        const turn = (task: string, model: string | null) => ({
            run_id: task,
            task,
            answer: `${task}: fatto.`,
            status: "completed",
            channel: "text",
            created_at: null,
            model,
        });
        const fetch = routes({
            "GET /api/conversations": () => ({
                body: {
                    total: 1,
                    conversations: [
                        {
                            id: "trip",
                            title: "Viaggio",
                            turns: 4,
                            started_at: null,
                            updated_at: null,
                            match: null,
                        },
                    ],
                },
            }),
            "GET /api/conversations/trip": () => ({
                body: {
                    id: "trip",
                    total: 4,
                    turns: [
                        turn("uno", "openai:gpt-5.5"),
                        turn("due", null),
                        turn("tre", "groq:llama"),
                        turn("quattro", "groq:llama"),
                    ],
                },
            }),
        });
        render(<Nucleo />);
        fireEvent.click(screen.getByRole("button", { name: /CRONOLOGIA/ }));
        fireEvent.click(await screen.findByRole("button", { name: /^Viaggio/ }));
        expect(await screen.findByText("quattro: fatto.")).toBeInTheDocument();

        // Once, where it changed; a turn without a model (older) changes nothing.
        const notes = screen.getAllByRole("note");
        expect(notes).toHaveLength(1);
        expect(notes[0]).toHaveAccessibleName(
            "Qui il modello è cambiato: da openai:gpt-5.5 a groq:llama."
        );
        expect(notes[0]).toHaveTextContent("gpt-5.5llama");
        expect(notes[0].previousElementSibling).toHaveTextContent("due: fatto.");
        expect(picker()).toHaveValue("groq:llama");
        send("E il ritorno?");
        await waitFor(() => expect(asks(fetch)).toHaveLength(1));
        expect(asks(fetch)[0].get("model")).toBe("groq:llama");
        expect(asks(fetch)[0].get("conversation")).toBe("trip");
    });
});

describe("the providers' logos", () => {
    it("are each provider's, the plans with their makers', a chip for the rest", () => {
        expect(brandOf("openai:gpt-5.5")).toBe("openai");
        expect(brandOf("chatgpt:gpt-5.5")).toBe("openai");
        expect(brandOf("google:gemini-3")).toBe(brandOf("gemini_plan:gemini-3"));
        expect(brandOf("mistral:large")).toBe(brandOf("vibe:devstral"));
        expect(brandOf("claude_code:sonnet")).toBe("claude");
        expect(BRANDS.claude.color).toBe("#d97757");
        expect(BRANDS.anthropic.path).not.toBe(BRANDS.claude.path);
        // A local server, groq, a provider added later: the plain chip.
        for (const entry of ["local:llama", "groq:llama", "someday:model"]) {
            expect(brandOf(entry)).toBeNull();
            expect(plainMarkOf(entry)).toBe(CHIP);
        }
        // Written by hand: the provider in capitals, or without a model.
        expect(brandOf("OpenAI:gpt-5.5")).toBe("openai");
        expect(brandOf("mistral")).toBe("mistral");
        expect(providerOf(" Groq :llama")).toBe("groq");
        // Automatic: the routes' mark.
        expect(brandOf("")).toBeNull();
        expect(plainMarkOf("")).toBe(AUTOMATIC);
    });

    it("load the brands after the page, the plain mark until then", async () => {
        chooseLanguage("en");
        const { container } = render(<ProviderLogo model="claude_code:sonnet" />);
        const logo = container.querySelector("svg")!;
        expect(logo).toHaveAttribute("data-provider", "claude_code");
        await waitFor(() => expect(logo).toHaveAttribute("data-brand", "claude"));
        expect(logo.querySelector("path")).toHaveAttribute("d", BRANDS.claude.path);
        // Already loaded: drawn at once.
        const again = render(<ProviderLogo model="vibe:devstral" />).container.querySelector("svg");
        expect(again).toHaveAttribute("data-brand", "mistral");
        // No brand: the chip, never a brand.
        const local = render(<ProviderLogo model="local:llama" />).container.querySelector("svg");
        expect(local).not.toHaveAttribute("data-brand");
        expect(local!.querySelector("path")).toHaveAttribute("d", CHIP.path);
    });

    it("tell apart two providers serving the same model in the switch line", () => {
        chooseLanguage("en");
        render(
            <ol>
                <ModelSwitchRow from="groq:llama" to="local:llama" text="Model changed here." />
            </ol>
        );
        const note = screen.getByRole("note", { name: "Model changed here." });
        expect(note).toHaveTextContent("groq:llamalocal:llama");
        expect(note.querySelector("[title='local:llama']")).not.toBeNull();
    });
});
