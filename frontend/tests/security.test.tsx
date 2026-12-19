/**
 * @file frontend/tests/security.test.tsx
 * @description Audit log, provenance and integrity checks on the Security page.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import SecurityPage from "@/app/control-plane/security/page";
import { chooseLanguage } from "@/lib/i18n";

import { stubFetch } from "./helpers";

beforeEach(() => chooseLanguage("it"));

describe("Sicurezza", () => {
    it("shows the chain, the provenance and filters the log", async () => {
        const fetchMock = stubFetch({
            "GET /api/audit": () => ({
                status: 200,
                body: {
                    chain: { valid: true, checked: 42, broken_at_seq: null, reason: null },
                    entries: [
                        {
                            id: "1",
                            timestamp: "2026-10-26T18:00:00",
                            session_id: "s",
                            run_id: "run_abcdef1234567890",
                            tool_call_id: "c",
                            principal_id: "owner",
                            tool_name: "perform_web_search",
                            risk: "medium",
                            decision: "ALLOW",
                            success: true,
                            duration: "120ms",
                            error: null,
                            result_preview: "results",
                            untrusted_output: true,
                        },
                        {
                            id: "2",
                            timestamp: "2026-10-26T17:00:00",
                            session_id: "control-plane",
                            run_id: null,
                            tool_call_id: null,
                            principal_id: "owner",
                            tool_name: "settings.update",
                            risk: "high",
                            decision: "ALLOW",
                            success: true,
                            duration: null,
                            error: null,
                            result_preview: "{}",
                            untrusted_output: null,
                        },
                    ],
                },
            }),
        });

        render(<SecurityPage />);

        expect(await screen.findByText("integra")).toBeInTheDocument();
        expect(screen.getByText(/42 record verificati/)).toBeInTheDocument();
        const log = screen.getByRole("region", { name: "Registro" });
        expect(
            within(log).getByText("impostazioni cambiate", { selector: "span" })
        ).toBeInTheDocument();
        expect(within(log).getByText("Control Plane")).toBeInTheDocument();
        expect(within(log).getByText("restituisce contenuto esterno")).toBeInTheDocument();
        expect(within(log).getAllByText("consentito", { selector: "span" })).toHaveLength(2);

        fireEvent.click(screen.getByRole("checkbox", { name: "solo contenuto esterno" }));
        expect(
            within(log).queryByText("impostazioni cambiate", { selector: "span" })
        ).not.toBeInTheDocument();
        expect(
            within(log).getByText("perform_web_search", { selector: "span" })
        ).toBeInTheDocument();

        // The filter offers a tool once the list has shown it (after a tick).
        const toolFilter = screen.getByLabelText("Tool");
        await waitFor(() =>
            expect(
                within(toolFilter)
                    .getAllByRole("option")
                    .map((option) => option.getAttribute("value"))
            ).toContain("perform_web_search")
        );
        fireEvent.change(toolFilter, { target: { value: "perform_web_search" } });
        await waitFor(() =>
            expect(
                fetchMock.mock.calls.some(([input]) =>
                    String(input).includes("tool=perform_web_search")
                )
            ).toBe(true)
        );
    });

    it("says when the chain is broken", async () => {
        stubFetch({
            "GET /api/audit": () => ({
                status: 200,
                body: {
                    chain: { valid: false, checked: 9, broken_at_seq: 7, reason: "hash mismatch" },
                    entries: [],
                },
            }),
        });

        render(<SecurityPage />);

        expect(await screen.findByText("rotta")).toBeInTheDocument();
        expect(screen.getByText(/Rotta al record 7: hash mismatch/)).toBeInTheDocument();
        expect(screen.getByText("Nessuna voce nell'audit.")).toBeInTheDocument();
    });
});
