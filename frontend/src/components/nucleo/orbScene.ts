/**
 * @file frontend/src/components/nucleo/orbScene.ts
 * @description The geometry and the moods of the sphere of the Nucleo: the
 * parameters of each mode, the lattice of its points, the colours, and the
 * satellites and sparks drawn around it.
 */
import type { Moon, OrbMode } from "@/lib/nucleo/engine";

export interface Params {
    spin: number;
    listen: number;
    speak: number;
    think: number;
    scan: number;
    approve: number;
    scale: number;
    glow: number;
}

export const MODES: Record<OrbMode, Params> = {
    idle: { spin: 0.14, listen: 0, speak: 0, think: 0, scan: 0, approve: 0, scale: 1, glow: 0.25 },
    listening: {
        spin: 0.08,
        listen: 1,
        speak: 0,
        think: 0,
        scan: 0,
        approve: 0,
        scale: 1.04,
        glow: 0.7,
    },
    thinking: {
        spin: 0.55,
        listen: 0,
        speak: 0,
        think: 1,
        scan: 0,
        approve: 0,
        scale: 0.97,
        glow: 0.55,
    },
    tool: {
        spin: 0.32,
        listen: 0,
        speak: 0,
        think: 0.45,
        scan: 1,
        approve: 0,
        scale: 1,
        glow: 0.6,
    },
    approval: {
        spin: 0.04,
        listen: 0,
        speak: 0,
        think: 0,
        scan: 0,
        approve: 1,
        scale: 0.9,
        glow: 0.35,
    },
    speaking: {
        spin: 0.2,
        listen: 0,
        speak: 1,
        think: 0,
        scan: 0,
        approve: 0,
        scale: 1.02,
        glow: 0.8,
    },
};

export const N = 1300;
export const MINI = 90;
export const GOLDEN = Math.PI * (3 - Math.sqrt(5));

// Fibonacci lattice: x, y, z, latitude, seed (seeded, so renders repeat).
export function lattice(count: number, stride: number): Float32Array {
    const points = new Float32Array(count * stride);
    let seed = 7;
    for (let i = 0; i < count; i++) {
        const y = 1 - (2 * (i + 0.5)) / count;
        const r = Math.sqrt(1 - y * y);
        const phi = i * GOLDEN;
        seed = (seed * 16807) % 2147483647;
        points.set(
            [Math.cos(phi) * r, y, Math.sin(phi) * r, Math.asin(y), seed / 2147483647].slice(
                0,
                stride
            ),
            i * stride
        );
    }
    return points;
}

export { rgb } from "./canvas";

export const wrap = (a: number) => Math.atan2(Math.sin(a), Math.cos(a));

export interface Satellite {
    id: string;
    label: string;
    a0: number;
    speed: number;
    tilt: number;
    life: number;
    dying: boolean;
    spin: number;
}

export interface Spark {
    a: number;
    d: number;
    v: number;
    life: number;
    amber: boolean;
}

/** The satellites follow the moons: new ones join, gone ones fade out. */
export function syncMoons(sats: Satellite[], moonList: Moon[]): void {
    for (const moon of moonList) {
        const known = sats.find((sat) => sat.id === moon.id && !sat.dying);
        if (known) {
            // A command's moon gets its text once the run is listed.
            known.label = moon.label;
        } else {
            const previous = sats[sats.length - 1];
            sats.push({
                id: moon.id,
                label: moon.label,
                a0: previous ? previous.a0 + Math.PI : Math.random() * Math.PI * 2,
                speed: 0.3 + Math.random() * 0.15,
                tilt: (sats.length % 2 ? -1 : 1) * (0.75 + Math.random() * 0.3),
                life: 0,
                dying: false,
                spin: 0,
            });
        }
    }
    for (const sat of sats) {
        if (!moonList.some((moon) => moon.id === sat.id)) {
            sat.dying = true;
        }
    }
}
