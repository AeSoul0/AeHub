/**
 * @file frontend/tests/nucleoTop.test.tsx
 * @description The Nucleo's header says the engine's state as asked (roadmap
 * point 3): the chip's word is just "Engine", its dot carries live, offline
 * and connecting, in both languages.
 */
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import NucleoTop from "@/components/nucleo/NucleoTop";
import type { ConnectionState } from "@/lib/api/events";
import { chooseLanguage } from "@/lib/i18n";

function top(connection: ConnectionState) {
    return render(
        <NucleoTop
            showChat
            showEvents
            onToggleChat={vi.fn()}
            onToggleEvents={vi.fn()}
            connection={connection}
            running={0}
            halted={false}
            confirmStop={false}
            onStopAll={vi.fn()}
            onResume={vi.fn()}
        />
    );
}

describe("The engine's state in the header", () => {
    it.each(["en", "it"] as const)("says Engine, with the dot's state (%s)", (language) => {
        chooseLanguage(language);
        const { rerender, unmount } = top("live");
        const state = screen.getByTestId("engine-state");
        expect(state).toHaveTextContent(/^Engine$/);
        expect(state.querySelector("[data-state]")).toHaveAttribute("data-state", "live");

        rerender(
            <NucleoTop
                showChat
                showEvents
                onToggleChat={vi.fn()}
                onToggleEvents={vi.fn()}
                connection="offline"
                running={0}
                halted={false}
                confirmStop={false}
                onStopAll={vi.fn()}
                onResume={vi.fn()}
            />
        );
        const gone = screen.getByTestId("engine-state");
        expect(gone).toHaveTextContent(/^Engine$/);
        expect(gone.querySelector("[data-state]")).toHaveAttribute("data-state", "offline");
        unmount();
    });

    it("is neither online nor offline while it connects", () => {
        chooseLanguage("en");
        top("connecting");
        const state = screen.getByTestId("engine-state");
        expect(state).toHaveTextContent("Engine");
        expect(state.querySelector("[data-state]")).toHaveAttribute("data-state", "connecting");
    });
});
