/**
 * @file frontend/tests/cli-plans.test.tsx
 * @description Provider-specific sign-in endpoints and controls for Gemini and Vibe.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import GeminiPlanCard from "@/components/control-plane/GeminiPlanCard";
import VibeCard from "@/components/control-plane/VibeCard";
import { chooseLanguage } from "@/lib/i18n";

import { stubFetch } from "./helpers";

beforeEach(() => chooseLanguage("en"));
afterEach(() => vi.unstubAllGlobals());

describe.each([
    { provider: "gemini-plan", Card: GeminiPlanCard, command: "agy login", name: "Google" },
    { provider: "vibe", Card: VibeCard, command: "vibe --setup", name: "Mistral" },
])("$provider", ({ provider, Card, command, name }) => {
    const path = `/api/models/${provider}`;
    const status = {
        usage_page: "https://example.org/usage",
        install_page: "https://example.org/install",
        login_command: command,
        disconnected: false,
    };

    it("links to installation without offering sign-in when the CLI is absent", async () => {
        stubFetch({
            [`GET ${path}`]: () => ({
                body: { ...status, check: { installed: false, signed_in: false } },
            }),
        });
        render(<Card />);
        expect(await screen.findByRole("link")).toHaveAttribute("href", status.install_page);
        expect(screen.queryByRole("button", { name: `Continue with ${name}` })).toBeNull();
    });

    it("waits for account confirmation when the browser returns", async () => {
        let signedIn = false;
        const onChange = vi.fn();
        const read = vi.fn(() => ({
            body: { ...status, check: { installed: true, signed_in: signedIn } },
        }));
        stubFetch({
            [`GET ${path}`]: read,
            [`POST ${path}/login`]: () => ({ body: { opened: true, command } }),
        });
        render(<Card onChange={onChange} />);
        fireEvent.click(await screen.findByRole("button", { name: `Continue with ${name}` }));
        expect(await screen.findByText(/in the browser. The plan status/)).toBeVisible();
        fireEvent.focus(window);
        await waitFor(() => expect(read).toHaveBeenCalledTimes(2));
        expect(onChange).not.toHaveBeenCalled();
        signedIn = true;
        fireEvent.focus(window);
        expect(await screen.findByRole("link", { name: "Manage usage" })).toHaveAttribute(
            "href",
            "/control-plane/usage#provider-limits"
        );
        expect(onChange).toHaveBeenCalledOnce();
    });

    it("checks a browser return even when focus precedes the login response", async () => {
        const read = vi.fn((url: URL) => ({
            body: {
                ...status,
                check: { installed: true, signed_in: url.searchParams.has("refresh") },
            },
        }));
        stubFetch({
            [`GET ${path}`]: read,
            [`POST ${path}/login`]: () => {
                fireEvent.focus(window);
                return { body: { opened: true, command } };
            },
        });
        render(<Card />);
        fireEvent.click(await screen.findByRole("button", { name: `Continue with ${name}` }));
        expect(await screen.findByRole("link", { name: "Manage usage" })).toBeVisible();
        expect(screen.queryByText(/in the browser. The plan status/)).toBeNull();
        fireEvent.focus(window);
        expect(read).toHaveBeenCalledTimes(2);
    });

    it("replaces the manual command with usage after a successful refresh", async () => {
        const onChange = vi.fn();
        stubFetch({
            [`GET ${path}`]: (url) => ({
                body: {
                    ...status,
                    check: {
                        installed: true,
                        version: "1.0",
                        signed_in: url.searchParams.get("refresh") === "true",
                    },
                },
            }),
            [`POST ${path}/login`]: () => ({ body: { opened: false, command } }),
        });
        render(<Card onChange={onChange} />);
        fireEvent.click(await screen.findByRole("button", { name: `Continue with ${name}` }));
        expect(await screen.findByText(command)).toBeVisible();
        expect(onChange).not.toHaveBeenCalled();
        fireEvent.click(screen.getByRole("button", { name: "Check again" }));
        expect(await screen.findByRole("link", { name: "Manage usage" })).toHaveAttribute(
            "href",
            "/control-plane/usage#provider-limits"
        );
        expect(onChange).toHaveBeenCalledOnce();
        expect(screen.queryByText(command)).toBeNull();
    });

    it("disconnects in two clicks, then continues without a new sign-in", async () => {
        let disconnected = false;
        const onChange = vi.fn();
        const remove = vi.fn(() => {
            disconnected = true;
            return { body: { disconnected: true } };
        });
        const login = vi.fn(() => {
            disconnected = false;
            return { body: { opened: false, command: "" } };
        });
        stubFetch({
            [`GET ${path}`]: () => ({
                body: { ...status, disconnected, check: { installed: true, signed_in: true } },
            }),
            [`DELETE ${path}`]: remove,
            [`POST ${path}/login`]: login,
        });
        render(<Card onChange={onChange} />);
        fireEvent.click(await screen.findByRole("button", { name: "Disconnect" }));
        // The first click only asks for confirmation, as on the ChatGPT plan.
        expect(remove).not.toHaveBeenCalled();
        fireEvent.click(screen.getByRole("button", { name: "Click again to disconnect" }));
        expect(await screen.findByText(/ÆHub does not use this plan/)).toBeVisible();
        expect(remove).toHaveBeenCalledOnce();
        expect(onChange).toHaveBeenCalledOnce();
        expect(screen.queryByRole("button", { name: "Disconnect" })).toBeNull();
        expect(screen.queryByRole("link", { name: "Manage usage" })).toBeNull();

        fireEvent.click(screen.getByRole("button", { name: `Continue with ${name}` }));
        expect(await screen.findByRole("button", { name: "Disconnect" })).toBeVisible();
        expect(login).toHaveBeenCalledOnce();
        expect(onChange).toHaveBeenCalledTimes(2);
        // Nothing to type: the program was still signed in.
        expect(screen.queryByText(/If the browser does not open/)).toBeNull();
    });

    it("keeps the plan connected when Disconnect fails", async () => {
        stubFetch({
            [`GET ${path}`]: () => ({
                body: { ...status, check: { installed: true, signed_in: true } },
            }),
            [`DELETE ${path}`]: () => ({
                status: 403,
                body: { detail: "Only the owner can disconnect the plan." },
            }),
        });
        render(<Card />);
        fireEvent.click(await screen.findByRole("button", { name: "Disconnect" }));
        fireEvent.click(screen.getByRole("button", { name: "Click again to disconnect" }));
        expect(await screen.findByText(/Only the owner can disconnect the plan/)).toBeVisible();
        expect(screen.getByRole("button", { name: "Disconnect" })).toBeEnabled();
        expect(screen.getByRole("link", { name: "Manage usage" })).toBeVisible();
    });
});
