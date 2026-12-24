/**
 * @file frontend/src/app/page.tsx
 * @description Home: the Nucleo (F1), behind the session check. The Nucleo's
 * code loads once the session is valid (Z9, ADR-077): the access key form,
 * or the message that the backend does not answer, shows without first
 * downloading and running the whole Nucleo.
 */
"use client";

import { Suspense, lazy } from "react";

import AuthGate from "@/components/control-plane/AuthGate";

const Nucleo = lazy(() => import("@/components/nucleo/Nucleo"));

export default function Home() {
    return (
        <AuthGate>
            <Suspense fallback={null}>
                <Nucleo />
            </Suspense>
        </AuthGate>
    );
}
