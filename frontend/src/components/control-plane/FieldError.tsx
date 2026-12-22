/**
 * @file frontend/src/components/control-plane/FieldError.tsx
 * @description What the backend said about one setting, shown beside its
 * field (Z3): every page that saves settings uses it, so a validation error
 * never ends up only in a note far from the field.
 */
"use client";

import styles from "@/components/control-plane/control.module.css";

export function FieldError({ errors, name }: { errors: Record<string, string>; name: string }) {
    return errors[name] ? (
        <span className={styles.error} role="alert">
            {errors[name]}
        </span>
    ) : null;
}
