/**
 * @file frontend/tests/helpers.ts
 * @description Shared helpers of the frontend tests: a stubbed fetch with one handler per route, and a fake EventSource.
 */
import { vi } from "vitest";

import type { SettingsView } from "@/lib/api/settings";

export type StubReply = { status?: number } & (
    { body: unknown; picture?: never } | { picture: string; body?: never }
);

export type StubRoutes = Record<string, (url: URL) => StubReply>;

/**
 * Stub global fetch with one handler per "METHOD path"; anything else is a
 * test failure. Replies default to HTTP 200. Only override status for other codes.
 */
export function stubFetch(routes: StubRoutes) {
    const mock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input));
        const key = `${init?.method ?? "GET"} ${url.pathname}`;
        const route = routes[key];

        if (!route) {
            throw new Error(`Unexpected request: ${key}`);
        }

        const { status = 200, body, picture } = route(url);
        if (picture) {
            return new Response(picture, { status, headers: { "Content-Type": "image/png" } });
        }

        return new Response(JSON.stringify(body), {
            status,
            headers: { "Content-Type": "application/json" },
        });
    });

    vi.stubGlobal("fetch", mock);
    return mock;
}

/**
 * Minimal EventSource double: tests drive open, messages and errors.
 */
export class FakeEventSource {
    static instances: FakeEventSource[] = [];

    readonly url: string;
    readonly withCredentials: boolean;
    closed = false;
    onopen: (() => void) | null = null;
    onerror: (() => void) | null = null;
    onmessage: ((message: { data: string }) => void) | null = null;

    constructor(url: string, init?: { withCredentials?: boolean }) {
        this.url = url;
        this.withCredentials = Boolean(init?.withCredentials);
        FakeEventSource.instances.push(this);
    }

    open() {
        this.onopen?.();
    }

    emit(type: string, data: Record<string, unknown>) {
        this.onmessage?.({ data: JSON.stringify({ type, data }) });
    }

    fail() {
        this.onerror?.();
    }

    close() {
        this.closed = true;
    }
}

export function installEventSource() {
    FakeEventSource.instances = [];
    vi.stubGlobal("EventSource", FakeEventSource);
    return FakeEventSource;
}

/**
 * The providers of a settings view as the backend sends them: every one,
 * without a key unless the test says so.
 */
export function providers(
    overrides: Partial<SettingsView["providers"]> = {}
): SettingsView["providers"] {
    const none = { key: false, needs_key: true };
    return {
        openai: none,
        openrouter: none,
        groq: none,
        anthropic: none,
        google: none,
        mistral: none,
        local: { key: false, needs_key: false, base_url: "http://localhost:11434/v1" },
        chatgpt: { key: false, needs_key: false },
        claude_code: { key: false, needs_key: false },
        vibe: { key: false, needs_key: false },
        gemini_plan: { key: false, needs_key: false },
        ...overrides,
    };
}
