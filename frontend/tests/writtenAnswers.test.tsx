/**
 * @file frontend/tests/writtenAnswers.test.tsx
 * @description ADR-087: the voice switch in the Nucleo's dock. Off, the
 * command goes with output=text, the draft grows formatted with a cursor,
 * the answer shows as the model formatted it (Markdown) and nothing is
 * spoken. Raw HTML in an answer is never rendered.
 */
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import ChatStream from "@/components/nucleo/ChatStream";
import { chooseLanguage } from "@/lib/i18n";
import { readVoiceOn } from "@/lib/nucleo/voiceSwitch";

import { jsonReply } from "./runFixtures";
import { renderPendingCommand } from "./voiceFixtures";

const REPORT =
    "## Risultato\n\n| file | stato |\n|---|---|\n| A | sistemato |\n\n```\nprint(42)\n```";

describe("the voice switch", () => {
    beforeEach(() => {
        chooseLanguage("it");
        window.localStorage.clear();
    });

    it("answers in writing only, formatted, as it is written, and says nothing", async () => {
        const spoken: unknown[] = [];
        const { stream, asked, answer } = renderPendingCommand((body) => {
            spoken.push(body);
            return jsonReply({ audio_base64: "", audio_mime: "" });
        });

        const toggle = screen.getByTestId("voice-switch");
        expect(toggle).toHaveAttribute("aria-pressed", "true");
        fireEvent.click(toggle);
        expect(toggle).toHaveAttribute("aria-pressed", "false");
        // Remembered in this browser; the microphone rests.
        expect(readVoiceOn()).toBe(false);
        expect(screen.getByRole("button", { name: "La voce è spenta" })).toBeDisabled();

        fireEvent.change(screen.getByRole("textbox", { name: "Comando" }), {
            target: { value: "sistema il file" },
        });
        fireEvent.click(screen.getByRole("button", { name: "INVIA" }));
        await waitFor(() => expect(asked).toHaveLength(1));
        expect(asked[0].get("output")).toBe("text");
        const id = String(asked[0].get("command_id"));

        // The draft: formatted, with the cursor of an answer being written.
        act(() =>
            stream.emit("answer.delta", { text: "## Risultato\n\n- file A", command_id: id })
        );
        const draft = await screen.findByTestId("answer-draft");
        await waitFor(() => expect(draft.querySelector("h2")).toHaveTextContent("Risultato"));
        await waitFor(() => expect(draft.querySelector("li")).toHaveTextContent("file A"));
        expect(draft.querySelector("[data-writing]")).not.toBeNull();
        // Nothing is said live with the voice off.
        act(() => stream.emit("answer.speak", { text: "Risultato.", command_id: id, index: 0 }));

        await act(async () =>
            answer({
                transcription: REPORT,
                audio_base64: "",
                audio_mime: "",
                written: true,
            })
        );

        const shown = await screen.findByTestId("markdown-answer");
        expect(screen.queryByTestId("answer-draft")).not.toBeInTheDocument();
        expect(shown.querySelector("h2")).toHaveTextContent("Risultato");
        expect(shown.querySelector("table td")).toHaveTextContent("A");
        expect(shown.querySelector("pre code")).toHaveTextContent("print(42)");
        expect(shown.querySelector("[data-writing]")).toBeNull();
        await new Promise((resolve) => setTimeout(resolve, 20));
        expect(spoken).toEqual([]);

        // Back on: the next command is answered aloud again.
        fireEvent.click(toggle);
        expect(readVoiceOn()).toBe(true);
        fireEvent.change(screen.getByRole("textbox", { name: "Comando" }), {
            target: { value: "ciao" },
        });
        fireEvent.click(screen.getByRole("button", { name: "INVIA" }));
        await waitFor(() => expect(asked).toHaveLength(2));
        expect(asked[1].get("output")).toBeNull();
    });

    it("never renders the raw HTML of an answer", async () => {
        render(
            <ChatStream
                chat={[
                    {
                        id: 1,
                        who: "aehub",
                        text: 'Ecco <img src=x onerror="alert(1)"> e <script>alert(2)</script> **fatto** [link](javascript:alert(3))',
                        written: true,
                    },
                ]}
                announced={{}}
                drafts={{}}
                now={0}
            />
        );
        const shown = await screen.findByTestId("markdown-answer");
        expect(shown.querySelector("img, script")).toBeNull();
        expect(shown.querySelector("strong")).toHaveTextContent("fatto");
        expect(shown.querySelector("a")?.getAttribute("href") ?? "").not.toContain("javascript");
    });

    it("keeps an answer said aloud as plain text", () => {
        render(
            <ChatStream
                chat={[{ id: 1, who: "aehub", text: "## Non è markdown qui" }]}
                announced={{}}
                drafts={{}}
                now={0}
            />
        );
        expect(screen.queryByTestId("markdown-answer")).not.toBeInTheDocument();
        expect(screen.getByText("## Non è markdown qui")).toBeInTheDocument();
    });
});

describe("the draft as it is written", () => {
    it("grows a few characters per frame, catches up, and jumps on a reset", async () => {
        const { renderHook } = await import("@testing-library/react");
        const { useSmoothText } = await import("@/components/nucleo/useSmoothText");
        const frames: FrameRequestCallback[] = [];
        vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
            frames.push(callback);
            return frames.length;
        });
        vi.stubGlobal("cancelAnimationFrame", () => undefined);
        const tick = () => act(() => frames.splice(0).forEach((callback) => callback(0)));

        const { result, rerender } = renderHook(({ text }) => useSmoothText(text), {
            initialProps: { text: "Ciao" },
        });
        expect(result.current).toBe("Ciao");

        const longer = `Ciao${" parola".repeat(20)}`;
        rerender({ text: longer });
        tick();
        const first = result.current.length;
        expect(first).toBeGreaterThan(4);
        expect(first).toBeLessThan(longer.length);
        for (let frame = 0; frame < 60 && result.current !== longer; frame += 1) {
            tick();
        }
        expect(result.current).toBe(longer);

        // Not a continuation (the Critic sent it back): shown at once.
        rerender({ text: "Altro" });
        expect(result.current).toBe("Altro");
        vi.unstubAllGlobals();
    });
});
