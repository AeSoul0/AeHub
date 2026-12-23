/**
 * @file frontend/src/components/control-plane/system/ApiReference.tsx
 * @description Search and read the running engine's OpenAPI reference inside System.
 */
import { useId, useState } from "react";

import Badge from "@/components/ui/Badge";
import { Field } from "@/components/ui/Field";
import { Empty, LoadError, Loading } from "@/components/ui/LoadState";
import { getJson } from "@/lib/api/client";
import { catalog, useText } from "@/lib/i18n";

import control from "../control.module.css";
import styles from "./apiReference.module.css";
import { message } from "./systemText";
import Select from "@/components/ui/Select";

const TEXT = catalog("system.ApiReference.TEXT", {
    en: {
        open: "API documentation",
        schema: "OpenAPI schema",
        method: "HTTP method",
        allMethods: "All methods",
        search: "Search the API",
        placeholder: "Path, method, or description",
        empty: "No routes match your search.",
        invalid: "The engine did not provide an OpenAPI document.",
        parameters: "Parameters",
        required: "required",
        request: "Request body",
        responses: "Responses",
    },
    it: {
        open: "Documentazione API",
        schema: "Schema OpenAPI",
        method: "Metodo HTTP",
        allMethods: "Tutti i metodi",
        search: "Cerca nell’API",
        placeholder: "Percorso, metodo o descrizione",
        empty: "Nessuna route corrisponde alla ricerca.",
        invalid: "Il motore non ha fornito un documento OpenAPI.",
        parameters: "Parametri",
        required: "obbligatorio",
        request: "Corpo della richiesta",
        responses: "Risposte",
    },
});

type Schema = { $ref?: string; title?: string; type?: string | string[] };
type Content = Record<string, { schema?: Schema }>;
type Parameter = {
    name: string;
    in: string;
    required?: boolean;
    description?: string;
    schema?: Schema;
};
type Operation = {
    tags?: string[];
    summary?: string;
    description?: string;
    parameters?: Parameter[];
    requestBody?: { content?: Content };
    responses?: Record<string, { description?: string; content?: Content }>;
};
type Spec = {
    paths: Record<string, Record<string, Operation>>;
    components?: { schemas?: Record<string, Schema> };
};
type Result = { method: string; path: string; operation: Operation };
type View =
    | { state: "idle" | "loading" }
    | { state: "error"; error: string }
    | { state: "ready"; spec: Spec; routes: Result[] };

const METHODS = ["get", "post", "put", "patch", "delete", "head", "options", "trace"];
const SCHEMA_PREFIX = "#/components/schemas/";

function describe(schema?: Schema) {
    return (
        schema?.$ref?.split("/").at(-1) ??
        schema?.title ??
        (Array.isArray(schema?.type) ? schema.type.join(" / ") : schema?.type)
    );
}

function ContentSchemas({ content, spec }: { content: Content; spec: Spec }) {
    return (
        <ul className={styles.items}>
            {Object.entries(content).map(([media, { schema }]) => {
                const ref = schema?.$ref;
                const definition = ref?.startsWith(SCHEMA_PREFIX)
                    ? spec.components?.schemas?.[ref.slice(SCHEMA_PREFIX.length)]
                    : schema;
                return (
                    <li key={media}>
                        {definition ? (
                            <details>
                                <summary>
                                    <code>{media}</code>
                                    {describe(schema) && ` · ${describe(schema)}`}
                                </summary>
                                <pre className={control.pre}>
                                    {JSON.stringify(definition, null, 2)}
                                </pre>
                            </details>
                        ) : (
                            <code>{media}</code>
                        )}
                    </li>
                );
            })}
        </ul>
    );
}

function Route({ result, spec }: { result: Result; spec: Spec }) {
    const t = useText(TEXT);
    const [expanded, setExpanded] = useState(false);
    const { method, path, operation } = result;
    return (
        <details
            className={styles.route}
            onToggle={(event) => setExpanded(event.currentTarget.open)}
        >
            <summary className={styles.routeHeading}>
                <Badge>{method.toUpperCase()}</Badge> <code className={styles.path}>{path}</code>
                {operation.summary && <span className={styles.summary}>{operation.summary}</span>}
            </summary>
            {expanded && (
                <div className={styles.body}>
                    {operation.description && (
                        <p className={styles.description}>{operation.description}</p>
                    )}
                    {Boolean(operation.parameters?.length) && (
                        <div>
                            <strong>{t.parameters}</strong>
                            <ul className={styles.items}>
                                {operation.parameters?.map((parameter) => (
                                    <li key={`${parameter.in}:${parameter.name}`}>
                                        <code>{parameter.name}</code> · {parameter.in}
                                        {parameter.required && ` · ${t.required}`}
                                        {describe(parameter.schema) &&
                                            ` · ${describe(parameter.schema)}`}
                                        {parameter.description && (
                                            <p className={control.muted}>{parameter.description}</p>
                                        )}
                                    </li>
                                ))}
                            </ul>
                        </div>
                    )}
                    {operation.requestBody?.content && (
                        <div>
                            <strong>{t.request}</strong>
                            <ContentSchemas content={operation.requestBody.content} spec={spec} />
                        </div>
                    )}
                    {operation.responses && (
                        <div>
                            <strong>{t.responses}</strong>
                            <ul className={styles.items}>
                                {Object.entries(operation.responses).map(([code, response]) => (
                                    <li key={code}>
                                        <code>{code}</code> {response.description}
                                        {response.content && (
                                            <ContentSchemas
                                                content={response.content}
                                                spec={spec}
                                            />
                                        )}
                                    </li>
                                ))}
                            </ul>
                        </div>
                    )}
                </div>
            )}
        </details>
    );
}

export default function ApiReference() {
    const t = useText(TEXT);
    const panelId = useId();
    const [active, setActive] = useState<"reference" | "schema" | null>(null);
    const [view, setView] = useState<View>({ state: "idle" });
    const [query, setQuery] = useState("");
    const [methodFilter, setMethodFilter] = useState("");

    const load = async () => {
        setView({ state: "loading" });
        try {
            const spec = await getJson<Spec>("/openapi.json");
            if (!spec?.paths || typeof spec.paths !== "object") throw new Error(t.invalid);
            const routes = Object.entries(spec.paths)
                .flatMap(([path, item]) =>
                    METHODS.flatMap((method) => {
                        const operation = item[method];
                        return operation ? [{ method, path, operation }] : [];
                    })
                )
                .sort((a, b) => a.path.localeCompare(b.path));
            setView({ state: "ready", spec, routes });
        } catch (error) {
            setView({ state: "error", error: message(error) });
        }
    };

    const toggle = (page: "reference" | "schema") => {
        setActive(active === page ? null : page);
        if (view.state === "idle") void load();
    };

    const methodCounts = new Map<string, number>();
    if (view.state === "ready") {
        for (const { method } of view.routes) {
            methodCounts.set(method, (methodCounts.get(method) ?? 0) + 1);
        }
    }

    const words = query.toLowerCase().trim().split(/\s+/).filter(Boolean);
    const matches =
        view.state === "ready"
            ? view.routes.filter(({ method, path, operation }) => {
                  if (methodFilter && method !== methodFilter) return false;
                  const searchable = [
                      method,
                      path,
                      operation.summary,
                      operation.description,
                      ...(operation.tags ?? []),
                  ]
                      .join(" ")
                      .toLowerCase();
                  return words.every((word) => searchable.includes(word));
              })
            : [];

    return (
        <div className={styles.reference}>
            <div className={styles.documents}>
                <button
                    type="button"
                    aria-expanded={active === "reference"}
                    aria-controls={`${panelId}-reference`}
                    onClick={() => toggle("reference")}
                >
                    {t.open}
                </button>
                <button
                    type="button"
                    aria-expanded={active === "schema"}
                    aria-controls={`${panelId}-schema`}
                    onClick={() => toggle("schema")}
                >
                    {t.schema}
                </button>
            </div>
            <div id={`${panelId}-reference`} hidden={active !== "reference"}>
                {active === "reference" && view.state === "ready" && (
                    <>
                        <div className={styles.filters}>
                            <Field>
                                {t.method}
                                <Select
                                    value={methodFilter}
                                    onChange={(event) => setMethodFilter(event.target.value)}
                                >
                                    <option value="">{t.allMethods}</option>
                                    {METHODS.filter((method) => methodCounts.has(method)).map(
                                        (method) => (
                                            <option key={method} value={method}>
                                                {method.toUpperCase()} ({methodCounts.get(method)})
                                            </option>
                                        )
                                    )}
                                </Select>
                            </Field>
                            <Field>
                                {t.search}
                                <input
                                    type="search"
                                    value={query}
                                    placeholder={t.placeholder}
                                    onChange={(event) => setQuery(event.target.value)}
                                />
                            </Field>
                        </div>
                        {matches.length === 0 ? (
                            <Empty>{t.empty}</Empty>
                        ) : (
                            matches.map((result) => (
                                <Route
                                    key={`${result.method} ${result.path}`}
                                    result={result}
                                    spec={view.spec}
                                />
                            ))
                        )}
                    </>
                )}
            </div>
            <div id={`${panelId}-schema`} hidden={active !== "schema"}>
                {active === "schema" && view.state === "ready" && (
                    <pre className={control.pre}>{JSON.stringify(view.spec, null, 2)}</pre>
                )}
            </div>
            {active && view.state === "loading" && <Loading />}
            {active && view.state === "error" && (
                <LoadError error={view.error} onRetry={() => void load()} />
            )}
        </div>
    );
}
