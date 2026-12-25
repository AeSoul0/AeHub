/**
 * @file frontend/tests/settings.test.tsx
 * @description Settings page, key management, API failures and first-run setup.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import SettingsPage from "@/app/control-plane/settings/page";
import SetupPage from "@/app/control-plane/setup/page";
import { ApiError, putJson } from "@/lib/api/client";
import { chooseLanguage } from "@/lib/i18n";

import { stubFetch } from "./helpers";
import { view, CATALOG, routingIssue } from "./settingsFixtures";

beforeEach(() => chooseLanguage("it"));

vi.mock("next/link", () => import("./TestLink"));

describe("SettingsPage", () => {
    it("shows every section and saves an engine setting", async () => {
        let current = view({
            onboarding: { completed: true, completed_at: "2026-10-26T10:00:00Z" },
        });
        const fetch = stubFetch({
            ...CATALOG,
            "GET /api/settings": () => ({ body: current }),
            "PUT /api/settings": () => {
                current = view({
                    onboarding: { completed: true, completed_at: "2026-10-26T10:00:00Z" },
                    settings: current.settings.map((entry) =>
                        entry.name === "AEHUB_BREAKER_THRESHOLD"
                            ? { ...entry, value: "2", source: "database" }
                            : entry
                    ),
                });
                return { body: current };
            },
        });

        render(<SettingsPage />);

        expect(await screen.findByText("IMPOSTAZIONI")).toBeInTheDocument();
        for (const title of [
            "Chiavi dei servizi AI",
            "Quale modello fa cosa",
            "Come risponde Aurora",
            "Spesa",
            "Prezzi dei modelli",
            "Allegati dei messaggi",
            "Messaggi scritti mentre Aurora lavora",
            "Cartella di lavoro",
        ]) {
            expect(screen.getByRole("heading", { name: title })).toBeInTheDocument();
        }
        expect(screen.getByRole("region", { name: "Fast Worker" })).toBeInTheDocument();

        // The everyday settings in their sections, the technical ones under Avanzate.
        const answers = screen.getByRole("region", { name: "Come risponde Aurora" });
        expect(within(answers).getByLabelText("Quanto ragionano i modelli")).toBeInTheDocument();
        expect(within(answers).getByLabelText("Risposte brevi e dirette")).toHaveDisplayValue(
            "attivo"
        );
        const spending = screen.getByRole("region", { name: "Spesa" });
        expect(within(spending).getByLabelText("Budget mensile (USD)")).toBeInTheDocument();
        expect(
            within(spending).queryByLabelText("Tempo massimo di lavoro di una run (secondi)")
        ).not.toBeInTheDocument();
        const advanced = screen.getByText("AVANZATE").closest("details") as HTMLElement;
        expect(advanced).not.toHaveAttribute("open");
        expect(
            within(advanced).getByLabelText("Tempo massimo di lavoro di una run (secondi)")
        ).toBeInTheDocument();

        const failing = within(advanced).getByRole("region", { name: "Modelli che sbagliano" });
        fireEvent.change(
            within(failing).getByLabelText("Errori di fila prima di provare il modello successivo"),
            { target: { value: "2" } }
        );
        fireEvent.click(within(failing).getByRole("button", { name: "Salva" }));

        expect(
            await screen.findByText("Salvato: la prossima run usa queste impostazioni.")
        ).toBeInTheDocument();
        const put = fetch.mock.calls.find(([, init]) => init?.method === "PUT");
        expect(JSON.parse(String(put?.[1]?.body))).toEqual({
            values: { AEHUB_BREAKER_THRESHOLD: "2" },
        });
    });
});

describe("Keys with the Windows launcher (Z5, ADR-059)", () => {
    it("offers the key form when the backend keeps keys in its encrypted vault", async () => {
        stubFetch({
            ...CATALOG,
            "GET /api/settings": () => ({
                body: view({
                    onboarding: { completed: true, completed_at: "2026-10-26T10:00:00Z" },
                }),
            }),
            "GET /api/desktop": () => ({ body: { desktop: false, keyring: true } }),
        });

        render(<SettingsPage />);

        expect(await screen.findByRole("form", { name: "Aggiungi chiavi" })).toBeInTheDocument();
        expect(screen.getByText(/Le chiavi restano al sicuro/)).toBeInTheDocument();
    });
});

describe("Settings API errors", () => {
    it("carries the per-field errors of a refused save", async () => {
        stubFetch({
            "PUT /api/settings": () => ({
                status: 422,
                body: {
                    detail: {
                        message: "Settings not saved.",
                        errors: { AEHUB_MONTHLY_BUDGET: "Enter a number." },
                    },
                },
            }),
        });

        const error = (await putJson("/api/settings", { values: {} }).catch(
            (err: unknown) => err
        )) as ApiError;

        expect(error).toBeInstanceOf(ApiError);
        expect(error.status).toBe(422);
        expect(error.message).toBe("Settings not saved.");
        expect(error.errors).toEqual({ AEHUB_MONTHLY_BUDGET: "Enter a number." });
    });
});

describe("First-run setup", () => {
    it("walks to the check, refuses while runs are blocked, then finishes", async () => {
        let current = view({
            ready: false,
            issues: [routingIssue()],
        });

        const fetch = stubFetch({
            ...CATALOG,
            "GET /api/settings": () => ({ body: current }),
            "PUT /api/settings": () => {
                current = view();
                return { body: current };
            },
            "POST /api/settings/onboarding": () => {
                current = view({
                    onboarding: { completed: true, completed_at: "2026-10-23T15:00:00Z" },
                });
                return { body: current };
            },
        });

        render(<SetupPage />);

        expect(await screen.findByText("PRIMO AVVIO")).toBeInTheDocument();
        expect(
            screen.getAllByRole("button", { name: /^\d\. / }).map((step) => step.textContent)
        ).toEqual(["1. Modello", "2. Cartelle", "3. Voce e controllo"]);
        expect(screen.getAllByText("OpenAI").length).toBeGreaterThan(0);

        // 1. The model: the Critic is set, the API accepts it, the wizard moves on.
        fireEvent.change(await screen.findByLabelText("Critic predefinito"), {
            target: { value: "critic-model" },
        });
        fireEvent.click(screen.getByRole("button", { name: "Salva e continua" }));

        // 2. The folders: a relative path is refused, a full one is saved.
        const folder = await screen.findByLabelText(
            "Un'altra cartella per gli agenti (facoltativa)"
        );
        const put = fetch.mock.calls.filter(([, init]) => init?.method === "PUT");
        expect(JSON.parse(String(put[0]?.[1]?.body))).toEqual({
            values: { AEHUB_CHECKER_MODEL: "critic-model" },
        });
        fireEvent.change(folder, { target: { value: "Documenti" } });
        expect(screen.getByRole("alert")).toHaveTextContent("percorso completo");
        expect(screen.getByRole("button", { name: "Salva e continua" })).toBeDisabled();
        fireEvent.change(folder, { target: { value: "/home/me/Documenti" } });
        fireEvent.click(screen.getByRole("button", { name: "Salva e continua" }));

        // 3. The voice and the check.
        const off = await screen.findByRole("radio", { name: "Spenta" });
        const puts = () => fetch.mock.calls.filter(([, init]) => init?.method === "PUT");
        expect(JSON.parse(String(puts()[1]?.[1]?.body))).toEqual({
            values: { AEHUB_AGENT_FOLDERS: JSON.stringify(["/home/me/Documenti"]) },
        });
        fireEvent.click(off);
        await waitFor(() => expect(puts()).toHaveLength(3));
        expect(JSON.parse(String(puts()[2]?.[1]?.body))).toEqual({
            values: { AEHUB_VOICE: "off" },
        });

        const finish = screen.getByRole("button", { name: "Finisci il primo avvio" });
        await waitFor(() => expect(finish).toBeEnabled());
        fireEvent.click(finish);

        expect(await screen.findByText("PRIMO AVVIO COMPLETATO")).toBeInTheDocument();
        expect(screen.getByRole("link", { name: "Apri il Nucleo" })).toHaveAttribute("href", "/");
    });

    // The warning follows the engine's check, not the OpenAI and OpenRouter keys alone.
    const NO_KEY = /Manca ancora una chiave di un provider di modelli/;
    const noKeys = (secrets: ReturnType<typeof view>["secrets"]) =>
        secrets.map((secret) => ({ ...secret, configured: false }));

    it("says nothing about keys when the roles use local models (Ollama, a codespace)", async () => {
        const base = view();
        stubFetch({
            ...CATALOG,
            "GET /api/settings": () => ({
                body: view({ secrets: noKeys(base.secrets), issues: [], ready: true }),
            }),
        });

        render(<SetupPage />);

        expect(await screen.findByText("PRIMO AVVIO")).toBeInTheDocument();
        expect(screen.queryByText(NO_KEY)).not.toBeInTheDocument();
    });

    it("says nothing when only another provider's key is set and the roles use it", async () => {
        const base = view();
        stubFetch({
            ...CATALOG,
            "GET /api/settings": () => ({
                body: view({
                    secrets: [
                        ...noKeys(base.secrets),
                        {
                            name: "ANTHROPIC_API_KEY",
                            label: "Anthropic API key",
                            used_for: "models with the anthropic provider",
                            configured: true,
                        },
                    ],
                    issues: [],
                    ready: true,
                }),
            }),
        });

        render(<SetupPage />);

        expect(await screen.findByText("PRIMO AVVIO")).toBeInTheDocument();
        expect(screen.queryByText(NO_KEY)).not.toBeInTheDocument();
    });

    it("warns when the provider of the roles has no key, even with OpenAI's set", async () => {
        stubFetch({
            ...CATALOG,
            "GET /api/settings": () => ({
                body: view({
                    ready: false,
                    issues: [
                        {
                            code: "provider_key_missing",
                            severity: "error",
                            message: "GROQ_API_KEY is not set.",
                            setting: null,
                            params: { provider: "groq", roles: "triage", key: "GROQ_API_KEY" },
                        },
                    ],
                }),
            }),
        });

        render(<SetupPage />);

        expect(await screen.findByText(NO_KEY)).toBeInTheDocument();
    });

    it("leaves other blocking issues to the check, not to the key warning", async () => {
        stubFetch({
            ...CATALOG,
            "GET /api/settings": () => ({
                body: view({ ready: false, issues: [routingIssue()] }),
            }),
        });

        render(<SetupPage />);

        expect(await screen.findByText("PRIMO AVVIO")).toBeInTheDocument();
        expect(screen.queryByText(NO_KEY)).not.toBeInTheDocument();
    });

    it("keeps Finish disabled while an error blocks runs", async () => {
        stubFetch({
            ...CATALOG,
            "GET /api/settings": () => ({
                body: view({
                    ready: false,
                    issues: [
                        {
                            code: "provider_key_missing",
                            severity: "error",
                            message: "OPENAI_API_KEY is not set.",
                            setting: null,
                            params: {
                                provider: "openai",
                                roles: "architect",
                                key: "OPENAI_API_KEY",
                            },
                        },
                    ],
                }),
            }),
        });

        render(<SetupPage />);

        fireEvent.click(await screen.findByRole("button", { name: "3. Voce e controllo" }));
        expect(screen.getByRole("button", { name: "Finisci il primo avvio" })).toBeDisabled();
        expect(screen.getByText(/manca la chiave OPENAI_API_KEY/)).toBeInTheDocument();
    });
});
