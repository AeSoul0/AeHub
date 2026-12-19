/**
 * @file frontend/tests/keyboard.test.tsx
 * @description The Nucleo by keyboard alone (Z2): Tab reaches every control,
 * an approval is decided with Enter, and SPACE speaks only when no control
 * has the focus.
 */
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import Nucleo from "@/components/nucleo/Nucleo";
import { chooseLanguage } from "@/lib/i18n";

import { installEventSource, stubFetch } from "./helpers";
import { pendingApproval } from "./runFixtures";

beforeEach(() => chooseLanguage("it"));

function routes(pending: () => unknown[]) {
    return stubFetch({
        "GET /api/approvals": () => ({ status: 200, body: pending() }),
        "GET /api/documents": () => ({ status: 200, body: { files: [] } }),
        "GET /api/runs/stats": () => ({
            status: 200,
            body: { budget: { month_spent: 0, monthly_budget: 2 } },
        }),
        "GET /api/runs/live": () => ({
            status: 200,
            body: {
                halted: false,
                halt_reason: null,
                runs: [],
                limits: {
                    max_run_cost: 2,
                    max_run_seconds: 900,
                    max_failed_tool_calls: 10,
                    max_files_modified: 20,
                    max_subagents: 3,
                    monthly_budget: 30,
                },
            },
        }),
        "POST /api/approvals/ap-1": () => ({
            status: 200,
            body: { id: "ap-1", decision: "allow" },
        }),
    });
}

/** The accessible name of what has the focus, as Tab moves through the page. */
function focusedName(): string {
    const element = document.activeElement as HTMLElement | null;
    if (!element || element === document.body) {
        return "";
    }
    return (
        element.getAttribute("aria-label") ?? (element.textContent ?? "").trim() ?? element.tagName
    );
}

describe("the Nucleo by keyboard", () => {
    it("reaches every control with Tab and decides an approval with Enter", async () => {
        const Source = installEventSource();
        let pending: unknown[] = pendingApproval();
        const fetch = routes(() => pending);
        const user = userEvent.setup();

        render(<Nucleo />);
        act(() => Source.instances[0].open());
        await screen.findByRole("button", { name: "Consenti" });

        const reached = new Set<string>();
        for (let step = 0; step < 40; step += 1) {
            await user.tab();
            reached.add(focusedName());
        }
        for (const control of [
            "Comando",
            "Parla",
            "Allega immagini o file",
            "Consenti",
            "Nega",
            "Control Plane",
            "CRONOLOGIA",
        ]) {
            expect(
                [...reached].some((name) => name.startsWith(control)),
                control
            ).toBe(true);
        }
        // Both panes can be made taller from the keyboard (their edge is a separator).
        expect([...reached].filter((name) => name.startsWith("Altezza"))).toHaveLength(2);

        const attach = screen.getByRole("button", { name: "Allega immagini o file" });
        attach.focus();
        await user.keyboard("{Enter}");
        // The "+" menu: the first item has the focus, the arrows move it.
        expect(
            await screen.findByRole("menuitem", { name: /Carica da questo dispositivo/ })
        ).toHaveFocus();
        await user.keyboard("{ArrowDown}{Enter}");
        expect(screen.getByRole("searchbox", { name: "Cerca nei file indicizzati" })).toHaveFocus();
        await user.keyboard("{Escape}");
        expect(attach).toHaveFocus();

        // Back to «Consenti» and Enter: the call is allowed.
        while (focusedName() !== "Consenti") {
            await user.tab();
        }
        pending = [];
        await user.keyboard("{Enter}");
        await waitFor(() =>
            expect(
                fetch.mock.calls.some(
                    ([url, init]) =>
                        String(url).endsWith("/api/approvals/ap-1") && init?.method === "POST"
                )
            ).toBe(true)
        );
    });

    it("SPACE on a focused control presses the control, not the microphone", async () => {
        installEventSource();
        routes(() => []);
        const user = userEvent.setup();
        render(<Nucleo />);

        const history = await screen.findByRole("button", { name: /CRONOLOGIA/ });
        history.focus();
        await user.keyboard(" ");

        expect(history).toHaveAttribute("aria-pressed", "true");
        expect(screen.getByRole("button", { name: "Parla" })).not.toHaveAttribute(
            "aria-pressed",
            "true"
        );
    });
});
