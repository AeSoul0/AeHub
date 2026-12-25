"""
@file backend/app/core/messages_it.py
@description The Italian version of every message the backend shows to the
user (Z2, app.core.messages). The key is the English message as the backend
writes it; {name} is a value, kept in the Italian version.

tests/unit/test_backend_messages.py finds, in the backend's source, every
message that can reach the user: each must be here, and nothing here may be
a message the backend no longer writes.
"""

from __future__ import annotations

from typing import Dict

ITALIAN: Dict[str, str] = {
    # --- Runs: stops, limits, budget --------------------------------------
    "Run cancelled.": "Run annullata.",
    "This setting is not available through Aurora.": "Questa impostazione non si può cambiare tramite Aurora.",
    "Cancelled by user.": "Annullata dall'utente.",
    "Cancelled by {id}.": "Annullata da {id}.",
    "Stopped by the global kill switch.": "Fermata da FERMA TUTTO.",
    "Stopped by the global kill switch ({id}).": "Fermata da FERMA TUTTO ({id}).",
    "Cancelled by the kill switch.": "Annullata da FERMA TUTTO.",
    "Agent runs are stopped.": "Le run sono ferme.",
    "Interrupted: ÆHub restarted while the run was working.": "Interrotta: ÆHub si è riavviato mentre la run lavorava.",
    "Task execution exceeded configured timeout.": "Il compito ha superato il tempo massimo impostato.",
    "Worker execution exceeded configured timeout.": "Il modello ha superato il tempo massimo impostato.",
    "The Critic rejected the result as unrecoverable.": "Il Critic ha respinto il risultato come non recuperabile.",
    "Modified files limit reached: {modified} of {max_files_modified}; '{tool_name}' was not run.": (
        "Raggiunto il limite di file modificati: {modified} su {max_files_modified}; "
        "'{tool_name}' non è stato eseguito."
    ),
    "Failed tool calls limit reached: {failed} of {max_failed_tool_calls}.": (
        "Raggiunto il limite di chiamate fallite: {failed} su {max_failed_tool_calls}."
    ),
    "Run budget exhausted: {run_cost} USD of {max_run_cost} USD.": (
        "Budget della run esaurito: {run_cost} USD su {max_run_cost} USD."
    ),
    "Monthly budget exhausted: {month_spent} USD of {monthly_budget} USD.": (
        "Budget mensile esaurito: {month_spent} USD su {monthly_budget} USD."
    ),
    "Spend ledger unavailable: model calls are blocked.": (
        "Il registro delle spese non è disponibile: le chiamate al modello sono bloccate."
    ),
    "The parent run has no budget left for a subagent.": "Alla run principale non resta budget per un subagente.",
    "Subagent deadline does not permit execution.": "Il tempo rimasto non basta per il subagente.",
    # --- Approvals and tools ----------------------------------------------
    "Approval request was already decided.": "La richiesta di approvazione è già stata decisa.",
    "Approval request expired and was denied by timeout.": (
        "La richiesta di approvazione è scaduta ed è stata negata per tempo."
    ),
    "Approval request not found.": "Richiesta di approvazione non trovata.",
    "This action needs your confirmation.": "Questa azione ha bisogno della tua conferma.",
    "Tool '{tool_name}' requires human approval.": "Lo strumento '{tool_name}' richiede un'approvazione.",
    "Tool '{tool_name}' is waiting for human approval.": "Lo strumento '{tool_name}' aspetta un'approvazione.",
    "Tool approval was denied.": "L'approvazione dello strumento è stata negata.",
    "Approval state is invalid or unresolved.": "Lo stato dell'approvazione non è valido o non è deciso.",
    "Unauthorized: missing principal.": "Non autorizzato: manca l'utente.",
    "Unauthorized: missing workspace binding.": "Non autorizzato: manca lo spazio di lavoro.",
    "Unauthorized: {reason}": "Non autorizzato: {reason}",
    "Audit log unavailable: tool execution blocked.": (
        "Il registro di controllo non è disponibile: strumento bloccato."
    ),
    "Tool guardrail rejected invocation: {exc}": "Una protezione ha respinto la chiamata: {exc}",
    "Schema validation failed: {exc}": "Argomenti non validi: {exc}",
    "Budget exceeded for this principal.": "Budget superato per questo utente.",
    "Budget became unavailable before execution.": "Il budget non era più disponibile prima dell'esecuzione.",
    "The same call is still running elsewhere.": "La stessa chiamata è ancora in corso altrove.",
    # --- Guardrails ---------------------------------------------------------
    "Path rejected: contains a NUL byte.": "Percorso respinto: contiene un byte NUL.",
    "Path rejected: empty path.": "Percorso respinto: è vuoto.",
    "Path rejected: '{raw_path}' is a Windows absolute path.": (
        "Percorso respinto: '{raw_path}' è un percorso assoluto di Windows."
    ),
    "Path rejected: '{raw_path}' is outside the allowed directories: use a path inside one, or add its folder in TOOLS.": (
        "Percorso respinto: '{raw_path}' è fuori dalle cartelle consentite: usa un percorso dentro una di loro, "
        "o aggiungi la sua cartella in STRUMENTI."
    ),
    "Path rejected: '{raw_path}' belongs to ÆHub itself.": "Percorso respinto: '{raw_path}' appartiene a ÆHub.",
    "Path rejected: '{raw_path}' is hidden or holds settings and credentials.": (
        "Percorso respinto: '{raw_path}' è nascosto o contiene impostazioni e credenziali."
    ),
    "Input rejected by guardrail: matched pattern {pattern}": (
        "Testo respinto da una protezione: corrisponde allo schema {pattern}"
    ),
    "ToolGuardrail rejected parameter for {tool_name}: {label}.": (
        "Una protezione ha respinto un argomento di {tool_name}: {label}."
    ),
    "SSRF protection rejected '{key}': {exc}": "La protezione degli indirizzi ha respinto '{key}': {exc}",
    "A network call may not carry a secret ('{key}'): blocked to keep it from leaving the computer.": "Una chiamata in rete non può portare con sé un segreto ('{key}'): bloccata perché non esca dal computer.",
    # --- Models and routing -----------------------------------------------
    "{url} answered {status_code}.": "{url} ha risposto {status_code}.",
    "{url} is not reachable: {__name__}": "{url} non è raggiungibile: {__name__}",
    "{url} did not answer with JSON.": "{url} non ha risposto in JSON.",
    "OPENAI_API_KEY is not set.": "OPENAI_API_KEY non è impostata.",
    "{variable} is not set.": "{variable} non è impostata.",
    "Unknown provider '{provider}'.": "Fornitore sconosciuto: '{provider}'.",
    "Prices must be finite and non-negative.": "I prezzi devono essere numeri finiti e non negativi.",
    'Prices must be a JSON object: model -> {"input": USD, "output": USD}.': (
        'I prezzi devono essere un oggetto JSON: modello -> {"input": USD, "output": USD}.'
    ),
    "The price must be 'input,output' in USD per 1M tokens.": (
        "Il prezzo va scritto 'input,output' in USD per 1M di token."
    ),
    "Implementer and Critic use the same model ({shared}).": "Esecutore e Critic usano lo stesso modello ({shared}).",
    "Invalid model target '{raw}': expected 'provider:model' with provider in {providers}.": (
        "Modello non valido '{raw}': serve 'fornitore:modello', con fornitore tra {providers}."
    ),
    (
        "Critic and {value} share model(s) {shared}: the Critic must be independent of every Implementer. "
        "Configure AEHUB_MODEL_ROLES (or AEHUB_CHECKER_MODEL) with a different model."
    ): (
        "Il Critic e {value} condividono il modello {shared}: il Critic deve essere indipendente da ogni "
        "esecutore. Scegli un modello diverso in AEHUB_MODEL_ROLES (o in AEHUB_CHECKER_MODEL)."
    ),
    "Role '{value}' has no provider.": "Il ruolo '{value}' non ha un fornitore.",
    "Role '{value}' needs a non-empty list of 'provider:model'.": (
        "Il ruolo '{value}' ha bisogno di una lista non vuota di 'fornitore:modello'."
    ),
    "AEHUB_MODEL_ROLES must be a JSON object.": "AEHUB_MODEL_ROLES deve essere un oggetto JSON.",
    "AEHUB_MODEL_ROLES is not valid JSON.": "AEHUB_MODEL_ROLES non è un JSON valido.",
    "Unknown roles in AEHUB_MODEL_ROLES: {unknown}.": "Ruoli sconosciuti in AEHUB_MODEL_ROLES: {unknown}.",
    # --- Commands and voice ------------------------------------------------
    "Transcription failed: {exc}": "La trascrizione non è riuscita: {exc}",
    "Voice node failure: {exc}": "Errore nel comando vocale: {exc}",
    "Text node failure: {exc}": "Errore nel comando scritto: {exc}",
    "an internal error; the details are in the backend log.": "un errore interno; i dettagli sono nel log del backend.",
    "The command was cancelled.": "Il comando è stato annullato.",
    "Resume failed: {exc}": "La ripresa della run non è riuscita: {exc}",
    "No such conversation.": "Conversazione non trovata.",
    "A command is still running in this conversation: stop it or wait for it to end.": (
        "In questa conversazione c'è ancora un comando in corso: fermalo o aspetta che finisca."
    ),
    "{model} is not a wake word model in use.": "{model} non è un modello di parola d'attivazione in uso.",
    "The wake word model could not be downloaded: {exc}": (
        "Non è stato possibile scaricare il modello della parola d'attivazione: {exc}"
    ),
    "ElevenLabs is not reachable: {exc}": "ElevenLabs non è raggiungibile: {exc}",
    "The voice did not answer within {speak_timeout_seconds} seconds.": (
        "La voce non ha risposto entro {speak_timeout_seconds} secondi."
    ),
    "The voice failed: {exc}": "La voce non ha funzionato: {exc}",
    "ELEVENLABS_API_KEY is not set.": "ELEVENLABS_API_KEY non è impostata.",
    "ElevenLabs answered {status_code}: {_cloud_error}": "ElevenLabs ha risposto {status_code}: {_cloud_error}",
    "Voice is off (AEHUB_VOICE=off).": "La voce è spenta (AEHUB_VOICE=off).",
    "No ElevenLabs voice is selected.": "Nessuna voce ElevenLabs scelta.",
    "Replies longer than {max_cloud_chars} characters are spoken by Piper.": (
        "Le risposte più lunghe di {max_cloud_chars} caratteri le legge Piper."
    ),
    "XAI_API_KEY is not set.": "XAI_API_KEY non è impostata.",
    "SpaceXAI answered {status_code}: {_spacexai_error}": "SpaceXAI ha risposto {status_code}: {_spacexai_error}",
    "SpaceXAI answered without audio.": "SpaceXAI ha risposto senza audio.",
    "Voice needs {missing}: pip install {packages}": "Per la voce serve {missing}: pip install {packages}",
    "Recordings are limited to {max_audio_bytes} MB.": "Le registrazioni arrivano al massimo a {max_audio_bytes} MB.",
    "Download of {url} failed: HTTP {status_code}.": "Il download di {url} non è riuscito: HTTP {status_code}.",
    "Download of {url} stopped: larger than a wake model.": (
        "Download di {url} interrotto: è più grande di un modello d'attivazione."
    ),
    "The Aurora model is not there: put your openWakeWord model in {path}, or choose a ready-made word.": (
        "Il modello Aurora non c'è: metti il tuo modello openWakeWord in {path}, oppure scegli una parola pronta."
    ),
    "The bundled Aurora Gen 2 model is missing or damaged.": "Il modello Aurora Gen 2 incluso è mancante o danneggiato.",
    # --- Piper voice browser (ADR-111) -------------------------------------
    "ÆHub reads Piper voices only from Hugging Face, not from {host}.": (
        "ÆHub legge le voci Piper solo da Hugging Face, non da {host}."
    ),
    "{what} is not on Hugging Face any more (404).": "{what} non è più su Hugging Face (404).",
    "Hugging Face asked to slow down (429): try again in a minute.": (
        "Hugging Face ha chiesto di rallentare (429): riprova tra un minuto."
    ),
    "Hugging Face answered {status_code} for {what}.": "Hugging Face ha risposto {status_code} per {what}.",
    "Hugging Face cannot be reached.": "Hugging Face non è raggiungibile.",
    "The voice catalogue is larger than expected: not read.": (
        "Il catalogo delle voci è più grande del previsto: non letto."
    ),
    "The voice catalogue has no voice ÆHub can use.": "Il catalogo non ha nessuna voce che ÆHub possa usare.",
    "{name} is not a Piper voice name.": "{name} non è il nome di una voce Piper.",
    "This voice speaks the replies: choose and save another one first.": (
        "Questa voce legge le risposte: prima scegline e salvane un'altra."
    ),
    "{name} is not installed.": "{name} non è installata.",
    "{name} is larger than the catalogue says: not kept.": "{name} è più grande di quanto dice il catalogo: scartata.",
    "{name} arrived cut short ({got} of {expected} bytes): not kept.": (
        "{name} è arrivata incompleta ({got} di {expected} byte): scartata."
    ),
    "{name} does not match the catalogue (MD5): not kept.": "{name} non corrisponde al catalogo (MD5): scartata.",
    "{name} is not valid JSON: not kept.": "{name} non è un JSON valido: scartato.",
    "The voice could not be written to disk: {detail}": "Non è stato possibile scrivere la voce sul disco: {detail}",
    "{name} is not in the Piper catalogue.": "{name} non è nel catalogo Piper.",
    "Another voice is downloading: wait for it or cancel it.": (
        "Un'altra voce si sta scaricando: aspetta che finisca o annullala."
    ),
    "{key} was not downloaded.": "{key} non è stata scaricata.",
    "The Piper voice {name} could not be downloaded: {exc}": "Non è stato possibile scaricare la voce Piper {name}: {exc}",
    "Only an admin can download or delete voices.": "Solo un amministratore può scaricare o eliminare le voci.",
    # --- Drafts of a conversation (ADR-112) --------------------------------
    "Drafts belong to a conversation, and this call has none.": (
        "Le bozze appartengono a una conversazione, e questa chiamata non ne ha."
    ),
    "Give the draft a file name, such as report.md.": "Dai alla bozza un nome di file, come report.md.",
    "{name} is not a draft of this conversation.": "{name} non è una bozza di questa conversazione.",
    "{cleaned} is not a draft of this conversation.": "{cleaned} non è una bozza di questa conversazione.",
    "A draft can be at most {mb} MB.": "Una bozza può essere al massimo di {mb} MB.",
    "This conversation already has {count} drafts: delete some first.": (
        "Questa conversazione ha già {count} bozze: eliminane qualcuna prima."
    ),
    "The drafts of a conversation can take at most {mb} MB.": "Le bozze di una conversazione possono occupare al massimo {mb} MB.",
    "{folder} is not a folder.": "{folder} non è una cartella.",
    "The draft could not be saved: {detail}": "Non è stato possibile salvare la bozza: {detail}",
    "{path} is too large to be a wake word model.": "{path} è troppo grande per essere un modello d'attivazione.",
    "Wake model {file} has SHA-256 {actual}, expected {sha256}. The file was not used.": (
        "Il modello d'attivazione {file} ha SHA-256 {actual}, atteso {sha256}. Il file non è stato usato."
    ),
    # --- Access and keys ----------------------------------------------------
    "Unauthorized": "Non autorizzato",
    "Unauthorized access. Invalid or missing session.": "Accesso non autorizzato: sessione mancante o non valida.",
    "The database is not reachable. Close ÆHub and open it again.": "Il database non risponde. Chiudi ÆHub e riaprilo.",
    "The session has no workspace.": "La sessione non ha uno spazio di lavoro.",
    "Too Many Requests. Rate limit exceeded.": "Troppe richieste: limite superato.",
    "Too many wrong access keys: try again in {minutes} min.": (
        "Troppe chiavi di accesso sbagliate: riprova tra {minutes} min."
    ),
    "Host not allowed for the {service} sign-in.": "Host non ammesso per l'accesso a {service}.",
    "That page is not an origin of ÆHub (AEHUB_ALLOWED_ORIGINS).": "Quella pagina non è un'origine di ÆHub (AEHUB_ALLOWED_ORIGINS).",
    "Host not allowed. Add it to AEHUB_ALLOWED_HOSTS to serve the API under that name.": (
        "Host non ammesso. Aggiungilo ad AEHUB_ALLOWED_HOSTS per servire l'API con quel nome."
    ),
    "Cross-origin request refused.": "Richiesta da un'altra origine rifiutata.",
    "Path Traversal detected and blocked.": "Percorso con '..' bloccato.",
    "Secret Redaction: Tokens must be passed in Auth headers, not URLs.": (
        "I token vanno nelle intestazioni di autenticazione, non negli indirizzi."
    ),
    "Unauthorized: missing session token.": "Non autorizzato: manca il token di sessione.",
    "Unauthorized: invalid or expired session.": "Non autorizzato: sessione non valida o scaduta.",
    "Invalid or inactive user.": "Utente non valido o non attivo.",
    "User is not a member of the requested workspace.": "L'utente non fa parte dello spazio di lavoro richiesto.",
    "Requested role does not match workspace membership.": (
        "Il ruolo richiesto non corrisponde a quello nello spazio di lavoro."
    ),
    "Only the owner can change keys.": "Solo il proprietario può cambiare le chiavi.",
    "Keys are set with: python scripts/aehub.py setup": "Le chiavi si impostano con: python scripts/aehub.py setup",
    "No key given.": "Nessuna chiave inserita.",
    "Confirm the rotation: every other session will be closed.": (
        "Conferma il cambio: ogni altra sessione verrà chiusa."
    ),
    "Device not found.": "Dispositivo non trovato.",
    "Sign in with the owner's access key to manage devices.": "Accedi con la chiave del proprietario per gestire i dispositivi.",
    "Confirm that this device can act as the owner.": "Conferma che il dispositivo può agire come proprietario.",
    "Sign in with the owner's access key to manage backups.": "Accedi con la chiave del proprietario per gestire i backup.",
    "Notification expired or unavailable.": "Notifica scaduta o non disponibile.",
    "The exact action is unavailable for review.": "Non è possibile esaminare i dettagli dell’azione.",
    "Sign in with the owner's access key to rotate it.": "Accedi con la chiave del proprietario per cambiarla.",
    "The key is set in the environment: change AEHUB_SECRET_KEY where it is set and restart.": (
        "La chiave viene dall'ambiente: cambia AEHUB_SECRET_KEY dove è impostata e riavvia."
    ),
    "Only the owner can see the system.": "Solo il proprietario può vedere il sistema.",
    # --- Backup (Z5, ADR-060) ---------------------------------------------
    "Only the owner can back up or restore ÆHub.": "Solo il proprietario può fare il backup di ÆHub o ripristinarlo.",
    "Confirm the restore: every table is replaced and every session closed.": (
        "Conferma il ripristino: tutti i dati vengono sostituiti e tutte le sessioni chiuse."
    ),
    "Unknown command or message id.": "Comando o messaggio sconosciuto.",
    "The message is empty.": "Il messaggio è vuoto.",
    "A message for a running command takes up to {MAX_NOTE_CHARS} characters.": (
        "Un messaggio per un comando in corso può avere al massimo {MAX_NOTE_CHARS} caratteri."
    ),
    "The passphrase must be at least {count} characters.": "La passphrase deve avere almeno {count} caratteri.",
    "This is not an ÆHub backup.": "Questo non è un backup di ÆHub.",
    "This backup was made by another version of ÆHub.": "Questo backup è stato fatto da un'altra versione di ÆHub.",
    "Wrong passphrase, or the file was changed.": "Passphrase sbagliata, oppure il file è stato modificato.",
    "The file is too large for an ÆHub backup.": "Il file è troppo grande per essere un backup di ÆHub.",
    "This backup is of database version {backup}, this ÆHub is at {current}: restore it with the ÆHub version that made it.": (
        "Questo backup è della versione {backup} del database, questo ÆHub è alla {current}: "
        "ripristinalo con la versione di ÆHub che l'ha fatto."
    ),
    "Only the owner can reconnect the MCP servers.": "Solo il proprietario può ricollegare i server MCP.",
    "Only the owner can sign in to MCP servers.": "Solo il proprietario può accedere ai server MCP.",
    "That server is not in the MCP allowlist.": "Quel server non è tra i server MCP consentiti.",
    "This server already has a fixed token (AEHUB_MCP_TOKENS).": "Questo server ha già un token fisso (AEHUB_MCP_TOKENS).",
    "The server's sign-in did not start: {exc}": "L'accesso al server non è partito: {exc}",
    "Not signed in to that server.": "Non c'è un accesso a quel server.",
    "Only the owner can connect MCP services.": "Solo il proprietario può collegare i servizi MCP.",
    "Unknown MCP service.": "Servizio MCP sconosciuto.",
    "Unknown method {method}": "Metodo sconosciuto {method}",
    "Only the owner can sign Claude Code in.": "Solo il proprietario può fare l'accesso a Claude Code.",
    "Claude Code is not installed.": "Claude Code non è installato.",
    "Write the server's address, starting with https://.": "Scrivi l'indirizzo del server, che inizia con https://.",
    "That address cannot be used for an MCP server.": "Quell'indirizzo non si può usare per un server MCP.",
    "Google needs your OAuth client first: Tools → Connections → Google.": (
        "Google vuole prima il tuo client OAuth: Strumenti → Collegamenti → Google."
    ),
    "The service's sign-in did not start: {exc}": "L'accesso al servizio non è partito: {exc}",
    "That service is not connected.": "Quel servizio non è collegato.",
    (
        "The MCP tool '{remote_name}' asks for more input (a form or a page) that ÆHub "
        "cannot show during a run: do it on the service's site, then try again."
    ): (
        "Lo strumento MCP '{remote_name}' chiede altri dati (un modulo o una pagina) che ÆHub "
        "non può mostrare durante un'esecuzione: fallo sul sito del servizio, poi riprova."
    ),
    "That is not a Google OAuth client id (…apps.googleusercontent.com).": (
        "Questo non è un ID client OAuth di Google (…apps.googleusercontent.com)."
    ),
    "The Google client could not be kept ({kind}).": "Non riesco a conservare il client Google ({kind}).",
    "Only the owner can connect the ChatGPT plan.": "Solo il proprietario può collegare il piano ChatGPT.",
    "The ChatGPT plan is not connected.": "Il piano ChatGPT non è collegato.",
    (
        "Continue with ChatGPT needs ÆHub opened on this computer (or through a Tailcat forward): "
        "OpenAI sends the browser back only to 127.0.0.1."
    ): (
        "Continua con ChatGPT richiede ÆHub aperto su questo computer (o tramite un inoltro Tailcat): "
        "OpenAI rimanda il browser solo a 127.0.0.1."
    ),
    "The ChatGPT plan's models cannot be listed ({kind}).": "Non riesco a elencare i modelli del piano ChatGPT ({kind}).",
    "Only the owner can {action}.": "Solo il proprietario può {action}.",
    "Only the owner can manage the Google account.": "Solo il proprietario può gestire l'account Google.",
    "Only an administrator can use the global kill switch.": "Solo un amministratore può usare FERMA TUTTO.",
    "Only the run owner or an administrator can cancel it.": (
        "Solo chi ha avviato la run o un amministratore può annullarla."
    ),
    "Only an admin can change settings.": "Solo un amministratore può cambiare le impostazioni.",
    "Only an admin can change skills.": "Solo un amministratore può cambiare le skill.",
    "Only an admin can control the home.": "Solo un amministratore può comandare la casa.",
    "Only an admin can add files to the working folder.": (
        "Solo un amministratore può aggiungere file alla cartella di lavoro."
    ),
    "An evaluation is already running.": "C'è già una valutazione in corso.",
    # --- Runs pages ---------------------------------------------------------
    "No run with this id in your workspace.": "Nessuna run con questo id nel tuo spazio di lavoro.",
    "No live or waiting run with this id in your workspace.": (
        "Nessuna run in corso o in attesa con questo id nel tuo spazio di lavoro."
    ),
    "Unknown run status: {unknown}.": "Stato della run sconosciuto: {unknown}.",
    # --- Settings -----------------------------------------------------------
    "Settings not saved.": "Impostazioni non salvate.",
    "The plan was not confirmed: its estimate is over the limits set in Settings.": (
        "Il piano non è stato confermato: la stima supera le soglie scelte in IMPOSTAZIONI."
    ),
    "Fix the configuration errors first.": "Correggi prima gli errori di configurazione.",
    "The value is too long.": "Il valore è troppo lungo.",
    "Choose one of: {options}.": "Scegli tra: {options}.",
    "The value does not have the expected form.": "Il valore non ha la forma prevista.",
    "Role routing must be a JSON object.": "I ruoli dei modelli devono essere un oggetto JSON.",
    "Role routing is not valid JSON.": "I ruoli dei modelli non sono un JSON valido.",
    "These folders do not exist here: {missing}.": "Queste cartelle qui non esistono: {missing}.",
    "Enter a number.": "Inserisci un numero.",
    "Enter a whole number.": "Inserisci un numero intero.",
    "Enter a number greater than or equal to 0.": "Inserisci un numero maggiore o uguale a 0.",
    "Enter a number between 0 and 1.": "Inserisci un numero tra 0 e 1.",
    "Enter at least {minimum}.": "Inserisci almeno {minimum}.",
    "Enter at most {maximum}.": "Inserisci al massimo {maximum}.",
    # --- Documents and files ------------------------------------------------
    "Reading the working folder needs file access.": "Serve il permesso di accesso ai file.",
    "The file is larger than the document size limit.": "Il file supera la dimensione massima dei documenti.",
    "This citation is not in the document index.": "Questa citazione non è nell'indice dei documenti.",
    "This file is not in the document index.": "Questo file non è nell'indice dei documenti.",
    "This folder does not exist.": "Questa cartella non esiste.",
    "A file with this name is already in the working folder.": (
        "C'è già un file con questo nome: spunta «sostituisci se esiste» per rimpiazzarlo."
    ),
    "the PDF is password protected": "il PDF è protetto da password",
    "workspace_id is required.": "Serve workspace_id.",
    "principal_id is required.": "Serve principal_id.",
    "Use a plain file name.": "Usa un nome di file semplice, senza cartelle né caratteri speciali.",
    # --- Tool errors (Z8, ADR-074): what went wrong and what to do --------
    "The search query cannot be empty: say what to look for in the documents.": (
        "La ricerca non può essere vuota: di' cosa cercare nei documenti."
    ),
    "Search query cannot be empty: say what to search for.": "La ricerca non può essere vuota: di' cosa cercare.",
    "No enabled imported skill is called '{name}': check the name (find_skill searches them), or turn the skill on in SKILLS.": (
        "Nessuna skill importata attiva si chiama '{name}': controlla il nome (find_skill le cerca), o attiva la skill in SKILL."
    ),
    "The interface is available in: {languages}.": "L'interfaccia è disponibile in: {languages}.",
    "{label} memory content cannot be empty: say what to remember.": (
        "Il contenuto da ricordare non può essere vuoto ({label}): di' cosa ricordare."
    ),
    "Memory session_id is required.": "La memoria funziona solo dentro una run (manca la sessione).",
    "Memory workspace_id is required.": "La memoria funziona solo dentro una run (manca lo spazio di lavoro).",
    "Delegation is not available here: do this part of the task in the run itself.": (
        "Qui non si può delegare: fai questa parte del compito nella run stessa."
    ),
    "The run has no budget left for a subagent: do the rest in the run itself, or raise the run budget in SETTINGS.": (
        "La run non ha più budget per un sub-agente: fai il resto nella run stessa, o alza il budget della run in IMPOSTAZIONI."
    ),
    "A plan has {min_steps} to {max_steps} steps.": "Un piano ha da {min_steps} a {max_steps} passi.",
    "There is no plan yet: write it with plan_steps.": "Non c'è ancora un piano: scrivilo con plan_steps.",
    "The plan has steps 1 to {count}.": "Il piano ha i passi da 1 a {count}.",
    "The state is one of {states}.": "Lo stato è uno di questi: {states}.",
    "Only .txt, .md, .markdown, .pdf, .docx, .xlsx and .pptx files are indexed.": "Si indicizzano solo file .txt, .md, .markdown, .pdf, .docx, .xlsx e .pptx.",
    "The working folder does not exist.": "La cartella di lavoro non esiste.",
    "{path} is not in an allowed folder: add its folder in TOOLS first.": (
        "{path} non è in una cartella consentita: prima aggiungi la sua cartella in STRUMENTI."
    ),
    "{path} is one of the allowed folders: it cannot be deleted.": (
        "{path} è una delle cartelle consentite: non si può eliminare."
    ),
    "This item is no longer in the trash.": "Questo elemento non è più nel cestino.",
    "{original} exists again: move or rename it, then restore.": (
        "{original} esiste di nuovo: spostalo o rinominalo, poi ripristina."
    ),
    "The folder {parent} no longer exists.": "La cartella {parent} non esiste più.",
    "{original} is not a place ÆHub may restore to: {exc}": "ÆHub non può ripristinare in {original}: {exc}",
    # --- Memory -------------------------------------------------------------
    "Memories must not contain credentials or secrets.": "Un ricordo non può contenere password, chiavi o token.",
    "No memory with this id in your scope.": "Questo ricordo non c'è più.",
    "The embedder is not available: {exc}": (
        "Il modello degli embedding non è disponibile ({exc}): controlla le impostazioni."
    ),
    "A memory cannot be empty.": "Un ricordo non può essere vuoto.",
    "A memory can be at most {chunk_max_chars} characters.": "Un ricordo può avere al massimo {chunk_max_chars} caratteri.",
    "The same memory already exists.": "Lo stesso ricordo c'è già.",
    # --- Skills -------------------------------------------------------------
    "Send either a link or the text of a SKILL.md file.": "Manda un link oppure il testo di un file SKILL.md.",
    "Skill not found.": "Skill non trovata.",
    "Too many redirects.": "Troppi rimandi.",
    "The file is not text.": "Il file non è testo.",
    "A SKILL.md can be at most {max_skill_chars} characters.": (
        "Uno SKILL.md può avere al massimo {max_skill_chars} caratteri."
    ),
    "A SKILL.md starts with a front matter block between --- lines.": (
        "Uno SKILL.md comincia con un blocco tra due righe ---, con name e description."
    ),
    "The front matter block is not closed by a --- line.": "Il blocco iniziale non è chiuso da una riga ---.",
    "The front matter has no name.": "Manca il campo name.",
    "The front matter has no description.": "Manca il campo description.",
    "The description can be at most {max_description_chars} characters.": (
        "La descrizione può avere al massimo {max_description_chars} caratteri."
    ),
    "The skill has no instructions after the front matter.": "Dopo il blocco iniziale non ci sono istruzioni.",
    "Use an https link.": "Usa un link https.",
    "Links with credentials are not allowed.": "Il link non può contenere credenziali.",
    "Link a SKILL.md file or a skill folder of a GitHub repository.": (
        "Su GitHub indica un file SKILL.md o la cartella di una skill."
    ),
    "The link redirects to an address that is not https.": "Il link rimanda a un indirizzo non https.",
    "The link points to an address that is not public.": "Il link punta a un indirizzo non pubblico: non viene scaricato.",
    "The link answered {status_code}.": "Il link ha risposto {status_code}.",
    "The file is too large for a SKILL.md.": "Il file è troppo grande per uno SKILL.md.",
    "The file is not UTF-8 text.": "Il file non è testo UTF-8.",
    # --- Computer (system skill) ------------------------------------------
    "None of {names} is installed.": "Nessuno tra {names} è installato.",
    "Unknown action '{action}': one of {actions}.": "Azione sconosciuta '{action}': scegli tra {actions}.",
    "Unknown mode '{chosen}': chat or agent.": "Modalità sconosciuta '{chosen}': chat o agent.",
    "The working folder {folder} does not exist: create it, or choose another one when ÆHub starts.": (
        "La cartella di lavoro {folder} non esiste: creala, o scegline un'altra all'avvio di ÆHub."
    ),
    "The screenshot was not saved: check that the working folder can be written.": (
        "La schermata non è stata salvata: controlla che nella cartella di lavoro si possa scrivere."
    ),
    "{command} is not installed.": "{command} non è installato.",
    "{command} failed{detail}.": "{command} non è riuscito{detail}.",
    "{command} did not answer.": "{command} non ha risposto.",
    "On macOS only the volume and mute are available.": "Su macOS ci sono solo il volume e il muto.",
    "The volume goes from 0 to 100.": "Il volume va da 0 a 100.",
    "set_volume needs a level from 0 to 100.": "set_volume vuole un livello da 0 a 100.",
    # --- Google ---------------------------------------------------------------
    "The page's origin is missing.": "Manca l'origine della pagina.",
    "Google refused the token: connect again from STRUMENTI.": (
        "Google ha rifiutato il token: collegati di nuovo da STRUMENTI."
    ),
    "Google answered {status_code}: {reason_phrase}.": "Google ha risposto {status_code}: {reason_phrase}.",
    "An event needs a title.": "Un evento ha bisogno di un titolo.",
    "The event ends before it starts.": "L'evento finisce prima di cominciare.",
    "Not a Gmail message id.": "Non è l'id di un messaggio Gmail.",
    "An email needs at least one recipient.": "Un'email ha bisogno di almeno un destinatario.",
    "At most {max_recipients} recipients.": "Al massimo {max_recipients} destinatari.",
    "Not an email address: {wrong}.": "Non è un indirizzo email: {wrong}.",
    "Add {client_id} and {client_secret} first.": "Aggiungi prima {client_id} e {client_secret}.",
    "This connection link has expired or was already used: start again.": (
        "Questo link di collegamento è scaduto o è già stato usato: ricomincia."
    ),
    "Google token request failed: {error}.": "La richiesta del token a Google non è riuscita: {error}.",
    "Google sent no refresh token: remove ÆHub from your Google account's apps and connect again.": (
        "Google non ha mandato il token di rinnovo: togli ÆHub dalle app del tuo account Google e collegati di nuovo."
    ),
    "Google is not connected: STRUMENTI → Google → Connect.": "Google non è collegato: STRUMENTI → Google → Collega.",
    "Google refused the account ({error}): connect again from STRUMENTI.": (
        "Google ha rifiutato l'account ({error}): collegati di nuovo da STRUMENTI."
    ),
    # --- Home -----------------------------------------------------------------
    "Unknown device.": "Dispositivo sconosciuto.",
    "The command failed.": "Il comando non è riuscito.",
    "The tool is off or not allowed: check STRUMENTI.": "Lo strumento è spento o non è permesso: controlla STRUMENTI.",
    "'{action}' is not an action of a {type}.": "'{action}' non è un'azione di un {type}.",
    "This device's topic has no known shape: its state cannot be asked.": (
        "Il topic non ha una forma nota: ÆHub non sa come chiedere lo stato a questo dispositivo."
    ),
    "The device did not answer.": "Il dispositivo non ha risposto.",
    "Home devices are off: {exc}": "I dispositivi di casa sono spenti: {exc}",
    "The home tools are not available: {exc}": "Gli strumenti della casa non sono disponibili: {exc}",
    'The device file must be {"devices": [...]}.': 'Il file dei dispositivi deve essere {"devices": [...]}.',
    "At most {max_devices} devices.": "Al massimo {max_devices} dispositivi.",
    "Declared both in the device file and in the Control Plane: {clash}.": (
        "Dichiarati sia nel file dei dispositivi sia nel Control Plane: {clash}."
    ),
    "No {device_type} named '{device_id}'. Known {device_type}s: {known}.": (
        "Nessun {device_type} di nome '{device_id}'. {device_type} noti: {known}."
    ),
    (
        "Device file {file} is inside the agent's working folder {root}: move it out, "
        "where the agent's file tools cannot change it."
    ): (
        "Il file dei dispositivi {file} è nella cartella di lavoro dell'agente {root}: spostalo fuori, "
        "dove gli strumenti dei file dell'agente non possono cambiarlo."
    ),
    "Device file {file} not found.": "File dei dispositivi {file} non trovato.",
    "Device file {file} is not valid JSON: {exc}": "Il file dei dispositivi {file} non è un JSON valido: {exc}",
    "No MQTT broker: set AEHUB_MQTT_URL (e.g. mqtt://192.168.1.10:1883).": (
        "Manca l'indirizzo del broker MQTT: imposta AEHUB_MQTT_URL (per esempio mqtt://192.168.1.10:1883)."
    ),
    "AEHUB_MQTT_URL must look like mqtt://host:1883 or mqtts://host:8883.": (
        "AEHUB_MQTT_URL deve essere come mqtt://host:1883 o mqtts://host:8883."
    ),
    "The broker refused the connection: {refused}.": (
        "Il broker ha rifiutato il collegamento ({refused}): controlla utente e password."
    ),
    "The broker did not answer in time.": "Il broker non ha risposto in tempo.",
    "Broker unreachable: {exc}": "Il broker non si raggiunge ({exc}): controlla indirizzo e porta.",
    "Already in the device file: {clash}.": "Questo id è già nel file dei dispositivi: {clash}.",
    "Devices of the Control Plane: {exc}": "Dispositivi del Control Plane: {exc}",
    # --- Apps (instant commands) ------------------------------------------
    'The app list must be a JSON object, e.g. {"spotify": "spotify"}.': (
        'L\'elenco delle app deve essere un oggetto JSON, per esempio {"spotify": "spotify"}.'
    ),
    "At most {max_apps} apps.": "Al massimo {max_apps} app.",
    "The app list is not valid JSON: {msg}.": "L'elenco delle app non è un JSON valido: {msg}.",
    "'{name}' is not a valid app name (letters, digits, spaces; at most 40).": (
        "'{name}' non è un nome di app valido (lettere, cifre, spazi; al massimo 40)."
    ),
    "'{name}': the program is empty.": "'{name}': il programma è vuoto.",
    "'{name}' is listed twice.": "'{name}' compare due volte.",
    "'{name}': give a path or command, or a list of program and arguments.": (
        "'{name}': indica un percorso o un comando, oppure una lista con programma e argomenti."
    ),
    # The skill and plugin browser (ADR-110).
    "Only an admin can browse and install skills.": "Solo un admin può sfogliare e installare skill.",
    "Write a GitHub repository as owner/name.": "Scrivi un repository GitHub come proprietario/nome.",
    "The plugin points outside its repository.": "Il plugin punta fuori dal suo repository.",
    "GitHub sent the request to another site, so ÆHub stopped.": "GitHub ha mandato la richiesta a un altro sito, quindi ÆHub si è fermato.",
    "Not found on GitHub.": "Non trovato su GitHub.",
    "GitHub's limit for reads without an account was reached: try again within an hour.": (
        "È stato raggiunto il limite di GitHub per le letture senza account: riprova entro un'ora."
    ),
    "GitHub answered {code}.": "GitHub ha risposto {code}.",
    "The file is larger than ÆHub accepts.": "Il file è più grande di quanto ÆHub accetti.",
    "GitHub cannot be reached ({error}).": "GitHub non è raggiungibile ({error}).",
    "GitHub sent something that is not JSON.": "GitHub ha mandato qualcosa che non è JSON.",
    "GitHub's list of files has an unexpected shape.": "L'elenco dei file di GitHub ha una forma inattesa.",
    "The marketplace file has an unexpected shape.": "Il file del marketplace ha una forma inattesa.",
    "No plugin called '{name}' in {repo}.": "Nessun plugin si chiama '{name}' in {repo}.",
    "This plugin is not on GitHub: ÆHub cannot read it.": "Questo plugin non è su GitHub: ÆHub non può leggerlo.",
    "This plugin brings no skill ÆHub can install.": "Questo plugin non porta skill che ÆHub possa installare.",
    "{failed} of {total} skills could not be read.": "{failed} skill su {total} non si possono leggere.",
    "Another install is running: wait for it or cancel it.": "C'è già un'installazione in corso: aspetta che finisca o annullala.",
    # --- Expenses shared with the ÆPlan app (ADR-122) ---------------------
    "Only the owner can read the expenses.": "Solo il proprietario può leggere le spese.",
    "A record cannot change its kind.": "Un record non può cambiare tipo.",
    "No category '{wanted}'. The categories are: {names}.": "Nessuna categoria '{wanted}'. Le categorie sono: {names}.",
    "No expense or planned item with id '{record_id}': planner_month shows the ids.": (
        "Nessuna spesa o voce prevista con id '{record_id}': gli id li mostra planner_month."
    ),
    "'{item}' is not one planned item of {month}. Planned: {names}.": (
        "'{item}' non è una sola voce prevista di {month}. Previste: {names}."
    ),
    "A planned item has a month, not a day.": "Una voce prevista ha un mese, non un giorno.",
    # --- Documentation in the app (ADR-115) -------------------------------
    "The documentation opens only on the computer ÆHub runs on (127.0.0.1).": (
        "La documentazione si apre solo sul computer dove gira ÆHub (127.0.0.1)."
    ),
    "The documentation is not available in this installation.": (
        "La documentazione non è disponibile in questa installazione."
    ),
    "No such page in the documentation.": "Questa pagina non c'è nella documentazione.",
    "No such picture in the documentation.": "Questa immagine non c'è nella documentazione.",
    "The picture is too large.": "L'immagine è troppo grande.",
    "No heading '{wanted}' on {path}.": "Nessun titolo '{wanted}' in {path}.",
}

# Parts of messages, never a message on their own: the values of a template.
VALUES: Dict[str, str] = {
    # "Only the owner can {action}." (the trash, in STRUMENTI).
    "see the trash": "vedere il cestino",
    "see the installed apps": "vedere le app installate",
    "restore from the trash": "ripristinare dal cestino",
    "empty the trash": "svuotare il cestino",
}
