/**
 * @file frontend/tests/TestLink.tsx
 * @description Render the link target in jsdom without requiring the Next.js router.
 */
import type { ComponentProps } from "react";

export default function TestLink({ href, children, ...rest }: ComponentProps<"a">) {
    return (
        <a href={href} {...rest}>
            {children}
        </a>
    );
}
