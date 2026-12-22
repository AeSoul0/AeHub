/**
 * @file frontend/src/lib/api/client.ts
 * @description Centralized HTTP client for the A.U.R.O.R.A. frontend.
 *
 * Provides a single transport boundary for backend communication with:
 * - a consistent API base URL;
 * - optional query-string parameters;
 * - browser-compatible request headers;
 * - JSON convenience helpers.
 *
 * The client deliberately preserves browser-managed multipart headers for
 * FormData and binary request bodies.
 */

// API CONFIGURATION

// The desktop app serves this frontend from the API's own origin (M14), on
// a port chosen at every start: there the base is wherever the page is.
const SAME_ORIGIN = process.env.NEXT_PUBLIC_AEHUB_SAME_ORIGIN === "1";

export const API_BASE_URL =
    SAME_ORIGIN && typeof window !== "undefined"
        ? window.location.origin
        : process.env.NEXT_PUBLIC_API_URL || process.env.API_URL || "http://127.0.0.1:3002";

// REQUEST TYPES

export interface ApiClientOptions extends RequestInit {
    params?: Record<string, string | number | boolean>;
}

// CORE HTTP CLIENT

/**
 * Executes an HTTP request against the configured backend.
 *
 * @param endpoint Relative backend endpoint, for example "/api/health".
 * @param options Standard fetch options plus optional query parameters.
 * @returns The raw backend response.
 */
export async function fetchApi(
    endpoint: string,
    options: ApiClientOptions = {}
): Promise<Response> {
    const { params, ...fetchOptions } = options;
    const url = new URL(endpoint, API_BASE_URL);

    if (params) {
        Object.entries(params).forEach(([key, value]) => {
            url.searchParams.set(key, String(value));
        });
    }

    const headers = new Headers(fetchOptions.headers);
    // A string is the only body for which we infer JSON. The browser owns
    // multipart boundaries, binary bodies and URL-encoded forms.
    if (!headers.has("Content-Type") && typeof fetchOptions.body === "string") {
        headers.set("Content-Type", "application/json");
    }

    return fetch(url.toString(), {
        ...fetchOptions,
        headers,
        credentials: "include",
    });
}

// ERRORS

/**
 * A non-2xx response. `status` lets callers tell an expired session (401)
 * from other failures; `message` carries the backend's `detail` when present;
 * `errors` holds per-field messages when the detail is
 * `{message, errors: {field: message}}` (Settings, M12).
 */
export class ApiError extends Error {
    readonly status: number;
    readonly errors: Record<string, string>;

    constructor(status: number, message: string, errors: Record<string, string> = {}) {
        super(message);
        this.name = "ApiError";
        this.status = status;
        this.errors = errors;
    }
}

async function raiseForStatus(response: Response): Promise<void> {
    if (response.ok) {
        return;
    }

    let message = `HTTP ${response.status} ${response.statusText}`.trim();
    let errors: Record<string, string> = {};

    try {
        const body = await response.json();
        const detail = body?.detail;
        if (typeof detail === "string") {
            message = detail;
        } else if (detail && typeof detail === "object") {
            if (typeof detail.message === "string") {
                message = detail.message;
            }
            if (detail.errors && typeof detail.errors === "object") {
                errors = detail.errors;
            }
        }
    } catch {
        // Not JSON: keep the status line.
    }

    throw new ApiError(response.status, message, errors);
}

// JSON HELPERS

async function checkedResponse(endpoint: string, options: ApiClientOptions): Promise<Response> {
    const response = await fetchApi(endpoint, options);
    await raiseForStatus(response);
    return response;
}

async function requestJson<T>(endpoint: string, options: ApiClientOptions): Promise<T> {
    const response = await checkedResponse(endpoint, options);
    return response.json() as Promise<T>;
}

function jsonOptions(
    method: "POST" | "PUT",
    body: unknown,
    options?: ApiClientOptions
): ApiClientOptions {
    const headers = new Headers(options?.headers);
    if (!headers.has("Content-Type")) {
        headers.set("Content-Type", "application/json");
    }
    return { ...options, method, headers, body: JSON.stringify(body) };
}

export async function getJson<T>(endpoint: string, options?: ApiClientOptions): Promise<T> {
    return requestJson<T>(endpoint, { ...options, method: "GET" });
}

export async function postJson<T>(
    endpoint: string,
    body: unknown,
    options?: ApiClientOptions
): Promise<T> {
    return requestJson<T>(endpoint, jsonOptions("POST", body, options));
}

/**
 * Executes a JSON POST whose answer is a file to save (the backup, Z5):
 * its bytes and the name the backend gives it.
 */
export async function postJsonForFile(
    endpoint: string,
    body: unknown,
    fallbackName: string
): Promise<{ blob: Blob; name: string }> {
    const response = await checkedResponse(endpoint, jsonOptions("POST", body));

    const disposition = response.headers.get("Content-Disposition") ?? "";
    const name = /filename="([^"]+)"/.exec(disposition)?.[1] ?? fallbackName;
    return { blob: await response.blob(), name };
}

/**
 * Executes a multipart POST (a file upload) and parses the JSON response.
 * The browser sets the multipart boundary.
 */
export async function postForm<T>(
    endpoint: string,
    form: FormData,
    options?: ApiClientOptions
): Promise<T> {
    return requestJson<T>(endpoint, { ...options, method: "POST", body: form });
}

export async function putJson<T>(
    endpoint: string,
    body: unknown,
    options?: ApiClientOptions
): Promise<T> {
    return requestJson<T>(endpoint, jsonOptions("PUT", body, options));
}

export async function deleteJson<T>(endpoint: string, options?: ApiClientOptions): Promise<T> {
    return requestJson<T>(endpoint, { ...options, method: "DELETE" });
}
