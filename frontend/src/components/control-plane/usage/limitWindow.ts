/**
 * @file frontend/src/components/control-plane/usage/limitWindow.ts
 * @description Time windows shared by plan settings and the two provider usage views.
 */

type Language = "en" | "it";

export function windowDuration(minutes: number | null, lang: Language, showHours = true) {
    if (minutes === 300) return lang === "it" ? "5 ore" : "5 hours";
    if (minutes === 10080) return lang === "it" ? "Settimana" : "Week";
    return minutes && showHours ? `${Math.round(minutes / 60)} h` : null;
}

export function resetDelay(seconds: number, lang: Language, precision: "minutes" | "hours") {
    if (precision === "minutes" && seconds < 3600)
        return `${Math.max(1, Math.round(seconds / 60))} min`;
    if (seconds >= 86400) return `${Math.round(seconds / 86400)} ${lang === "it" ? "g" : "d"}`;
    return `${Math.max(1, Math.round(seconds / 3600))} h`;
}

export function planWindowText(lang: Language, provider: "chatgpt" | "claude-code") {
    const it = lang === "it";
    return {
        // Claude labels unknown windows generically. ChatGPT shows their length.
        window: (minutes: number | null) =>
            windowDuration(minutes, lang, provider === "chatgpt") ?? (it ? "Finestra" : "Window"),
        used: (percent: number) => `${Math.round(percent)}% ${it ? "usato" : "used"}`,
        resets: (seconds: number) =>
            `${it ? "si azzera tra" : "resets in"} ${resetDelay(seconds, lang, "hours")}`,
        reportedAt: (at: string) => `${it ? "come riportato alle" : "as reported at"} ${at}`,
    };
}
