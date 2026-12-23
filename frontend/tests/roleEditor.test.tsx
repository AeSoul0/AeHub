/**
 * @file frontend/tests/roleEditor.test.tsx
 * @description Editing fallback chains and detecting conflicts between roles.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import RoleEditor from "@/components/control-plane/RoleEditor";
import type { RoleName } from "@/lib/api/settings";
import { chooseLanguage } from "@/lib/i18n";
import {
    criticConflicts,
    emptyRoles,
    parseTarget,
    rolesJson,
    type Chains,
} from "@/lib/nucleo/models";

import { stubFetch } from "./helpers";
import { DEFAULT_ROLES, view, CATALOG } from "./settingsFixtures";

beforeEach(() => chooseLanguage("it"));

vi.mock("next/link", () => import("./TestLink"));

describe("role chains", () => {
    const chains = (overrides: Partial<Record<RoleName, string[]>> = {}): Chains =>
        Object.fromEntries(
            Object.entries({
                ...Object.fromEntries(Object.entries(DEFAULT_ROLES).map(([r, v]) => [r, v.chain])),
                ...overrides,
            }).map(([role, labels]) => [role, (labels as string[]).map(parseTarget)])
        ) as Chains;

    it("writes only the custom roles and finds a Critic shared with a worker", () => {
        const custom = {
            architect: false,
            research: false,
            critic: true,
            fast_worker: false,
            triage: true,
        };
        const current = chains({
            critic: ["openrouter:anthropic/claude-sonnet-5.5"],
            triage: ["local:llama3.3", "openai:gpt-5.5-mini"],
        });

        expect(JSON.parse(rolesJson(current, custom))).toEqual({
            critic: ["openrouter:anthropic/claude-sonnet-5.5"],
            triage: ["local:llama3.3", "openai:gpt-5.5-mini"],
        });
        expect(rolesJson(current, { ...custom, critic: false, triage: false })).toBe("");
        expect(criticConflicts(current)).toEqual([]);

        const clash = chains({ critic: ["openrouter:gpt-5.5"] });
        expect(criticConflicts(clash).map((entry) => entry.role)).toEqual([
            "architect",
            "research",
            "fast_worker",
            "triage",
        ]);
        expect(emptyRoles(chains({ triage: [] }), { ...custom })).toEqual(["triage"]);
        expect(parseTarget("openrouter:meta/llama:free")).toEqual({
            provider: "openrouter",
            model: "meta/llama:free",
        });
    });
});

describe("RoleEditor", () => {
    it("customises the Critic, refuses a shared model, saves the chain", async () => {
        stubFetch(CATALOG);
        const onSave = vi.fn();
        render(<RoleEditor view={view()} busy={false} onSave={onSave} />);

        const critic = screen.getByRole("region", { name: "Critic · supervisore" });
        expect(within(critic).getByText("predefinito")).toBeInTheDocument();
        expect(within(critic).getByLabelText("Modello 1 di Critic · supervisore")).toBeDisabled();
        expect(screen.getByRole("button", { name: "Salva i modelli" })).toBeDisabled();

        fireEvent.click(within(critic).getByRole("button", { name: "Personalizza" }));
        const model = within(critic).getByLabelText("Modello 1 di Critic · supervisore");
        fireEvent.change(model, { target: { value: "gpt-5.5" } });

        expect(screen.getByRole("alert")).toHaveTextContent("gpt-5.5 è anche in Architect");
        expect(screen.getByRole("button", { name: "Salva i modelli" })).toBeDisabled();

        fireEvent.change(within(critic).getByLabelText("Provider 1 di Critic · supervisore"), {
            target: { value: "openrouter" },
        });
        fireEvent.change(model, { target: { value: "anthropic/claude-sonnet-5.5" } });
        fireEvent.click(within(critic).getByRole("button", { name: "+ modello di riserva" }));
        // A fallback starts on the provider of the row above.
        const provider2 = within(critic).getByLabelText("Provider 2 di Critic · supervisore");
        expect(provider2).toHaveValue("openrouter");
        fireEvent.change(provider2, { target: { value: "openai" } });
        fireEvent.change(within(critic).getByLabelText("Modello 2 di Critic · supervisore"), {
            target: { value: "gpt-5.5-critic" },
        });
        fireEvent.click(within(critic).getByRole("button", { name: "Sposta su gpt-5.5-critic" }));

        expect(within(critic).getByText("Manca la chiave di OpenRouter.")).toBeInTheDocument();
        // The OpenRouter field suggests OpenRouter's models, in the app's own list.
        const openrouter = within(critic).getByLabelText("Modello 2 di Critic · supervisore");
        expect(openrouter).toHaveValue("anthropic/claude-sonnet-5.5");
        await waitFor(() => {
            fireEvent.keyDown(openrouter, { key: "Escape" });
            fireEvent.keyDown(openrouter, { key: "ArrowDown" });
            const list = screen.getByRole("listbox", { name: "Modello 2 di Critic · supervisore" });
            expect(
                within(list).getByRole("option", { name: /anthropic\/claude-sonnet-5\.5/ })
            ).toBeInTheDocument();
        });
        fireEvent.keyDown(openrouter, { key: "Escape" });

        fireEvent.click(screen.getByRole("button", { name: "Salva i modelli" }));
        expect(onSave).toHaveBeenCalledWith({
            AEHUB_MODEL_ROLES: JSON.stringify({
                critic: ["openai:gpt-5.5-critic", "openrouter:anthropic/claude-sonnet-5.5"],
            }),
        });
    });

    it("goes back to the default by saving no routing", () => {
        stubFetch(CATALOG);
        const onSave = vi.fn();
        const custom = view({
            roles: { ...DEFAULT_ROLES, triage: { chain: ["local:llama3.3"], custom: true } },
            settings: view().settings.map((entry) =>
                entry.name === "AEHUB_MODEL_ROLES"
                    ? { ...entry, value: '{"triage": ["local:llama3.3"]}', source: "database" }
                    : entry
            ),
        });
        render(<RoleEditor view={custom} busy={false} onSave={onSave} />);

        const triage = screen.getByRole("region", { name: "Triage" });
        expect(within(triage).getByText("personalizzato")).toBeInTheDocument();
        fireEvent.click(within(triage).getByRole("button", { name: "torna al predefinito" }));
        fireEvent.click(screen.getByRole("button", { name: "Salva i modelli" }));

        expect(onSave).toHaveBeenCalledWith({ AEHUB_MODEL_ROLES: null });
    });

    it("offers Groq, Anthropic and Gemini only once their key is set", () => {
        stubFetch({
            ...CATALOG,
            "GET /api/settings/provider-models/groq": () => ({
                body: { provider: "groq", models: [] },
            }),
        });
        const providers = {
            ...view().providers,
            groq: { key: true, needs_key: true },
            anthropic: { key: false, needs_key: true },
            google: { key: false, needs_key: true },
        };
        render(<RoleEditor view={view({ providers })} busy={false} onSave={vi.fn()} />);

        const critic = screen.getByRole("region", { name: "Critic · supervisore" });
        fireEvent.click(within(critic).getByRole("button", { name: "Personalizza" }));
        const options = within(within(critic).getByLabelText("Provider 1 di Critic · supervisore"))
            .getAllByRole("option")
            .map((option) => option.textContent);

        // The menu groups its providers (keys first, the local server last);
        // the options read in that order.
        expect(options).toEqual(["OpenAI", "OpenRouter", "Groq", "Server locale"]);
    });

    it("keeps a newer provider a saved chain already uses", () => {
        stubFetch(CATALOG);
        const custom = view({
            roles: {
                ...DEFAULT_ROLES,
                triage: { chain: ["anthropic:claude-haiku"], custom: true },
            },
        });
        render(<RoleEditor view={custom} busy={false} onSave={vi.fn()} />);

        expect(screen.getByLabelText("Provider 1 di Triage")).toHaveValue("anthropic");
    });
});
