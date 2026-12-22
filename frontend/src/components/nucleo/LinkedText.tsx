/**
 * @file frontend/src/components/nucleo/LinkedText.tsx
 * @description A spoken answer in the conversation: its links clickable
 * (they open in the system browser in the desktop app), its citations chips.
 */
"use client";

import CitedText from "@/components/control-plane/CitedText";
import { splitLinks } from "@/lib/nucleo/links";

export default function LinkedText({ text }: { text: string }) {
    const parts = splitLinks(text);
    if (parts.every((part) => typeof part === "string")) {
        return <CitedText text={text} />;
    }
    return (
        <>
            {parts.map((part, index) =>
                typeof part === "string" ? (
                    <CitedText key={index} text={part} />
                ) : (
                    <a key={index} href={part.href} target="_blank" rel="noopener noreferrer">
                        {part.text}
                    </a>
                )
            )}
        </>
    );
}
