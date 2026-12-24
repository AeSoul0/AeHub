/**
 * @file frontend/tests/entry.test.tsx
 * @description The two ways in (Z2): the home page asks for the access key
 * before the Nucleo, whose code loads only once the session is valid (Z9), and /control-plane opens on the setup until it is done,
 * then on the approval queue.
 */
import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import ControlPlaneIndex from "@/app/control-plane/page";
import Home from "@/app/page";
import { chooseLanguage } from "@/lib/i18n";

import { installEventSource, stubFetch } from "./helpers";
import { idleRoutes } from "./runFixtures";

const replace = vi.fn();
vi.mock("next/navigation", () => ({
    useRouter: () => ({ replace, push: vi.fn() }),
    usePathname: () => "/",
}));

beforeEach(() => {
    chooseLanguage("it");
    replace.mockReset();
});

describe("the home page", () => {
    it("asks for the access key before showing the Nucleo", async () => {
        stubFetch({
            "GET /api/auth/verify": () => ({ status: 401, body: { detail: "Unauthorized" } }),
        });
        render(<Home />);

        expect(await screen.findByRole("button", { name: "Entra" })).toBeInTheDocument();
        expect(screen.queryByRole("textbox", { name: "Comando" })).not.toBeInTheDocument();
    });

    it("loads the Nucleo once the session is valid (its code waits behind the gate, Z9)", async () => {
        installEventSource();
        stubFetch({
            ...idleRoutes(null),
            "GET /api/auth/verify": () => ({ body: { status: "ok" } }),
            "GET /api/settings": () => ({ body: { settings: [], roles: {} } }),
        });
        render(<Home />);

        expect(
            await screen.findByRole("textbox", { name: "Comando" }, { timeout: 5_000 })
        ).toBeInTheDocument();
        expect(screen.queryByRole("button", { name: "Entra" })).not.toBeInTheDocument();
    });
});

describe("the Control Plane's index", () => {
    function settings(completed: boolean) {
        return { body: { onboarding: { completed } } };
    }

    it("says it is loading, then opens the setup until it is done", async () => {
        stubFetch({ "GET /api/settings": () => settings(false) });
        render(<ControlPlaneIndex />);

        expect(screen.getByRole("status")).toHaveTextContent("Caricamento…");
        await waitFor(() => expect(replace).toHaveBeenCalledWith("/control-plane/setup"));
    });

    it("opens the approvals once the setup is done, or when the settings cannot be read", async () => {
        stubFetch({ "GET /api/settings": () => settings(true) });
        const { unmount } = render(<ControlPlaneIndex />);
        await waitFor(() => expect(replace).toHaveBeenCalledWith("/control-plane/approvals"));
        unmount();

        replace.mockReset();
        stubFetch({ "GET /api/settings": () => ({ status: 503, body: {} }) });
        render(<ControlPlaneIndex />);
        await waitFor(() => expect(replace).toHaveBeenCalledWith("/control-plane/approvals"));
    });
});
