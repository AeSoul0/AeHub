/**
 * @file frontend/src/components/control-plane/tools/toolsText.ts
 * @description The texts of the STRUMENTI page in English and Italian, and
 * what its parts share: the tones of an MCP server's state and the risks a
 * tool may have.
 */
import type { McpServerStatus, Risk, SandboxState } from "@/lib/api/tools";
import { catalog } from "@/lib/i18n";

export { errorMessage as message } from "@/lib/errors";

export type Tone = "ok" | "warn" | "bad";

export const MCP_TONES: Record<McpServerStatus["state"], Tone> = {
    connected: "ok",
    error: "bad",
    login: "warn",
    waiting: "warn",
};

export const SANDBOX_TONES: Record<SandboxState, Tone> = {
    ready: "ok",
    service: "ok",
    not_running: "warn",
    not_installed: "warn",
};

export const TEXT = catalog("toolsText.TEXT", {
    en: {
        riskChoices: { high: "high: always asks", medium: "medium", low: "low" } as Record<
            Risk,
            string
        >,
        mcpStates: {
            connected: "connected",
            error: "not answering",
            login: "wants a sign-in",
            waiting: "not checked yet",
        } as Record<McpServerStatus["state"], string>,
        toolState: (name: string, enabled: boolean) => `${name} ${enabled ? "on" : "off"}`,
        alwaysAsks: "always asks for approval",
        network: "network",
        file: "file",
        modifiesFiles: "modifies files",
        external: "external content",
        risk: "Risk",
        riskOf: (name: string) => `Risk of ${name}`,
        noSkill: "No skill is on:",
        importThem: "import and turn them on",
        noMcp: "No MCP server connected: add one under Boundaries, then Reconnect.",
        noTools: "No tools at the moment.",
        notSaved: "Not saved.",
        unavailable: "Tools not available:",
        loading: "Loading the tools…",
        riskHigh: (name: string) => `${name} asks for approval on every call again.`,
        lowerTitle: (name: string) => `Lower the risk of ${name}?`,
        lowerBody: "It may run without your approval.",
        lowerConfirm: "Lower the risk",
        riskLowered: (name: string, risk: Risk) =>
            `${name} is now ${risk === "low" ? "low" : "medium"} risk: it no longer asks for approval.`,
        reconnected: "MCP servers checked again.",
        reconnectFailed: "Reconnecting failed:",
        toolOn: (name: string) => `${name} is on from the next run.`,
        toolOff: (name: string) => `${name} is off from the next run.`,
        title: "TOOLS",
        active: (active: number, total: number) => `${active} of ${total} tools on`,
        gateway:
            "Every call goes through the Tool Gateway: policy, approvals, provenance, audit and budget. A tool that is off is not shown to the agent and, if it asks for it anyway, the call is refused. After external content every high-risk action waits for your approval.",
        index: "Skill index",
        indexHelp:
            "Before each run the index picks from the task's text the tools it needs: the agent sees only those, and an instruction hidden in a page cannot call others.",
        on: "on",
        off: "off",
        perRun: "Tools per run",
        save: "Save",
        indexSaved: "Index saved: it applies from the next run.",
        indexOff: "Off: every run sees all the tools that are on.",
        indexActive: (topK: number, tools: number) =>
            `Each run sees at most ${topK} of ${tools} tools. Which ones it chose is in the run's view.`,
        indexAll: (tools: number, topK: number) =>
            `${tools} tools are on, no more than ${topK}: every run sees them all.`,
        catalog: "Catalog",
        skills: (count: number) => `${count} skills`,
        stale: "Off but no longer present:",
        cleaned: "List cleaned.",
        removeFromList: "Remove from the list",
        boundaries: "Boundaries",
        folders: "Folders of the agents",
        foldersHelp: "The working folder is chosen at start, by the launcher or with",
        agentFoldersHelp:
            "Add the folders the agents may use: list, find, read and write files there. Replacing or deleting a file always waits for your approval. ÆHub's own files, hidden files (.ssh, .env…) and AppData stay out of reach.",
        working: "working folder",
        folderN: (index: number) => `Agent folder ${index}`,
        removeFolder: (index: number) => `Remove folder ${index}`,
        addFolder: "+ add a folder",
        saveFolders: "Save the folders",
        foldersSaved: "Folders saved: the agents use them from the next call.",
        folderInvalid: "Write the full path of each folder.",
        exists: "exists",
        notYet: "does not exist yet",
        hosts: "API hosts",
        hostsHelp:
            "The API answers only to these names, against DNS rebinding. More are added at start with",
        allowedServers: "Allowed MCP servers",
        serversHelp:
            "The MCP client connects only to these addresses (https, or http only to this computer); empty means none. What an MCP server returns always counts as external content, and each of its tools asks for your approval until you lower its risk in the catalog.",
        serverN: (index: number) => `MCP server ${index}`,
        removeServer: (index: number) => `Remove server ${index}`,
        addServer: "+ add a server",
        serversSaved: "MCP servers saved.",
        saveServers: "Save the servers",
        serverInvalid: "One http(s) address per line, without credentials.",
        mcpServers: "MCP servers",
        tokenHelpStart: "A server that asks for a login needs a token: it goes in the keyring as",
        tokenHelpMid: "comma-separated) with",
        tokenHelpEnd: "The token goes only to its host. After a new token, reconnect.",
        serverStates: "State of the MCP servers",
        connectedTools: (label: string, count: number) => `${label} · ${count} tools`,
        tokenSet: "token in the keyring",
        noToken: "no token",
        signIn: "Sign in",
        signOut: "Sign out",
        signedInBadge: "signed in",
        signInHelp:
            "A server that offers OAuth needs no token: Sign in opens its page, and ÆHub keeps the sign-in in the keyring (or the vault) and renews it by itself.",
        signedIn: "Signed in to the MCP server.",
        signInRefused: "The MCP server's sign-in was not allowed.",
        signedOut: "Signed out of the MCP server.",
        signInFailed: "Sign-in failed:",
        noServers: "No server allowed.",
        reconnect: "Reconnect",
        sandbox: "Docker sandbox",
        dockerState: {
            ready: "available",
            service: "available (sandbox service)",
            not_running: "installed but not running",
            not_installed: "not installed",
        } as Record<SandboxState, string>,
        dockerHelp: {
            not_running:
                "Start Docker Desktop: until then Python and shell answer that Docker is off. ÆHub never runs code on this computer outside the sandbox.",
            not_installed:
                "Python and shell are off, and the assistant is not offered them. ÆHub never runs code on this computer outside the sandbox: install Docker Desktop to turn them on, then open this page again.",
        } as Partial<Record<SandboxState, string>>,
        image: "Image",
        memory: "Memory",
        net: "Network",
        netOn: "on",
        netOff: "off: the code does not reach the internet",
        wasi: "Python without Docker",
        wasiOn: "on",
        wasiFirstUse: "(downloaded at first use)",
        wasiOff: "off",
        wasiHelp: {
            not_running:
                "Until Docker Desktop starts, Python runs without Docker: in WebAssembly, with the standard library only, no network and no file of this computer. The shell waits for Docker.",
            not_installed:
                "Python runs without Docker: in WebAssembly, with the standard library only, no network and no file of this computer. The shell needs Docker Desktop. ÆHub never runs code on this computer outside a sandbox.",
        } as Partial<Record<SandboxState, string>>,
    },
    it: {
        riskChoices: { high: "alto: chiede sempre", medium: "medio", low: "basso" } as Record<
            Risk,
            string
        >,
        mcpStates: {
            connected: "collegato",
            error: "non risponde",
            login: "chiede l'accesso",
            waiting: "non ancora controllato",
        } as Record<McpServerStatus["state"], string>,
        toolState: (name: string, enabled: boolean) => `${name} ${enabled ? "attivo" : "spento"}`,
        alwaysAsks: "chiede sempre approvazione",
        network: "rete",
        file: "file",
        modifiesFiles: "modifica file",
        external: "contenuto esterno",
        risk: "Rischio",
        riskOf: (name: string) => `Rischio di ${name}`,
        noSkill: "Nessuna skill accesa:",
        importThem: "importale e accendile",
        noMcp: "Nessun server MCP collegato: aggiungilo in Confini, poi Ricollega.",
        noTools: "Nessun tool in questo momento.",
        notSaved: "Non salvato.",
        unavailable: "Strumenti non disponibili:",
        loading: "Carico gli strumenti…",
        riskHigh: (name: string) => `${name} chiede di nuovo l'approvazione a ogni chiamata.`,
        lowerTitle: (name: string) => `Abbassare il rischio di ${name}?`,
        lowerBody: "Potrà essere eseguito senza la tua approvazione.",
        lowerConfirm: "Abbassa il rischio",
        riskLowered: (name: string, risk: Risk) =>
            `${name} ora è a rischio ${risk === "low" ? "basso" : "medio"}: non chiede più l'approvazione.`,
        reconnected: "Server MCP ricontrollati.",
        reconnectFailed: "Ricollegamento non riuscito:",
        toolOn: (name: string) => `${name} è attivo dalla prossima run.`,
        toolOff: (name: string) => `${name} è spento dalla prossima run.`,
        title: "STRUMENTI",
        active: (active: number, total: number) => `${active} tool attivi su ${total}`,
        gateway:
            "Ogni chiamata passa dal Tool Gateway: policy, approvazioni, provenienza, audit e budget. Un tool spento non viene mostrato all'agente e, se lo chiede lo stesso, la chiamata è rifiutata. Dopo un contenuto esterno ogni azione a rischio alto aspetta la tua approvazione.",
        index: "Indice delle skill",
        indexHelp:
            "Prima di ogni run l'indice sceglie dal testo del compito i tool che servono: l'agente vede solo quelli, e un'istruzione nascosta in una pagina non può chiamarne altri.",
        on: "acceso",
        off: "spento",
        perRun: "Tool per run",
        save: "Salva",
        indexSaved: "Indice salvato: vale dalla prossima run.",
        indexOff: "Spento: ogni run vede tutti i tool attivi.",
        indexActive: (topK: number, tools: number) =>
            `Ogni run vede al massimo ${topK} tool su ${tools}. Quali ha scelto lo trovi nella vista della run.`,
        indexAll: (tools: number, topK: number) =>
            `I tool attivi sono ${tools}, non più di ${topK}: ogni run li vede tutti.`,
        catalog: "Catalogo",
        skills: (count: number) => `${count} skill`,
        stale: "Spenti ma non più presenti:",
        cleaned: "Elenco ripulito.",
        removeFromList: "Togli dall'elenco",
        boundaries: "Confini",
        folders: "Cartelle degli agenti",
        foldersHelp: "La cartella di lavoro si sceglie all'avvio, dal launcher o da",
        agentFoldersHelp:
            "Aggiungi le cartelle che gli agenti possono usare: elencare, cercare, leggere e scrivere file lì dentro. Sostituire o eliminare un file aspetta sempre la tua approvazione. I file di ÆHub, i file nascosti (.ssh, .env…) e AppData restano fuori portata.",
        working: "cartella di lavoro",
        folderN: (index: number) => `Cartella degli agenti ${index}`,
        removeFolder: (index: number) => `Togli la cartella ${index}`,
        addFolder: "+ aggiungi una cartella",
        saveFolders: "Salva le cartelle",
        foldersSaved: "Cartelle salvate: gli agenti le usano dalla prossima chiamata.",
        folderInvalid: "Scrivi il percorso completo di ogni cartella.",
        exists: "esiste",
        notYet: "non esiste ancora",
        hosts: "Host dell'API",
        hostsHelp:
            "L'API risponde solo a questi nomi, contro il DNS rebinding. Si aggiungono all'avvio con",
        allowedServers: "Server MCP consentiti",
        serversHelp:
            "Il client MCP si collega solo a questi indirizzi (https, o http solo verso questo computer); vuoto vuol dire nessuno. Quello che un server MCP restituisce conta sempre come contenuto esterno, e ogni suo tool chiede la tua approvazione finché non ne abbassi il rischio nel catalogo.",
        serverN: (index: number) => `Server MCP ${index}`,
        removeServer: (index: number) => `Togli il server ${index}`,
        addServer: "+ aggiungi un server",
        serversSaved: "Server MCP salvati.",
        saveServers: "Salva i server",
        serverInvalid: "Un indirizzo http(s) per riga, senza credenziali.",
        mcpServers: "Server MCP",
        tokenHelpStart: "Un server che chiede un login vuole un token: va nel keyring come",
        tokenHelpMid: "separati da virgole) con",
        tokenHelpEnd: "Il token va solo al suo host. Dopo un token nuovo, ricollega.",
        serverStates: "Stato dei server MCP",
        connectedTools: (label: string, count: number) => `${label} · ${count} tool`,
        tokenSet: "token nel keyring",
        noToken: "senza token",
        signIn: "Accedi",
        signOut: "Esci",
        signedInBadge: "accesso fatto",
        signInHelp:
            "Un server che offre OAuth non ha bisogno di token: Accedi apre la sua pagina, e ÆHub tiene l'accesso nel keyring (o nella cassaforte) e lo rinnova da solo.",
        signedIn: "Accesso al server MCP fatto.",
        signInRefused: "L'accesso al server MCP non è stato concesso.",
        signedOut: "Uscito dal server MCP.",
        signInFailed: "Accesso non riuscito:",
        noServers: "Nessun server consentito.",
        reconnect: "Ricollega",
        sandbox: "Sandbox Docker",
        dockerState: {
            ready: "disponibile",
            service: "disponibile (servizio sandbox)",
            not_running: "installato ma spento",
            not_installed: "non installato",
        } as Record<SandboxState, string>,
        dockerHelp: {
            not_running:
                "Avvia Docker Desktop: fino ad allora Python e shell rispondono che Docker è spento. ÆHub non esegue mai codice su questo computer fuori dalla sandbox.",
            not_installed:
                "Python e shell sono spenti, e l'assistente non li vede nemmeno. ÆHub non esegue mai codice su questo computer fuori dalla sandbox: installa Docker Desktop per accenderli, poi riapri questa pagina.",
        } as Partial<Record<SandboxState, string>>,
        image: "Immagine",
        memory: "Memoria",
        net: "Rete",
        netOn: "accesa",
        netOff: "spenta: il codice non esce su internet",
        wasi: "Python senza Docker",
        wasiOn: "acceso",
        wasiFirstUse: "(scaricato al primo uso)",
        wasiOff: "spento",
        wasiHelp: {
            not_running:
                "Finché Docker Desktop non parte, Python gira senza Docker: in WebAssembly, solo con la libreria standard, senza rete e senza i file di questo computer. La shell aspetta Docker.",
            not_installed:
                "Python gira senza Docker: in WebAssembly, solo con la libreria standard, senza rete e senza i file di questo computer. La shell richiede Docker Desktop. ÆHub non esegue mai codice su questo computer fuori da una sandbox.",
        } as Partial<Record<SandboxState, string>>,
    },
});

export const RISKS: Risk[] = ["high", "medium", "low"];
