/**
 * @file frontend/tests/voiceFixtures.tsx
 * @description Italian voice preferences and a Nucleo command whose response the test controls.
 */
import { act, render } from "@testing-library/react";

import Nucleo from "@/components/nucleo/Nucleo";
import { applyInterface } from "@/lib/i18n";

import { installEventSource } from "./helpers";
import { jsonReply, LIMITS, stubNucleoRoutes } from "./runFixtures";

export function configureVoice({ enabled = true, bargeIn = false } = {}) {
    act(() =>
        applyInterface({
            language: "it",
            languages: ["en", "it"],
            voice_language_warning: false,
            voice: {
                enabled,
                engine: "piper",
                name: "it_IT-paola-medium",
                language: "it",
                barge_in: bargeIn,
            },
            wake: { word: "off", label: "", threshold: 0.5 },
        })
    );
}

export function renderPendingCommand(
    speak: (body: RequestInit["body"]) => Response,
    limits: Partial<typeof LIMITS> = LIMITS
) {
    const source = installEventSource();
    const asked: FormData[] = [];
    let answer: (body: unknown) => void = () => undefined;
    stubNucleoRoutes(
        {
            "/api/orchestrator/ask": (body) => {
                asked.push(body as FormData);
                return new Promise<Response>((resolve) => {
                    answer = (reply) => resolve(jsonReply(reply));
                });
            },
            "/api/voice/speak": speak,
        },
        limits
    );
    render(<Nucleo />);
    const stream = source.instances[0];
    act(() => stream.open());
    return { stream, asked, answer: (reply: unknown) => answer(reply) };
}
