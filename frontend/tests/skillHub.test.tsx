/**
 * @file frontend/tests/skillHub.test.tsx
 * @description The skill and plugin browser of the SKILL page (ADR-110):
 * a source's plugins and the search, a plugin's skills and what is left out
 * before installing, the install window (progress, result, cancel, retry),
 * uninstall in the app's own dialog, a source added, a source that cannot
 * be read.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import InstallDialog from "@/components/control-plane/skills/InstallDialog";
import SkillBrowser from "@/components/control-plane/skills/SkillBrowser";
import type { Schemas } from "@/lib/api/types";
import { chooseLanguage } from "@/lib/i18n";

import { stubFetch } from "./helpers";

type Source = Schemas["HubSource"];
type Detail = Schemas["HubPluginDetail"];
type Job = Schemas["InstallJob"];

const SOURCES = ["anthropics/skills", "anthropics/claude-plugins-official"];

function source(installed = 0, repo = "anthropics/skills"): Source {
    return {
        repo,
        title: "anthropic-agent-skills",
        description: "Example skills",
        marketplace: true,
        sources: SOURCES,
        plugins: [
            {
                name: "document-skills",
                description: "Excel, Word, PowerPoint and PDF",
                category: null,
                available: true,
                origin: "anthropics/skills",
                listed_skills: 2,
                installed,
            },
            {
                name: "gitlab-thing",
                description: "Lives on GitLab",
                category: "dev",
                available: false,
                origin: "https://gitlab.com/x/y.git",
                listed_skills: null,
                installed: 0,
            },
        ],
    };
}

function detail(installed = false): Detail {
    return {
        ...source(installed ? 2 : 0).plugins[0],
        skills: [
            {
                folder: "pdf",
                path: "skills/pdf/SKILL.md",
                name: "pdf",
                description: "Fill PDF forms.",
                warnings: [],
                chars: 12000,
                error: null,
                installed,
            },
            {
                folder: "xlsx",
                path: "skills/xlsx/SKILL.md",
                name: "xlsx",
                description: "Spreadsheets.",
                warnings: ["download_and_run"],
                chars: 800,
                error: null,
                installed,
            },
        ],
        left_out: { commands: 2, agents: 0, hooks: true, mcp_servers: false, bundled_files: 3 },
        truncated: false,
    };
}

function job(extra: Partial<Job>): Job {
    return {
        state: "running",
        id: "j1",
        repo: "anthropics/skills",
        plugin: "document-skills",
        total: 2,
        done: 0,
        bytes: 0,
        current: null,
        imported: [],
        unchanged: [],
        failed: [],
        error: null,
        started_at: 1,
        finished_at: null,
        ...extra,
    };
}

beforeEach(() => {
    chooseLanguage("it");
    vi.restoreAllMocks();
});

afterEach(() => {
    vi.useRealTimers();
});

describe("Sfoglia skill e plugin", () => {
    it("lists a source's plugins, searches them, and shows a plugin before installing", async () => {
        stubFetch({
            "GET /api/skill-hub": () => ({ body: source() }),
            "GET /api/skill-hub/plugin": (url) => {
                expect(url.searchParams.get("name")).toBe("document-skills");
                return { body: detail() };
            },
        });
        render(<SkillBrowser onChanged={() => undefined} />);

        expect(await screen.findByText("2 plugin")).toBeInTheDocument();
        // Not on GitHub: listed, not openable.
        expect(screen.getByRole("button", { name: "Dettagli di gitlab-thing" })).toBeDisabled();
        expect(
            within(screen.getByRole("button", { name: "Dettagli di gitlab-thing" })).getByText(
                "non su GitHub"
            )
        ).toBeInTheDocument();

        fireEvent.change(screen.getByLabelText("Cerca plugin"), { target: { value: "excel" } });
        expect(screen.getByText("1 di 2 plugin")).toBeInTheDocument();
        expect(
            screen.queryByRole("button", { name: "Dettagli di gitlab-thing" })
        ).not.toBeInTheDocument();

        fireEvent.click(screen.getByRole("button", { name: "Dettagli di document-skills" }));
        const card = await screen.findByRole("region", { name: "Dettagli di document-skills" });
        expect(within(card).getByText("Fill PDF forms.")).toBeInTheDocument();
        expect(within(card).getByText("12.000 caratteri")).toBeInTheDocument();
        expect(within(card).getByText("da controllare")).toBeInTheDocument();
        const leftOut = within(card).getByRole("list", {
            name: "Restano fuori: ÆHub non esegue mai il codice di un plugin",
        });
        expect(within(leftOut).getByText("2 comandi")).toBeInTheDocument();
        expect(within(leftOut).getByText("hook (codice eseguito su eventi)")).toBeInTheDocument();
        expect(within(leftOut).getByText(/3 file allegati/)).toBeInTheDocument();
        expect(within(card).queryByRole("button", { name: "Disinstalla" })).not.toBeInTheDocument();
    });

    it("installs with progress, says the result, and refreshes the list", async () => {
        let polls = 0;
        const changed = vi.fn();
        stubFetch({
            "GET /api/skill-hub": () => ({ body: source(polls > 1 ? 2 : 0) }),
            "GET /api/skill-hub/plugin": () => ({ body: detail(polls > 1) }),
            "POST /api/skill-hub/install": () => ({ body: job({}) }),
            "GET /api/skill-hub/install": () => {
                polls += 1;
                return {
                    body:
                        polls === 1
                            ? job({ done: 1, bytes: 2048, current: "skills/xlsx/SKILL.md" })
                            : job({
                                  state: "done",
                                  done: 2,
                                  bytes: 4096,
                                  imported: ["pdf", "xlsx"],
                                  finished_at: 2,
                              }),
                };
            },
        });
        render(<SkillBrowser onChanged={changed} />);
        fireEvent.click(await screen.findByRole("button", { name: "Dettagli di document-skills" }));
        const card = await screen.findByRole("region", { name: "Dettagli di document-skills" });
        fireEvent.click(within(card).getByRole("button", { name: "Installa" }));

        const dialog = await screen.findByRole("dialog", { name: "Installa document-skills" });
        expect(
            within(dialog).getByText(/2 skill da anthropics\/skills, installate spente/)
        ).toBeInTheDocument();
        expect(
            await within(dialog).findByText("1 di 2 file · 2,0 KB", {}, { timeout: 3000 })
        ).toBeInTheDocument();
        expect(within(dialog).getByText("skills/xlsx/SKILL.md")).toBeInTheDocument();
        // While it runs: only Cancel.
        expect(within(dialog).getByRole("button", { name: "Annulla" })).toBeInTheDocument();
        expect(within(dialog).queryByRole("button", { name: "Chiudi" })).not.toBeInTheDocument();

        expect(
            await within(dialog).findByText("Installato.", {}, { timeout: 3000 })
        ).toBeInTheDocument();
        expect(within(dialog).getByText("Nuove o cambiate, spente: pdf, xlsx")).toBeInTheDocument();
        expect(within(dialog).queryByRole("button", { name: "Riprova" })).not.toBeInTheDocument();
        await waitFor(() => expect(changed).toHaveBeenCalled());

        fireEvent.click(within(dialog).getByRole("button", { name: "Chiudi" }));
        expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
        expect((await screen.findAllByText("2 installate")).length).toBeGreaterThan(0);
    });

    it("reports an install that finishes in the initial response", async () => {
        const completed = job({ state: "done", done: 2, imported: ["pdf", "xlsx"] });
        const finished = vi.fn();
        stubFetch({ "POST /api/skill-hub/install": () => ({ body: completed }) });
        render(
            <InstallDialog
                repo="anthropics/skills"
                plugin="document-skills"
                skills={2}
                onFinished={finished}
                onClose={vi.fn()}
            />
        );
        await waitFor(() => expect(finished).toHaveBeenCalledWith(completed));
        expect(finished).toHaveBeenCalledTimes(1);
    });

    it("cancels an install and retries one that failed", async () => {
        let started = 0;
        const fetchMock = stubFetch({
            "GET /api/skill-hub": () => ({ body: source() }),
            "GET /api/skill-hub/plugin": () => ({ body: detail() }),
            "POST /api/skill-hub/install": () => {
                started += 1;
                return started === 1
                    ? { body: job({}) }
                    : {
                          body: job({
                              state: "partial",
                              imported: ["pdf"],
                              failed: [
                                  { path: "skills/xlsx/SKILL.md", reason: "GitHub answered 500." },
                              ],
                              error: "1 of 2 skills could not be read.",
                          }),
                      };
            },
            "GET /api/skill-hub/install": () => ({
                body: job({ done: 1, bytes: 100 }),
            }),
            "DELETE /api/skill-hub/install": () => ({
                body: job({ state: "cancelled" }),
            }),
        });
        render(<SkillBrowser onChanged={() => undefined} />);
        fireEvent.click(await screen.findByRole("button", { name: "Dettagli di document-skills" }));
        fireEvent.click(await screen.findByRole("button", { name: "Installa" }));
        const dialog = await screen.findByRole("dialog");

        fireEvent.click(await within(dialog).findByRole("button", { name: "Annulla" }));
        expect(
            await within(dialog).findByText("Annullato: non è stato installato niente.")
        ).toBeInTheDocument();
        expect(fetchMock.mock.calls.some(([, init]) => init?.method === "DELETE")).toBe(true);

        fireEvent.click(within(dialog).getByRole("button", { name: "Riprova" }));
        expect(await within(dialog).findByText("Installato in parte.")).toBeInTheDocument();
        const failed = within(dialog).getByRole("list", { name: "Non installate" });
        expect(within(failed).getByText("GitHub answered 500.")).toBeInTheDocument();
        expect(within(dialog).getByRole("alert")).toHaveTextContent(
            "1 of 2 skills could not be read."
        );
        expect(within(dialog).getByRole("button", { name: "Riprova" })).toBeInTheDocument();
    });

    it("uninstalls after asking in the app's own dialog", async () => {
        let removed = false;
        stubFetch({
            "GET /api/skill-hub": () => ({ body: source(removed ? 0 : 2) }),
            "GET /api/skill-hub/plugin": () => ({ body: detail(!removed) }),
            "DELETE /api/skill-hub/plugin": (url) => {
                expect(url.searchParams.get("repo")).toBe("anthropics/skills");
                removed = true;
                return { body: { removed: ["pdf", "xlsx"] } };
            },
        });
        const confirm = vi.spyOn(window, "confirm");
        render(<SkillBrowser onChanged={() => undefined} />);
        fireEvent.click(await screen.findByRole("button", { name: "Dettagli di document-skills" }));
        fireEvent.click(await screen.findByRole("button", { name: "Disinstalla" }));

        const ask = await screen.findByRole("dialog", { name: "Disinstallare document-skills?" });
        expect(within(ask).getByText(/Le sue 2 skill vengono rimosse/)).toBeInTheDocument();
        fireEvent.click(within(ask).getByRole("button", { name: "Disinstalla" }));
        expect(await screen.findByText("Rimosse: pdf, xlsx.")).toBeInTheDocument();
        expect(confirm).not.toHaveBeenCalled();
    });

    it("adds a source as owner/name and reads it", async () => {
        const fetchMock = stubFetch({
            "GET /api/skill-hub": (url) => ({
                body: source(0, url.searchParams.get("repo") ?? "anthropics/skills"),
            }),
            "PUT /api/settings": () => ({ body: { ready: true, issues: [] } }),
        });
        render(<SkillBrowser onChanged={() => undefined} />);
        const field = await screen.findByLabelText("Aggiungi un repository GitHub");
        fireEvent.change(field, { target: { value: "not a repo" } });
        expect(
            screen.getByText("Scrivi un repository GitHub come proprietario/nome.")
        ).toBeInTheDocument();
        expect(screen.getByRole("button", { name: "Aggiungi" })).toBeDisabled();

        fireEvent.change(field, { target: { value: "me/my-skills" } });
        await act(async () => {
            fireEvent.click(screen.getByRole("button", { name: "Aggiungi" }));
        });
        expect(await screen.findByText("me/my-skills aggiunto alle fonti.")).toBeInTheDocument();
        const put = fetchMock.mock.calls.find(([, init]) => init?.method === "PUT");
        expect(JSON.parse(String(put?.[1]?.body))).toEqual({
            values: { AEHUB_SKILL_SOURCES: "me/my-skills" },
        });
    });

    it("says when a source cannot be read", async () => {
        stubFetch({
            "GET /api/skill-hub": () => ({
                status: 502,
                body: { detail: "GitHub's limit for reads without an account was reached" },
            }),
        });
        render(<SkillBrowser onChanged={() => undefined} />);
        expect(await screen.findByText(/Non riesco a leggere la fonte/)).toBeInTheDocument();
        expect(screen.getByText(/limit for reads without an account/)).toBeInTheDocument();
    });
});
