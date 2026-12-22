/**
 * @file frontend/tests/piperVoices.test.tsx
 * @description The Piper voice browser of the VOCE page (ADR-111): the
 * catalogue with search and filters (language first the chosen voice's),
 * a download with percent and MB, cancel and retry, "Use" that only fills
 * the field, delete in the app's own dialog (never the voice in use), the
 * offline copy said so, a catalogue that cannot be read.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import PiperVoices from "@/components/control-plane/voice/PiperVoices";
import type { Schemas } from "@/lib/api/types";
import { chooseLanguage } from "@/lib/i18n";

import { stubFetch } from "./helpers";

type Catalogue = Schemas["PiperCatalog"];
type Voice = Schemas["PiperVoice"];
type Job = Schemas["PiperDownload"];

const MB = 1024 * 1024;

function voice(key: string, extra: Partial<Voice> = {}): Voice {
    const [code, name, quality] = key.split("-");
    const family = code.split("_")[0];
    return {
        key,
        name,
        language: code,
        family,
        language_native: family === "it" ? "Italiano" : "English",
        language_english: family === "it" ? "Italian" : "English",
        country: family === "it" ? "Italy" : "United States",
        quality,
        speakers: 1,
        bytes: 60 * MB,
        installed: false,
        ...extra,
    };
}

function catalogue(installed: string[] = ["it_IT-paola-medium"], extra: Partial<Catalogue> = {}) {
    const voices = [
        voice("en_US-lessac-high", { bytes: 110 * MB }),
        voice("en_US-libritts-high", { speakers: 904 }),
        voice("it_IT-paola-medium"),
        voice("it_IT-riccardo-x_low", { bytes: 20 * MB }),
    ].map((entry) => ({ ...entry, installed: installed.includes(entry.key) }));
    return {
        voices,
        languages: [
            { family: "en", native: "English", english: "English", voices: 2 },
            { family: "it", native: "Italiano", english: "Italian", voices: 2 },
        ],
        fetched_at: Date.UTC(2026, 11, 15) / 1000,
        offline: false,
        error: null,
        selected: "it_IT-paola-medium",
        ...extra,
    } satisfies Catalogue;
}

function job(extra: Partial<Job>): Job {
    return {
        state: "running",
        id: "d1",
        voice: "it_IT-riccardo-x_low",
        total: 20 * MB,
        done: 0,
        current: "it_IT-riccardo-x_low.onnx",
        error: null,
        started_at: 1,
        finished_at: null,
        ...extra,
    };
}

const IDLE = { body: { state: "idle" } };

beforeEach(() => {
    chooseLanguage("it");
    vi.restoreAllMocks();
});

describe("Voci Piper", () => {
    it("shows the chosen voice's language first, searches and filters", async () => {
        stubFetch({
            "GET /api/voice/piper/voices": () => ({ body: catalogue() }),
            "GET /api/voice/piper/install": () => IDLE,
        });
        render(<PiperVoices chosen="it_IT-paola-medium" onPick={vi.fn()} onChanged={vi.fn()} />);

        expect(await screen.findByText("2 di 4 voci")).toBeInTheDocument();
        const list = screen.getByRole("list", { name: "Voci Piper" });
        expect(within(list).getByText("it_IT-paola-medium")).toBeInTheDocument();
        expect(within(list).getByText("in uso")).toBeInTheDocument();
        expect(within(list).getByText("installata")).toBeInTheDocument();
        expect(
            within(list).getByText("Italiano · Italia · molto bassa · 20,0 MB")
        ).toBeInTheDocument();

        fireEvent.change(screen.getByLabelText("Lingua"), { target: { value: "" } });
        expect(screen.getByText("4 voci")).toBeInTheDocument();
        expect(screen.getByText(/904 voci parlanti/)).toBeInTheDocument();

        fireEvent.change(screen.getByLabelText("Cerca"), { target: { value: "stati uniti" } });
        expect(screen.getByText("2 di 4 voci")).toBeInTheDocument();
        fireEvent.change(screen.getByLabelText("Qualità"), { target: { value: "high" } });
        fireEvent.change(screen.getByLabelText("Cerca"), { target: { value: "" } });
        expect(screen.getByText("2 di 4 voci")).toBeInTheDocument();
        fireEvent.click(screen.getByLabelText("Solo installate"));
        expect(screen.getByText("Nessuna voce corrisponde.")).toBeInTheDocument();
    });

    it("downloads with percent and MB, then refreshes the list", async () => {
        let polls = 0;
        const changed = vi.fn();
        stubFetch({
            "GET /api/voice/piper/voices": () => ({
                body: catalogue(
                    polls > 1 ? ["it_IT-paola-medium", "it_IT-riccardo-x_low"] : undefined
                ),
            }),
            "POST /api/voice/piper/install": () => ({ body: job({}) }),
            "GET /api/voice/piper/install": () => {
                polls += 1;
                if (polls === 1) {
                    return IDLE;
                }
                return {
                    body:
                        polls === 2
                            ? job({ done: 8.4 * MB })
                            : job({ state: "done", done: 20 * MB, current: null, finished_at: 2 }),
                };
            },
        });
        render(<PiperVoices chosen="it_IT-paola-medium" onPick={vi.fn()} onChanged={changed} />);

        fireEvent.click(
            await screen.findByRole("button", { name: "Scarica it_IT-riccardo-x_low (20,0 MB)" })
        );
        expect(await screen.findByText("Scarico it_IT-riccardo-x_low")).toBeInTheDocument();
        expect(
            await screen.findByText("42% · 8,4 di 20,0 MB", {}, { timeout: 3000 })
        ).toBeInTheDocument();
        expect(screen.getByText("it_IT-riccardo-x_low.onnx")).toBeInTheDocument();
        // While it runs: Cancel, and no other download.
        expect(screen.getByRole("button", { name: "Annulla" })).toBeInTheDocument();
        expect(screen.getByRole("button", { name: "Elimina it_IT-paola-medium" })).toBeDisabled();

        expect(
            await screen.findByText("Scaricata e controllata.", {}, { timeout: 3000 })
        ).toBeInTheDocument();
        expect(screen.getByText("100% · 20,0 di 20,0 MB")).toBeInTheDocument();
        await waitFor(() => expect(changed).toHaveBeenCalled());
        expect(
            await screen.findByRole("button", { name: "Elimina it_IT-riccardo-x_low" })
        ).toBeInTheDocument();
        fireEvent.click(screen.getByRole("button", { name: "Chiudi" }));
        expect(screen.queryByText("Scarico it_IT-riccardo-x_low")).not.toBeInTheDocument();
    });

    it("refreshes the catalogue if saving finished before Cancel arrived", async () => {
        const changed = vi.fn();
        stubFetch({
            "GET /api/voice/piper/voices": () => ({ body: catalogue() }),
            "GET /api/voice/piper/install": () => ({ body: job({}) }),
            "DELETE /api/voice/piper/install": () => ({ body: job({ state: "done" }) }),
        });
        render(<PiperVoices chosen="it_IT-paola-medium" onPick={vi.fn()} onChanged={changed} />);
        fireEvent.click(await screen.findByRole("button", { name: "Annulla" }));
        await waitFor(() => expect(changed).toHaveBeenCalledTimes(1));
    });

    it("cancels, says nothing was kept, and retries", async () => {
        const posts = vi.fn();
        stubFetch({
            "GET /api/voice/piper/voices": () => ({ body: catalogue() }),
            "GET /api/voice/piper/install": () => ({ body: job({ done: 2 * MB }) }),
            "POST /api/voice/piper/install": () => {
                posts();
                return { body: job({}) };
            },
            "DELETE /api/voice/piper/install": () => ({
                body: job({ state: "cancelled", done: 2 * MB, current: null }),
            }),
        });
        render(<PiperVoices chosen="it_IT-paola-medium" onPick={vi.fn()} onChanged={vi.fn()} />);

        // A download already running when the page opened is picked up.
        expect(await screen.findByText("Scarico it_IT-riccardo-x_low")).toBeInTheDocument();
        fireEvent.click(screen.getByRole("button", { name: "Annulla" }));
        expect(await screen.findByText("Annullato: non è stato tenuto nulla.")).toBeInTheDocument();
        fireEvent.click(screen.getByRole("button", { name: "Riprova" }));
        await waitFor(() => expect(posts).toHaveBeenCalledTimes(1));
    });

    it("shows a failed download's reason with Retry", async () => {
        stubFetch({
            "GET /api/voice/piper/voices": () => ({ body: catalogue() }),
            "GET /api/voice/piper/install": () => IDLE,
            "POST /api/voice/piper/install": () => ({
                body: job({
                    state: "failed",
                    error: "it_IT-riccardo-x_low.onnx non corrisponde al catalogo (MD5): scartata.",
                }),
            }),
        });
        render(<PiperVoices chosen="it_IT-paola-medium" onPick={vi.fn()} onChanged={vi.fn()} />);
        fireEvent.click(
            await screen.findByRole("button", { name: "Scarica it_IT-riccardo-x_low (20,0 MB)" })
        );
        expect(await screen.findByRole("alert")).toHaveTextContent("(MD5): scartata.");
        expect(screen.getByText("Non scaricata: non è stato tenuto nulla.")).toBeInTheDocument();
        expect(screen.getByRole("button", { name: "Riprova" })).toBeInTheDocument();
    });

    it("Use only fills the field; the page's Save makes it speak", async () => {
        const pick = vi.fn();
        stubFetch({
            "GET /api/voice/piper/voices": () => ({ body: catalogue() }),
            "GET /api/voice/piper/install": () => IDLE,
        });
        const { rerender } = render(
            <PiperVoices chosen="it_IT-paola-medium" onPick={pick} onChanged={vi.fn()} />
        );
        expect(
            await screen.findByRole("button", { name: "Usa it_IT-paola-medium" })
        ).toBeDisabled();
        fireEvent.click(screen.getByRole("button", { name: "Usa it_IT-riccardo-x_low" }));
        expect(pick).toHaveBeenCalledWith("it_IT-riccardo-x_low");
        expect(
            screen.getByText("it_IT-riccardo-x_low scelta: salva perché legga le risposte.")
        ).toBeInTheDocument();
        rerender(<PiperVoices chosen="it_IT-riccardo-x_low" onPick={pick} onChanged={vi.fn()} />);
        expect(screen.getByText("scelta, da salvare")).toBeInTheDocument();
    });

    it("deletes an installed voice in the app's own dialog, never the voice in use", async () => {
        const removed = vi.fn();
        const confirmSpy = vi.spyOn(window, "confirm");
        stubFetch({
            "GET /api/voice/piper/voices": () => ({
                body: catalogue(
                    removed.mock.calls.length
                        ? ["it_IT-paola-medium"]
                        : ["it_IT-paola-medium", "it_IT-riccardo-x_low"]
                ),
            }),
            "GET /api/voice/piper/install": () => IDLE,
            "DELETE /api/voice/piper/voices/it_IT-riccardo-x_low": () => {
                removed();
                return { body: { removed: "it_IT-riccardo-x_low" } };
            },
        });
        render(<PiperVoices chosen="it_IT-paola-medium" onPick={vi.fn()} onChanged={vi.fn()} />);

        expect(
            await screen.findByRole("button", { name: "Elimina it_IT-paola-medium" })
        ).toBeDisabled();
        fireEvent.click(screen.getByRole("button", { name: "Elimina it_IT-riccardo-x_low" }));
        const dialog = screen.getByRole("dialog", { name: "Eliminare it_IT-riccardo-x_low?" });
        expect(within(dialog).getByText(/20,0 MB/)).toBeInTheDocument();
        fireEvent.click(within(dialog).getByRole("button", { name: "Elimina" }));
        expect(await screen.findByText("it_IT-riccardo-x_low eliminata.")).toBeInTheDocument();
        expect(removed).toHaveBeenCalledTimes(1);
        expect(confirmSpy).not.toHaveBeenCalled();
    });

    it("says when the list is the offline copy, and when nothing can be read", async () => {
        stubFetch({
            "GET /api/voice/piper/voices": () => ({
                body: catalogue(undefined, {
                    offline: true,
                    error: "Hugging Face non è raggiungibile.",
                }),
            }),
            "GET /api/voice/piper/install": () => IDLE,
        });
        const { unmount } = render(
            <PiperVoices chosen="it_IT-paola-medium" onPick={vi.fn()} onChanged={vi.fn()} />
        );
        expect(
            await screen.findByText(
                /Copia offline del 15\/12\/2026: Hugging Face non è raggiungibile\./
            )
        ).toBeInTheDocument();
        expect(screen.getByRole("button", { name: "Rileggi" })).toBeInTheDocument();
        unmount();

        stubFetch({
            "GET /api/voice/piper/voices": () => ({
                status: 502,
                body: { detail: "Hugging Face non è raggiungibile." },
            }),
            "GET /api/voice/piper/install": () => IDLE,
        });
        render(<PiperVoices chosen="it_IT-paola-medium" onPick={vi.fn()} onChanged={vi.fn()} />);
        expect(await screen.findByRole("alert")).toHaveTextContent(
            "Non riesco a leggere il catalogo Piper Hugging Face non è raggiungibile."
        );
        expect(screen.getByRole("button", { name: "Riprova" })).toBeInTheDocument();
    });
});
