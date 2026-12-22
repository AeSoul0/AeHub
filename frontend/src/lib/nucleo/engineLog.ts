/**
 * @file frontend/src/lib/nucleo/engineLog.ts
 * @description The engine's events as lines of the Nucleo's log, in Italian
 * or English: the time, the event, what it did and its kind; and the names of
 * the roles.
 */
import { catalog, type Lang } from "@/lib/i18n";
import type { EngineEvent, LogKind, LogLine } from "@/lib/nucleo/engine";
import { parseTime } from "@/lib/time";

// The worker roles by name (F8): a role chosen for a command or a subagent.
const ROLE_NAMES: Record<string, string> = {
    architect: "Architect",
    research: "Research",
    fast_worker: "Fast Worker",
    triage: "Triage",
};

export const roleName = (role: string | null | undefined) =>
    role ? (ROLE_NAMES[role] ?? role) : "";

// The engine's run ids all start with "run_": the part after it tells them apart.
const short = (id: string | null | undefined) => (id ? id.replace(/^run_/, "").slice(0, 4) : "");

// Backend timestamps are naive UTC.
export function clock(timestamp?: string): string {
    const parsed = timestamp ? parseTime(timestamp) : NaN;
    const date = Number.isNaN(parsed) ? new Date() : new Date(parsed);
    return date.toTimeString().slice(0, 8);
}

function kindOf(name: string): LogKind {
    const head = name.split(".")[0];
    // The Critic's verdicts and the retries they ask for (F8).
    if (head === "checker" || head === "retry") {
        return "critic";
    }
    if (["run", "model", "tool", "approval", "voice", "subagent"].includes(head)) {
        return head as LogKind;
    }
    return "other";
}

const TEXT = catalog("engineLog.TEXT", {
    en: {
        attempt: (attempt: number, max?: number) =>
            max === undefined ? `attempt ${attempt}` : `attempt ${attempt} of ${max}`,
        role: (role: string) => `role ${role}`,
        accepted: "accepted",
        unverified: "delivered without the Critic's check",
        skipped: "simple answer, not checked",
        diagnosisOnly: "read-only diagnosis",
        recovery: { retry: "retry", analyze: "analyze the error", repair: "analyze and repair" },
        rejected: "rejected",
        failed: "failed",
        retry: "new attempt",
        toolFailed: "failed",
        subagent: "subagent",
        budget: "monthly budget almost used up",
        plan: (done: number, total: number) => `plan: ${done} of ${total} steps done`,
    },
    it: {
        attempt: (attempt: number, max?: number) =>
            max === undefined ? `tentativo ${attempt}` : `tentativo ${attempt} di ${max}`,
        role: (role: string) => `ruolo ${role}`,
        accepted: "accettato",
        unverified: "consegnata senza il controllo del Critic",
        skipped: "risposta semplice, senza controllo",
        diagnosisOnly: "diagnosi in sola lettura",
        recovery: { retry: "riprova", analyze: "analizza l’errore", repair: "analizza e correggi" },
        rejected: "respinto",
        failed: "bocciato",
        retry: "nuovo tentativo",
        toolFailed: "fallito",
        subagent: "sub-agente",
        budget: "budget del mese quasi esaurito",
        plan: (done: number, total: number) => `piano: ${done} di ${total} passi fatti`,
    },
});

/** "attempt 2 of 3" for a Critic verdict or a retry; "" without an attempt. */
export function attemptText(event: EngineEvent, lang: Lang = "en"): string {
    if (event.attempt == null) {
        return "";
    }
    const max = event.details?.max_attempts;
    return TEXT[lang].attempt(event.attempt, typeof max === "number" ? max : undefined);
}

/** The log line for one engine event. */
export function describe(event: EngineEvent, lang: Lang = "en"): Omit<LogLine, "id"> {
    const t = TEXT[lang];
    const name = event.event_type;
    const status = typeof event.details?.status === "string" ? event.details.status : "";
    const reason = typeof event.details?.reason === "string" ? event.details.reason : "";
    const instruction =
        typeof event.details?.retry_instruction === "string" ? event.details.retry_instruction : "";
    let detail: string;

    switch (name) {
        case "run.started":
            detail = [`run ${short(event.run_id)}`, event.role ? t.role(roleName(event.role)) : ""]
                .filter(Boolean)
                .join(" · ");
            break;
        case "checker.accepted": {
            // ADR-118: a safe answer the Critic could not check, or still wanted retried.
            const unverified = event.details?.unverified;
            detail = [
                attemptText(event, lang),
                typeof unverified === "string" ? t.unverified : t.accepted,
                typeof unverified === "string" ? unverified : "",
            ]
                .filter(Boolean)
                .join(" · ");
            break;
        }
        case "checker.skipped":
            detail = reason === "diagnosis_only" ? t.diagnosisOnly : t.skipped;
            break;
        case "run.recovery_requested": {
            const mode = event.details?.mode;
            const source = event.details?.source_run_id;
            const action = mode === "analyze" || mode === "repair" ? mode : "retry";
            detail = [t.recovery[action], typeof source === "string" ? `run ${short(source)}` : ""]
                .filter(Boolean)
                .join(" · ");
            break;
        }
        case "checker.rejected":
            detail = [attemptText(event, lang), t.rejected, instruction]
                .filter(Boolean)
                .join(" · ");
            break;
        case "checker.failed":
            detail = [attemptText(event, lang), t.failed, reason].filter(Boolean).join(" · ");
            break;
        case "retry.requested":
            detail = attemptText(event, lang) || t.retry;
            break;
        case "model.called":
            detail = [
                event.model,
                event.tokens != null ? `${event.tokens} tok` : "",
                event.cost != null ? `$${event.cost.toFixed(4)}` : "",
                event.role,
            ]
                .filter(Boolean)
                .join(" · ");
            break;
        case "tool.proposed":
        case "tool.approval_required":
            detail = event.tool ?? "";
            break;
        case "tool.completed":
            detail = [event.tool, event.details?.succeeded === false ? t.toolFailed : "ok"]
                .filter(Boolean)
                .join(" · ");
            break;
        case "subagent.spawned":
            detail = `${roleName(event.role) || t.subagent} · ${short(event.run_id)}`;
            break;
        case "subagent.completed":
            detail = [roleName(event.role) || t.subagent, status.toLowerCase()]
                .filter(Boolean)
                .join(" · ");
            break;
        case "budget.warning":
            detail = t.budget;
            break;
        case "plan.updated": {
            const steps = Array.isArray(event.details?.steps)
                ? (event.details.steps as { status?: string }[])
                : [];
            detail = t.plan(
                steps.filter((step) => step.status === "done" || step.status === "skipped").length,
                steps.length
            );
            break;
        }
        default:
            detail = [`run ${short(event.run_id)}`, reason].filter(Boolean).join(" · ");
    }

    return {
        at: clock(event.timestamp),
        name,
        detail,
        risk: event.risk ? event.risk.toUpperCase() : undefined,
        kind:
            (name === "tool.completed" && event.details?.succeeded === false) ||
            name === "checker.failed"
                ? "deny"
                : kindOf(name),
    };
}
