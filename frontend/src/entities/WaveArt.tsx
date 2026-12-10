import { useEffect, useRef } from "react";
import { WAVE_PALETTES, WAVE_TIMES, type WaveStyle, type WaveTime } from "../shared/waveTheme.ts";
import { WAVE_VERTEX, waveFragmentShader } from "../shared/waveShaders.ts";

const FRAME_WIDTH = 1368;
const FRAME_HEIGHT = 420;
const FRAME_INTERVAL = 1000 / 30;
const ANIMATION_SLOWDOWN = 4;
const COLOR_KEYS = ["bg", "ink", "line", "acc", "acc2", "sun", "cloud", "b1", "b2", "b3", "b4"] as const;
type ColorKey = typeof COLOR_KEYS[number];
const UNIFORM_NAMES: Record<ColorKey, string> = {
    bg: "uBg",
    ink: "uInk",
    line: "uLine",
    acc: "uAcc",
    acc2: "uAcc2",
    sun: "uSun",
    cloud: "uCloud",
    b1: "uB1",
    b2: "uB2",
    b3: "uB3",
    b4: "uB4",
};

type ShaderState = {
    colors: Record<ColorKey, number[]>
    stars: number
}

function artIntensity(width: number) {
    if (width < 640) {
        return 0.32;
    }
    if (width < 1000) {
        return 0.55;
    }
    return 1;
}

function hexToVec(hex: string) {
    const value = parseInt(hex.slice(1), 16);
    return [((value >> 16) & 255) / 255, ((value >> 8) & 255) / 255, (value & 255) / 255];
}

function targetState(style: WaveStyle, time: WaveTime): ShaderState {
    const palette = WAVE_PALETTES[style][time];
    const info = WAVE_TIMES[time];
    const source: Record<ColorKey, string> = {
        bg: palette.bg,
        ink: palette.ink,
        line: palette.line,
        acc: palette.acc,
        acc2: palette.acc2,
        sun: palette.sun,
        cloud: palette.cloud ?? palette.line,
        b1: palette.b1 ?? palette.acc,
        b2: palette.b2 ?? palette.acc2,
        b3: palette.b3 ?? palette.acc,
        b4: palette.b4 ?? palette.acc2,
    };
    const colors = {} as Record<ColorKey, number[]>;
    for (const key of COLOR_KEYS) {
        colors[key] = hexToVec(source[key]);
    }
    return {
        colors,
        stars: info.starOpacity,
    };
}

function lerpState(current: ShaderState, target: ShaderState, amount: number) {
    let moving = false;
    const step = (a: number[], b: number[]) => a.map((value, i) => {
        const next = value + (b[i] - value) * amount;
        if (Math.abs(b[i] - next) > 0.001) {
            moving = true;
            return next;
        }
        return b[i];
    });
    for (const key of COLOR_KEYS) {
        current.colors[key] = step(current.colors[key], target.colors[key]);
    }
    [current.stars] = step([current.stars], [target.stars]);
    return moving;
}

function compile(gl: WebGL2RenderingContext, type: number, source: string) {
    const shader = gl.createShader(type);
    if (!shader) {
        return null;
    }
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
        console.error(gl.getShaderInfoLog(shader));
        gl.deleteShader(shader);
        return null;
    }
    return shader;
}

function createProgram(gl: WebGL2RenderingContext, style: WaveStyle) {
    const vertex = compile(gl, gl.VERTEX_SHADER, WAVE_VERTEX);
    const fragment = compile(gl, gl.FRAGMENT_SHADER, waveFragmentShader(style));
    if (!vertex || !fragment) {
        return null;
    }
    const program = gl.createProgram();
    gl.attachShader(program, vertex);
    gl.attachShader(program, fragment);
    gl.linkProgram(program);
    gl.deleteShader(vertex);
    gl.deleteShader(fragment);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
        console.error(gl.getProgramInfoLog(program));
        gl.deleteProgram(program);
        return null;
    }
    return program;
}

type WaveCanvasProps = {
    style: WaveStyle
    time: WaveTime
    focusX?: number
}

const FOCUS_X: Record<WaveStyle, number> = {
    grid: 1010,
    blue: 1000,
    glitch: 1000,
    spec: 1040,
    scope: 1120,
};

function WaveCanvas({ style, time, focusX }: WaveCanvasProps) {
    const canvasRef = useRef<HTMLCanvasElement>(null);
    const focusRef = useRef(focusX);
    const targetRef = useRef<ShaderState>(targetState(style, time));
    const requestRef = useRef<(() => void) | null>(null);

    useEffect(() => {
        targetRef.current = targetState(style, time);
        requestRef.current?.();
    }, [style, time]);

    useEffect(() => {
        focusRef.current = focusX;
        requestRef.current?.();
    }, [focusX]);

    useEffect(() => {
        const canvas = canvasRef.current;
        if (!canvas) {
            return;
        }
        const gl = canvas.getContext("webgl2", { antialias: false, alpha: false, powerPreference: "low-power", preserveDrawingBuffer: false });
        if (!gl) {
            canvas.hidden = true;
            return;
        }
        const program = createProgram(gl, style);
        if (!program) {
            canvas.hidden = true;
            return;
        }
        gl.useProgram(program);
        const buffer = gl.createBuffer();
        gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
        gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
        const position = gl.getAttribLocation(program, "aPos");
        gl.enableVertexAttribArray(position);
        gl.vertexAttribPointer(position, 2, gl.FLOAT, false, 0, 0);

        const location = (name: string) => gl.getUniformLocation(program, name);
        const uniforms = {
            res: location("uRes"),
            time: location("uTime"),
            scale: location("uScale"),
            offset: location("uOffset"),
            stars: location("uStars"),
            intensity: location("uIntensity"),
        };
        const colorUniforms = COLOR_KEYS.map((key) => [key, location(UNIFORM_NAMES[key])] as const);

        const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
        const current: ShaderState = structuredClone(targetRef.current);
        const start = performance.now() - Math.random() * 80000;
        let frame = 0;
        let lastDraw = 0;
        let visible = true;
        let lost = false;

        const resize = () => {
            const ratio = Math.min(window.devicePixelRatio || 1, 1.25);
            const width = Math.max(1, Math.round(canvas.clientWidth * ratio));
            const height = Math.max(1, Math.round(canvas.clientHeight * ratio));
            if (canvas.width !== width || canvas.height !== height) {
                canvas.width = width;
                canvas.height = height;
            }
        };

        const draw = (now: number) => {
            resize();
            const width = canvas.width;
            const height = canvas.height;
            const scale = Math.max(width / FRAME_WIDTH, height / FRAME_HEIGHT);
            gl.viewport(0, 0, width, height);
            gl.uniform2f(uniforms.res, width, height);
            gl.uniform1f(uniforms.time, (now - start) / 1000 / ANIMATION_SLOWDOWN);
            gl.uniform1f(uniforms.scale, scale);
            const visible = width / scale;
            const focus = focusRef.current;
            const offsetX = focus === undefined
                ? FRAME_WIDTH - visible
                : Math.min(FRAME_WIDTH - visible, Math.max(0, focus - visible / 2));
            gl.uniform2f(uniforms.offset, offsetX, (FRAME_HEIGHT - height / scale) / 2);
            gl.uniform1f(uniforms.stars, current.stars);
            gl.uniform1f(uniforms.intensity, artIntensity(canvas.clientWidth));
            for (const [key, uniform] of colorUniforms) {
                const [r, g, b] = current.colors[key];
                gl.uniform3f(uniform, r, g, b);
            }
            gl.drawArrays(gl.TRIANGLES, 0, 3);
        };

        const loop = (now: number) => {
            frame = 0;
            if (lost) {
                return;
            }
            const animate = !reduceMotion.matches;
            const moving = lerpState(current, targetRef.current, animate ? 0.06 : 1);
            if (now - lastDraw >= FRAME_INTERVAL || !animate) {
                lastDraw = now;
                draw(now);
            }
            if (visible && !document.hidden && (animate || moving)) {
                frame = requestAnimationFrame(loop);
            }
        };

        const request = () => {
            if (!frame && !lost) {
                frame = requestAnimationFrame(loop);
            }
        };
        requestRef.current = request;

        const observer = new IntersectionObserver(([entry]) => {
            visible = entry.isIntersecting;
            if (visible) {
                request();
            }
        });
        observer.observe(canvas);
        const resizeObserver = new ResizeObserver(request);
        resizeObserver.observe(canvas);
        const onVisibility = () => request();
        document.addEventListener("visibilitychange", onVisibility);
        reduceMotion.addEventListener("change", onVisibility);
        const onLost = (event: Event) => {
            event.preventDefault();
            lost = true;
        };
        canvas.addEventListener("webglcontextlost", onLost);
        request();

        return () => {
            cancelAnimationFrame(frame);
            requestRef.current = null;
            observer.disconnect();
            resizeObserver.disconnect();
            document.removeEventListener("visibilitychange", onVisibility);
            reduceMotion.removeEventListener("change", onVisibility);
            canvas.removeEventListener("webglcontextlost", onLost);
            gl.deleteBuffer(buffer);
            gl.deleteProgram(program);
        };
    }, [style]);

    return <canvas ref={canvasRef} className="wave-canvas" aria-hidden="true"/>;
}

type WaveArtProps = {
    style: WaveStyle
    time: WaveTime
    centered?: boolean
}

function WaveArt({ style, time, centered = false }: WaveArtProps) {
    return (
        <>
            <WaveCanvas style={style} time={time} focusX={centered ? FOCUS_X[style] : undefined}/>
            <span className="wave-veil" aria-hidden="true"/>
        </>
    );
}

export default WaveArt
