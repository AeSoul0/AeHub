/**
 * @file frontend/src/components/nucleo/Orb.tsx
 * @description The sphere at the centre of the Nucleo (F1).
 *
 * A dotted Fibonacci sphere on a 2D canvas, after the thinking-orbs idea
 * (MIT): each mode moves it differently. Listening rolls a wave through
 * its rings with the microphone level, speaking swells it with the reply's
 * level, thinking adds orbits, a tool call sweeps a scan meridian, an
 * approval turns it amber inside a dashed ring, and every subagent is a
 * small moon. Every event leaves a spark towards the log.
 *
 * Z2: the moods, the lattice and the satellites are in orbScene.ts.
 */
"use client";

import { useEffect, useRef } from "react";

import { MODES, type Params, type Satellite, type Spark, syncMoons } from "./orbScene";
import { type Moon, type OrbMode } from "@/lib/nucleo/engine";
import { sceneContext } from "./canvas";
import { drawOrb, orbStyle } from "./orbRenderer";

export interface OrbProps {
    mode: OrbMode;
    moons: Moon[];
    /** Current audio level, 0..1 (microphone or reply). */
    level: () => number;
    /** Increment to send a spark towards the log; `amber` for approvals. */
    spark: { count: number; amber: boolean };
}

export default function Orb({ mode, moons, level, spark }: OrbProps) {
    const canvasRef = useRef<HTMLCanvasElement>(null);
    const latest = useRef({ mode, moons, level, spark });

    useEffect(() => {
        latest.current = { mode, moons, level, spark };
    });

    useEffect(() => {
        const scene = sceneContext(canvasRef.current);
        if (!scene) return;
        const { canvas, ctx, reduce, token, resize: resizeCanvas } = scene;
        const style = orbStyle(token);

        let width = 0;
        let height = 0;
        const resize = () => {
            const rect = canvas.getBoundingClientRect();
            width = rect.width;
            height = rect.height;
            resizeCanvas(width, height, 1);
        };
        const observer = new ResizeObserver(resize);
        observer.observe(canvas);
        resize();

        const modeParams: Params = { ...MODES[latest.current.mode] };
        const satellites: Satellite[] = [];
        const sparks: Spark[] = [];
        let sparkSeen = latest.current.spark.count;
        let t = 0;
        let rotation = 0;
        let audioLevel = 0;
        let last = performance.now();
        let frame = 0;

        const draw = (now: number) => {
            const dt = Math.min(0.05, (now - last) / 1000);
            last = now;
            const speed = reduce ? 0.35 : 1;
            t += dt * speed;

            const props = latest.current;
            const target = MODES[props.mode];
            const k = 1 - Math.exp(-dt * 3.5);
            for (const key of Object.keys(modeParams) as (keyof Params)[]) {
                modeParams[key] += (target[key] - modeParams[key]) * k;
            }
            const wantLevel =
                props.mode === "listening" || props.mode === "speaking" ? props.level() : 0;
            audioLevel += (wantLevel - audioLevel) * (1 - Math.exp(-dt * 16));
            rotation += dt * modeParams.spin * speed;
            syncMoons(satellites, props.moons);
            if (props.spark.count !== sparkSeen) {
                sparkSeen = props.spark.count;
                sparks.push({
                    a: (Math.random() - 0.5) * 0.9,
                    d: 1.05,
                    v: 1.6 + Math.random(),
                    life: 1,
                    amber: props.spark.amber,
                });
            }

            drawOrb({
                ctx,
                style,
                width,
                height,
                t,
                dt,
                rotation,
                audioLevel,
                modeParams,
                satellites,
                sparks,
            });

            frame = requestAnimationFrame(draw);
        };

        frame = requestAnimationFrame(draw);

        return () => {
            cancelAnimationFrame(frame);
            observer.disconnect();
        };
    }, []);

    return (
        <canvas
            ref={canvasRef}
            aria-hidden="true"
            className="absolute inset-0 block h-full w-full"
        />
    );
}
