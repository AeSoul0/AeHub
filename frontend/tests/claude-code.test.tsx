/**
 * @file frontend/tests/claude-code.test.tsx
 * @description The Claude plan card on SETTINGS (ADR-100): Claude Code
 * missing, installed but signed out, signed in with an API key instead of
 * the plan, signed in with the plan with its windows and Manage usage; Sign
 * in with a terminal opened or with the command to type; the roles offer
 * claude_code only once it is signed in.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import ClaudeCodeCard, { type ClaudeCodeStatus } from "@/components/control-plane/ClaudeCodeCard";
import { offeredProviders } from "@/lib/nucleo/models";
import { chooseLanguage } from "@/lib/i18n";

import { providers, stubFetch } from "./helpers";

function status(
    check: Partial<ClaudeCodeStatus["check"]> = {},
    overrides: Partial<ClaudeCodeStatus> = {}
): ClaudeCodeStatus {
    return {
        check: {
            installed: true,
            version: "2.1.346",
            signed_in: false,
            auth_method: null,
            plan: false,
            error: null,
            ...check,
        },
        windows: [],
        windows_at: null,
        limit: null,
        usage_page: "https://claude.ai/settings/usage",
        install_page: "https://code.claude.com/docs/en/setup",
        login_command: "claude auth login --claudeai",
        ...overrides,
    };
}

beforeEach(() => chooseLanguage("en"));
afterEach(() => vi.unstubAllGlobals());

describe("Claude plan", () => {
    it("says Claude Code is missing, with the install page and no Sign in", async () => {
        stubFetch({
            "GET /api/models/claude-code": () => ({
                status: 200,
                body: status({ installed: false, version: null }),
            }),
        });
        render(<ClaudeCodeCard />);
        expect(
            await screen.findByText(/Claude Code is not installed on this computer/)
        ).toBeTruthy();
        expect(screen.getByRole("link", { name: "How to install it" }).getAttribute("href")).toBe(
            "https://code.claude.com/docs/en/setup"
        );
        expect(screen.queryByRole("button", { name: "Continue with Claude" })).toBeNull();
    });

    it("shows the command to type when no terminal opens, then sees the sign-in", async () => {
        const onChange = vi.fn();
        let signedIn = false;
        const fetchMock = stubFetch({
            "GET /api/models/claude-code": () => ({
                status: 200,
                body: signedIn
                    ? status({ signed_in: true, auth_method: "claude.ai", plan: true })
                    : status(),
            }),
            "POST /api/models/claude-code/login": () => ({
                status: 200,
                body: { opened: false, command: "claude auth login --claudeai" },
            }),
        });
        render(<ClaudeCodeCard onChange={onChange} />);
        expect(await screen.findByText(/installed, but not signed in/)).toBeTruthy();

        fireEvent.click(screen.getByRole("button", { name: "Continue with Claude" }));
        expect(await screen.findByText("claude auth login --claudeai")).toBeTruthy();

        signedIn = true;
        fireEvent.click(screen.getByRole("button", { name: "Check again" }));
        expect(await screen.findByText(/Using Claude plan · Claude Code 2.1.346/)).toBeTruthy();
        expect(onChange).toHaveBeenCalled();
        // The check asks Claude Code again, not the cache.
        expect(fetchMock.mock.calls.some(([url]) => String(url).includes("refresh=true"))).toBe(
            true
        );
        // Signed in: the command is gone.
        expect(screen.queryByText("claude auth login --claudeai")).toBeNull();
    });

    it("guides the owner to the browser on sign-in", async () => {
        stubFetch({
            "GET /api/models/claude-code": () => ({ status: 200, body: status() }),
            "POST /api/models/claude-code/login": () => ({
                status: 200,
                body: { opened: true, command: "claude auth login --claudeai" },
            }),
        });
        render(<ClaudeCodeCard />);
        fireEvent.click(await screen.findByRole("button", { name: "Continue with Claude" }));
        expect(await screen.findByText(/in the browser/)).toBeTruthy();
        expect(screen.queryByText("claude auth login --claudeai")).toBeNull();
    });

    it("tells an API-key sign-in apart from the plan", async () => {
        stubFetch({
            "GET /api/models/claude-code": () => ({
                status: 200,
                body: status({ signed_in: true, auth_method: "api_key", plan: false }),
            }),
        });
        render(<ClaudeCodeCard />);
        expect(
            await screen.findByText(/signed in with api_key, which is billed per token/)
        ).toBeTruthy();
        expect(screen.getByRole("button", { name: "Continue with Claude" })).toBeTruthy();
    });

    it("shows the windows Claude Code reported and the limit reached", async () => {
        stubFetch({
            "GET /api/models/claude-code": () => ({
                status: 200,
                body: status(
                    { signed_in: true, auth_method: "claude.ai", plan: true },
                    {
                        windows: [
                            {
                                name: "five_hour",
                                used_percent: 42,
                                window_minutes: 300,
                                resets_in_seconds: 7200,
                                status: "allowed",
                            },
                        ],
                        windows_at: 1_765_000_000,
                        limit: { kind: "limit", code: "five_hour", at: 1_765_000_000 },
                    }
                ),
            }),
        });
        render(<ClaudeCodeCard />);
        expect(await screen.findByText(/5 hours · 42% used · resets in 2 h/)).toBeTruthy();
        expect(screen.getByRole("alert").textContent).toMatch(/Plan limit reached/);
        expect(screen.getByRole("link", { name: "Manage usage" }).getAttribute("href")).toBe(
            "/control-plane/usage#provider-limits"
        );
    });

    it("speaks Italian", async () => {
        chooseLanguage("it");
        stubFetch({
            "GET /api/models/claude-code": () => ({ status: 200, body: status() }),
        });
        render(<ClaudeCodeCard />);
        expect(await screen.findByText(/non ha fatto l'accesso con un piano Claude/)).toBeTruthy();
        expect(screen.getByRole("button", { name: "Continua con Claude" })).toBeTruthy();
    });

    it("offers claude_code and mistral to the roles only once usable", () => {
        expect(offeredProviders(providers())).not.toContain("claude_code");
        expect(offeredProviders(providers())).not.toContain("mistral");
        const ready = providers({
            claude_code: { key: true, needs_key: false },
            mistral: { key: true, needs_key: true },
        });
        expect(offeredProviders(ready)).toEqual(expect.arrayContaining(["claude_code", "mistral"]));
        // A saved chain keeps it even when signed out.
        expect(offeredProviders(providers(), ["claude_code"])).toContain("claude_code");
    });
});

describe("Claude plan errors", () => {
    it("says when the status cannot be read", async () => {
        stubFetch({
            "GET /api/models/claude-code": () => ({ status: 500, body: { detail: "boom" } }),
        });
        render(<ClaudeCodeCard />);
        await waitFor(() => expect(screen.getByRole("status").textContent).toMatch(/Not done/));
    });
});
