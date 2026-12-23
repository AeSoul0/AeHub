/**
 * @file frontend/src/components/nucleo/orbRenderer.ts
 * @description Draw the Nucleo sphere in canvas order. Geometry and theme
 * values are prepared once per mount. Only the frame and paths change.
 */
import { rgb } from "./canvas";
import { lattice, MINI, N, type Params, type Satellite, type Spark, wrap } from "./orbScene";

export function orbStyle(token: (name: string, fallback: string) => string) {
    const COLORS = [
        token("--ink", "#dce6ff"),
        token("--ice", "#8fb8ff"),
        token("--amber", "#f2b54c"),
    ];
    const VOID = token("--void", "#030714");
    const ICE = rgb(COLORS[1]);
    const AMBER = rgb(COLORS[2]);
    const MONO = token("--font-code", "monospace");

    const surfacePoints = lattice(N, 5);
    const moonPoints = lattice(MINI, 3);

    return { COLORS, VOID, ICE, AMBER, MONO, surfacePoints, moonPoints };
}

interface Frame {
    ctx: CanvasRenderingContext2D;
    style: ReturnType<typeof orbStyle>;
    width: number;
    height: number;
    t: number;
    dt: number;
    rotation: number;
    audioLevel: number;
    modeParams: Params;
    satellites: Satellite[];
    sparks: Spark[];
}

interface Sphere {
    cx: number;
    cy: number;
    radiusPx: number;
    dotBase: number;
}

export function drawOrb(frame: Frame) {
    const { ctx, width, height, modeParams, t } = frame;
    ctx.clearRect(0, 0, width, height);
    const cx = width / 2;
    const cy = height * 0.47;
    const radiusPx =
        Math.min(width, height) * 0.29 * modeParams.scale * (1 + 0.018 * Math.sin(t * 1.2));
    const dotBase = Math.max(0.75, radiusPx / 165);

    const sphere = { cx, cy, radiusPx, dotBase };
    drawRings(frame, sphere);
    drawSurface(frame, sphere);
    drawMoons(frame, sphere);
    drawSparks(frame, sphere);
}

function drawRings(
    {
        ctx,
        style: { AMBER, ICE, COLORS },
        width,
        height,
        modeParams,
        rotation,
        t,
        audioLevel,
    }: Frame,
    { cx, cy, radiusPx }: Sphere
) {
    // halo
    const halo = modeParams.approve > 0.5 ? AMBER : ICE;
    const g = ctx.createRadialGradient(cx, cy, radiusPx * 0.1, cx, cy, radiusPx * 2);
    g.addColorStop(
        0,
        `rgba(${halo[0]},${halo[1]},${halo[2]},${0.05 + 0.08 * modeParams.glow + 0.14 * audioLevel})`
    );
    g.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, width, height);

    // bearing ring: a tick every 6°, a long one every 30°
    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(-rotation * 0.15);
    ctx.strokeStyle = COLORS[0];
    ctx.globalAlpha = 0.12;
    ctx.lineWidth = 1;
    ctx.beginPath();
    const rr = radiusPx * 1.42;
    for (let i = 0; i < 60; i++) {
        const a = (i / 60) * Math.PI * 2;
        const l = i % 5 === 0 ? 9 : 4;
        ctx.moveTo(Math.cos(a) * rr, Math.sin(a) * rr);
        ctx.lineTo(Math.cos(a) * (rr + l), Math.sin(a) * (rr + l));
    }
    ctx.stroke();
    ctx.restore();
    ctx.globalAlpha = 1;

    // approval ring
    if (modeParams.approve > 0.02) {
        ctx.save();
        ctx.translate(cx, cy);
        ctx.strokeStyle = COLORS[2];
        ctx.lineWidth = 1;
        ctx.globalAlpha = modeParams.approve * (0.45 + 0.35 * Math.sin(t * 4));
        ctx.setLineDash([2, 7]);
        ctx.lineDashOffset = -t * 18;
        ctx.beginPath();
        ctx.arc(0, 0, radiusPx * 1.22, 0, Math.PI * 2);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.globalAlpha = modeParams.approve * 0.5;
        ctx.beginPath();
        ctx.arc(0, 0, radiusPx * 1.22, -Math.PI / 2, -Math.PI / 2 + ((t * 0.6) % 1) * Math.PI * 2);
        ctx.stroke();
        ctx.restore();
        ctx.globalAlpha = 1;
    }
}

// dots go into 3 colours x 6 alpha buckets, one fill each
const buckets = () => Array.from({ length: 18 }, () => new Path2D());
function flush({ ctx, style: { COLORS } }: Frame, paths: Path2D[]) {
    for (let c = 0; c < 3; c++) {
        ctx.fillStyle = COLORS[c];
        for (let al = 0; al < 6; al++) {
            ctx.globalAlpha = (al + 0.6) / 6;
            ctx.fill(paths[c * 6 + al]);
        }
    }
    ctx.globalAlpha = 1;
}
const put = (paths: Path2D[], c: number, a: number, x: number, y: number, r: number) => {
    const al = Math.max(0, Math.min(5, Math.floor(a * 6)));
    paths[c * 6 + al].moveTo(x + r, y);
    paths[c * 6 + al].arc(x, y, r, 0, Math.PI * 2);
};

function drawSurface(frame: Frame, { cx, cy, radiusPx, dotBase }: Sphere) {
    const {
        style: { surfacePoints },
        rotation,
        t,
        modeParams,
        audioLevel,
    } = frame;
    const paths = buckets();
    const tilt = 0.36 + 0.05 * Math.sin(t * 0.3);
    const ct = Math.cos(tilt);
    const st = Math.sin(tilt);
    const cr = Math.cos(rotation);
    const sr = Math.sin(rotation);
    const scanAngle = wrap(t * 1.7);
    for (let i = 0; i < N; i++) {
        const o = i * 5;
        const lat = surfacePoints[o + 3];
        const seed = surfacePoints[o + 4];
        let d = 1;
        d += modeParams.listen * audioLevel * 0.2 * Math.sin(lat * 7 - t * 6.5);
        d += modeParams.speak * audioLevel * (0.09 + 0.08 * Math.sin(seed * 40 + t * 9));
        d += modeParams.think * 0.03 * Math.sin(seed * 60 + t * 4);
        const x = surfacePoints[o] * d;
        const y = surfacePoints[o + 1] * d;
        const z = surfacePoints[o + 2] * d;
        const x1 = x * cr + z * sr;
        const z1 = -x * sr + z * cr;
        const y1 = y * ct - z1 * st;
        const z2 = y * st + z1 * ct;
        const depth = (z2 / d + 1) / 2;
        let a = 0.06 + 0.94 * depth * depth;
        let c = 0;
        if (
            modeParams.scan > 0.05 &&
            depth > 0.35 &&
            Math.abs(wrap(Math.atan2(x1, z2) - scanAngle)) < 0.28 * modeParams.scan
        ) {
            c = 1;
            a = Math.min(1, a + 0.35);
        }
        if (modeParams.approve > 0.05 && seed < modeParams.approve * 0.55) {
            c = 2;
        }
        put(paths, c, a, cx + x1 * radiusPx, cy + y1 * radiusPx, (0.45 + 1.2 * depth) * dotBase);
    }

    // thinking: three tilted orbits
    if (modeParams.think > 0.03) {
        for (let j = 0; j < 3; j++) {
            const ta = 0.9 + j * 0.7;
            const ca = Math.cos(ta);
            const sa = Math.sin(ta);
            const tz = j * 2.1;
            const cz = Math.cos(tz);
            const sz = Math.sin(tz);
            for (let q = 0; q < 46; q += 3) {
                const ang = (q / 46) * Math.PI * 2 + t * (0.7 + j * 0.25) * (j % 2 ? -1 : 1);
                const x = Math.cos(ang) * 1.3;
                const z = Math.sin(ang) * 1.3;
                const y2 = -z * sa;
                const z2 = z * ca;
                const x3 = x * cz - y2 * sz;
                const y3 = x * sz + y2 * cz;
                const depth = (z2 / 1.3 + 1) / 2;
                put(
                    paths,
                    1,
                    modeParams.think * (0.15 + 0.85 * depth),
                    cx + x3 * radiusPx,
                    cy + y3 * radiusPx,
                    (0.6 + depth) * dotBase
                );
            }
        }
    }
    flush(frame, paths);
}

function drawMoons(frame: Frame, { cx, cy, radiusPx, dotBase }: Sphere) {
    const {
        ctx,
        style: { moonPoints, ICE, VOID, COLORS, MONO },
        satellites,
        dt,
        t,
        width,
    } = frame;
    // moons: one per subagent, drawn over the sphere
    ctx.lineWidth = 1;
    for (let s = satellites.length - 1; s >= 0; s--) {
        const sat = satellites[s];
        sat.life += ((sat.dying ? 0 : 1) - sat.life) * Math.min(1, dt * 3);
        if (sat.dying && sat.life < 0.02) {
            satellites.splice(s, 1);
            continue;
        }
        sat.spin += dt * 1.2;
        const ang = sat.a0 + t * sat.speed;
        const ox = Math.cos(ang) * 1.75;
        const oy = Math.sin(ang) * sat.tilt;
        const sx = cx + ox * radiusPx;
        const sy = cy + oy * radiusPx;
        const radius = radiusPx * 0.17 * sat.life;
        const norm = Math.hypot(ox, oy) || 1;

        ctx.strokeStyle = `rgba(${ICE[0]},${ICE[1]},${ICE[2]},${0.2 * sat.life})`;
        ctx.setLineDash([1, 4]);
        ctx.beginPath();
        ctx.moveTo(cx + (ox / norm) * radiusPx * 1.02, cy + (oy / norm) * radiusPx * 1.02);
        ctx.lineTo(sx, sy);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.strokeStyle = `rgba(${ICE[0]},${ICE[1]},${ICE[2]},${0.45 * sat.life})`;
        ctx.beginPath();
        ctx.arc(sx, sy, radius * 1.45, t * 2, t * 2 + Math.PI * 1.4);
        ctx.stroke();

        ctx.fillStyle = VOID;
        ctx.globalAlpha = 0.85 * sat.life;
        ctx.beginPath();
        ctx.arc(sx, sy, radius * 1.1, 0, Math.PI * 2);
        ctx.fill();
        ctx.globalAlpha = 1;

        const moonPaths = buckets();
        const c1 = Math.cos(sat.spin);
        const s1 = Math.sin(sat.spin);
        for (let i = 0; i < MINI; i++) {
            const mx = moonPoints[i * 3];
            const my = moonPoints[i * 3 + 1];
            const mz = moonPoints[i * 3 + 2];
            const x1 = mx * c1 + mz * s1;
            const depth = (-mx * s1 + mz * c1 + 1) / 2;
            put(
                moonPaths,
                1,
                sat.life * (0.15 + 0.85 * depth),
                sx + x1 * radius,
                sy + my * radius,
                (0.5 + 0.8 * depth) * dotBase
            );
        }
        flush(frame, moonPaths);

        ctx.globalAlpha = 0.75 * sat.life;
        ctx.fillStyle = COLORS[0];
        ctx.font = `10px ${MONO}`;
        ctx.textAlign = "center";
        ctx.fillText(sat.label, Math.max(90, Math.min(width - 90, sx)), sy + radius * 1.45 + 16);
        ctx.textAlign = "left";
        ctx.globalAlpha = 1;
    }
}

function drawSparks(
    { ctx, style: { AMBER, ICE }, sparks, dt, width }: Frame,
    { cx, cy, radiusPx }: Sphere
) {
    // sparks: an event leaves the core towards the log
    for (let i = sparks.length - 1; i >= 0; i--) {
        const p = sparks[i];
        p.d += dt * p.v;
        p.life -= dt * 0.9;
        if (p.life <= 0 || cx + Math.cos(p.a) * p.d * radiusPx > width) {
            sparks.splice(i, 1);
            continue;
        }
        const color = p.amber ? AMBER : ICE;
        const x0 = cx + Math.cos(p.a) * (p.d - 0.35) * radiusPx;
        const y0 = cy + Math.sin(p.a) * (p.d - 0.35) * radiusPx;
        const x1 = cx + Math.cos(p.a) * p.d * radiusPx;
        const y1 = cy + Math.sin(p.a) * p.d * radiusPx;
        const trail = ctx.createLinearGradient(x0, y0, x1, y1);
        trail.addColorStop(0, "rgba(0,0,0,0)");
        trail.addColorStop(1, `rgba(${color[0]},${color[1]},${color[2]},${p.life})`);
        ctx.strokeStyle = trail;
        ctx.lineWidth = 1.2;
        ctx.beginPath();
        ctx.moveTo(x0, y0);
        ctx.lineTo(x1, y1);
        ctx.stroke();
    }
}
