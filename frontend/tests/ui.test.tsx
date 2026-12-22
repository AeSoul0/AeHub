/**
 * @file frontend/tests/ui.test.tsx
 * @description The shared components of the Control Plane (Z2): Button,
 * Badge, Card, Field, Check, Toggle and Dialog render the element, the role
 * and the attributes the pages and their tests rely on.
 */
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import Dialog from "@/components/ui/Dialog";
import { Check, Field, Toggle } from "@/components/ui/Field";
import { Empty, Loading, LoadError } from "@/components/ui/LoadState";
import { chooseLanguage } from "@/lib/i18n";

describe("ui components", () => {
    it("a button is a plain button unless told otherwise", () => {
        const click = vi.fn();
        render(
            <>
                <Button onClick={click}>Save</Button>
                <Button type="submit" variant="go">
                    Send
                </Button>
            </>
        );
        const save = screen.getByRole("button", { name: "Save" });
        expect(save).toHaveAttribute("type", "button");
        fireEvent.click(save);
        expect(click).toHaveBeenCalledOnce();
        expect(screen.getByRole("button", { name: "Send" })).toHaveAttribute("type", "submit");
    });

    it("each variant has its own look, and a page class is kept", () => {
        render(
            <>
                <Button>a</Button>
                <Button variant="go">b</Button>
                <Button variant="danger" className="extra">
                    c
                </Button>
                <Button variant="link">d</Button>
            </>
        );
        const classes = ["a", "b", "c", "d"].map(
            (name) => screen.getByRole("button", { name }).className
        );
        expect(new Set(classes).size).toBe(4);
        expect(classes[2]).toContain("extra");
    });

    it("a badge carries its tone, none when neutral", () => {
        render(
            <>
                <Badge tone="ok">on</Badge>
                <Badge>off</Badge>
            </>
        );
        expect(screen.getByText("on")).toHaveAttribute("data-tone", "ok");
        expect(screen.getByText("off")).not.toHaveAttribute("data-tone");
    });

    it("a card is the element it is asked to be", () => {
        render(
            <Card as="section" aria-label="Index" amber data-depth={1}>
                text
            </Card>
        );
        const card = screen.getByRole("region", { name: "Index" });
        expect(card.tagName).toBe("SECTION");
        expect(card).toHaveAttribute("data-depth", "1");
        expect(card.className.split(" ")).toHaveLength(2);
    });

    it("a field labels its input, a check its box, a toggle is a switch", () => {
        const change = vi.fn();
        render(
            <>
                <Field>
                    Name
                    <input />
                </Field>
                <Check>
                    <input type="checkbox" />
                    Remember
                </Check>
                <Toggle aria-label="Memory" checked={false} onChange={change} />
            </>
        );
        expect(screen.getByLabelText("Name").tagName).toBe("INPUT");
        expect(screen.getByLabelText("Remember")).toHaveAttribute("type", "checkbox");
        const toggle = screen.getByRole("switch", { name: "Memory" });
        fireEvent.click(toggle);
        expect(change).toHaveBeenCalledOnce();
    });

    it("a dialog is modal", () => {
        render(<Dialog aria-label="Notice">body</Dialog>);
        expect(screen.getByRole("dialog", { name: "Notice" })).toHaveAttribute(
            "aria-modal",
            "true"
        );
    });

    it("loading is announced, empty is said, a failed read offers «Riprova»", () => {
        chooseLanguage("it");
        const retry = vi.fn();
        render(
            <>
                <Loading />
                <Empty />
                <LoadError error="503" onRetry={retry}>
                    Non disponibile:
                </LoadError>
            </>
        );
        expect(screen.getByRole("status")).toHaveTextContent("Caricamento…");
        expect(screen.getByText("Ancora niente qui.")).toBeInTheDocument();
        const alert = screen.getByRole("alert");
        expect(alert).toHaveTextContent("Non disponibile: 503");
        fireEvent.click(screen.getByRole("button", { name: "Riprova" }));
        expect(retry).toHaveBeenCalledOnce();
    });

    it("a failed read with nothing to retry has no button", () => {
        render(<LoadError error="gone" />);
        expect(screen.getByRole("alert")).toHaveTextContent("gone");
        expect(screen.queryByRole("button")).not.toBeInTheDocument();
    });
});
