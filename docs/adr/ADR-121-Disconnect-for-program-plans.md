# ADR-121: Disconnect for the plans signed in through a provider's program

## Status
**Accepted** (2026-12-23). Requested by the owner: every card of SETTINGS → AI subscriptions the same size, each with a way to disconnect, as on the ChatGPT plan (ADR-092).

## Context
- The ChatGPT plan's Disconnect forgets ÆHub's own token: only ÆHub stops using the plan.
- The Claude, Mistral and Gemini plans are signed in through the owner's programs: Claude Code (ADR-100), Vibe (ADR-101), Antigravity (ADR-102). Their sign-in belongs to the program, and the owner may use it in other apps. ÆHub never reads or keeps those credentials.
- Signing the program out (`claude auth logout`, …) would also sign out the owner's other uses of it, and Vibe and Antigravity document no such command.

## Decision
- **Disconnect in ÆHub only.** `DELETE /api/models/{claude-code,vibe,gemini-plan}` (owner only, audited) marks the plan disconnected. The program keeps its sign-in.
  - The roles skip the plan: `providers.<plan>.key` is false.
  - Its turns are refused before the program is started (`kind: disconnected`), so a chain moves to its next model.
  - The plan's status says `disconnected: true`; the card says that ÆHub does not use the plan and the program stays signed in.
- **Kept across restarts** in the settings table as `_plan_disconnected:<provider>`, a name outside the settings registry, like the onboarding date. `plan_switch` holds it in memory, loaded at startup and after each change.
- **Continue uses the plan again.** The sign-in endpoint clears the mark. If the program is still signed in with the plan, nothing is opened (`opened: false`, empty command) and the card updates at once; otherwise the program's own sign-in starts as before.
- **The cards**: two clicks to disconnect, as on the ChatGPT plan. Side by side, the four cards share one height and their buttons sit at the foot; in one column each card fits its content. Notes appear above the buttons so the buttons stay aligned.

## Consequences
- Disconnecting a plan never touches the owner's other apps.
- A plan disconnected here and then signed out of its program needs a full sign-in on Continue, like a first connection.
