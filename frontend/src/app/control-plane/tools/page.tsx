/**
 * @file frontend/src/app/control-plane/tools/page.tsx
 * @description Tools (F5, ADR-026): every skill with its tools and the risk
 * of each, switching tools on and off, the skill index, the folders, hosts
 * and MCP servers the tools may reach, what each MCP server answered and the
 * risk of its tools (ADR-033), and the sandbox.
 *
 * Reads GET /api/tools; every change is a setting saved through
 * PUT /api/settings (validated, audited, applied to the next run without a
 * restart): AEHUB_DISABLED_TOOLS, AEHUB_TOOL_SELECTION, AEHUB_TOOL_TOP_K,
 * AEHUB_MCP_ALLOWED_SERVERS, AEHUB_MCP_TOOL_RISK. POST /api/tools/mcp/refresh
 * connects to the MCP servers again. Folders and API hosts are startup
 * parameters, shown read only.
 *
 * Connections (ADR-097) come first: connect an MCP service, Google's
 * included, by signing in on its own site (McpServicesCard).
 *
 * Z2: each section is its own component in components/control-plane/tools/.
 */
"use client";

import { useCallback, useEffect, useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import GoogleCard from "@/components/control-plane/GoogleCard";
import SectionLinks from "@/components/control-plane/SectionLinks";
import McpServicesCard from "@/components/control-plane/tools/McpServicesCard";
import { SERVICES_TEXT } from "@/components/control-plane/tools/mcpServicesText";
import ToolBoundaries from "@/components/control-plane/tools/ToolBoundaries";
import ToolCatalog, { SandboxCard } from "@/components/control-plane/tools/ToolCatalog";
import ToolIndex, { type Selection } from "@/components/control-plane/tools/ToolIndex";
import { message, TEXT } from "@/components/control-plane/tools/toolsText";
import TrashCard from "@/components/control-plane/TrashCard";
import Badge from "@/components/ui/Badge";

import { deleteJson, getJson, postJson } from "@/lib/api/client";
import type { Schemas } from "@/lib/api/types";
import { useSettings, type SettingChanges } from "@/lib/api/settings";
import { agentFolders, foldersValue, serversValue, type ToolsView } from "@/lib/api/tools";
import { useText } from "@/lib/i18n";
import { useSignInReturn } from "@/lib/signInReturn";
import SettingsLoadState from "@/components/control-plane/SettingsLoadState";

export default function ToolsPage() {
    const t = useText(TEXT);
    const services = useText(SERVICES_TEXT);
    const { save } = useSettings();
    const [view, setView] = useState<ToolsView | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [busy, setBusy] = useState(false);
    const [note, setNote] = useState<string | null>(null);
    // What the backend said about each setting, shown beside its field.
    const [errors, setErrors] = useState<Record<string, string>>({});
    // What is being edited; read again from the backend after every save.
    const [selection, setSelection] = useState<Selection | null>(null);
    const [servers, setServers] = useState<string[]>([]);
    const [folders, setFolders] = useState<string[]>([]);

    const refresh = useCallback(async () => {
        try {
            const next = await getJson<ToolsView>("/api/tools");
            setView(next);
            setSelection({ enabled: next.selection.enabled, topK: String(next.selection.top_k) });
            setServers(next.boundaries.mcp_servers.length ? next.boundaries.mcp_servers : [""]);
            const chosen = agentFolders(next);
            setFolders(chosen.length ? chosen : [""]);
            setError(null);
        } catch (err) {
            setError(message(err));
        }
    }, []);

    const signInLeft = useSignInReturn(
        useCallback(() => {
            setBusy(false);
            void refresh();
        }, [refresh])
    );

    useEffect(() => {
        const first = setTimeout(() => {
            // Back from an MCP server's sign-in page: ?mcp=signed_in | refused
            const back = new URLSearchParams(window.location.search).get("mcp");
            if (back) {
                setNote(back === "signed_in" ? t.signedIn : t.signInRefused);
                const url = new URL(window.location.href);
                url.searchParams.delete("mcp");
                window.history.replaceState(null, "", url.toString());
            }
            void refresh();
        }, 0);
        return () => clearTimeout(first);
    }, [refresh, t]);

    const apply = async (changes: SettingChanges, done: string, confirmMcpDowngrade = false) => {
        setBusy(true);
        setNote(null);
        const outcome = await save(changes, confirmMcpDowngrade);
        setBusy(false);
        setErrors(outcome.errors);
        if (outcome.ok) {
            setNote(done);
            await refresh();
        } else {
            setNote(outcome.message ?? t.notSaved);
        }
    };

    if (error || !view || !selection) {
        return (
            <SettingsLoadState
                error={error}
                refresh={refresh}
                loading={t.loading}
                unavailable={t.unavailable}
            />
        );
    }

    const tools = view.skills.flatMap((skill) => skill.tools);
    const active = tools.filter((tool) => tool.enabled).length;

    const signIn = async (url: string) => {
        setBusy(true);
        setNote(null);
        try {
            const started = await postJson<Schemas["McpSignIn"]>("/api/tools/mcp/oauth/connect", {
                url,
                origin: window.location.origin,
            });
            if (started.url) {
                // The server's sign-in page; it sends the browser back with ?mcp=…
                signInLeft();
                window.location.assign(started.url);
                return;
            }
            setNote(t.signedIn);
            await refresh();
        } catch (err) {
            setNote(`${t.signInFailed} ${message(err)}`);
        }
        setBusy(false);
    };

    const signOut = async (url: string) => {
        setBusy(true);
        setNote(null);
        try {
            await deleteJson<Schemas["McpSignedOut"]>(
                `/api/tools/mcp/oauth?url=${encodeURIComponent(url)}`
            );
            setNote(t.signedOut);
            await refresh();
        } catch (err) {
            setNote(`${t.signInFailed} ${message(err)}`);
        } finally {
            setBusy(false);
        }
    };

    const reconnect = async () => {
        setBusy(true);
        setNote(null);
        try {
            await postJson("/api/tools/mcp/refresh", {});
            setNote(t.reconnected);
            await refresh();
        } catch (err) {
            setNote(`${t.reconnectFailed} ${message(err)}`);
        } finally {
            setBusy(false);
        }
    };

    return (
        <main className={styles.page}>
            <div className={styles.head}>
                <h1 className={styles.title}>{t.title}</h1>
                <Badge tone="ok">{t.active(active, tools.length)}</Badge>
                {note && (
                    <span className={styles.muted} role="status">
                        {note}
                    </span>
                )}
            </div>

            <p className={styles.muted}>{t.gateway}</p>

            <SectionLinks
                links={{
                    connections: services.title,
                    catalog: t.catalog,
                    boundaries: t.boundaries,
                    sandbox: t.sandbox,
                }}
            />

            <div id="connections">
                <McpServicesCard onChange={() => void refresh()} />
            </div>

            <ToolIndex
                view={view}
                selection={selection}
                onSelection={setSelection}
                busy={busy}
                errors={errors}
                apply={apply}
            />

            <div id="catalog">
                <ToolCatalog view={view} busy={busy} errors={errors} apply={apply} />
            </div>

            <div id="boundaries">
                <ToolBoundaries
                    view={view}
                    busy={busy}
                    folders={folders}
                    onFolders={setFolders}
                    foldersDirty={foldersValue(folders) !== foldersValue(agentFolders(view))}
                    servers={servers}
                    onServers={setServers}
                    serversDirty={
                        serversValue(servers) !== serversValue(view.boundaries.mcp_servers)
                    }
                    errors={errors}
                    apply={apply}
                    onReconnect={reconnect}
                    onSignIn={signIn}
                    onSignOut={signOut}
                />
            </div>

            <div className={styles.grid}>
                <GoogleCard />
                <TrashCard />
            </div>

            <div id="sandbox">
                <SandboxCard view={view} />
            </div>
        </main>
    );
}
