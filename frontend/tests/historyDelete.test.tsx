/**
 * @file frontend/tests/historyDelete.test.tsx
 * @description Deleting the chat history in the Nucleo's HISTORY tab: one
 * conversation or all of them, each after a question in the app's own
 * dialog; Cancel deletes nothing; a refusal (a command still running) is
 * shown and the list stays; while commands run nothing can be deleted; the
 * own session ("") is deleted through "_"; the button to clear everything is
 * not offered for an empty list or a search.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import HistoryPanel from "@/components/nucleo/HistoryPanel";
import type { Schemas } from "@/lib/api/types";
import { chooseLanguage } from "@/lib/i18n";

type Summary = Schemas["ConversationSummary"];

function item(id: string, title: string): Summary {
    return { id, title, turns: 2, started_at: null, updated_at: null, match: null };
}

function json(body: unknown, status = 200): Response {
    return new Response(JSON.stringify(body), {
        status,
        headers: { "Content-Type": "application/json" },
    });
}

/** A server with these conversations; DELETE answers with `refuse` when given. */
function server(start: Summary[], refuse?: { status: number; detail: string }) {
    let list = [...start];
    const deleted: string[] = [];
    const mock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input));
        const method = init?.method ?? "GET";
        if (method === "GET" && url.pathname === "/api/conversations") {
            const q = url.searchParams.get("q") ?? "";
            const found = list.filter((entry) => entry.title.includes(q));
            return json({ conversations: found, total: found.length });
        }
        if (method === "DELETE" && url.pathname.startsWith("/api/conversations")) {
            deleted.push(url.pathname);
            if (refuse) {
                return json({ detail: refuse.detail }, refuse.status);
            }
            if (url.pathname === "/api/conversations") {
                const count = list.length;
                list = [];
                return json({ conversations: count, runs: count * 2 });
            }
            const id = decodeURIComponent(url.pathname.split("/").pop() ?? "");
            list = list.filter((entry) => (entry.id || "_") !== id);
            return json({ conversations: 1, runs: 2 });
        }
        throw new Error(`Unexpected request: ${method} ${url.pathname}`);
    });
    vi.stubGlobal("fetch", mock);
    return deleted;
}

function panel(props: Partial<Parameters<typeof HistoryPanel>[0]> = {}) {
    const onDeleted = vi.fn();
    render(
        <HistoryPanel
            current="c-1"
            busy={false}
            onOpen={vi.fn()}
            onNew={vi.fn()}
            onDeleted={onDeleted}
            {...props}
        />
    );
    return onDeleted;
}

beforeEach(() => {
    chooseLanguage("it");
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
});

describe("Cancellare la cronologia della chat", () => {
    it("deletes one conversation after asking, and tells the Nucleo which", async () => {
        const deleted = server([item("c-1", "Mele"), item("c-2", "Pere")]);
        const onDeleted = panel();
        await screen.findByText("Pere");

        fireEvent.click(screen.getByRole("button", { name: "Elimina la conversazione: Pere" }));
        const dialog = screen.getByRole("dialog", { name: "Eliminare questa conversazione?" });
        expect(dialog).toHaveTextContent("«Pere»");
        fireEvent.click(within(dialog).getByRole("button", { name: "Elimina" }));

        await screen.findByText("Conversazione eliminata.");
        expect(deleted).toEqual(["/api/conversations/c-2"]);
        expect(onDeleted).toHaveBeenCalledWith("c-2");
        await waitFor(() => expect(screen.queryByText("Pere")).toBeNull());
        expect(screen.getByText("Mele")).toBeInTheDocument();
    });

    it("Cancel deletes nothing", async () => {
        const deleted = server([item("c-1", "Mele")]);
        const onDeleted = panel();
        await screen.findByText("Mele");
        fireEvent.click(screen.getByRole("button", { name: "Cancella cronologia" }));
        fireEvent.click(screen.getByRole("button", { name: "Annulla" }));
        expect(screen.queryByRole("dialog")).toBeNull();
        expect(deleted).toEqual([]);
        expect(onDeleted).not.toHaveBeenCalled();
    });

    it("clears the whole history after asking", async () => {
        const deleted = server([item("c-1", "Mele"), item("", "Vecchia"), item("c-3", "Uva")]);
        const onDeleted = panel();
        await screen.findByText("Uva");

        fireEvent.click(screen.getByRole("button", { name: "Cancella cronologia" }));
        const dialog = screen.getByRole("dialog", {
            name: "Cancellare tutta la cronologia della chat?",
        });
        expect(dialog).toHaveTextContent("Non si può annullare");
        fireEvent.click(within(dialog).getByRole("button", { name: "Cancella cronologia" }));

        await screen.findByText("Cronologia cancellata: 3 conversazioni eliminate.");
        expect(deleted).toEqual(["/api/conversations"]);
        expect(onDeleted).toHaveBeenCalledWith(null);
        await screen.findByText("Ancora nessuna conversazione.");
        // Nothing left to clear.
        expect(screen.queryByRole("button", { name: "Cancella cronologia" })).toBeNull();
    });

    it("deletes the own session through _", async () => {
        const deleted = server([item("", "Vecchia")]);
        panel({ current: "" });
        await screen.findByText("Vecchia");
        fireEvent.click(screen.getByRole("button", { name: "Elimina la conversazione: Vecchia" }));
        fireEvent.click(
            within(screen.getByRole("dialog")).getByRole("button", { name: "Elimina" })
        );
        await screen.findByText("Conversazione eliminata.");
        expect(deleted).toEqual(["/api/conversations/_"]);
    });

    it("shows a refusal and keeps the list", async () => {
        server([item("c-1", "Mele")], {
            status: 409,
            detail: "A command is still running in this conversation: stop it or wait for it to end.",
        });
        const onDeleted = panel();
        await screen.findByText("Mele");
        fireEvent.click(screen.getByRole("button", { name: "Elimina la conversazione: Mele" }));
        fireEvent.click(
            within(screen.getByRole("dialog")).getByRole("button", { name: "Elimina" })
        );
        await screen.findByText(/Non eliminata:.*still running/);
        expect(onDeleted).not.toHaveBeenCalled();
        expect(screen.getByText("Mele")).toBeInTheDocument();
    });

    it("cannot delete while commands are running", async () => {
        server([item("c-1", "Mele")]);
        panel({ busy: true });
        await screen.findByText("Mele");
        expect(
            screen.getByRole("button", { name: "Elimina la conversazione: Mele" })
        ).toBeDisabled();
        expect(screen.getByRole("button", { name: "Cancella cronologia" })).toBeDisabled();
    });

    it("does not offer to clear everything while searching", async () => {
        vi.useFakeTimers({ shouldAdvanceTime: true });
        try {
            server([item("c-1", "Mele"), item("c-2", "Pere")]);
            panel();
            await screen.findByText("Pere");
            fireEvent.change(screen.getByRole("searchbox"), { target: { value: "Pe" } });
            await act(async () => {
                await vi.advanceTimersByTimeAsync(300);
            });
            await waitFor(() => expect(screen.queryByText("Mele")).toBeNull());
            expect(screen.queryByRole("button", { name: "Cancella cronologia" })).toBeNull();
            expect(
                screen.getByRole("button", { name: "Elimina la conversazione: Pere" })
            ).toBeEnabled();
        } finally {
            vi.useRealTimers();
        }
    });

    it("speaks English too", async () => {
        chooseLanguage("en");
        server([item("c-1", "Apples")]);
        panel();
        await screen.findByText("Apples");
        expect(
            screen.getByRole("button", { name: "Delete the conversation: Apples" })
        ).toBeEnabled();
        fireEvent.click(screen.getByRole("button", { name: "Clear history" }));
        expect(
            screen.getByRole("dialog", { name: "Clear the whole chat history?" })
        ).toBeInTheDocument();
    });
});
