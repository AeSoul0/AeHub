/**
 * @file frontend/tests/toolFixtures.ts
 * @description Tool inventory, connected servers and the last settings write.
 */
import type { ToolInfo, ToolsView } from "@/lib/api/tools";

import { stubFetch } from "./helpers";

export const EMPTY_HUB = {
    repo: "anthropics/skills",
    title: "anthropic-agent-skills",
    description: null,
    marketplace: true,
    plugins: [],
    sources: ["anthropics/skills"],
};

function tool(name: string, extra: Partial<ToolInfo> = {}): ToolInfo {
    return {
        name,
        description: name,
        risk: "low",
        requires_approval: false,
        network: false,
        filesystem: false,
        modifies_files: false,
        untrusted_output: false,
        enabled: true,
        ...extra,
    };
}

export function toolsView(disabled: string[] = [], servers: string[] = []): ToolsView {
    const on = (name: string) => !disabled.includes(name);
    return {
        skills: [
            {
                name: "sandbox",
                description: "Sandbox.",
                version: "1.0.0",
                source: "builtin",
                tools: [
                    tool("execute_python_code", {
                        risk: "medium",
                        enabled: on("execute_python_code"),
                    }),
                    tool("execute_shell_script", {
                        risk: "high",
                        requires_approval: true,
                        enabled: on("execute_shell_script"),
                    }),
                ],
            },
            {
                name: "web_search",
                description: "Web.",
                version: "1.0.0",
                source: "builtin",
                tools: [
                    tool("perform_web_search", {
                        risk: "medium",
                        network: true,
                        untrusted_output: true,
                        enabled: on("perform_web_search"),
                    }),
                ],
            },
            {
                name: "imported_skills",
                description: "Imported.",
                version: "1.0.0",
                source: "imported",
                tools: [],
            },
        ],
        disabled,
        selection: {
            enabled: true,
            top_k: 6,
            tools: 3 - disabled.filter((name) => name !== "gone_tool").length,
            active: false,
        },
        boundaries: {
            directories: [{ path: "C:\\Users\\me\\ÆHub", exists: true, kind: "working" }],
            api_hosts: ["localhost", "127.0.0.1", "::1"],
            mcp_servers: servers,
        },
        mcp: { servers: [], risk: {} },
        sandbox: {
            docker: false,
            state: "not_installed",
            image: "python:3.11-slim",
            memory_limit: "512m",
            network: false,
            python_without_docker: {
                available: false,
                downloaded: false,
                python: "3.14.9",
                memory_mb: 512,
            },
        },
        sources: {},
    };
}

export function mcpView(risk: Record<string, "low" | "medium" | "high"> = {}): ToolsView {
    const view = toolsView([], ["https://mcp.notion.com/mcp", "http://localhost:9000/mcp"]);
    const level = (name: string) => risk[name] ?? "high";
    view.skills.push({
        name: "mcp",
        description: "MCP.",
        version: "1.0.0",
        source: "mcp",
        tools: ["mcp_notion_search", "mcp_notion_create_page"].map((name) =>
            tool(name, {
                risk: level(name),
                requires_approval: level(name) === "high",
                network: true,
                untrusted_output: true,
            })
        ),
    });
    view.mcp = {
        servers: [
            {
                url: "https://mcp.notion.com/mcp",
                name: "notion",
                state: "connected",
                tools: ["mcp_notion_create_page", "mcp_notion_search"],
                error: null,
                checked_at: "2026-11-25T12:00:00+00:00",
                token: true,
                signed_in: false,
            },
            {
                url: "http://localhost:9000/mcp",
                name: "local9000",
                state: "error",
                tools: [],
                error: "ConnectError: All connection attempts failed",
                checked_at: "2026-11-25T12:00:00+00:00",
                token: false,
                signed_in: false,
            },
        ],
        risk,
    };
    return view;
}

export function putBody(
    fetchMock: ReturnType<typeof stubFetch>,
    path: string,
    method = "PUT"
): unknown {
    const call = [...fetchMock.mock.calls]
        .reverse()
        .find(([input, init]) => String(input).includes(path) && init?.method === method);
    return call ? JSON.parse(String(call[1]?.body)) : undefined;
}
