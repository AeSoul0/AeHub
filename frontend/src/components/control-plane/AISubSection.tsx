/**
 * @file frontend/src/components/control-plane/AISubSection.tsx
 * @description The "AI subscriptions" section of SETTINGS: the owner's plans
 * through each AI's own program, one card each - the ChatGPT plan (ADR-092),
 * the Gemini plan through Antigravity (ADR-102), the Claude plan (ADR-100)
 * and the Mistral plan through Vibe (ADR-101). The sign-in is each program's
 * own: ÆHub never sees the credentials. The API keys of the pay-as-you-go
 * providers stay in the Keys section.
 */
"use client";

import ChatGPTPlanCard from "@/components/control-plane/ChatGPTPlanCard";
import ClaudeCodeCard from "@/components/control-plane/ClaudeCodeCard";
import GeminiPlanCard from "@/components/control-plane/GeminiPlanCard";
import VibeCard from "@/components/control-plane/VibeCard";
import styles from "@/components/control-plane/control.module.css";
import providerStyles from "./providers.module.css";
import { catalog, useLanguage } from "@/lib/i18n";

const TEXT = catalog("AISubSection.TEXT", {
    en: {
        title: "AI subscriptions",
        help: "Connect your accounts through the providers' own apps, then assign their models to roles.",
    },
    it: {
        title: "Abbonamenti AI",
        help: "Collega i tuoi account tramite le app dei provider, poi assegna i modelli ai ruoli.",
    },
});

export default function AISubSection({ onChange }: { onChange?: () => void }) {
    const lang = useLanguage();
    const t = TEXT[lang];
    return (
        <section className={styles.section} aria-label={t.title}>
            <h2 className={styles.h2}>{t.title}</h2>
            <p className={styles.help}>{t.help}</p>
            <div className={`${providerStyles.list} ${providerStyles.plans}`}>
                <ChatGPTPlanCard onChange={onChange} />
                <ClaudeCodeCard onChange={onChange} />
                <VibeCard onChange={onChange} />
                <GeminiPlanCard onChange={onChange} />
            </div>
        </section>
    );
}
