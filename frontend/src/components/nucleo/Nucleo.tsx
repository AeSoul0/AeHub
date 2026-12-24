/**
 * @file frontend/src/components/nucleo/Nucleo.tsx
 * @description The home of ÆHub (F1): the sphere in the centre, the
 * conversation on the left, the engine's live events on the right.
 *
 * Everything the sphere does comes from the engine: `engine.event`,
 * `run.state` and the approval events on the workspace stream, plus what
 * the user is doing here (talking, sending, listening to the reply).
 * Commands go to the orchestrator: text to /api/orchestrator/ask, voice to
 * /api/orchestrator/listen (transcribed locally, ADR-021).
 *
 * N1 (ADR-040): commands go with delivery=live. While the model writes, the
 * draft of the answer shows in the conversation (answer.delta, marked as
 * being checked) and is replaced by the accepted answer; the answer is then
 * spoken sentence by sentence, the next one synthesized while one plays.
 *
 * N2 (ADR-041): with a wake word chosen, the page listens for it (in the
 * browser, wakeListener.ts) and, once heard, records the command until the
 * speaker stops, as if the microphone had been pressed. Listening pauses
 * while a command is recorded, sent or spoken.
 *
 * F2: the right pane also shows the runs of this session with their totals
 * against the limits and their timeline; a run, or all of them, stops from
 * here (POST /api/runs/{id}/cancel, /api/runs/stop-all, /api/runs/resume).
 *
 * ADR-087: the voice switch in the dock. Off, the same engine loop answers
 * in writing only: commands go with output=text, the answer comes back
 * whole and formatted, its draft grows as it is written, and nothing is
 * spoken; the microphone, the wake word and barge-in rest.
 *
 * Z2: the parts live next to it. The bar, the conversation, the log and the
 * dock are their own components; the commands, the stream, the voice, the
 * wake word, the runs and the conversation are hooks (use*.ts).
 */
"use client";

import { Suspense, lazy, useEffect, useReducer, useRef, useState } from "react";

import {
    commandMoons,
    initialNucleo,
    MODE_LABELS,
    modeDetail,
    nucleoReducer,
    orbMode,
} from "@/lib/nucleo/engine";
import { keepNucleo, recallNucleo } from "@/lib/nucleo/keep";
import { liveCount } from "@/lib/nucleo/runs";
import { chosenModel, saveChosenModel } from "@/lib/nucleo/modelChoice";
import { readVoiceOn, saveVoiceOn } from "@/lib/nucleo/voiceSwitch";
import { useInterface, useLanguage, useText } from "@/lib/i18n";
import { useClock } from "@/lib/useClock";

import ApprovalPrompt from "./ApprovalPrompt";
import ChatStream from "./ChatStream";
import DraftsPanel, { useDrafts } from "./DraftsPanel";
import { DRAFTS_TEXT } from "./draftsText";
import { useAgentSwitch } from "./AgentSwitch";
import CommandDock from "./CommandDock";
import EngineLog from "./EngineLog";
import { MODEL_TEXT } from "./modelText";
import NucleoTop from "./NucleoTop";
import Orb from "./Orb";
import RunsPanel from "./RunsPanel";
import SidePane from "./SidePane";
import { TEXT } from "./nucleoText";
import { useCommands } from "./useCommands";
import { useConversation } from "./useConversation";
import { useMicrophone } from "./useMicrophone";
import { useNucleoStream } from "./useNucleoStream";
import { useRunControls } from "./useRunControls";
import { useSpeech } from "./useSpeech";
import { useBargeIn } from "./useBargeIn";
import { useMessageQueue } from "./useMessageQueue";

// Loaded the first time a message waits: the Nucleo's first paint stays as light as before.
const QueueTray = lazy(() => import("./QueueTray"));
// Loaded the first time the HISTORY tab opens.
const HistoryPanel = lazy(() => import("./HistoryPanel"));
import ModelChoice from "./ModelChoice";
import styles from "./nucleo.module.css";

export default function Nucleo() {
    const lang = useLanguage();
    const t = TEXT[lang];
    // Back from another page: what was here is here again (keep.ts).
    const [state, dispatch] = useReducer(
        nucleoReducer,
        initialNucleo,
        (initial) => recallNucleo()?.nucleo ?? initial
    );
    const [showChat, setShowChat] = useState(true);
    const [showEvents, setShowEvents] = useState(true);
    // The voice switch (ADR-087), remembered in this browser.
    const [voiceOn, setVoiceOn] = useState(readVoiceOn);
    const agent = useAgentSwitch();
    const [rightTab, setRightTab] = useState<"events" | "runs">(
        () => recallNucleo()?.tab ?? "events"
    );
    const top = useRef<HTMLElement>(null);

    const {
        chat,
        say,
        noteSwitch,
        conversation,
        leftTab,
        setLeftTab,
        openConversation,
        newConversation,
        forgotten,
    } = useConversation();
    const {
        speaking,
        level,
        setLevel,
        playAudio,
        speakText,
        speakLive,
        hushLive,
        announce,
        interrupt,
    } = useSpeech(voiceOn);
    const controls = useRunControls(say, dispatch);
    const { runs, runsDispatch } = controls;
    // The model for the next messages of this conversation (point 6): kept per conversation.
    const [models, setModels] = useState<Record<string, string>>({});
    const model = models[conversation] ?? chosenModel(conversation);
    const modelText = useText(MODEL_TEXT);
    const chooseModel = (next: string) => {
        saveChosenModel(conversation, next);
        setModels((current) => ({ ...current, [conversation]: next }));
        // Where the conversation changes hands, and what goes with it.
        if (chat.length && next !== model)
            noteSwitch(
                model,
                next,
                modelText.switched(model || modelText.automatic, next || modelText.automatic)
            );
    };
    const voice = { voiceOn, playAudio, speakText };
    const commands = useCommands({ say, conversation, model, agent, ...voice });
    // The files Aurora made here (ADR-112), read again with each new line.
    const files = useDrafts(conversation, chat.length);
    const { sending, drafts, draftStates, announced } = commands;
    const [now, setNow] = useClock(Object.keys(announced).length > 0);
    // Messages written while Aurora works: queued, steering, or at once (point 5).
    const queue = useMessageQueue({
        preferred: useInterface()?.busy_messages ?? "queue",
        sending,
        send: (text, files) => void commands.send(text, files),
        say,
    });
    const { connection, spark } = useNucleoStream({
        say,
        dispatch,
        runsDispatch,
        setNow,
        finish: commands.finish,
        streamBack: commands.streamBack,
        handleReply: commands.handleReply,
        announce: commands.announce,
        draft: commands.draft,
        draftState: commands.draftState,
        steered: queue.steered,
        // Voice off: nothing is said, whatever the stream brings.
        speakText: voiceOn ? speakText : async () => undefined,
        speakLive: voiceOn ? speakLive : () => undefined,
        hushLive,
        announceAloud: voiceOn ? announce : async () => undefined,
        refreshApprovals: controls.refreshApprovals,
        refreshLive: controls.refreshLive,
        refreshLiveSoon: controls.refreshLiveSoon,
    });

    // What is on screen is kept for when you come back from another page.
    useEffect(() => {
        keepNucleo({ nucleo: state, chat, runs, tab: rightTab, leftTab });
    }, [state, chat, runs, rightTab, leftTab]);

    // The scan of a tool call fades on its own.
    useEffect(() => {
        if (state.toolUntil <= now) {
            return;
        }
        const timer = setTimeout(() => setNow(Date.now()), state.toolUntil - now + 20);
        return () => clearTimeout(timer);
    }, [state.toolUntil, now, setNow]);

    const { listening, byWordNow, toggleMic, wake, wakeStatus } = useMicrophone({
        say,
        sendVoice: commands.sendVoice,
        setLevel,
        busyElsewhere: sending || speaking,
        voiceOn,
    });
    // Speaking over the answer stops it and records the new command (Z6).
    const iface = useInterface();
    useBargeIn({
        enabled: Boolean(voiceOn && iface?.voice.enabled && iface.voice.barge_in !== false),
        speaking,
        level,
        interrupt,
        listen: () => void toggleMic(true),
    });
    // Only recording blocks a new command: more can be sent while others run.
    const busy = listening;

    const mode = orbMode(state, { listening, speaking, sending }, now);
    const appClass = [
        styles.app,
        showChat ? "" : styles.noLeft,
        showEvents ? "" : styles.noRight,
    ].join(" ");
    const running = Math.max(state.activeRuns.length, liveCount(runs));
    // Commands running together: one moon each, next to the subagents' moons.
    const commandsRunning = runs.runs.filter(
        (run) =>
            !run.parentId &&
            (run.status === "running" || run.status === "waiting" || run.status === "cancelling")
    );
    const orbMoons = [...commandMoons(commandsRunning), ...state.moons];

    return (
        <div className={appClass}>
            <NucleoTop
                ref={top}
                showChat={showChat}
                showEvents={showEvents}
                onToggleChat={() => setShowChat((value) => !value)}
                onToggleEvents={() => setShowEvents((value) => !value)}
                connection={connection}
                running={running}
                halted={runs.halted}
                confirmStop={controls.confirmStop}
                onStopAll={controls.askStopAll}
                onResume={() => void controls.resumeAll()}
            />

            <SidePane
                id="nucleo-chat"
                side="left"
                title={t.conversationTitle}
                count={chat.length}
                hidden={!showChat}
                ceiling={top}
                header={
                    <div
                        className={`${styles.paneTitle} ${styles.tabs}`}
                        role="group"
                        aria-label={t.conversationView}
                    >
                        <button
                            type="button"
                            aria-pressed={leftTab === "chat"}
                            onClick={() => setLeftTab("chat")}
                        >
                            {t.chatTab} <span>{chat.length || ""}</span>
                        </button>
                        <button
                            type="button"
                            aria-pressed={leftTab === "history"}
                            onClick={() => setLeftTab("history")}
                        >
                            {t.historyTab}
                        </button>
                        <button
                            type="button"
                            aria-pressed={leftTab === "files"}
                            onClick={() => setLeftTab("files")}
                        >
                            {DRAFTS_TEXT[lang].tab} <span>{files.found?.drafts?.length || ""}</span>
                        </button>
                    </div>
                }
            >
                {leftTab === "files" ? (
                    <DraftsPanel conversation={conversation} {...files} />
                ) : leftTab === "history" ? (
                    <Suspense fallback={null}>
                        <HistoryPanel
                            current={conversation}
                            busy={sending}
                            onOpen={(id) => void openConversation(id)}
                            onNew={newConversation}
                            onDeleted={forgotten}
                        />
                    </Suspense>
                ) : (
                    <ChatStream
                        chat={chat}
                        announced={announced}
                        drafts={drafts}
                        states={draftStates}
                        now={now}
                        written={!voiceOn}
                    />
                )}
            </SidePane>

            <main className={styles.core}>
                <Orb mode={mode} moons={orbMoons} level={() => level.current()} spark={spark} />
                <span className={`${styles.tick} ${styles.tl}`} />
                <span className={`${styles.tick} ${styles.tr}`} />
                <span className={`${styles.tick} ${styles.bl}`} />
                <span className={`${styles.tick} ${styles.br}`} />
                <div className={styles.state} data-mode={mode} aria-live="polite">
                    <strong>{MODE_LABELS[lang][mode]}</strong>
                    <span>
                        {listening && byWordNow
                            ? t.wake.speak
                            : modeDetail(mode, state, lang, commandsRunning.length)}
                    </span>
                </div>
                <ApprovalPrompt
                    pending={controls.approvals}
                    busy={controls.deciding}
                    onDecide={controls.decide}
                />
            </main>

            <SidePane
                id="nucleo-events"
                side="right"
                title={t.engineTitle}
                count={state.log.length}
                hidden={!showEvents}
                ceiling={top}
                header={
                    <div
                        className={`${styles.paneTitle} ${styles.tabs}`}
                        role="group"
                        aria-label={t.engineView}
                    >
                        <button
                            type="button"
                            aria-pressed={rightTab === "events"}
                            onClick={() => setRightTab("events")}
                        >
                            {t.events} <span>{state.log.length || ""}</span>
                        </button>
                        <button
                            type="button"
                            aria-pressed={rightTab === "runs"}
                            onClick={() => setRightTab("runs")}
                        >
                            {t.runs} <span>{liveCount(runs) || ""}</span>
                        </button>
                    </div>
                }
            >
                {rightTab === "runs" ? (
                    <RunsPanel state={runs} onStop={(runId) => void controls.stopRun(runId)} />
                ) : (
                    <EngineLog log={state.log} />
                )}
            </SidePane>

            <CommandDock
                listening={listening}
                busy={busy}
                onMic={() => void toggleMic()}
                voiceOn={voiceOn}
                onVoice={(on) => {
                    setVoiceOn(on);
                    saveVoiceOn(on);
                    if (!on) {
                        // Switched off while it speaks: it stops at once.
                        interrupt();
                    }
                }}
                agent={agent}
                onSend={queue.submit}
                above={
                    queue.items.length > 0 && (
                        <Suspense fallback={null}>
                            <QueueTray
                                items={queue.items}
                                paused={queue.paused}
                                running={sending}
                                onEdit={queue.edit}
                                onRemove={queue.remove}
                                onMove={queue.move}
                                onSteer={queue.steerItem}
                                onSendAll={queue.sendAll}
                                onPause={queue.pause}
                                onResume={queue.resume}
                                onClear={queue.clear}
                            />
                        </Suspense>
                    )
                }
                wake={wake}
                wakeStatus={wakeStatus}
                upload={commands.upload}
                onNewConversation={newConversation}
                tools={<ModelChoice value={model} onChange={chooseModel} />}
            />
        </div>
    );
}
