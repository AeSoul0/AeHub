/**
 * @file frontend/tests/slash.test.tsx
 * @description Slash commands (roadmap point 13, ADR-113): the menu of the
 * Nucleo's command field, filtered in both languages, driven by the keys;
 * the commands the app runs itself; what cannot run here; the model's
 * state; and the menu's helpers.
 */
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import { slashChoices, slashQuery } from "@/components/nucleo/SlashMenu";
import Nucleo from "@/components/nucleo/Nucleo";
import type { Schemas } from "@/lib/api/types";
import { chooseLanguage } from "@/lib/i18n";

import { installEventSource, stubFetch } from "./helpers";
import { idleRoutes } from "./runFixtures";

type Command = Schemas["SlashCommand"];

const COMMANDS: Command[] = [
    { id: "help", it: "aiuto", en: "help", kind: "interface", args: "none", where: "anywhere" },
    { id: "new", it: "nuova", en: "new", kind: "interface", args: "none", where: "anywhere" },
    { id: "voice", it: "voce", en: "voice", kind: "interface", args: "none", where: "anywhere" },
    { id: "open", it: "apri", en: "open", kind: "instant", args: "required", where: "computer" },
    { id: "pause", it: "pausa", en: "pause", kind: "instant", args: "none", where: "computer" },
    { id: "timer", it: "timer", en: "timer", kind: "instant", args: "required", where: "anywhere" },
    {
        id: "pomodoro",
        it: "pomodoro",
        en: "pomodoro",
        kind: "instant",
        args: "none",
        where: "anywhere",
    },
    { id: "search", it: "cerca", en: "search", kind: "model", args: "required", where: "anywhere" },
];

function nucleo(state: { computer?: boolean; model_problem?: string | null } = {}) {
    installEventSource();
    const fetch = stubFetch({
        ...idleRoutes(),
        "GET /api/instant/commands": () => ({
            status: 200,
            body: {
                commands: COMMANDS,
                computer: state.computer ?? true,
                model_problem: state.model_problem ?? null,
            },
        }),
        "POST /api/orchestrator/ask": () => ({
            status: 200,
            body: {
                transcription: "Timer di 10 minuti avviato.",
                audio_base64: "",
                instant: { tool: "set_timer", ms: 4, success: true },
            },
        }),
    });
    render(<Nucleo />);
    const field = screen.getByRole("textbox", { name: "Comando" });
    const sentTexts = () =>
        fetch.mock.calls
            .filter(([url]) => String(url).endsWith("/api/orchestrator/ask"))
            .map(([, init]) => String((init?.body as FormData).get("text")));
    return { field, sentTexts };
}

async function type(field: HTMLElement, value: string) {
    await act(async () => {
        fireEvent.change(field, { target: { value } });
    });
}

describe("the slash commands' menu", () => {
    beforeEach(() => chooseLanguage("it"));

    it("opens on a slash, filters in both languages and closes on a space or Esc", async () => {
        const { field } = nucleo();
        await type(field, "/");
        const menu = await screen.findByTestId("slash-menu");
        expect(within(menu).getAllByRole("option")).toHaveLength(COMMANDS.length);
        expect(within(menu).getAllByText("usa il modello")).toHaveLength(1);
        expect(within(menu).getAllByText("solo sul tuo PC")).toHaveLength(2);

        await type(field, "/ti");
        expect(within(screen.getByTestId("slash-menu")).getAllByRole("option")).toHaveLength(1);
        // The English name finds it too, and shows as typed.
        await type(field, "/sea");
        expect(
            within(screen.getByTestId("slash-menu")).getByRole("option", { name: /\/search/ })
        ).toBeInTheDocument();
        await type(field, "/xyz");
        expect(
            screen.getByText("Nessun comando inizia così: /aiuto li elenca tutti.")
        ).toBeInTheDocument();

        await type(field, "/timer 10");
        expect(screen.queryByTestId("slash-menu")).not.toBeInTheDocument();
        await type(field, "/ti");
        fireEvent.keyDown(field, { key: "Escape" });
        expect(screen.queryByTestId("slash-menu")).not.toBeInTheDocument();
        // A path is not a command.
        await type(field, "/home/marco");
        expect(screen.queryByTestId("slash-menu")).not.toBeInTheDocument();
    });

    it("chooses with the arrows: a command with words fills the field, one without is sent", async () => {
        const { field, sentTexts } = nucleo();
        await type(field, "/p");
        const options = () => within(screen.getByTestId("slash-menu")).getAllByRole("option");
        expect(options().map((option) => option.getAttribute("aria-selected"))).toEqual([
            "true",
            "false",
        ]);
        fireEvent.keyDown(field, { key: "ArrowDown" });
        expect(field).toHaveAttribute("aria-activedescendant", expect.stringMatching(/-pomodoro$/));
        fireEvent.keyDown(field, { key: "ArrowDown" });
        expect(options()[0]).toHaveAttribute("aria-selected", "true");
        await act(async () => {
            fireEvent.keyDown(field, { key: "Enter" });
        });
        expect(sentTexts()).toEqual(["/pausa"]);

        await type(field, "/tim");
        await act(async () => {
            fireEvent.keyDown(field, { key: "Tab" });
        });
        expect(field).toHaveValue("/timer ");
        expect(sentTexts()).toEqual(["/pausa"]);
        await type(field, "/timer 10");
        await act(async () => {
            fireEvent.click(screen.getByRole("button", { name: "INVIA" }));
        });
        expect(sentTexts()).toEqual(["/pausa", "/timer 10"]);
        // Both answers came with no model: the stub answers each the same.
        expect(await screen.findAllByText("Timer di 10 minuti avviato.")).toHaveLength(2);
    });

    it("runs /nuova and /voce itself, without sending anything", async () => {
        const { field, sentTexts } = nucleo();
        const voice = screen.getByTestId("voice-switch");
        const before = voice.getAttribute("aria-pressed");

        await type(field, "/voce");
        await act(async () => {
            fireEvent.keyDown(field, { key: "Enter" });
        });
        expect(voice.getAttribute("aria-pressed")).not.toBe(before);
        expect(field).toHaveValue("");

        await type(field, "/new");
        await act(async () => {
            fireEvent.click(screen.getByRole("button", { name: "INVIA" }));
        });
        expect(field).toHaveValue("");
        expect(sentTexts()).toEqual([]);
    });

    it("shows what cannot run here, and why the model may not answer", async () => {
        const { field, sentTexts } = nucleo({ computer: false, model_problem: "Manca la chiave." });
        await type(field, "/");
        const pause = screen.getByRole("option", { name: /\/pausa/ });
        expect(pause).toHaveAttribute("aria-disabled", "true");
        expect(within(pause).getByText(/non può partire/)).toBeInTheDocument();
        expect(screen.getByRole("note")).toHaveTextContent(
            "Il modello potrebbe non rispondere ora: Manca la chiave."
        );

        await act(async () => {
            fireEvent.mouseDown(pause);
        });
        expect(sentTexts()).toEqual([]);
    });
});

describe("the menu's helpers", () => {
    const found = { commands: COMMANDS, computer: true, model_problem: null };

    it("reads the query only from a name at the start of the field", () => {
        expect(slashQuery("/")).toBe("");
        expect(slashQuery("/Tìm")).toBe("tim");
        expect(slashQuery("/timer 10")).toBeNull();
        expect(slashQuery("apri /tmp")).toBeNull();
        expect(slashQuery("/tmp/out")).toBeNull();
    });

    it("prefers the name in the interface's language", () => {
        expect(slashChoices(found, "a", "it").map((choice) => choice.name)).toEqual([
            "aiuto",
            "apri",
        ]);
        expect(slashChoices(found, "", "en").map((choice) => choice.name)).toContain("new");
        expect(slashChoices(null, "", "it")).toEqual([]);
        expect(
            slashChoices({ ...found, computer: false }, "ap", "it").map((choice) => choice.disabled)
        ).toEqual([true]);
    });
});
