/**
 * @file frontend/src/components/control-plane/documents/OcrSetting.tsx
 * @description OCR of scanned PDFs on the DOCUMENTI page (Z7, ADR-071):
 * on or off (AEHUB_DOCUMENTS_OCR), saved at once, with a warning when it is
 * on and Tesseract is not installed, so nothing would be read.
 */
"use client";

import { useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import { FieldError } from "@/components/control-plane/FieldError";
import { TEXT } from "@/components/control-plane/documents/documentsText";
import { Field } from "@/components/ui/Field";
import type { DocumentsView } from "@/lib/api/memory";
import { useSettings } from "@/lib/api/settings";
import { useLanguage } from "@/lib/i18n";
import Select from "@/components/ui/Select";

export default function OcrSetting({
    ocr,
    onSaved,
}: {
    ocr: DocumentsView["ocr"];
    onSaved: (note: string) => void;
}) {
    const t = TEXT[useLanguage()];
    const { save } = useSettings();
    const [busy, setBusy] = useState(false);
    const [errors, setErrors] = useState<Record<string, string>>({});

    const change = async (value: string) => {
        setBusy(true);
        const outcome = await save({ AEHUB_DOCUMENTS_OCR: value });
        setBusy(false);
        setErrors(outcome.errors);
        onSaved(outcome.ok ? t.ocrSaved : (outcome.message ?? t.notSaved));
    };

    return (
        <>
            <Field>
                {t.ocr}
                <Select
                    value={ocr.enabled ? "on" : "off"}
                    disabled={busy}
                    onChange={(event) => void change(event.target.value)}
                >
                    <option value="off">{t.ocrOff}</option>
                    <option value="on">{t.ocrOn}</option>
                </Select>
                <FieldError errors={errors} name="AEHUB_DOCUMENTS_OCR" />
            </Field>
            <p className={styles.help}>{t.ocrHelp}</p>
            {ocr.enabled && !ocr.available && <p className={styles.warn}>{t.ocrMissing}</p>}
        </>
    );
}
