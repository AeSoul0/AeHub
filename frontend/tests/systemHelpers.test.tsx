/**
 * @file frontend/tests/systemHelpers.test.tsx
 * @description Formatting system metrics, startup parameters and recorder queries.
 */
import { beforeEach, describe, expect, it } from "vitest";

import { groupParameters, plainValue } from "@/lib/api/startupParameters";
import {
    bytesText,
    eventTime,
    metricText,
    recorderQuery,
    schemaText,
    uptimeText,
    voiceText,
} from "@/lib/api/system";
import { chooseLanguage } from "@/lib/i18n";
import { describe as describeEvent } from "@/lib/nucleo/engineLog";
import { VOICE_SETTINGS } from "@/lib/nucleo/voice";

beforeEach(() => chooseLanguage("it"));

describe("system helpers", () => {
    it("say sizes, times and metrics the Italian way", () => {
        expect(bytesText(300 * 1024 * 1024, "it")).toBe("300 MB");
        expect(bytesText(2.5 * 1024 ** 3, "it")).toBe("2,5 GB");
        expect(bytesText(512, "it")).toBe("512 B");
        expect(uptimeText(40, "it")).toBe("40 s");
        expect(uptimeText(3700, "it")).toBe("1 h 1 min");
        expect(uptimeText(3 * 86_400 + 4 * 3600, "it")).toBe("3 g 4 h");
        expect(metricText("success_rate", 0.9545, "it")).toBe("95,5%");
        expect(metricText("mean_cost", 0.0012, "it")).toBe("$0.0012");
        expect(metricText("mean_latency_seconds", 0.25, "it")).toBe("0.25 s");
        expect(metricText("cases", 44, "it")).toBe("44");
    });

    it("say whether the database schema is up to date", () => {
        expect(schemaText("0001", "0001", "it")).toBe("0001, aggiornato");
        expect(schemaText("0001", "0002", "it")).toBe("0001, da aggiornare a 0002");
        expect(schemaText(null, "0001", "it")).toBe("non migrato (ultima 0001)");
    });

    it("name the local models in memory", () => {
        expect(voiceText({ kind: "stt", config: ["base", "it"], idle_seconds: 180 }, "it")).toBe(
            "Whisper base, ferma da 3 min"
        );
        expect(
            voiceText(
                { kind: "tts", config: ["piper", "it_IT-paola-medium"], idle_seconds: 5 },
                "it"
            )
        ).toBe("Piper it_IT-paola-medium, ferma da 5 s");
        expect(
            voiceText(
                {
                    kind: "tts",
                    config: ["elevenlabs", "v1", "m", "it_IT-paola-medium"],
                    idle_seconds: 5,
                },
                "it"
            )
        ).toBe("Piper it_IT-paola-medium (riserva di ElevenLabs), ferma da 5 s");
        expect(
            voiceText(
                {
                    kind: "tts",
                    config: ["spacexai", "eve", "it", "it_IT-paola-medium"],
                    idle_seconds: 5,
                },
                "it"
            )
        ).toBe("Piper it_IT-paola-medium (riserva di SpaceXAI), ferma da 5 s");
        expect(
            voiceText({ kind: "embedder", config: ["all-MiniLM-L6-v2"], idle_seconds: 60 }, "en")
        ).toBe("all-MiniLM-L6-v2 (memory), idle for 1 min");
    });

    it("show an event's day and time in local time", () => {
        const local = new Date(Date.parse("2026-11-06T23:30:05Z"));
        const pad = (value: number) => String(value).padStart(2, "0");
        expect(eventTime("2026-11-06T23:30:05")).toBe(
            `${pad(local.getDate())}/${pad(local.getMonth() + 1)} ${local.toTimeString().slice(0, 8)}`
        );
        expect(eventTime(undefined)).toBe("");
    });

    it("tell runs apart by what follows run_", () => {
        expect(describeEvent({ event_type: "run.started", run_id: "run_ab12cd34" }).detail).toBe(
            "run ab12"
        );
        expect(
            describeEvent({ event_type: "subagent.spawned", run_id: "run_9c1d", role: "research" })
                .detail
        ).toBe("Research · 9c1d");
    });

    it("leave empty filters out of the recorder query", () => {
        expect(recorderQuery({ q: " luce ", event_type: "", run_id: "run-1" })).toBe(
            "?q=luce&run_id=run-1"
        );
        expect(recorderQuery({ q: "", event_type: "", run_id: "" })).toBe("");
    });

    it("put the voice switch on the VOCE page", () => {
        expect(VOICE_SETTINGS.slice(0, 2)).toEqual(["AEHUB_VOICE", "AEHUB_VOICE_IDLE_MINUTES"]);
    });
});

describe("startup parameters in plain words", () => {
    const item = (name: string, value: string | null) => ({
        name,
        value,
        source: "environment" as const,
    });

    it("says where things are and who can connect", () => {
        expect(plainValue(item("POSTGRES_URL", "postgresql://127.0.0.1:62415/aehub"), "en")).toBe(
            "On this computer, port 62415"
        );
        expect(plainValue(item("POSTGRES_URL", "postgresql://db.lan:5432/x"), "en")).toBe(
            "On db.lan"
        );
        expect(plainValue(item("REDIS_URL", "memory://"), "en")).toBe(
            "Inside the app, nothing else needed"
        );
        expect(plainValue(item("AEHUB_EVENT_BUS", "redis"), "it")).toBe("Tramite Redis");
        expect(plainValue(item("AEHUB_HOST", "0.0.0.0"), "en")).toBe(
            "Every device on your network"
        );
        expect(plainValue(item("FRONTEND_URL", "http://127.0.0.1:62421"), "it")).toBe(
            "Su questo computer, porta 62421"
        );
        expect(plainValue(item("ENVIRONMENT", "desktop"), "it")).toBe("App desktop");
        expect(plainValue(item("AEHUB_TELEMETRY_CONSOLE", "0"), "en")).toBe("Off");
        expect(plainValue(item("OPENAI_BASE_URL", "https://api.openai.com/v1"), "en")).toBe(
            "OpenAI's own service"
        );
        expect(plainValue(item("OPENROUTER_BASE_URL", "http://127.0.0.1:4000/v1"), "en")).toBe(
            "Your own address: 127.0.0.1"
        );
        expect(plainValue(item("AEHUB_ALLOWED_ORIGINS", null), "en")).toBe("None");
        // Folders are shown as they are.
        expect(
            plainValue(item("AEHUB_DATA_DIR", "C:\\Users\\me\\AppData\\Local\\AEHub"), "en")
        ).toBe("C:\\Users\\me\\AppData\\Local\\AEHub");
    });

    it("groups them by theme and keeps one it does not know", () => {
        const groups = groupParameters([
            item("OPENAI_BASE_URL", null),
            item("AEHUB_SOMETHING_NEW", "1"),
            item("POSTGRES_URL", null),
            item("AEHUB_DATA_DIR", null),
        ]);
        expect(groups.map((entry) => [entry.group, entry.items.map((i) => i.name)])).toEqual([
            ["data", ["AEHUB_DATA_DIR", "POSTGRES_URL"]],
            ["engine", ["AEHUB_SOMETHING_NEW"]],
            ["models", ["OPENAI_BASE_URL"]],
        ]);
    });
});
