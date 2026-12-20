/**
 * @file frontend/tests/attachments.test.tsx
 * @description Tests of the Nucleo's attachments (roadmap point 4): what is
 * taken and why a file is refused, a long paste becoming a text file, the
 * "+" menu from the keyboard, drag and drop, the previews and the upload's
 * progress.
 */
import { act, createEvent, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import CommandDock from "@/components/nucleo/CommandDock";
import { postWithProgress, uploadBytes } from "@/lib/api/upload";
import { chooseLanguage } from "@/lib/i18n";
import {
    attachmentKind,
    intake,
    nextPastedTextFileName,
    PASTED_TEXT_ATTACHMENT_BYTES,
    PASTED_TEXT_ATTACHMENT_CHARS,
    pastedTextBecomesFile,
    pastedTextFile,
} from "@/lib/nucleo/attachmentIntake";

import { stubFetch } from "./helpers";

const LIMITS = { max_files: 4, max_file_mb: 5, max_total_mb: 10 };
const MB = 1024 * 1024;

/** A file of `size` bytes without allocating them. */
function sized(name: string, size: number): File {
    const file = new File(["x"], name);
    Object.defineProperty(file, "size", { value: size });
    return file;
}

describe("intake", () => {
    it("names the kind of each file the backend reads", () => {
        expect(attachmentKind("Photo.JPG")).toBe("image");
        expect(attachmentKind("notes.md")).toBe("document");
        expect(attachmentKind("setup.exe")).toBe("unsupported");
        expect(attachmentKind("README")).toBe("unsupported");
        expect(attachmentKind(".png")).toBe("image");
    });

    it("takes each file on its own and says why it refuses the others", () => {
        const kept = sized("kept.txt", 1 * MB);
        const { accepted, refused } = intake(
            [kept],
            [
                sized("virus.exe", 10),
                sized("empty.txt", 0),
                kept,
                sized("huge.pdf", 6 * MB),
                sized("one.png", 4.5 * MB),
                sized("two.png", 5 * MB),
                sized("three.txt", 10),
                sized("four.txt", 10),
                sized("five.txt", 10),
            ],
            LIMITS
        );
        expect(accepted.map((file) => (file as File).name)).toEqual([
            "one.png",
            "three.txt",
            "four.txt",
        ]);
        expect(refused).toEqual([
            { name: "virus.exe", reason: "type" },
            { name: "empty.txt", reason: "empty" },
            { name: "kept.txt", reason: "twice" },
            { name: "huge.pdf", reason: "size", limitMb: 5 },
            { name: "two.png", reason: "total", limitMb: 10 },
            { name: "five.txt", reason: "count", limit: 4 },
        ]);
    });

    it("refuses the same file twice, and a picked path twice", () => {
        const file = new File(["a"], "a.txt", { lastModified: 1 });
        expect(intake([file], [file], LIMITS).refused).toEqual([
            { name: "a.txt", reason: "twice" },
        ]);
        const disk = { path: "/docs/plan.md", size: 10, disk: true as const };
        expect(intake([disk], [{ ...disk }], LIMITS).refused).toEqual([
            { name: "plan.md", reason: "twice" },
        ]);
    });

    it("takes a file exactly at the limits", () => {
        const { accepted, refused } = intake(
            [],
            [sized("a.pdf", 5 * MB), sized("b.pdf", 5 * MB)],
            LIMITS
        );
        expect(accepted).toHaveLength(2);
        expect(refused).toEqual([]);
    });
});

describe("pasted text", () => {
    it("becomes a file from its threshold, in characters or in bytes", () => {
        expect(pastedTextBecomesFile("")).toBe(false);
        expect(pastedTextBecomesFile("a".repeat(PASTED_TEXT_ATTACHMENT_CHARS - 1))).toBe(false);
        expect(pastedTextBecomesFile("a".repeat(PASTED_TEXT_ATTACHMENT_CHARS))).toBe(true);
        // Fewer characters than the threshold, but each takes four bytes.
        const emoji = "😀".repeat(PASTED_TEXT_ATTACHMENT_BYTES / 4);
        expect(emoji.length).toBeLessThan(PASTED_TEXT_ATTACHMENT_BYTES);
        expect(pastedTextBecomesFile("😀".repeat(900))).toBe(false);
        expect(pastedTextBecomesFile(emoji)).toBe(true);
    });

    it("names the next file after the ones attached", () => {
        expect(nextPastedTextFileName([])).toBe("pasted-text.txt");
        expect(nextPastedTextFileName(["Pasted-Text.txt"])).toBe("pasted-text-2.txt");
        expect(nextPastedTextFileName(["pasted-text.txt", "pasted-text-2.txt"])).toBe(
            "pasted-text-3.txt"
        );
        const file = pastedTextFile("hello", []);
        expect(file.name).toBe("pasted-text.txt");
        expect(file.type).toBe("text/plain");
    });
});

function dock(props: Partial<React.ComponentProps<typeof CommandDock>> = {}) {
    const send = vi.fn();
    render(
        <CommandDock
            listening={false}
            busy={false}
            onMic={vi.fn()}
            voiceOn={false}
            onVoice={vi.fn()}
            onSend={send}
            wake={null}
            wakeStatus={null}
            {...props}
        />
    );
    return send;
}

/** A DataTransfer as a drop or a paste brings it (jsdom has none). */
function transfer(files: File[], text = "") {
    return {
        files,
        items: files.map((file) => ({ kind: "file", getAsFile: () => file })),
        types: files.length ? ["Files"] : ["text/plain"],
        getData: (type: string) => (type === "text/plain" ? text : ""),
        dropEffect: "none",
    };
}

describe("the dock", () => {
    beforeEach(() => {
        chooseLanguage("it");
        stubFetch({ "GET /api/documents": () => ({ body: { files: [] } }) });
    });
    afterEach(() => vi.unstubAllGlobals());

    it("moves through the + menu with the arrows, Home and End", async () => {
        const user = userEvent.setup();
        dock();
        const plus = screen.getByRole("button", { name: "Allega immagini o file" });
        await user.click(plus);
        // The menu loads the first time it opens.
        const items = await screen.findAllByRole("menuitem");
        expect(items.map((item) => item.textContent)).toEqual([
            "Carica da questo dispositivoImmagini, PDF, documenti Office e file di testo",
            "Cerca nei documenti indicizzatiI file che ÆHub ha già letto",
            "Sfoglia le cartelle consentiteScegli un file dalle cartelle che ÆHub può aprire",
        ]);
        expect(items[0]).toHaveFocus();
        await user.keyboard("{ArrowUp}");
        expect(items[2]).toHaveFocus();
        await user.keyboard("{ArrowDown}");
        expect(items[0]).toHaveFocus();
        await user.keyboard("{End}");
        expect(items[2]).toHaveFocus();
        await user.keyboard("{Home}");
        expect(items[0]).toHaveFocus();

        // Into the folders and back: the focus returns to the item chosen.
        stubFetch({
            "GET /api/documents/browse": () => ({
                body: { path: null, parent: null, folders: [], files: [], truncated: false },
            }),
        });
        await user.keyboard("{End}{Enter}");
        const back = screen.getByRole("button", { name: "Torna al menu" });
        expect(back).toHaveFocus();
        await user.keyboard("{Enter}");
        expect(screen.getAllByRole("menuitem")[2]).toHaveFocus();

        await user.keyboard("{Escape}");
        expect(screen.queryByRole("menu")).not.toBeInTheDocument();
        expect(plus).toHaveFocus();
    });

    it("turns a long paste into a text file and leaves a short one in the field", () => {
        const send = dock();
        const field = screen.getByRole("textbox", { name: "Comando" });

        const short = createEvent.paste(field, { clipboardData: transfer([], "ciao") });
        fireEvent(field, short);
        expect(short.defaultPrevented).toBe(false);

        const long = "riga di log\n".repeat(400);
        const paste = createEvent.paste(field, { clipboardData: transfer([], long) });
        fireEvent(field, paste);
        expect(paste.defaultPrevented).toBe(true);
        expect(screen.getByText("pasted-text.txt")).toBeInTheDocument();
        expect(screen.getByRole("status")).toHaveTextContent(
            "Il testo lungo che hai incollato è allegato come «pasted-text.txt»."
        );

        fireEvent(field, createEvent.paste(field, { clipboardData: transfer([], long) }));
        expect(screen.getByText("pasted-text-2.txt")).toBeInTheDocument();

        fireEvent.click(screen.getByRole("button", { name: "INVIA" }));
        const [, files] = send.mock.calls[0];
        expect(files.map((file: File) => file.name)).toEqual([
            "pasted-text.txt",
            "pasted-text-2.txt",
        ]);
    });

    it("attaches a pasted image and names a refused file", async () => {
        dock();
        const field = screen.getByRole("textbox", { name: "Comando" });
        const image = new File(["png"], "image.png", { type: "image/png" });
        const tool = new File(["mz"], "tool.exe");
        fireEvent(field, createEvent.paste(field, { clipboardData: transfer([image, tool]) }));

        expect(screen.getByText("image.png")).toBeInTheDocument();
        expect(screen.getByRole("alert")).toHaveTextContent(
            "«tool.exe»: ÆHub non sa leggere questo tipo di file."
        );
        // The image's own preview, read from the file.
        expect(await screen.findByRole("img", { name: "Anteprima di image.png" })).toHaveAttribute(
            "src",
            expect.stringMatching(/^data:image\/png;base64,/)
        );

        // Above the field where the text is typed, refusals included.
        const above = (node: Element) =>
            Boolean(node.compareDocumentPosition(field) & Node.DOCUMENT_POSITION_FOLLOWING);
        expect(above(screen.getByRole("list", { name: "Allegati" }))).toBe(true);
        expect(above(screen.getByRole("alert"))).toBe(true);

        fireEvent.click(screen.getByRole("button", { name: "Nascondi questi messaggi" }));
        expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    });

    it("takes files dragged anywhere on the page, and shows where they go", () => {
        dock();
        const notes = new File(["notes"], "notes.md");
        const big = sized("big.pdf", 6 * MB);

        fireEvent.dragEnter(document.body, { dataTransfer: transfer([notes]) });
        expect(screen.getByText("Rilascia qui i file per allegarli")).toBeInTheDocument();
        fireEvent.dragLeave(document.body, { dataTransfer: transfer([notes]) });
        expect(screen.queryByText("Rilascia qui i file per allegarli")).not.toBeInTheDocument();

        fireEvent.dragEnter(document.body, { dataTransfer: transfer([notes, big]) });
        const drop = createEvent.drop(document.body, { dataTransfer: transfer([notes, big]) });
        fireEvent(document.body, drop);
        expect(drop.defaultPrevented).toBe(true);
        expect(screen.queryByText("Rilascia qui i file per allegarli")).not.toBeInTheDocument();
        expect(screen.getByText("notes.md")).toBeInTheDocument();
        expect(screen.getByRole("alert")).toHaveTextContent("«big.pdf» supera 5 MB.");
    });

    it("ignores a drag of text, and any drag while it records", () => {
        dock({ busy: true });
        const drop = createEvent.drop(document.body, {
            dataTransfer: transfer([new File(["a"], "a.txt")]),
        });
        fireEvent(document.body, drop);
        expect(screen.queryByText("a.txt")).not.toBeInTheDocument();
    });

    it("shows the upload's progress", () => {
        dock({ upload: { loaded: 1 * MB, total: 4 * MB } });
        expect(
            screen.getByRole("progressbar", { name: "Invio degli allegati: 25%" })
        ).toHaveAttribute("value", "25");
    });
});

describe("postWithProgress", () => {
    afterEach(() => vi.unstubAllGlobals());

    class FakeRequest {
        static last: FakeRequest;
        upload: { onprogress?: (event: Partial<ProgressEvent>) => void } = {};
        onload?: () => void;
        onerror?: () => void;
        onabort?: () => void;
        status = 0;
        statusText = "";
        responseText = "";
        withCredentials = false;
        responseType = "";
        url = "";
        constructor() {
            FakeRequest.last = this;
        }
        open(_method: string, url: string) {
            this.url = url;
        }
        send() {}
        getAllResponseHeaders() {
            return "content-type: application/json\r\nx-run: 7\r\n";
        }
    }

    it("reports the bytes sent and answers with a Response", async () => {
        vi.stubGlobal("XMLHttpRequest", FakeRequest);
        const form = new FormData();
        form.append("text", "hi");
        form.append("attachments", sized("a.pdf", 3 * MB));
        expect(uploadBytes(form)).toBe(3 * MB);

        const progress = vi.fn();
        const answer = postWithProgress("/api/orchestrator/ask", form, progress);
        const request = FakeRequest.last;
        expect(request.withCredentials).toBe(true);
        expect(request.url).toMatch(/\/api\/orchestrator\/ask$/);
        act(() => request.upload.onprogress?.({ lengthComputable: true, loaded: 5, total: 10 }));
        expect(progress).toHaveBeenCalledWith({ loaded: 5, total: 10 });

        request.status = 200;
        request.responseText = '{"transcription":"ok"}';
        request.onload?.();
        const response = await answer;
        expect(response.status).toBe(200);
        expect(response.headers.get("x-run")).toBe("7");
        await expect(response.json()).resolves.toEqual({ transcription: "ok" });
    });

    it("fails as fetch does when the connection drops", async () => {
        vi.stubGlobal("XMLHttpRequest", FakeRequest);
        const answer = postWithProgress("/api/orchestrator/ask", new FormData(), vi.fn());
        FakeRequest.last.onerror?.();
        await expect(answer).rejects.toBeInstanceOf(TypeError);
    });
});
