/**
 * @file frontend/src/lib/nucleo/models.ts
 * @description Models, keys and limits in the Control Plane (F4): what each
 * role does, the text of every setting in each interface language, and the
 * role chains the role editor turns into AEHUB_MODEL_ROLES.
 *
 * The role of a task is chosen by rules from its text, without a model; each
 * role then runs on its own chain "provider:model", the first entry first,
 * the others as fallbacks. The Critic (the supervisor) reviews every result
 * and must not share a model with any other role: the backend refuses such a
 * routing, and the editor says so before saving.
 *
 * Z2: the name and the help of every setting are in settingText.ts.
 */
import { type ProviderName, type RoleName, type SettingSource } from "@/lib/api/settings";
import { catalog, type Lang } from "@/lib/i18n";

export const ROLES: RoleName[] = ["architect", "research", "critic", "fast_worker", "triage"];
export const IMPLEMENTER_ROLES: RoleName[] = ["architect", "research", "fast_worker", "triage"];
export const PROVIDERS: ProviderName[] = [
    "openai",
    "openrouter",
    "local",
    "groq",
    "anthropic",
    "google",
    "mistral",
    "chatgpt",
    "claude_code",
    "vibe",
    "gemini_plan",
];
/** Always offered in the role editor. */
export const BASE_PROVIDERS: ProviderName[] = ["openai", "openrouter", "local"];

export const ROLE_INFO = catalog<Record<RoleName, { title: string; job: string }>>(
    "models.ROLE_INFO",
    {
        en: {
            architect: {
                title: "Architect",
                job: "Long tasks: code, design, refactoring, debugging.",
            },
            research: { title: "Research", job: "Research, analysis and comparisons." },
            critic: {
                title: "Critic · supervisor",
                job: "Checks the result of every run and has it redone when it is not right. Uses a model different from every other role.",
            },
            fast_worker: {
                title: "Fast Worker",
                job: "Repetitive work: tests, documents, conversions, extraction.",
            },
            triage: {
                title: "Triage",
                job: "Short, simple requests: the cheapest models go here.",
            },
        },
        it: {
            architect: {
                title: "Architect",
                job: "Compiti lunghi: codice, progettazione, refactoring, debug.",
            },
            research: { title: "Research", job: "Ricerche, analisi e confronti." },
            critic: {
                title: "Critic · supervisore",
                job: "Controlla il risultato di ogni run e lo fa rifare se non va. Usa un modello diverso da tutti gli altri ruoli.",
            },
            fast_worker: {
                title: "Fast Worker",
                job: "Lavori ripetitivi: test, documenti, conversioni, estrazioni.",
            },
            triage: {
                title: "Triage",
                job: "Richieste brevi e semplici: qui vanno i modelli più economici.",
            },
        },
    }
);

export const PROVIDER_LABELS = catalog<Record<ProviderName, string>>("models.PROVIDER_LABELS", {
    en: {
        openai: "OpenAI",
        openrouter: "OpenRouter",
        local: "Local server",
        groq: "Groq",
        anthropic: "Anthropic",
        google: "Google Gemini",
        mistral: "Mistral",
        chatgpt: "ChatGPT plan",
        claude_code: "Claude plan (Claude Code)",
        vibe: "Mistral plan (Vibe)",
        gemini_plan: "Gemini plan (Antigravity)",
    },
    it: {
        openai: "OpenAI",
        openrouter: "OpenRouter",
        local: "Server locale",
        groq: "Groq",
        anthropic: "Anthropic",
        google: "Google Gemini",
        mistral: "Mistral",
        chatgpt: "Piano ChatGPT",
        claude_code: "Piano Claude (Claude Code)",
        vibe: "Piano Mistral (Vibe)",
        gemini_plan: "Piano Gemini (Antigravity)",
    },
});

/**
 * The providers the role editor offers (P1, ADR-032): the base ones always,
 * a newer one (Groq, Anthropic, Gemini, Mistral) once its key is set, the
 * ChatGPT plan once it is connected (ADR-092), the Claude plan once Claude
 * Code is signed in with it (ADR-100), the Mistral plan once Vibe has a
 * key (ADR-101), the Gemini plan once Antigravity has a sign-in cached
 * (ADR-102), or when a saved chain already uses it, so an existing
 * routing never disappears.
 */
export function offeredProviders(
    providers: Partial<Record<ProviderName, { key: boolean }>>,
    used: ProviderName[] = []
): ProviderName[] {
    return PROVIDERS.filter(
        (provider) =>
            BASE_PROVIDERS.includes(provider) || providers[provider]?.key || used.includes(provider)
    );
}

/**
 * The providers of the role editor in groups, so eleven names read as three:
 * the ones with an API key, the ones signed in with a plan, and the local
 * server. What is in no group (a provider of a next version) lands in
 * "other", so it never disappears from the menu.
 */
const PROVIDER_GROUP_KEYS = ["keys", "plans", "local"] as const;
export type ProviderGroupKey = (typeof PROVIDER_GROUP_KEYS)[number];

const PROVIDER_GROUP_MEMBERS: Record<ProviderGroupKey, ProviderName[]> = {
    keys: ["openai", "openrouter", "groq", "anthropic", "google", "mistral"],
    plans: ["chatgpt", "claude_code", "vibe", "gemini_plan"],
    local: ["local"],
};

export const PROVIDER_GROUP_LABELS = catalog<Record<ProviderGroupKey, string>>(
    "models.PROVIDER_GROUP_LABELS",
    {
        en: { keys: "API keys", plans: "AI subscriptions", local: "Local server" },
        it: { keys: "Chiavi API", plans: "Abbonamenti AI", local: "Server locale" },
    }
);

export function groupedProviders(
    offered: ProviderName[]
): Array<{ key: ProviderGroupKey | "other"; providers: ProviderName[] }> {
    const groups: Array<{ key: ProviderGroupKey | "other"; providers: ProviderName[] }> =
        PROVIDER_GROUP_KEYS.map((key) => ({
            key,
            providers: PROVIDER_GROUP_MEMBERS[key].filter((provider) => offered.includes(provider)),
        }));
    const others = offered.filter(
        (provider) => !groups.some((group) => group.providers.includes(provider))
    );
    if (others.length > 0) groups.push({ key: "other", providers: others });
    return groups.filter((group) => group.providers.length > 0);
}

export const SOURCE_LABELS = catalog<Record<SettingSource, string>>("models.SOURCE_LABELS", {
    en: { database: "set here", environment: "from backend/.env", default: "default" },
    it: { database: "impostato qui", environment: "da backend/.env", default: "predefinito" },
});

export interface Target {
    provider: ProviderName;
    model: string;
}

export type Chains = Record<RoleName, Target[]>;

export function parseTarget(label: string): Target {
    const at = label.indexOf(":");
    const provider = label.slice(0, at) as ProviderName;
    return {
        provider: PROVIDERS.includes(provider) ? provider : "openai",
        model: at >= 0 ? label.slice(at + 1) : label,
    };
}

export function targetLabel(target: Target): string {
    return `${target.provider}:${target.model.trim()}`;
}

/** The chains of the custom roles as AEHUB_MODEL_ROLES; "" when none is custom. */
export function rolesJson(chains: Chains, custom: Record<RoleName, boolean>): string {
    const entries = ROLES.filter((role) => custom[role]).map((role) => [
        role,
        chains[role].filter((target) => target.model.trim()).map(targetLabel),
    ]);
    return entries.length ? JSON.stringify(Object.fromEntries(entries)) : "";
}

/** Models the Critic shares with another role: the backend refuses them. */
export function criticConflicts(chains: Chains): { role: RoleName; model: string }[] {
    const critic = new Set(chains.critic.map((target) => target.model.trim()).filter(Boolean));
    const shared: { role: RoleName; model: string }[] = [];
    for (const role of IMPLEMENTER_ROLES) {
        for (const target of chains[role]) {
            const model = target.model.trim();
            if (
                critic.has(model) &&
                !shared.some((entry) => entry.role === role && entry.model === model)
            ) {
                shared.push({ role, model });
            }
        }
    }
    return shared;
}

/** Roles whose custom chain has no model left: the backend refuses them too. */
export function emptyRoles(chains: Chains, custom: Record<RoleName, boolean>): RoleName[] {
    return ROLES.filter(
        (role) => custom[role] && !chains[role].some((target) => target.model.trim())
    );
}

/** "128k", "1M" context windows. */
export function contextLabel(tokens: number | null): string {
    if (!tokens) {
        return "";
    }
    return tokens >= 1_000_000
        ? `${+(tokens / 1_000_000).toFixed(1)}M`
        : `${Math.round(tokens / 1000)}k`;
}

/** Name and use of each key; the backend's text is the fallback. */
export const SECRET_TEXT = catalog<Record<string, { label: string; use: string }>>(
    "models.SECRET_TEXT",
    {
        en: {
            OPENAI_API_KEY: { label: "OpenAI", use: "models of the openai provider" },
            OPENROUTER_API_KEY: { label: "OpenRouter", use: "models of the openrouter provider" },
            GROQ_API_KEY: { label: "Groq", use: "models of the groq provider (optional)" },
            ANTHROPIC_API_KEY: {
                label: "Anthropic",
                use: "models of the anthropic provider (optional)",
            },
            GEMINI_API_KEY: {
                label: "Google Gemini",
                use: "models of the google provider (optional)",
            },
            MISTRAL_API_KEY: {
                label: "Mistral",
                use: "models of the mistral provider (optional)",
            },
            AEHUB_LOCAL_API_KEY: {
                label: "Local server",
                use: "local provider, if the server asks for one (optional)",
            },
            AEHUB_MQTT_PASSWORD: { label: "MQTT broker", use: "home devices (optional)" },
            ELEVENLABS_API_KEY: { label: "ElevenLabs", use: "cloud voice (optional)" },
            AEHUB_MCP_TOKENS: {
                label: "MCP tokens",
                use: "MCP servers with a login, as host=token,host=token (optional)",
            },
            XAI_API_KEY: { label: "SpaceXAI", use: "cloud voice SpaceXAI (optional)" },
            GOOGLE_CLIENT_ID: {
                label: "Google OAuth client id",
                use: "Google Calendar and Gmail (optional)",
            },
            GOOGLE_CLIENT_SECRET: {
                label: "Google OAuth client secret",
                use: "Google Calendar and Gmail (optional)",
            },
            GOOGLE_REFRESH_TOKEN: {
                label: "Google account",
                use: "the connected account; STRUMENTI → Google writes it (optional)",
            },
        },
        it: {
            OPENAI_API_KEY: { label: "OpenAI", use: "modelli del provider openai" },
            OPENROUTER_API_KEY: { label: "OpenRouter", use: "modelli del provider openrouter" },
            GROQ_API_KEY: { label: "Groq", use: "modelli del provider groq (facoltativa)" },
            ANTHROPIC_API_KEY: {
                label: "Anthropic",
                use: "modelli del provider anthropic (facoltativa)",
            },
            GEMINI_API_KEY: {
                label: "Google Gemini",
                use: "modelli del provider google (facoltativa)",
            },
            MISTRAL_API_KEY: {
                label: "Mistral",
                use: "modelli del provider mistral (facoltativa)",
            },
            AEHUB_LOCAL_API_KEY: {
                label: "Server locale",
                use: "provider local, se il server la chiede (facoltativa)",
            },
            AEHUB_MQTT_PASSWORD: { label: "Broker MQTT", use: "dispositivi di casa (facoltativa)" },
            ELEVENLABS_API_KEY: { label: "ElevenLabs", use: "voce nel cloud (facoltativa)" },
            AEHUB_MCP_TOKENS: {
                label: "Token MCP",
                use: "server MCP con login, come host=token,host=token (facoltativa)",
            },
            XAI_API_KEY: { label: "SpaceXAI", use: "voce nel cloud SpaceXAI (facoltativa)" },
            GOOGLE_CLIENT_ID: {
                label: "Client id OAuth di Google",
                use: "Google Calendar e Gmail (facoltativa)",
            },
            GOOGLE_CLIENT_SECRET: {
                label: "Client secret OAuth di Google",
                use: "Google Calendar e Gmail (facoltativa)",
            },
            GOOGLE_REFRESH_TOKEN: {
                label: "Account Google",
                use: "l'account collegato; lo scrive STRUMENTI → Google (facoltativa)",
            },
        },
    }
);

type IssueParams = Record<string, string>;

const SETUP =
    "Aggiungila con python scripts/aehub.py setup, poi riavvia con python scripts/aehub.py up.";

/** Each configuration issue in Italian, from its code and values; unknown codes keep the backend text. */
const ISSUE_TEXT: Partial<Record<string, (p: IssueParams) => string>> = {
    routing_invalid: (p) => `I modelli per ruolo non sono validi: ${p.error}`,
    chatgpt_signed_out: (p) =>
        `Il piano ChatGPT serve a ${p.roles}, ma non è collegato: IMPOSTAZIONI → Continua con ChatGPT.`,
    claude_code_missing: (p) =>
        `Il piano Claude serve a ${p.roles}, ma il programma Claude Code non c'è su questo computer: installalo, poi IMPOSTAZIONI → Piano Claude → Ricontrolla.`,
    claude_code_signed_out: (p) =>
        `Il piano Claude serve a ${p.roles}, ma Claude Code non ha fatto l'accesso con un piano Claude: IMPOSTAZIONI → Piano Claude → Continua con Claude.`,
    vibe_missing: (p) =>
        `Il piano Mistral serve a ${p.roles}, ma il programma Vibe non c'è su questo computer: installalo, poi IMPOSTAZIONI → Piano Mistral → Ricontrolla.`,
    vibe_signed_out: (p) =>
        `Il piano Mistral serve a ${p.roles}, ma Vibe non è collegato: IMPOSTAZIONI → Piano Mistral → Continua con Mistral.`,
    gemini_plan_missing: (p) =>
        `Il piano Gemini serve a ${p.roles}, ma la CLI di Antigravity (agy) non c'è su questo computer: installala, poi IMPOSTAZIONI → Piano Gemini → Ricontrolla.`,
    gemini_plan_signed_out: (p) =>
        `Il piano Gemini serve a ${p.roles}, ma Antigravity non ha un accesso memorizzato: IMPOSTAZIONI → Piano Gemini → Continua con Google.`,
    provider_key_missing: (p) =>
        `Il provider ${p.provider} serve a ${p.roles}, ma manca la chiave ${p.key}. ${SETUP}`,
    price_missing: (p) =>
        `Manca il prezzo di ${p.models}: il costo si stima con quello di un modello non in elenco (${p.price} USD per 1M token), quindi spesa e budget sono approssimati.`,
    window_unknown: (p) =>
        `La finestra di contesto di ${p.models} non è nota: ÆHub ipotizza ${p.cloud} token per un modello nel cloud e ${p.local} per uno locale. Imposta il valore vero in AEHUB_MODEL_CONTEXT.`,
    run_cost_above_budget: (p) =>
        `Una run può costare fino a ${p.run_cost} USD, più del budget mensile di ${p.monthly} USD.`,
    workspace_missing: (p) =>
        `La cartella di lavoro ${p.folder} non esiste: i tool sui file non funzioneranno. Si sceglie con python scripts/aehub.py setup.`,
    workspace_read_only: (p) => `Nella cartella di lavoro ${p.folder} non si può scrivere.`,
    voice_disabled: (p) =>
        p.packages
            ? `La voce ha bisogno di ${p.packages}: installa i requisiti del backend.`
            : "La voce è spenta (AEHUB_VOICE=off).",
    voice_cloud_key_missing: () =>
        "È scelta la voce di ElevenLabs, ma manca la chiave ELEVENLABS_API_KEY: le risposte le legge Piper.",
    voice_cloud_voice_missing: () =>
        "È scelta la voce di ElevenLabs, ma non è selezionata nessuna voce: le risposte le legge Piper.",
    voice_spacexai_key_missing: () =>
        "È scelta la voce di SpaceXAI, ma manca la chiave XAI_API_KEY: le risposte le legge Piper.",
    voice_wake_model_missing: (p) =>
        `La parola di attivazione è aurora, ma non c'è nessun modello in ${p.path}: il Nucleo non può ascoltarla.`,
    home_devices_invalid: (p) => `I dispositivi di casa sono spenti: ${p.error}`,
    home_broker_missing: (p) => `${p.devices} dispositivi di casa dichiarati, ma: ${p.error}`,
};

/** A configuration issue in the interface language; English is the backend's own text. */
export function issueText(
    issue: { code: string; message: string; params?: IssueParams },
    lang: Lang = "it"
): string {
    if (lang === "en") {
        return issue.message;
    }
    const text = ISSUE_TEXT[issue.code];
    return text && issue.params !== undefined ? text(issue.params) : issue.message;
}
