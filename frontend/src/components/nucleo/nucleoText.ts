/**
 * @file frontend/src/components/nucleo/nucleoText.ts
 * @description What the parts of the Nucleo share: its texts in Italian and
 * English, the shape of a command's reply, and a few small helpers.
 */
import { catalog } from "@/lib/i18n";
import type { ChatLine } from "@/lib/nucleo/keep";
import type { Schemas } from "@/lib/api/types";

/**
 * A command's reply (POST /api/orchestrator/ask and /listen, and the
 * answer.final of a live command): a field is there only when it says
 * something.
 */
export type Reply = Schemas["CommandReply"];

/**
 * The state of a draft (ADR-079), shown as it is, in English: the
 * Architect's work, an answer the Critic may still send back, an answer that
 * will not change.
 */
export const DRAFT_STATES = ["processing", "refining", "final"] as const;
export type DraftState = (typeof DRAFT_STATES)[number];

export function isDraftState(value: unknown): value is DraftState {
    return DRAFT_STATES.includes(value as DraftState);
}

/**
 * Whether a draft has its own line. Voice off (written): as soon as it has
 * text. Voice on (spoken): only while it is refining, with or without text
 * (the Critic may have sent it back), and then the line shows no text.
 */
export function showsDraft(
    text: string | undefined,
    state: DraftState | undefined,
    written: boolean
): boolean {
    return written ? Boolean(text) : state === "refining";
}

/** A command as announced by answer.class (Z1-B). */
export interface Announced {
    guess: "simple" | "long";
    /** The median time of the past commands with the same guess, in seconds; null the first time. */
    estimate: number | null;
    since: number;
}

export const TEXT = catalog("nucleoText.TEXT", {
    en: {
        denied: "denied · the call does not start",
        allowed: "allowed",
        commandFailed: "Command failed:",
        stillWorking:
            "The connection was cut, but ÆHub is still working: the answer will appear here.",
        longTask: "This takes longer: ÆHub goes on working and the answer will appear here.",
        connectionLost: "The connection with ÆHub dropped: waiting for it to come back.",
        restarted:
            "ÆHub restarted while working on this command, so it stopped. Ask again if you still need it.",
        connectionBack:
            "The connection is back. If the command ended meanwhile, its answer is in the history.",
        reminder: "⏰ Reminder:",
        instant: "instant",
        draft: "draft",
        fullInRun: "Full answer, step by step, in the run's history",
        working: {
            simple: "Answering",
            long: "Working on it: this may take several steps",
        },
        usually: "usually about {s}",
        soFar: "{s} so far",
        micUnavailable: "Microphone not available:",
        micMissing: "The microphone is not available in this browser.",
        nothingHeard: "I heard nothing: try again closer to the microphone.",
        voiceFailed: "The voice did not arrive:",
        decisionFailed: "Decision not recorded:",
        stopFailed: "The run did not stop:",
        halted: "Engine stopped: the running runs stop and new ones are refused until you resume.",
        stopAllFailed: "Stop failed:",
        resumeFailed: "The engine does not restart:",
        panels: "Panels",
        conversation: "CONVERSATION",
        engine: "ENGINE",
        // The engine's real state is the chip's dot, green or red; the word
        // stays "Engine" (roadmap point 3).
        engineChip: "Engine",
        runsChip: "Runs",
        haltedButton: "ENGINE STOPPED · RESUME",
        confirmStop: "SURE? STOP EVERYTHING",
        stopAll: "STOP EVERYTHING",
        conversationTitle: "Conversation",
        conversationView: "Conversation view",
        chatTab: "CONVERSATION",
        historyTab: "HISTORY",
        openFailed: "The conversation did not open:",
        emptyChat: "Your commands and the answers appear here.",
        me: "You",
        system: "System",
        channels: { voice: "voice", text: "text" },
        engineTitle: "Engine",
        engineView: "Engine view",
        events: "EVENTS",
        runs: "RUNS",
        emptyLog: "Run events appear here while the engine works.",
        sendVoice: "Stop and send the voice",
        speak: "Speak",
        voiceOn: "Voice on: answers are also spoken. Click for written answers only",
        voiceOff: "Voice off: answers are written only. Click to hear them too",
        micOff: "The voice is off",
        command: "Command",
        placeholder: "Type a command…",
        send: "SEND",
        attach: "Attach images or files",
        agentOn:
            "Agents on: Aurora plans, uses its tools and checks the answer (Ctrl+Shift+A for Chat)",
        agentOff:
            "Chat: one quick answer, and Aurora asks before using the agents (Ctrl+Shift+A for the agents)",
        proposal: "Aurora proposes the agents",
        useAgents: "Use the agents",
        justAnswer: "Just answer",
        folderUp: "Up one folder",
        allowedFolders: "Allowed folders",
        loadingFolder: "Opening the folder…",
        emptyFolder: "No files to attach here.",
        folderFailed: "Could not open this folder.",
        folderTruncated: "Only the first files are shown.",
        searchIndexedFiles: "Search indexed files",
        searchingFiles: "Searching files…",
        noMatchingFiles: "No matching files.",
        noIndexedFiles: "No indexed files yet.",
        fileSearchFailed: "Could not search indexed files.",
        attachments: "Attachments",
        removeAttachment: (name: string) => `Remove ${name}`,
        attachmentPrompt: "Review the attached files.",
        hint: "SPACE to speak · drag the edge of the panels to make them taller",
        wake: {
            loading: (word: string) => `Wake word: loading «${word}»…`,
            listening: (word: string) => `Listening for «${word}»`,
            paused: (word: string) => `«${word}» paused while I listen or answer`,
            blocked: (word: string) => `Touch the page to start listening for «${word}»`,
            error: (word: string, detail: string) => `«${word}» not available: ${detail}`,
            speak: "speak now · it ends when you stop",
        },
    },
    it: {
        denied: "negata · la chiamata non parte",
        allowed: "consentita",
        commandFailed: "Comando fallito:",
        stillWorking:
            "La connessione si è interrotta, ma ÆHub sta ancora lavorando: la risposta arriverà qui.",
        longTask: "Ci vuole più tempo: ÆHub continua a lavorare e la risposta arriverà qui.",
        connectionLost: "La connessione con ÆHub si è interrotta: aspetto che torni.",
        restarted:
            "ÆHub si è riavviato mentre lavorava a questo comando, che quindi si è fermato. Ripetilo se ti serve ancora.",
        connectionBack:
            "La connessione è tornata. Se nel frattempo il comando è finito, la risposta è nella cronologia.",
        reminder: "⏰ Promemoria:",
        instant: "istantaneo",
        draft: "bozza",
        fullInRun: "Risposta completa, passo per passo, nello storico della run",
        working: {
            simple: "Sto rispondendo",
            long: "Ci lavoro: potrebbe richiedere più passi",
        },
        usually: "di solito circa {s}",
        soFar: "{s} finora",
        micUnavailable: "Microfono non disponibile:",
        micMissing: "Il microfono non è disponibile in questo browser.",
        nothingHeard: "Non ho sentito niente: riprova più vicino al microfono.",
        voiceFailed: "La voce non è arrivata:",
        decisionFailed: "Decisione non registrata:",
        stopFailed: "La run non si è fermata:",
        halted: "Motore fermato: le run in corso si fermano e le nuove sono rifiutate finché non riprendi.",
        stopAllFailed: "Stop non riuscito:",
        resumeFailed: "Il motore non riparte:",
        panels: "Pannelli",
        conversation: "CONVERSAZIONE",
        engine: "MOTORE",
        // The owner wants the English words here too (roadmap point 3).
        engineChip: "Engine",
        runsChip: "Runs",
        haltedButton: "MOTORE FERMO · RIPRENDI",
        confirmStop: "CONFERMI? FERMA TUTTO",
        stopAll: "FERMA TUTTO",
        conversationTitle: "Conversazione",
        conversationView: "Vista della conversazione",
        chatTab: "CONVERSAZIONE",
        historyTab: "CRONOLOGIA",
        openFailed: "La conversazione non si è aperta:",
        emptyChat: "Qui compaiono i tuoi comandi e le risposte.",
        me: "Tu",
        system: "Sistema",
        channels: { voice: "voce", text: "testo" },
        engineTitle: "Motore",
        engineView: "Vista del motore",
        events: "EVENTI",
        runs: "RUN",
        emptyLog: "Gli eventi delle run compaiono qui mentre il motore lavora.",
        sendVoice: "Ferma e invia la voce",
        speak: "Parla",
        voiceOn: "Voce attiva: le risposte sono anche lette. Clicca per averle solo scritte",
        voiceOff: "Voce spenta: le risposte sono solo scritte. Clicca per sentirle anche",
        micOff: "La voce è spenta",
        command: "Comando",
        placeholder: "Scrivi un comando…",
        send: "INVIA",
        attach: "Allega immagini o file",
        agentOn:
            "Agenti attivi: Aurora pianifica, usa gli strumenti e verifica la risposta (Ctrl+Shift+A per la Chat)",
        agentOff:
            "Chat: una risposta veloce, e Aurora chiede prima di usare gli agenti (Ctrl+Shift+A per gli agenti)",
        proposal: "Aurora propone gli agenti",
        useAgents: "Usa gli agenti",
        justAnswer: "Rispondi tu",
        folderUp: "Cartella superiore",
        allowedFolders: "Cartelle consentite",
        loadingFolder: "Apro la cartella…",
        emptyFolder: "Nessun file allegabile qui.",
        folderFailed: "Impossibile aprire questa cartella.",
        folderTruncated: "Mostro solo i primi file.",
        searchIndexedFiles: "Cerca nei file indicizzati",
        searchingFiles: "Cerco i file…",
        noMatchingFiles: "Nessun file corrispondente.",
        noIndexedFiles: "Nessun file indicizzato.",
        fileSearchFailed: "Impossibile cercare nei file indicizzati.",
        attachments: "Allegati",
        removeAttachment: (name: string) => `Rimuovi ${name}`,
        attachmentPrompt: "Esamina i file allegati.",
        hint: "SPAZIO per parlare · trascina il bordo dei pannelli per allungarli",
        wake: {
            loading: (word: string) => `Parola di attivazione: carico «${word}»…`,
            listening: (word: string) => `In ascolto di «${word}»`,
            paused: (word: string) => `«${word}» in pausa mentre ascolto o rispondo`,
            blocked: (word: string) => `Tocca la pagina per ascoltare «${word}»`,
            error: (word: string, detail: string) => `«${word}» non disponibile: ${detail}`,
            speak: "parla ora · finisce quando smetti",
        },
    },
});

/** Who says a line in the conversation, what, by which channel, with which note. */
export type Say = (
    who: ChatLine["who"],
    line: string,
    channel?: ChatLine["channel"],
    note?: string,
    runId?: string,
    /** The whole answer in markdown: the voice was off (ADR-087). */
    written?: boolean
) => void;

export { errorMessage as errorOf } from "@/lib/errors";

export const silence = () => 0;
export const CHAT_LIMIT = 100;
// A burst of run events reads the live runs once.
export const LIVE_REFRESH_MS = 300;
// The second click on "stop all" must come within this time.
export const CONFIRM_MS = 4000;

export async function detailOf(response: Response): Promise<string> {
    try {
        const body = await response.json();
        if (typeof body?.detail === "string") {
            return body.detail;
        }
    } catch {
        // not JSON
    }
    return `HTTP ${response.status}`;
}
