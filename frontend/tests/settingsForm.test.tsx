/**
 * @file frontend/tests/settingsForm.test.tsx
 * @description Editing values, translating validation errors and displaying prices and secrets.
 */
import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import SettingsForm, { decimalPoint } from "@/components/control-plane/SettingsForm";
import { IssueList, PriceTable, SecretList } from "@/components/control-plane/SettingsPanels";
import { mergePrices, type SettingField } from "@/lib/api/settings";
import { chooseLanguage } from "@/lib/i18n";
import { issueText } from "@/lib/nucleo/models";

import { field, view } from "./settingsFixtures";

beforeEach(() => chooseLanguage("it"));

vi.mock("next/link", () => import("./TestLink"));

describe("SettingsForm", () => {
    it("saves only what changed and shows where each value comes from", () => {
        const onSave = vi.fn();
        render(
            <SettingsForm
                fields={[
                    field(),
                    field({
                        name: "AEHUB_MONTHLY_BUDGET",
                        label: "Monthly budget",
                        value: "30",
                        source: "environment",
                    }),
                ]}
                errors={{}}
                busy={false}
                onSave={onSave}
            />
        );

        expect(screen.getByText("predefinito")).toBeInTheDocument();
        expect(screen.getByText("da backend/.env")).toBeInTheDocument();

        const save = screen.getByRole("button", { name: "Salva" });
        expect(save).toBeDisabled();

        fireEvent.change(screen.getByLabelText("Costo massimo di una run (USD)"), {
            target: { value: "0.5" },
        });
        fireEvent.click(save);

        expect(onSave).toHaveBeenCalledWith({ AEHUB_RUN_MAX_COST: "0.5" });
    });

    it("resets a stored value, shows field errors and offers the choices", () => {
        const onSave = vi.fn();
        render(
            <SettingsForm
                fields={[
                    field({ value: "0.5", source: "database" }),
                    view().settings.find(
                        (entry) => entry.name === "AEHUB_FORCE_ROLE"
                    ) as SettingField,
                ]}
                errors={{ AEHUB_RUN_MAX_COST: "Enter a number." }}
                busy={false}
                onSave={onSave}
            />
        );

        expect(screen.getByText("Enter a number.")).toBeInTheDocument();
        expect(screen.getByLabelText("Costo massimo di una run (USD)")).toHaveAttribute(
            "aria-invalid",
            "true"
        );

        const role = screen.getByLabelText("Usa sempre lo stesso ruolo");
        expect(
            within(role).getByRole("option", { name: "per regole (consigliato)" })
        ).toBeInTheDocument();
        // The options in words; the value saved stays the role's id.
        expect(within(role).getByRole("option", { name: "Fast Worker" })).toHaveValue(
            "fast_worker"
        );
        fireEvent.change(role, { target: { value: "research" } });

        fireEvent.click(
            screen.getByRole("button", { name: "Ripristina Costo massimo di una run (USD)" })
        );
        expect(onSave).toHaveBeenCalledWith({ AEHUB_RUN_MAX_COST: null });

        fireEvent.click(screen.getByRole("button", { name: "Salva" }));
        expect(onSave).toHaveBeenLastCalledWith({ AEHUB_FORCE_ROLE: "research" });
    });
});

describe("a decimal comma (roadmap point 14)", () => {
    it("is sent as a point for numbers and shares, and left alone elsewhere", () => {
        expect(decimalPoint({ kind: "ratio" }, "0,9")).toBe("0.9");
        expect(decimalPoint({ kind: "number" }, " 2,5 ")).toBe("2.5");
        expect(decimalPoint({ kind: "number" }, "2.5")).toBe("2.5");
        expect(decimalPoint({ kind: "number" }, "1,2,3")).toBe("1,2,3");
        // A price pair is "input,output": its comma is the separator.
        expect(decimalPoint({ kind: "price_pair" }, "15,60")).toBe("15,60");
        expect(decimalPoint({ kind: "integer" }, "3,5")).toBe("3,5");
    });

    it("saves 0,9 typed on an Italian keyboard as 0.9", () => {
        const onSave = vi.fn();
        render(
            <SettingsForm
                fields={[
                    view().settings.find(
                        (entry) => entry.name === "AEHUB_BUDGET_WARNING_RATIO"
                    ) as SettingField,
                ]}
                errors={{}}
                busy={false}
                onSave={onSave}
            />
        );
        fireEvent.change(
            screen.getByLabelText("Avvisami quando ho speso questa parte del budget"),
            { target: { value: "0,9" } }
        );
        fireEvent.click(screen.getByRole("button", { name: "Salva" }));
        expect(onSave).toHaveBeenCalledWith({ AEHUB_BUDGET_WARNING_RATIO: "0.9" });
    });
});

describe("configuration issues in Italian", () => {
    it("builds the sentence from the code and its values", () => {
        expect(
            issueText({
                code: "voice_disabled",
                message: "Voice is off (AEHUB_VOICE=off).",
                params: {},
            })
        ).toBe("La voce è spenta (AEHUB_VOICE=off).");
        expect(
            issueText({
                code: "voice_disabled",
                message: "Voice needs piper.",
                params: { packages: "piper, faster_whisper" },
            })
        ).toBe("La voce ha bisogno di piper, faster_whisper: installa i requisiti del backend.");
        expect(
            issueText({
                code: "provider_key_missing",
                message: "The openai provider…",
                params: { provider: "openai", roles: "architect, critic", key: "OPENAI_API_KEY" },
            })
        ).toMatch(
            /^Il provider openai serve a architect, critic, ma manca la chiave OPENAI_API_KEY\./
        );
    });

    it("keeps the backend text for an unknown code or without values", () => {
        expect(issueText({ code: "something_new", message: "Something new.", params: {} })).toBe(
            "Something new."
        );
        expect(
            issueText({ code: "voice_disabled", message: "Voice is off (AEHUB_VOICE=off)." })
        ).toBe("Voice is off (AEHUB_VOICE=off).");
    });
});

describe("Settings panels", () => {
    it("lists blocking issues first", () => {
        render(
            <IssueList
                issues={[
                    {
                        code: "voice_disabled",
                        severity: "info",
                        message: "Voice input is off.",
                        setting: null,
                        params: {},
                    },
                    {
                        code: "routing_invalid",
                        severity: "error",
                        message: "Model roles are not valid: Critic equals Worker.",
                        setting: null,
                        params: { error: "Critic equals Worker." },
                    },
                ]}
            />
        );

        const items = screen.getAllByRole("listitem");
        expect(items[0]).toHaveTextContent("blocca le run");
        expect(items[0]).toHaveTextContent("Critic equals Worker.");
    });

    it("shows whether a key is set, never a value, and how to add one", () => {
        render(<SecretList secrets={view().secrets} />);

        const [openai, openrouter] = screen.getAllByRole("listitem");
        expect(openai).toHaveTextContent("OpenAI");
        expect(openai).toHaveTextContent("impostata");
        expect(openrouter).toHaveTextContent("mancante");
        expect(screen.getByText("python scripts/aehub.py setup")).toBeInTheDocument();
    });

    it("shows automatic prices and persists only manual overrides", () => {
        const onSave = vi.fn();
        render(
            <PriceTable
                models={[
                    {
                        model: "worker-model",
                        providers: ["openai"],
                        roles: ["triage"],
                        priced: false,
                    },
                    {
                        model: "anthropic/claude-sonnet-5.5",
                        providers: ["openrouter"],
                        roles: ["critic"],
                        priced: true,
                        catalog_price: { input: 3, output: 15 },
                    },
                ]}
                pricesJson={JSON.stringify({ "old-model": { input: 1, output: 2 } })}
                busy={false}
                onSave={onSave}
            />
        );

        fireEvent.change(screen.getByLabelText("Prezzo input di worker-model"), {
            target: { value: "1.25" },
        });
        fireEvent.change(screen.getByLabelText("Prezzo output di worker-model"), {
            target: { value: "10" },
        });
        const automatic = screen.getByLabelText("Prezzo output di anthropic/claude-sonnet-5.5");
        expect(automatic).toHaveAttribute("placeholder", "15");
        expect(automatic).toHaveValue("");
        fireEvent.click(screen.getByRole("button", { name: "Salva i prezzi" }));

        const rows = onSave.mock.calls[0][0];
        expect(
            JSON.parse(mergePrices(JSON.stringify({ "old-model": { input: 1, output: 2 } }), rows))
        ).toEqual({
            "old-model": { input: 1, output: 2 },
            "worker-model": { input: 1.25, output: 10 },
        });
        // Empty rows add nothing.
        expect(mergePrices("", { x: { input: "", output: "" } })).toBe("{}");
        expect(mergePrices('{"x":{"input":1,"output":2}}', { x: { input: "", output: "" } })).toBe(
            "{}"
        );
    });
});
