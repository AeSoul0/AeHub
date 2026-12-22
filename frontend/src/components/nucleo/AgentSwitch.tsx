/**
 * @file frontend/src/components/nucleo/AgentSwitch.tsx
 * @description The agent switch next to "+" in the Nucleo's dock (ADR-117):
 * off, Chat, one call to the model; on, the agents. Ctrl+Shift+A (Cmd on a
 * Mac) switches it wherever the focus is; the choice stays in this browser.
 * When Aurora in Chat proposes the agents for one request, its two answers
 * show above the bar as buttons: they send the words the engine waits for.
 */
"use client";

import { useEffect, useEffectEvent, useState } from "react";

import { isAgentShortcut, readAgentOn, saveAgentOn } from "@/lib/nucleo/agentSwitch";
import type { CommandAttachment } from "@/lib/nucleo/attachments";
import { useText } from "@/lib/i18n";

import { TEXT } from "./nucleoText";
import styles from "./dock.module.css";
import queue from "./queue.module.css";

export interface AgentSwitch {
    on: boolean;
    switchTo: (on: boolean) => void;
    /** Why Aurora in Chat proposes the agents, in words; null: no proposal. */
    proposal: string | null;
    setProposal: (reason: string | null) => void;
}

export function useAgentSwitch(): AgentSwitch {
    const [on, setOn] = useState(readAgentOn);
    const [proposal, setProposal] = useState<string | null>(null);
    const switchTo = (next: boolean) => {
        setOn(next);
        saveAgentOn(next);
    };
    return { on, switchTo, proposal, setProposal };
}

export function AgentButton({ agent }: { agent: AgentSwitch }) {
    const t = useText(TEXT);
    const flip = useEffectEvent(() => agent.switchTo(!agent.on));
    useEffect(() => {
        const onKey = (event: KeyboardEvent) => {
            if (!isAgentShortcut(event)) return;
            event.preventDefault();
            flip();
        };
        document.addEventListener("keydown", onKey);
        return () => document.removeEventListener("keydown", onKey);
    }, []);
    const label = agent.on ? t.agentOn : t.agentOff;
    return (
        <button
            type="button"
            className={`${styles.attach} ${styles.agent}`}
            aria-pressed={agent.on}
            aria-label={label}
            title={label}
            aria-keyshortcuts="Control+Shift+A"
            data-testid="agent-switch"
            onClick={() => agent.switchTo(!agent.on)}
        >
            <svg viewBox="0 0 24 24" aria-hidden="true">
                <circle cx="12" cy="5" r="2.2" />
                <circle cx="5" cy="18" r="2.2" />
                <circle cx="19" cy="18" r="2.2" />
                <path d="M11 7l-5 9M13 7l5 9M7.2 18h9.6" />
            </svg>
        </button>
    );
}

interface ProposalProps {
    agent: AgentSwitch;
    onSend: (command: string, attachments: CommandAttachment[], alternate: boolean) => void;
}

export function AgentProposal({ agent, onSend }: ProposalProps) {
    const t = useText(TEXT);
    if (!agent.proposal) return null;
    const answer = (words: string) => {
        agent.setProposal(null);
        onSend(words, [], false);
    };
    return (
        <section className={queue.tray} aria-label={t.proposal} data-testid="agent-proposal">
            <div className={queue.head}>
                <strong>{t.proposal}</strong>
                <span className={queue.hint}>{agent.proposal}</span>
                <span className={queue.actions}>
                    <button type="button" onClick={() => answer(t.useAgents)}>
                        {t.useAgents}
                    </button>
                    <button type="button" onClick={() => answer(t.justAnswer)}>
                        {t.justAnswer}
                    </button>
                </span>
            </div>
        </section>
    );
}
