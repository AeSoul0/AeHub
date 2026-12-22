/**
 * @file frontend/src/lib/errors.ts
 * @description Read the message of a rejected request or other thrown value.
 */
export function errorMessage(error: unknown): string {
    return error instanceof Error ? error.message : String(error);
}
