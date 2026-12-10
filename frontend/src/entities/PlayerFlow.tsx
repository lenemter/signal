import { useEffect, useRef } from "react";
import { readAudioLevels } from "../shared/player/audioLevels.ts";

const VERTEX = `#version 300 es
in vec2 aPos;
void main() {
    gl_Position = vec4(aPos, 0.0, 1.0);
}
`;

const FRAGMENT = `#version 300 es
precision highp float;

uniform vec2 uRes;
uniform float uTime;
uniform float uPixel;
uniform vec3 uAccent;
uniform vec3 uOrange;
uniform vec3 uDark;
uniform float uBass;
uniform float uMid;
uniform float uHigh;

out vec4 outColor;

float hash(vec2 p) {
    p = fract(p * vec2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
}

float noise(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash(i), hash(i + vec2(1.0, 0.0)), u.x), mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), u.x), u.y);
}

float fbm(vec2 p) {
    float v = 0.0;
    float a = 0.5;
    mat2 rot = mat2(0.8, -0.6, 0.6, 0.8);
    for (int i = 0; i < 3; i++) {
        v += a * noise(p);
        p = rot * p * 2.02 + vec2(13.1, 7.7);
        a *= 0.5;
    }
    return v;
}

void main() {
    vec2 frag = gl_FragCoord.xy / uPixel;
    vec2 p = frag / 135.0;
    p = vec2(p.x * 0.55 + p.y * 0.35, p.y * 0.9 - p.x * 0.25);
    float t = uTime;

    vec2 q = vec2(fbm(p + vec2(0.0, t * 0.06)), fbm(p + vec2(5.2, 1.3) - t * 0.05));
    vec2 r = vec2(fbm(p + (3.0 + uBass * 0.8) * q + vec2(1.7, 9.2) + t * 0.09), fbm(p + 3.6 * q + vec2(8.3, 2.8) - t * 0.07));
    float v = fbm(p + (3.0 + uBass * 1.0) * r);

    vec3 light = mix(uAccent, vec3(1.0, 0.97, 0.9), 0.3);
    vec3 col = mix(uAccent, uOrange, smoothstep(0.3, 0.8, r.x) * (0.45 + 0.25 * uMid));
    col = mix(col, light, smoothstep(0.5, 0.9, v) * 0.4);
    col = mix(col, mix(uAccent, uDark, 0.25), smoothstep(0.45, 0.1, v) * 0.25);

    float bands = 0.5 + 0.5 * sin(v * 6.0 + length(q) * 2.0 - t * 0.3);
    col = mix(col, light, bands * bands * (0.06 + 0.12 * uHigh));

    col = mix(uAccent, col, 0.52 + 0.22 * clamp(uBass + uMid * 0.5, 0.0, 1.0));
    outColor = vec4(col, 1.0);
}
`;

const FRAME_INTERVAL = 1000 / 30;
const FALLBACK = { accent: [0.949, 0.71, 0.11], orange: [0.941, 0.498, 0.165], dark: [0.07, 0.075, 0.06] };

function parseColor(value: string, fallback: number[]) {
    const hex = value.trim().match(/^#([0-9a-f]{6})$/i);
    if (hex) {
        const n = parseInt(hex[1], 16);
        return [((n >> 16) & 255) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255];
    }
    const rgb = value.match(/rgba?\(\s*(\d+)[,\s]+(\d+)[,\s]+(\d+)/i);
    if (rgb) {
        return [Number(rgb[1]) / 255, Number(rgb[2]) / 255, Number(rgb[3]) / 255];
    }
    return fallback;
}

function readThemeColors() {
    const style = getComputedStyle(document.documentElement);
    return {
        accent: parseColor(style.getPropertyValue("--accent"), FALLBACK.accent),
        orange: parseColor(style.getPropertyValue("--orange"), FALLBACK.orange),
        dark: parseColor(style.getPropertyValue("--black"), FALLBACK.dark),
    };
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

type PlayerFlowProps = {
    isPlaying: boolean
}

function PlayerFlow({ isPlaying }: PlayerFlowProps) {
    const canvasRef = useRef<HTMLCanvasElement>(null);
    const playingRef = useRef(isPlaying);
    const wakeRef = useRef<(() => void) | null>(null);

    useEffect(() => {
        playingRef.current = isPlaying;
        wakeRef.current?.();
    }, [isPlaying]);

    useEffect(() => {
        const canvas = canvasRef.current;
        const gl = canvas?.getContext("webgl2", { antialias: false, alpha: false, powerPreference: "low-power" });
        if (!canvas || !gl) {
            if (canvas) {
                canvas.hidden = true;
            }
            return;
        }
        const vertex = compile(gl, gl.VERTEX_SHADER, VERTEX);
        const fragment = compile(gl, gl.FRAGMENT_SHADER, FRAGMENT);
        if (!vertex || !fragment) {
            canvas.hidden = true;
            return;
        }
        const program = gl.createProgram();
        gl.attachShader(program, vertex);
        gl.attachShader(program, fragment);
        gl.linkProgram(program);
        gl.deleteShader(vertex);
        gl.deleteShader(fragment);
        if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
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
        const u = (name: string) => gl.getUniformLocation(program, name);
        const uniforms = {
            res: u("uRes"), time: u("uTime"), pixel: u("uPixel"),
            accent: u("uAccent"), orange: u("uOrange"), dark: u("uDark"),
            bass: u("uBass"), mid: u("uMid"), high: u("uHigh"),
        };

        const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
        let colors = readThemeColors();
        let colorsReadAt = 0;
        let flowTime = Math.random() * 100;
        let bass = 0;
        let mid = 0;
        let high = 0;
        let lastFrame = 0;
        let lastDraw = 0;
        let frame = 0;
        let visible = true;
        let lost = false;

        const draw = (ratio: number) => {
            const width = Math.max(1, Math.round(canvas.clientWidth * ratio));
            const height = Math.max(1, Math.round(canvas.clientHeight * ratio));
            if (canvas.width !== width || canvas.height !== height) {
                canvas.width = width;
                canvas.height = height;
            }
            gl.viewport(0, 0, width, height);
            gl.uniform2f(uniforms.res, width, height);
            gl.uniform1f(uniforms.pixel, ratio);
            gl.uniform1f(uniforms.time, flowTime);
            gl.uniform3fv(uniforms.accent, colors.accent);
            gl.uniform3fv(uniforms.orange, colors.orange);
            gl.uniform3fv(uniforms.dark, colors.dark);
            gl.uniform1f(uniforms.bass, bass);
            gl.uniform1f(uniforms.mid, mid);
            gl.uniform1f(uniforms.high, high);
            gl.drawArrays(gl.TRIANGLES, 0, 3);
        };

        const loop = (now: number) => {
            frame = 0;
            if (lost) {
                return;
            }
            const dt = Math.min(0.1, lastFrame ? (now - lastFrame) / 1000 : 0);
            lastFrame = now;
            if (now - colorsReadAt > 500) {
                colors = readThemeColors();
                colorsReadAt = now;
            }
            const playing = playingRef.current && !reduceMotion.matches;
            let target = { bass: 0, mid: 0, high: 0 };
            if (playing) {
                const levels = readAudioLevels();
                if (levels.live) {
                    target = { bass: Math.min(1, levels.bass * 1.25), mid: Math.min(1, levels.mid * 1.6), high: Math.min(1, levels.high * 2.4) };
                } else {
                    const beat = 0.5 + 0.5 * Math.sin(now / 1000 * Math.PI * 0.5);
                    const drift = 0.5 + 0.5 * Math.sin(now / 1700);
                    target = { bass: 0.3 + 0.45 * beat, mid: 0.3 + 0.25 * drift, high: 0.2 + 0.3 * beat * drift };
                }
            }
            const ease = (current: number, next: number) => current + (next - current) * Math.min(1, dt * (next > current ? 1.6 : 0.9));
            bass = ease(bass, target.bass);
            mid = ease(mid, target.mid);
            high = ease(high, target.high);
            flowTime += dt * (playing ? 0.28 + bass * 0.35 : 0.06);
            if (now - lastDraw >= FRAME_INTERVAL) {
                lastDraw = now;
                draw(Math.min(window.devicePixelRatio || 1, 1.25));
            }
            const settled = !playing && bass < 0.01 && mid < 0.01 && high < 0.01;
            if (visible && !document.hidden && !settled) {
                frame = requestAnimationFrame(loop);
            }
        };

        const wake = () => {
            if (!frame && !lost) {
                lastFrame = 0;
                colorsReadAt = 0;
                frame = requestAnimationFrame(loop);
            }
        };
        wakeRef.current = wake;
        const observer = new IntersectionObserver(([entry]) => {
            visible = entry.isIntersecting;
            if (visible) {
                wake();
            }
        });
        observer.observe(canvas);
        const resizeObserver = new ResizeObserver(wake);
        resizeObserver.observe(canvas);
        const themeObserver = new MutationObserver(wake);
        themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ["style"] });
        document.addEventListener("visibilitychange", wake);
        const onLost = (event: Event) => {
            event.preventDefault();
            lost = true;
        };
        canvas.addEventListener("webglcontextlost", onLost);
        wake();

        return () => {
            cancelAnimationFrame(frame);
            wakeRef.current = null;
            observer.disconnect();
            resizeObserver.disconnect();
            themeObserver.disconnect();
            document.removeEventListener("visibilitychange", wake);
            canvas.removeEventListener("webglcontextlost", onLost);
            gl.deleteBuffer(buffer);
            gl.deleteProgram(program);
        };
    }, []);

    return <canvas ref={canvasRef} className="player-flow" aria-hidden="true"/>;
}

export default PlayerFlow
