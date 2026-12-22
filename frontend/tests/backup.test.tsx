/**
 * @file frontend/tests/backup.test.tsx
 * @description The encrypted backup of SISTEMA (Z5, ADR-060).
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { Backup } from "@/components/control-plane/system/Backup";
import { chooseLanguage } from "@/lib/i18n";

import { stubFetch } from "./helpers";

const PASSPHRASE = "cavallo batteria graffetta";

describe("Backup", () => {
    beforeEach(() => chooseLanguage("it"));

    it("downloads only with a long passphrase typed twice", async () => {
        const fetch = stubFetch({
            "POST /api/system/backup": () => ({ body: "AEHUB-BACKUP" }),
        });
        const created = vi.fn(() => "blob:backup");
        vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
        vi.stubGlobal(
            "URL",
            Object.assign(URL, { createObjectURL: created, revokeObjectURL: vi.fn() })
        );
        render(<Backup />);

        const form = screen.getByRole("form", { name: "Fai un backup" });
        const download = within(form).getByRole("button", { name: "Scarica il backup" });
        fireEvent.change(within(form).getByLabelText("Passphrase"), {
            target: { value: "corta" },
        });
        expect(within(form).getByText(/Almeno 12 caratteri/)).toBeInTheDocument();
        expect(download).toBeDisabled();

        fireEvent.change(within(form).getByLabelText("Passphrase"), {
            target: { value: PASSPHRASE },
        });
        fireEvent.change(within(form).getByLabelText("Ripeti la passphrase"), {
            target: { value: PASSPHRASE + "!" },
        });
        expect(within(form).getByText("Le due passphrase sono diverse.")).toBeInTheDocument();
        expect(download).toBeDisabled();

        fireEvent.change(within(form).getByLabelText("Ripeti la passphrase"), {
            target: { value: PASSPHRASE },
        });
        fireEvent.click(download);

        await waitFor(() => expect(created).toHaveBeenCalled());
        const [, init] = fetch.mock.calls.find(([url]) =>
            String(url).endsWith("/api/system/backup")
        )!;
        expect(JSON.parse(String(init?.body))).toEqual({ passphrase: PASSPHRASE });
        expect(await within(form).findByRole("status")).toHaveTextContent(
            /Tienilo, con la passphrase, in due posti diversi/
        );
        // The passphrase does not stay on the page.
        expect(within(form).getByLabelText("Passphrase")).toHaveValue("");
    });

    it("restores only once the replacement is understood", async () => {
        const fetch = stubFetch({
            "POST /api/system/backup/restore": () => ({
                body: { tables: { app_settings: 3 }, rows: 42 },
            }),
        });
        render(<Backup />);

        const form = screen.getByRole("form", { name: "Ripristina un backup" });
        const restore = within(form).getByRole("button", { name: "Ripristina" });
        fireEvent.change(within(form).getByLabelText("File del backup"), {
            target: { files: [new File(["AEHUB-BACKUP"], "aehub-backup.aehub")] },
        });
        fireEvent.change(within(form).getByLabelText("Passphrase"), {
            target: { value: PASSPHRASE },
        });
        expect(restore).toBeDisabled();

        fireEvent.click(within(form).getByLabelText(/Ho capito/));
        fireEvent.click(restore);

        expect(await within(form).findByRole("status")).toHaveTextContent(
            "Ripristinato: 42 righe. Entra di nuovo con la chiave di accesso."
        );
        const [, init] = fetch.mock.calls.find(([url]) =>
            String(url).endsWith("/api/system/backup/restore")
        )!;
        const sent = init?.body as FormData;
        expect(sent.get("passphrase")).toBe(PASSPHRASE);
        expect(sent.get("confirm")).toBe("true");
    });

    it("says why a restore is refused", async () => {
        stubFetch({
            "POST /api/system/backup/restore": () => ({
                status: 422,
                body: { detail: "Passphrase sbagliata, oppure il file è stato modificato." },
            }),
        });
        render(<Backup />);

        const form = screen.getByRole("form", { name: "Ripristina un backup" });
        fireEvent.change(within(form).getByLabelText("File del backup"), {
            target: { files: [new File(["x"], "b.aehub")] },
        });
        fireEvent.change(within(form).getByLabelText("Passphrase"), {
            target: { value: "sbagliata sbagliata" },
        });
        fireEvent.click(within(form).getByLabelText(/Ho capito/));
        fireEvent.click(within(form).getByRole("button", { name: "Ripristina" }));

        expect(await within(form).findByRole("status")).toHaveTextContent(
            "Passphrase sbagliata, oppure il file è stato modificato."
        );
    });
});
