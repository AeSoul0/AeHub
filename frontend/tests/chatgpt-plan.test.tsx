/**
 * @file frontend/tests/chatgpt-plan.test.tsx
 * @description The ChatGPT plan card on SETTINGS (ADR-092): Continue with
 * ChatGPT, the welcome after the return, the limit the plan reported with
 * Manage usage, the usage windows when OpenAI sends them, Disconnect.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import ChatGPTPlanCard, { type ChatGPTPlan } from "@/components/control-plane/ChatGPTPlanCard";
import { offeredProviders } from "@/lib/nucleo/models";
import { chooseLanguage } from "@/lib/i18n";

import { providers, stubFetch } from "./helpers";

function plan(overrides: Partial<ChatGPTPlan> = {}): ChatGPTPlan {
    return {
        connected: false,
        email: null,
        plan_usage: false,
        storage: "keyring",
        limit: null,
        windows: [],
        windows_at: null,
        usage_page: "https://chatgpt.com/settings/usage",
        ...overrides,
    };
}

function at(href: string) {
    const assign = vi.fn();
    vi.stubGlobal("location", {
        ...window.location,
        assign,
        origin: "http://localhost:3000",
        search: new URL(href).search,
        href,
    });
    return assign;
}

beforeEach(() => chooseLanguage("en"));
afterEach(() => vi.unstubAllGlobals());

describe("ChatGPT plan", () => {
    it("continues with ChatGPT on OpenAI's page", async () => {
        const assign = at("http://localhost:3000/control-plane/settings");
        const fetchMock = stubFetch({
            "GET /api/models/chatgpt": () => ({ status: 200, body: plan() }),
            "POST /api/models/chatgpt/connect": () => ({
                status: 200,
                body: { url: "https://auth.openai.com/api/accounts/authorize?x=1" },
            }),
        });

        render(<ChatGPTPlanCard />);
        fireEvent.click(await screen.findByRole("button", { name: "Continue with ChatGPT" }));

        await waitFor(() =>
            expect(assign).toHaveBeenCalledWith(
                "https://auth.openai.com/api/accounts/authorize?x=1"
            )
        );
        const connect = fetchMock.mock.calls.find(([url]) =>
            String(url).endsWith("/api/models/chatgpt/connect")
        );
        expect(JSON.parse(String(connect?.[1]?.body))).toEqual({ origin: "http://localhost:3000" });
    });

    it("welcomes the first return, then shows the plan, its limit and Manage usage", async () => {
        at("http://localhost:3000/control-plane/settings?chatgpt=connected");
        vi.spyOn(window.history, "replaceState").mockImplementation(() => undefined);
        const onChange = vi.fn();
        stubFetch({
            "GET /api/models/chatgpt": () => ({
                status: 200,
                body: plan({
                    connected: true,
                    plan_usage: true,
                    email: "owner@example.com",
                    limit: {
                        kind: "limit",
                        code: "subscription_sharing_usage_limit_exceeded",
                        at: 1_700_000_000,
                    },
                    windows: [
                        {
                            name: "primary",
                            used_percent: 100,
                            window_minutes: 300,
                            resets_in_seconds: 5400,
                        },
                        {
                            name: "secondary",
                            used_percent: 42,
                            window_minutes: 10080,
                            resets_in_seconds: 200000,
                        },
                    ],
                    windows_at: 1_700_000_000,
                }),
            }),
        });

        render(<ChatGPTPlanCard onChange={onChange} />);

        const welcome = await screen.findByRole("dialog");
        expect(welcome).toHaveTextContent("You're using your ChatGPT plan");
        expect(onChange).toHaveBeenCalled();
        fireEvent.click(screen.getByRole("button", { name: "Got it" }));
        expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

        expect(
            await screen.findByText("Using ChatGPT plan · owner@example.com")
        ).toBeInTheDocument();
        expect(screen.getByRole("alert")).toHaveTextContent(/Plan limit reached at .*next model/);
        const manage = screen.getAllByRole("link", { name: "Manage usage" })[0];
        expect(manage).toHaveAttribute("href", "/control-plane/usage#provider-limits");
        expect(screen.getByRole("progressbar", { name: "5 hours: 100% used" })).toBeInTheDocument();
        expect(screen.getByRole("progressbar", { name: "Week: 42% used" })).toBeInTheDocument();
    });

    it("asks again when plan use was not allowed, and disconnects", async () => {
        at("http://localhost:3000/control-plane/settings");
        let status = plan({ connected: true, plan_usage: false });
        stubFetch({
            "GET /api/models/chatgpt": () => ({ status: 200, body: status }),
            "DELETE /api/models/chatgpt": () => {
                status = plan();
                return { status: 200, body: { disconnected: true, revoked: false } };
            },
        });

        render(<ChatGPTPlanCard />);
        expect(await screen.findByText(/plan use was not allowed/)).toBeInTheDocument();
        expect(screen.getByRole("button", { name: "Allow plan use" })).toBeInTheDocument();

        fireEvent.click(screen.getByRole("button", { name: "Disconnect" }));
        fireEvent.click(screen.getByRole("button", { name: "Click again to disconnect" }));
        expect(
            await screen.findByText(/disconnect ÆHub in ChatGPT's settings/)
        ).toBeInTheDocument();
        expect(
            await screen.findByRole("button", { name: "Continue with ChatGPT" })
        ).toBeInTheDocument();
    });

    it("is offered in the role editor once connected", () => {
        expect(offeredProviders(providers())).not.toContain("chatgpt");
        expect(offeredProviders(providers({ chatgpt: { key: true, needs_key: false } }))).toContain(
            "chatgpt"
        );
    });
});
