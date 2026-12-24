/**
 * @file frontend/src/components/nucleo/ProviderLogo.tsx
 * @description The provider's mark of a model ("provider:model"), small, as
 * T3 Code draws it beside a model's name: in the model picker by the command
 * bar and in the line where the model changed (roadmap point 6). Decorative:
 * the name next to it says which model it is. The brands' paths load after
 * the page (brandMarks.ts); until then, and for a provider without a brand,
 * the plain mark shows in the same place.
 */
"use client";

import { useEffect, useState } from "react";

import { brandOf, plainMarkOf, type Brand, type Mark } from "./providerMarks";
import styles from "./modelSwitch.module.css";

type Brands = Record<Brand, Mark>;
let loaded: Brands | null = null;
let loading: Promise<Brands> | null = null;

function loadBrands(): Promise<Brands> {
    loading ??= import("./brandMarks").then((module) => (loaded = module.BRANDS));
    return loading;
}

export default function ProviderLogo({ model }: { model: string }) {
    const brand = brandOf(model);
    const [brands, setBrands] = useState<Brands | null>(loaded);
    useEffect(() => {
        if (!brand || brands) return;
        let current = true;
        loadBrands()
            .then((found) => {
                if (current) setBrands(found);
            })
            .catch(() => {
                // Offline or a stale page: the plain mark stays.
            });
        return () => {
            current = false;
        };
    }, [brand, brands]);
    const mark = (brand && brands?.[brand]) || plainMarkOf(model);
    return (
        <svg
            className={styles.logo}
            viewBox={mark.viewBox}
            aria-hidden="true"
            focusable="false"
            data-provider={model ? model.split(":")[0] : "automatic"}
            data-brand={brand && brands ? brand : undefined}
            style={mark.color ? { color: mark.color } : undefined}
        >
            {mark.stroke ? (
                <path
                    d={mark.path}
                    fill="none"
                    stroke="currentColor"
                    strokeWidth={1.8}
                    strokeLinecap="round"
                    strokeLinejoin="round"
                />
            ) : (
                <path
                    d={mark.path}
                    fill="currentColor"
                    fillRule={mark.evenOdd ? "evenodd" : undefined}
                />
            )}
        </svg>
    );
}
