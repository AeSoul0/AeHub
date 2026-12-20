/**
 * @file frontend/tests/instant.test.tsx
 * @description Instant commands (V1, ADR-035): the Nucleo marks a reply that came without the model, and Settings edits the app list row by row.
 */
import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import AppListEditor, { appRows, splitArgs } from "@/components/control-plane/AppListEditor";
import { spokenName } from "@/components/control-plane/InstalledAppPicker";
import Nucleo from "@/components/nucleo/Nucleo";
import { chooseLanguage } from "@/lib/i18n";

import { installEventSource, stubFetch } from "./helpers";
import { idleRoutes } from "./runFixtures";

function nucleo(reply: Record<string, unknown>) {
    installEventSource();
    stubFetch({
        ...idleRoutes(),
        "POST /api/orchestrator/ask": () => ({ status: 200, body: reply }),
    });
    render(<Nucleo />);
}

describe("an instant command in the Nucleo", () => {
    beforeEach(() => chooseLanguage("it"));

    it("says it ran at once, and how fast", async () => {
        nucleo({
            transcription: "Apro Spotify.",
            audio_base64: "",
            instant: { tool: "open_app", ms: 8, success: true },
        });

        fireEvent.change(screen.getByRole("textbox", { name: "Comando" }), {
            target: { value: "apri spotify" },
        });
        fireEvent.click(screen.getByRole("button", { name: "INVIA" }));

        expect(await screen.findByText("Apro Spotify.")).toBeInTheDocument();
        expect(screen.getByText(/istantaneo · 8 ms/)).toBeInTheDocument();
    });

    it("marks nothing when the engine answered", async () => {
        nucleo({ transcription: "Domani piove.", audio_base64: "" });

        fireEvent.change(screen.getByRole("textbox", { name: "Comando" }), {
            target: { value: "che tempo fa?" },
        });
        fireEvent.click(screen.getByRole("button", { name: "INVIA" }));

        expect(await screen.findByText("Domani piove.")).toBeInTheDocument();
        expect(screen.queryByText(/istantaneo/)).not.toBeInTheDocument();
    });
});

describe("the app list in Settings", () => {
    beforeEach(() => chooseLanguage("en"));

    it("reads the stored list into rows and saves rows back as the JSON the backend reads", () => {
        expect(
            appRows('{"spotify": "spotify", "code": ["code", "--new-window", "my project"]}')
        ).toEqual([
            { name: "spotify", program: "spotify", args: "" },
            { name: "code", program: "code", args: '--new-window "my project"' },
        ]);
        expect(appRows("not json")).toEqual([]);
        expect(splitArgs('--a "b c" d')).toEqual(["--a", "b c", "d"]);

        const onSave = vi.fn();
        render(<AppListEditor value='{"spotify": "spotify"}' busy={false} onSave={onSave} />);

        fireEvent.click(screen.getByRole("button", { name: "Add an app" }));
        const names = screen.getAllByLabelText("Name you say");
        const programs = screen.getAllByLabelText("Program, path or link");
        fireEvent.change(names[1], { target: { value: "Code" } });
        fireEvent.change(programs[1], { target: { value: "code" } });
        fireEvent.change(screen.getAllByLabelText("Arguments (optional)")[1], {
            target: { value: '--new-window "my project"' },
        });
        fireEvent.click(screen.getByRole("button", { name: "Save apps" }));

        expect(onSave).toHaveBeenCalledWith(
            '{"spotify":"spotify","Code":["code","--new-window","my project"]}'
        );
    });

    it("refuses an incomplete row or a name used twice, and removes a row", () => {
        const onSave = vi.fn();
        render(<AppListEditor value='{"spotify": "spotify"}' busy={false} onSave={onSave} />);

        fireEvent.click(screen.getByRole("button", { name: "Add an app" }));
        fireEvent.click(screen.getByRole("button", { name: "Save apps" }));
        expect(screen.getByRole("alert")).toHaveTextContent(
            "Every row needs a name and a program."
        );

        fireEvent.change(screen.getAllByLabelText("Name you say")[1], {
            target: { value: "Spotify" },
        });
        fireEvent.change(screen.getAllByLabelText("Program, path or link")[1], {
            target: { value: "x" },
        });
        fireEvent.click(screen.getByRole("button", { name: "Save apps" }));
        expect(screen.getByRole("alert")).toHaveTextContent("Two apps have the same name.");
        expect(onSave).not.toHaveBeenCalled();

        fireEvent.click(screen.getAllByRole("button", { name: "Remove" })[1]);
        fireEvent.click(screen.getByRole("button", { name: "Save apps" }));
        expect(onSave).toHaveBeenCalledWith('{"spotify":"spotify"}');
    });
});

describe("finding the installed apps (ADR-093)", () => {
    beforeEach(() => chooseLanguage("en"));

    it("turns a menu name into a name the owner says", () => {
        expect(spokenName("Visual Studio Code")).toBe("visual studio code");
        expect(spokenName("Microsoft Edge (Beta)")).toBe("microsoft edge beta");
        expect(spokenName("Café Écrit™")).toBe("cafe ecrit");
        expect(spokenName("  -- Notes++ ")).toBe("notes++");
    });

    it("adds an installed app to the list with its shortcut, and looks again on request", async () => {
        const fetchMock = stubFetch({
            "GET /api/tools/installed-apps": () => ({
                status: 200,
                body: {
                    available: true,
                    apps: [
                        { name: "Spotify", target: "C:/Start Menu/Spotify.lnk" },
                        { name: "Visual Studio Code", target: "C:/Start Menu/Code.lnk" },
                    ],
                },
            }),
        });
        const onSave = vi.fn();
        render(<AppListEditor value='{"spotify": "spotify"}' busy={false} onSave={onSave} />);

        fireEvent.click(screen.getByRole("button", { name: "Find my apps" }));
        const list = await screen.findByRole("list", { name: "Installed apps" });
        // Already in the list: shown as added.
        expect(within(list).getByRole("button", { name: "Added" })).toBeDisabled();

        fireEvent.change(screen.getByLabelText("Search the installed apps"), {
            target: { value: "studio" },
        });
        expect(within(list).queryByText("Spotify")).not.toBeInTheDocument();
        fireEvent.click(within(list).getByRole("button", { name: "Add" }));
        fireEvent.click(screen.getByRole("button", { name: "Save apps" }));
        expect(onSave).toHaveBeenCalledWith(
            '{"spotify":"spotify","visual studio code":"C:/Start Menu/Code.lnk"}'
        );

        fireEvent.click(screen.getByRole("button", { name: "Look again" }));
        await screen.findByRole("list", { name: "Installed apps" });
        expect(String(fetchMock.mock.calls.at(-1)?.[0])).toContain("fresh=true");
    });

    it("says when ÆHub cannot see the computer's apps", async () => {
        stubFetch({
            "GET /api/tools/installed-apps": () => ({
                status: 200,
                body: { available: false, apps: [] },
            }),
        });
        render(<AppListEditor value="" busy={false} onSave={vi.fn()} />);

        fireEvent.click(screen.getByRole("button", { name: "Find my apps" }));
        expect(await screen.findByText(/runs in a container here/)).toBeInTheDocument();
    });
});
