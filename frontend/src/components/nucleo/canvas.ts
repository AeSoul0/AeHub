/**
 * @file frontend/src/components/nucleo/canvas.ts
 * @description Canvas colors and motion preferences read when each scene mounts.
 */
export function rgb(hex: string): [number, number, number] {
    const n = parseInt(hex.replace("#", ""), 16);
    return [n >> 16, (n >> 8) & 255, n & 255];
}

function canvasTheme() {
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const css = getComputedStyle(document.documentElement);
    const token = (name: string, fallback: string) => css.getPropertyValue(name).trim() || fallback;

    return { reduce, token };
}

export function sceneContext(
    canvas: HTMLCanvasElement | null,
    settings?: CanvasRenderingContext2DSettings
) {
    const ctx = canvas?.getContext("2d", settings);
    if (!canvas || !ctx) return null;

    const resize = (width: number, height: number, minimum: number) => {
        const dpr = Math.min(2, window.devicePixelRatio || 1);
        canvas.width = Math.max(minimum, Math.round(width * dpr));
        canvas.height = Math.max(minimum, Math.round(height * dpr));
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };

    return { canvas, ctx, resize, ...canvasTheme() };
}
