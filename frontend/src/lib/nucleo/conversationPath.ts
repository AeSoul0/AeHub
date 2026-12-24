/**
 * @file frontend/src/lib/nucleo/conversationPath.ts
 * @description The path segment of a conversation of the Nucleo in
 * /api/conversations/{id}, apart from the HISTORY panel so the panel can load
 * only when its tab opens.
 */

/** The segment of a conversation: "_" is the principal's own session, whose id is "". */
export function conversationSegment(id: string): string {
    return id ? encodeURIComponent(id) : "_";
}
