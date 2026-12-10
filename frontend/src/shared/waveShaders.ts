import type { WaveStyle } from "./waveTheme.ts";

export const WAVE_VERTEX = `#version 300 es
in vec2 aPos;
void main() {
    gl_Position = vec4(aPos, 0.0, 1.0);
}
`;

const PRELUDE = `#version 300 es
precision highp float;

uniform vec2 uRes;
uniform float uTime;
uniform float uScale;
uniform vec2 uOffset;
uniform vec3 uBg;
uniform vec3 uInk;
uniform vec3 uLine;
uniform vec3 uAcc;
uniform vec3 uAcc2;
uniform vec3 uSun;
uniform vec3 uCloud;
uniform vec3 uB1;
uniform vec3 uB2;
uniform vec3 uB3;
uniform vec3 uB4;
uniform float uStars;
uniform float uIntensity;

out vec4 outColor;

const float PI = 3.14159265;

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
    for (int i = 0; i < 5; i++) {
        v += a * noise(p);
        p = p * 2.03 + vec2(17.1, 9.2);
        a *= 0.5;
    }
    return v;
}

float fbm3(vec2 p) {
    float v = 0.0;
    float a = 0.5;
    for (int i = 0; i < 3; i++) {
        v += a * noise(p);
        p = p * 2.07 + vec2(11.3, 5.7);
        a *= 0.5;
    }
    return v;
}

float lineAA(float v, float width) {
    float w = fwidth(v);
    return 1.0 - smoothstep(width * 0.5, width * 0.5 + 1.0, abs(v) / max(w, 1e-5));
}

float gridAA(float v, float width) {
    float w = max(fwidth(v), 1e-5);
    float d = abs(fract(v - 0.5) - 0.5) / w;
    float fade = 1.0 - smoothstep(0.18, 0.5, w);
    return (1.0 - smoothstep(width * 0.5, width * 0.5 + 1.0, d)) * fade;
}

float segment(vec2 p, vec2 a, vec2 b) {
    vec2 pa = p - a;
    vec2 ba = b - a;
    float h = clamp(dot(pa, ba) / dot(ba, ba), 0.0, 1.0);
    return length(pa - ba * h);
}

float stars(vec2 f, float cell, float density) {
    vec2 id = floor(f / cell);
    vec2 lp = fract(f / cell) - 0.5;
    float h = hash(id);
    if (h > density) {
        return 0.0;
    }
    vec2 o = vec2(hash(id + 3.1), hash(id + 7.7)) - 0.5;
    float d = length(lp - o * 0.7) * cell;
    float size = 0.5 + 1.4 * pow(hash(id + 1.3), 6.0);
    float twinkle = 0.55 + 0.45 * sin(uTime * (0.8 + h * 3.0) + h * 40.0);
    return smoothstep(size + 0.9, size - 0.4, d) * twinkle * (0.35 + 0.65 * hash(id + 2.9));
}

vec3 finish(vec3 col, vec2 f, float grainAmount) {
    col = mix(uBg * 0.85, col, uIntensity);
    vec2 px = gl_FragCoord.xy;
    col += (hash(px + fract(uTime * 55.0) * 97.0) - 0.5) * grainAmount;
    vec2 v = (f - vec2(1368.0, 420.0) * 0.5) / vec2(1368.0, 420.0);
    col *= 1.0 - 0.35 * dot(v, v);
    return clamp(col, 0.0, 1.0);
}

vec2 frameCoord() {
    return uOffset + vec2(gl_FragCoord.x, uRes.y - gl_FragCoord.y) / uScale;
}
`;

const GRID = `
vec3 scene(vec2 f) {
    vec2 vp = vec2(1010.0, 212.0);
    vec2 q = (f - vp) / 420.0;
    vec3 d = vec3(q.x, -q.y, 0.78);
    const float W = 1.05;
    const float H = 0.6;
    const float D = 4.2;
    float tx = W / max(abs(d.x), 1e-4);
    float ty = H / max(abs(d.y), 1e-4);
    float t = min(tx, ty);
    float depth = d.z * t;
    float move = uTime * 0.22;

    vec3 col;
    if (depth > D) {
        vec3 sky = uBg * 0.55;
        sky += uLine * stars(f, 7.0, 0.55) * (0.35 + uStars);
        col = sky;
    } else {
        vec3 p = d * t;
        float haze = smoothstep(0.0, D, depth);
        bool side = tx < ty;
        bool floorHit = !side && d.y < 0.0;
        vec2 uv = side ? vec2(p.z + move, p.y) : vec2(p.x, p.z + move);
        float lines = max(gridAA(uv.x / 0.35, 0.9), gridAA(uv.y / 0.3, 0.9));
        float halo = max(gridAA(uv.x / 0.35, 4.0), gridAA(uv.y / 0.3, 4.0));
        float edge = lineAA(tx - ty, 1.4);
        vec3 wall = mix(uBg * 0.45, uBg * 1.35 + uAcc * 0.08, haze);
        if (floorHit) {
            wall = mix(uBg * 0.8 + uCloud * 0.08, uCloud * 0.45 + uAcc * 0.18, pow(haze, 1.4));
        }
        vec3 lineCol = mix(uLine, uInk, 0.35) * (0.55 + 0.6 * (1.0 - haze));
        col = wall + lineCol * halo * 0.08;
        col = mix(col, lineCol, clamp(lines * (floorHit ? 0.7 : 0.55) + edge * 0.6, 0.0, 1.0));
    }

    return col;
}

void main() {
    vec2 f = frameCoord();
    outColor = vec4(finish(scene(f), f, 0.05), 1.0);
}
`;

const BLUE = `
vec3 wireSphere(vec3 col, vec2 f, vec2 c, float r, float spin, float tilt, vec3 tint) {
    vec2 p = (f - c) / r;
    float l = dot(p, p);
    float rim = lineAA(length(f - c) - r, 1.4);
    float glow = exp(-abs(length(f - c) - r) / 18.0) * 0.12;
    col += tint * glow;
    if (l < 1.0) {
        float z = sqrt(1.0 - l);
        float cs = cos(spin);
        float sn = sin(spin);
        float ct = cos(tilt);
        float st = sin(tilt);
        for (int k = 0; k < 2; k++) {
            vec3 n = vec3(p.x, -p.y, k == 0 ? z : -z);
            n = vec3(n.x, n.y * ct - n.z * st, n.y * st + n.z * ct);
            n = vec3(n.x * cs + n.z * sn, n.y, -n.x * sn + n.z * cs);
            float lat = asin(clamp(n.y, -1.0, 1.0)) / (PI / 10.0);
            float lonA = atan(n.x, n.z) / (PI / 9.0);
            float lonB = atan(-n.x, -n.z) / (PI / 9.0);
            float lonLine = fwidth(lonA) < fwidth(lonB) ? gridAA(lonA, 1.2) : gridAA(lonB, 1.2);
            float edgeFade = smoothstep(0.0, 0.18, z);
            float w = max(gridAA(lat, 1.2), lonLine * smoothstep(0.98, 0.85, abs(n.y))) * edgeFade;
            col = mix(col, tint, w * (k == 0 ? 0.95 : 0.3));
        }
    }
    return mix(col, tint, rim);
}

float glyphs(vec2 f, vec2 origin, vec2 size, float seed) {
    vec2 p = f - origin;
    if (p.x < 0.0 || p.y < 0.0 || p.x > size.x || p.y > size.y) {
        return 0.0;
    }
    float row = floor(p.y / 12.0);
    float rowLen = size.x * (0.35 + 0.65 * hash(vec2(row, seed)));
    if (p.x > rowLen || fract(p.y / 12.0) > 0.62) {
        return 0.0;
    }
    vec2 cell = floor(vec2(p.x / 7.0, row));
    if (hash(cell + seed) < 0.16) {
        return 0.0;
    }
    vec2 g = floor(vec2(fract(p.x / 7.0) * 4.0, fract(p.y / 12.0) / 0.62 * 5.0));
    if (g.x > 2.0) {
        return 0.0;
    }
    return step(0.45, hash(cell * 7.1 + g * 1.7 + seed));
}

vec3 scene(vec2 f) {
    vec3 col = uBg * (0.82 + 0.35 * fbm(f / 260.0));
    col += uLine * stars(f, 5.0, 0.35) * 0.55;
    col += uLine * step(0.9965, hash(floor(f / 1.5))) * 0.35;

    vec2 c1 = vec2(1220.0, 470.0);
    float d1 = length(f - c1);
    float rings = gridAA(log(d1 / 40.0) / log(1.32), 1.1);
    float spokes = gridAA((atan(f.y - c1.y, f.x - c1.x) + uTime * 0.01) / (2.0 * PI) * 28.0, 1.0) * smoothstep(60.0, 160.0, d1);
    vec2 c2 = vec2(560.0, -260.0);
    float d2 = length(f - c2);
    float arcs = gridAA(d2 / 95.0, 1.0);
    col = mix(col, uLine, clamp(rings * 0.42 + spokes * 0.22 + arcs * 0.22, 0.0, 1.0));


    vec2 s1 = vec2(960.0, 196.0);
    float tumble = uTime * 0.25;
    for (int i = 0; i < 3; i++) {
        float a = float(i) * 1.05 + tumble * (0.6 + float(i) * 0.25);
        vec2 u = vec2(cos(a), sin(a));
        vec2 v = vec2(-u.y, u.x);
        float k = 0.18 + 0.7 * abs(sin(tumble * 0.7 + float(i) * 1.9));
        vec2 e = vec2(dot(f - s1, u), dot(f - s1, v) / k);
        float ring = length(e) - 150.0 - float(i) * 12.0;
        col = mix(col, uAcc, lineAA(ring, 1.3) * 0.75);
    }
    col = wireSphere(col, f, s1, 118.0, uTime * 0.35, 0.45, uAcc);
    col = wireSphere(col, f, vec2(1072.0, 118.0), 76.0, -uTime * 0.5, -0.3, mix(uAcc, uLine, 0.25));
    col = mix(col, uAcc, lineAA(segment(f, s1 + vec2(0.0, -180.0), s1 + vec2(0.0, 180.0)), 1.0) * 0.6);
    col = mix(col, uAcc, lineAA(segment(f, s1 + vec2(-180.0, 0.0), s1 + vec2(180.0, 0.0)), 1.0) * 0.6);

    vec2 zz = f - vec2(1160.0, 250.0);
    if (zz.x > 0.0 && zz.x < 190.0 && abs(zz.y) < 46.0) {
        float tri = abs(fract(zz.x / 34.0 + uTime * 0.15) - 0.5) * 2.0;
        float z1 = 0.0;
        float z2 = 0.0;
        for (int k = -1; k <= 1; k++) {
            float off = float(k) * 22.0;
            z1 = max(z1, lineAA(zz.y - off + (tri - 0.5) * 44.0, 1.2));
            z2 = max(z2, lineAA(zz.y - off - (tri - 0.5) * 44.0, 1.2));
        }
        float fade = smoothstep(0.0, 18.0, zz.x) * smoothstep(190.0, 160.0, zz.x) * smoothstep(46.0, 30.0, abs(zz.y));
        col = mix(col, uAcc, max(z1, z2) * fade * 0.9);
    }

    float t1 = glyphs(f, vec2(1150.0, 36.0), vec2(190.0, 96.0), 3.0);
    float box = lineAA(max(abs(f.x - 1245.0) - 104.0, abs(f.y - 84.0) - 56.0), 1.0);
    col = mix(col, uLine, max(t1 * 0.75, box * 0.55));
    float t2 = glyphs(f, vec2(700.0, 318.0), vec2(150.0, 60.0), 9.0);
    col = mix(col, uAcc2, t2 * 0.8);
    float blink = step(0.5, fract(uTime * 1.2));
    col = mix(col, uAcc2, blink * step(abs(f.x - 856.0), 3.0) * step(abs(f.y - 372.0), 5.0));

    return col;
}

void main() {
    vec2 f = frameCoord();
    outColor = vec4(finish(scene(f), f, 0.06), 1.0);
}
`;

const GLITCH = `
vec3 rainbow(float h) {
    vec3 c = clamp(abs(fract(h + vec3(0.0, 2.0 / 3.0, 1.0 / 3.0)) * 6.0 - 3.0) - 1.0, 0.0, 1.0);
    return mix(c, uAcc, 0.22);
}

vec3 rays(vec2 p, float count, float seed, float maxLen) {
    float r = length(p);
    float a = atan(p.y, p.x) / (2.0 * PI) + 0.5;
    float k = a * count;
    float id = floor(k);
    float h = hash(vec2(id, seed));
    float len = maxLen * (0.25 + 0.75 * pow(hash(vec2(id, seed + 1.0)), 1.6));
    float width = 0.6 + 1.6 * hash(vec2(id, seed + 2.0));
    float center = (id + 0.5 + (hash(vec2(id, seed + 3.0)) - 0.5) * 0.6) / count;
    float da = abs(a - center) * 2.0 * PI * r;
    float line = smoothstep(width + 0.8, width - 0.4, da);
    float along = smoothstep(len, len * 0.55, r) * smoothstep(18.0, 50.0, r);
    float sparkle = 0.35 + 0.9 * pow(noise(vec2(id * 3.7 + seed, r / 7.0 - uTime * 2.2)), 2.5);
    float bright = 0.3 + 0.9 * hash(vec2(id, seed + 4.0));
    vec3 c = rainbow(h + r / 900.0);
    float tip = exp(-abs(r - len * 0.62) / 3.0) * step(0.8, hash(vec2(id, seed + 5.0)));
    return c * (line * along * sparkle * bright + tip * line * 2.0);
}

vec3 flareStar(vec2 p, float size, vec3 c) {
    float d = length(p);
    float core = exp(-d / (size * 0.18)) * 1.6;
    float cross = exp(-abs(p.y) / 0.9) * exp(-abs(p.x) / size) + exp(-abs(p.x) / 0.9) * exp(-abs(p.y) / size);
    vec2 q = mat2(0.7071, -0.7071, 0.7071, 0.7071) * p;
    float diag = exp(-abs(q.y) / 0.8) * exp(-abs(q.x) / (size * 0.55)) + exp(-abs(q.x) / 0.8) * exp(-abs(q.y) / (size * 0.55));
    float a = atan(p.y, p.x);
    float spikes = pow(abs(sin(a * 8.0)), 40.0) * exp(-d / (size * 0.7)) * 0.6;
    return c * (core + cross * 0.9 + diag * 0.5 + spikes) + vec3(1.0) * exp(-d / (size * 0.08));
}

vec3 scene(vec2 f) {
    vec3 col = uBg * 0.5;
    col += uLine * stars(f, 7.0, 0.3) * (0.3 + 0.5 * uStars);

    vec2 c = vec2(1000.0, 205.0);
    vec2 p = f - c;
    float r = length(p);
    float breathe = 1.0 + 0.04 * sin(uTime * 1.3);

    vec2 tail = normalize(vec2(-0.62, 0.78));
    float along = dot(p, tail);
    float across = abs(dot(p, vec2(-tail.y, tail.x)));
    if (along > 0.0) {
        float w = 2.0 + along * 0.035;
        float trail = smoothstep(w + 1.5, w * 0.3, across) * exp(-along / 520.0);
        float glitter = 0.55 + 0.6 * smoothstep(0.45, 0.85, noise(vec2(along / 9.0 - uTime * 1.6, across / 4.0)));
        col += rainbow(0.08 + along / 700.0) * trail * glitter * 0.42;
        col += mix(uSun, vec3(1.0), 0.4) * exp(-abs(along - 110.0) / 30.0) * smoothstep(w + 3.0, 0.0, across) * 0.45;
    }

    col += rays(p / breathe, 170.0, 1.0, 330.0) * 0.5;
    col += rays(p / breathe, 260.0, 7.0, 210.0) * 0.38;
    col += rays(p / breathe, 90.0, 13.0, 470.0) * 0.45;

    float pr = log(max(r, 1.0)) * 9.0 - uTime * 0.9;
    float pa = (atan(p.y, p.x) / (2.0 * PI) + 0.5) * 120.0;
    vec2 cell = vec2(floor(pa), floor(pr));
    if (hash(cell + 2.0) > 0.72) {
        vec2 lp = vec2(fract(pa), fract(pr)) - 0.5 - (vec2(hash(cell + 3.0), hash(cell + 4.0)) - 0.5) * 0.5;
        float dpx = length(lp * vec2(r * 2.0 * PI / 120.0, r / 9.0));
        float dot = smoothstep(1.8, 0.4, dpx) * smoothstep(30.0, 70.0, r) * exp(-r / 420.0);
        col += rainbow(hash(cell + 5.0)) * dot * 0.8;
    }

    float core = exp(-r / (22.0 * breathe)) * 0.9 + exp(-r / 70.0) * 0.32 + exp(-r / 180.0) * 0.12;
    col += mix(uSun, vec3(1.0, 0.97, 0.85), 0.55) * core;
    col += mix(rainbow(0.02), rainbow(0.6), smoothstep(-1.0, 1.0, sin(atan(p.y, p.x) * 3.0 + uTime * 0.2))) * exp(-r / 95.0) * 0.35;

    for (int i = 0; i < 7; i++) {
        float fi = float(i);
        float ang = hash(vec2(fi, 11.0)) * 2.0 * PI;
        float dist = 110.0 + 260.0 * hash(vec2(fi, 12.0));
        vec2 sp = c + vec2(cos(ang), sin(ang)) * dist * vec2(1.25, 0.75);
        float tw = 0.75 + 0.25 * sin(uTime * (1.0 + fi * 0.37) + fi * 4.0);
        float size = (9.0 + 12.0 * hash(vec2(fi, 13.0))) * tw;
        col += flareStar(f - sp, size, rainbow(hash(vec2(fi, 14.0)))) * 0.45;
    }
    return 1.0 - exp(-col * 1.15);
}

void main() {
    vec2 f = frameCoord();
    outColor = vec4(finish(scene(f), f, 0.035), 1.0);
}
`;

const SPEC = `
vec3 spectrum(float t) {
    t = clamp(t, 0.0, 1.0) * 4.0;
    if (t < 1.0) return mix(uB1, uB2, t);
    if (t < 2.0) return mix(uB2, uB3, t - 1.0);
    if (t < 3.0) return mix(uB3, uB4, t - 2.0);
    return mix(uB4, uB1, t - 3.0);
}

float shaftCone(vec2 f) {
    float y = f.y - 58.0;
    if (y < 0.0) {
        return 0.0;
    }
    float u = f.x - 845.0 - y * 0.42;
    float w = 120.0 + y * 0.28;
    return smoothstep(w, w * 0.55, abs(u)) * exp(-y / 520.0);
}

float shaftLight(vec2 f) {
    float y = f.y - 58.0;
    float u = f.x - 845.0 - y * 0.42;
    float stripes = pow(noise(vec2(u / 13.0, uTime * 0.12)), 2.2) * 0.8 + pow(noise(vec2(u / 41.0 + 7.0, uTime * 0.07)), 2.0) * 0.6;
    return shaftCone(f) * stripes;
}

vec3 waterWindow(vec3 col, vec2 f) {
    float left = 690.0 + f.y * 0.95;
    float right = 1010.0 - f.y * 0.3;
    float inside = smoothstep(left - 1.0, left + 1.0, f.x) * smoothstep(right + 1.0, right - 1.0, f.x) * smoothstep(60.0, 57.0, f.y);
    if (inside > 0.0) {
        vec2 w = vec2(f.x / 34.0, f.y / 11.0);
        float warp = fbm3(w * 0.6 + vec2(uTime * 0.06, uTime * 0.04));
        float n = fbm(w + warp * 2.2 + vec2(0.0, uTime * 0.08));
        vec3 wc = spectrum(fract(n * 1.7 + f.x / 520.0));
        wc = mix(wc, uB3, 0.3 * smoothstep(0.45, 0.7, n));
        float caust = pow(1.0 - abs(sin(n * 17.0 + uTime * 0.5)), 7.0);
        wc = wc * (0.45 + 0.75 * n) + uLine * caust * 0.7;
        wc *= 0.75 + 0.35 * smoothstep(0.0, 60.0, f.y);
        col = mix(col, wc, inside);
    }
    float edge = max(lineAA(f.x - left, 1.2), lineAA(f.x - right, 1.2)) * step(f.y, 60.0);
    edge = max(edge, lineAA(f.y - 59.0, 1.4) * step(left, f.x) * step(f.x, right));
    col += mix(uLine, uB3, 0.3) * edge * 0.55;
    return col;
}

float fishMask(vec2 p, float len) {
    vec2 b = p / vec2(len, len * 0.34);
    float body = smoothstep(1.08, 0.92, length(b));
    vec2 t = p + vec2(len * 0.95, 0.0);
    float tailLen = len * 0.5;
    float halfH = clamp(-t.x / tailLen, 0.0, 1.0) * len * 0.42;
    float tail = step(-tailLen, t.x) * step(t.x, 0.0) * smoothstep(halfH + 0.6, halfH - 0.6, abs(t.y));
    return max(body, tail);
}

vec3 fishLayer(vec3 col, vec2 f, vec2 portal, vec2 portalRad) {
    float region = smoothstep(500.0, 560.0, f.x) * smoothstep(portal.x + 40.0, portal.x - 40.0, f.x) * smoothstep(62.0, 100.0, f.y) * smoothstep(405.0, 370.0, f.y);
    float outside = smoothstep(0.9, 1.0, length((f - portal) / portalRad));
    float cone = shaftCone(f);
    for (int i = 0; i < 24; i++) {
        float fi = float(i);
        float seed = hash(vec2(fi, 3.7));
        float phase = fract(uTime * (0.07 + 0.03 * hash(vec2(fi, 8.1))) + seed);
        float cycle = floor(uTime * (0.07 + 0.03 * hash(vec2(fi, 8.1))) + seed);
        vec2 start = vec2(520.0 + 220.0 * hash(vec2(fi, cycle)), 80.0 + 300.0 * hash(vec2(cycle, fi + 2.0)));
        vec2 target = portal + (vec2(hash(vec2(fi, 5.0)), hash(vec2(fi, 6.0))) - 0.5) * portalRad * 0.5;
        float ease = phase * phase * (3.0 - 2.0 * phase);
        vec2 dir = normalize(target - start);
        vec2 nrm = vec2(-dir.y, dir.x);
        vec2 pos = mix(start, target, ease) + nrm * sin(phase * 6.0 + seed * 20.0) * 14.0 * (1.0 - phase);
        vec2 vel = normalize(dir + nrm * cos(phase * 6.0 + seed * 20.0) * 0.25 * (1.0 - phase));
        float len = (11.0 + 5.0 * seed) * (1.0 - 0.6 * ease);
        vec2 p = f - pos;
        if (dot(p, p) > len * len * 9.0) {
            continue;
        }
        p = vec2(dot(p, vel), dot(p, vec2(-vel.y, vel.x)));
        p.y += sin(p.x * 0.6 - uTime * 10.0 - seed * 30.0) * 0.8 * smoothstep(0.0, -len, p.x);
        float m = fishMask(p, len);
        vec3 fc = mix(spectrum(fract(seed * 0.9 + 0.05)), uSun, 0.12);
        float shade = 0.55 + 0.55 * clamp(-p.y / (len * 0.34), -1.0, 1.0) + 0.5 * cone;
        float fade = smoothstep(0.0, 0.08, phase) * outside;
        col += fc * exp(-length(p) / (len * 1.2)) * 0.2 * fade;
        col = mix(col, fc * shade, m * fade);
    }
    vec2 bg = f + vec2(0.0, uTime * 11.0);
    vec2 bid = floor(bg / 10.0);
    if (hash(bid + 3.3) > 0.95) {
        vec2 bp = fract(bg / 10.0) * 10.0 - 5.0 - (vec2(hash(bid + 1.1), hash(bid + 2.2)) - 0.5) * 5.0;
        float r = 0.7 + 1.3 * hash(bid + 6.6);
        float bubble = max(lineAA(length(bp) - r, 0.9), smoothstep(r * 0.6, 0.0, length(bp - vec2(-0.3, -0.3) * r)) * 0.6);
        col += uLine * bubble * region * outside * (0.25 + 0.6 * cone);
    }
    return col;
}

vec3 scene(vec2 f) {
    vec3 col = uBg * 0.7;
    col += uLine * stars(f, 7.0, 0.32) * (0.4 + 0.6 * uStars);
    col += uLine * stars(f + 3.0, 15.0, 0.25) * 0.8;

    float floorY = 330.0;
    if (f.y > floorY) {
        float depth = (f.y - floorY) / 90.0;
        float gx = (f.x - 900.0) / (depth + 0.05) / 160.0;
        float gz = 1.0 / (depth + 0.05) - uTime * 0.25;
        float lines = max(gridAA(gx, 1.0), gridAA(gz, 1.0));
        col = mix(col, uLine * 0.5, lines * 0.45 * smoothstep(0.0, 0.4, depth));
        float hitX = 845.0 + (f.y - 58.0) * 0.42;
        float pool = smoothstep(190.0, 60.0, abs(f.x - hitX - 20.0)) * smoothstep(0.0, 0.5, depth) * smoothstep(1010.0, 930.0, f.x);
        float ripple = pow(1.0 - abs(sin(fbm3(vec2(f.x / 18.0, f.y / 6.0) + uTime * 0.1) * 14.0)), 5.0);
        col += uB3 * pool * (0.12 + 0.45 * ripple);
    }

    vec2 R = vec2(1075.0, 205.0);
    vec2 rad = vec2(70.0, 102.0);

    vec2 box1 = vec2(R.x - 150.0, 16.0);
    vec2 box2 = vec2(R.x + 150.0, 16.0);
    float boxLines = max(lineAA(segment(f, box1, box1 + vec2(0.0, 360.0)), 1.0), lineAA(segment(f, box2, box2 + vec2(0.0, 360.0)), 1.0));
    boxLines = max(boxLines, lineAA(segment(f, box1, box2), 1.0));
    boxLines = max(boxLines, lineAA(segment(f, box1 + vec2(45.0, -26.0), box2 + vec2(45.0, -26.0)), 1.0));
    boxLines = max(boxLines, lineAA(segment(f, box1, box1 + vec2(45.0, -26.0)), 1.0));
    boxLines = max(boxLines, lineAA(segment(f, box2, box2 + vec2(45.0, -26.0)), 1.0));
    col = mix(col, mix(uLine, uB2, 0.4), boxLines * 0.45);

    vec2 L = vec2(R.x + 20.0, 6.0);
    if (f.y > L.y && f.y < R.y - rad.y + 10.0) {
        float spread = (f.y - L.y) * 0.55 + 2.0;
        float u = (f.x - L.x) / spread;
        if (abs(u) < 1.0) {
            float k = u * 26.0;
            float fiber = gridAA(k, 0.9) * (0.3 + 0.7 * hash(vec2(floor(k), 2.0)));
            col += spectrum(fract(floor(k) * 0.137)) * fiber * 0.55 * (1.0 - abs(u));
        }
    }

    float flicker = 0.85 + 0.15 * sin(uTime * 3.0);
    col += mix(uLine, uB3, 0.45) * shaftLight(f) * 0.32;
    col = waterWindow(col, f);

    if (f.x > R.x - 10.0) {
        float s = (f.x - R.x) / 300.0;
        float w = rad.y * 0.92 + s * 120.0;
        float v = (f.y - R.y - s * 14.0) / w;
        float inside = smoothstep(1.0, 0.94, abs(v));
        if (inside > 0.0) {
            float k = v * 70.0;
            float id = floor(k);
            float fiber = gridAA(k, 1.0);
            float dash = smoothstep(0.25, 0.75, noise(vec2(id * 3.1, f.x / 46.0 - uTime * 2.2)));
            float bright = 0.35 + 0.65 * hash(vec2(id, 7.0));
            vec3 sc = spectrum((v + 1.0) * 0.5);
            float near = smoothstep(0.0, 0.08, s);
            col += sc * fiber * (0.45 + 1.3 * dash) * bright * inside * near * flicker;
            col += sc * 0.16 * inside * near * (0.6 + 0.4 * s);
        }
    }

    vec2 e = (f - R) / rad;
    float el = length(e);
    float portal = smoothstep(1.0, 0.96, el);
    col = mix(col, uBg * 0.25, portal * 0.92);
    float ang = atan(e.y, e.x);
    for (int j = 0; j < 5; j++) {
        float fj = float(j);
        float wob = (noise(vec2(ang * 3.0 + fj * 5.0, uTime * 0.6)) - 0.5) * 0.05;
        float ring = lineAA((el - 1.0 - fj * 0.045 - wob) * 100.0, 1.6);
        col += spectrum(fract(fj * 0.23 + ang / (2.0 * PI))) * ring * (0.9 - fj * 0.12);
    }
    float fibers = gridAA((el - 1.0) * 160.0 + noise(vec2(ang * 12.0, 1.0)) * 3.0, 0.8) * smoothstep(0.25, 0.0, abs(el - 1.12));
    col += uLine * fibers * 0.25;
    col = fishLayer(col, f, R, rad);

    vec2 fl = f - (R + vec2(30.0, 0.0));
    float flare = exp(-length(fl) / 7.0) + exp(-abs(fl.y) / 1.2) * exp(-abs(fl.x) / 70.0) * 0.6 + exp(-abs(fl.x) / 1.2) * exp(-abs(fl.y) / 40.0) * 0.5;
    col += mix(uLine, uB2, 0.2) * flare * flicker;
    vec2 fl2 = f - (R + vec2(230.0, 4.0));
    col += uLine * (exp(-length(fl2) / 4.0) + exp(-abs(fl2.y) / 1.0) * exp(-abs(fl2.x) / 40.0) * 0.5) * 0.8;
    vec2 fl3 = f - L;
    col += uLine * (exp(-length(fl3) / 5.0) + exp(-abs(fl3.y) / 1.0) * exp(-abs(fl3.x) / 55.0) * 0.7 + exp(-abs(fl3.x) / 1.0) * exp(-abs(fl3.y) / 24.0) * 0.5);

    return col;
}

void main() {
    vec2 f = frameCoord();
    outColor = vec4(finish(scene(f), f, 0.045), 1.0);
}
`;

const SCOPE = `
float sdBox(vec2 p, vec2 b) {
    vec2 q = abs(p) - b;
    return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0);
}

vec3 planet(vec3 col, vec2 f, out float inside) {
    vec2 c = vec2(1150.0, 975.0);
    float R = 770.0;
    vec2 q = f - c;
    vec2 p = q / R;
    float r2 = dot(p, p);
    float rim = length(q) - R;
    inside = step(r2, 1.0);
    col += uB1 * (exp(-max(rim, 0.0) / 10.0) * 0.18 + exp(-max(rim, 0.0) / 45.0) * 0.08);
    if (r2 >= 1.0) {
        return col;
    }
    float z = sqrt(1.0 - r2);
    vec3 n = vec3(p.x, -p.y, z);
    float tilt = 1.05;
    n.yz = mat2(cos(tilt), -sin(tilt), sin(tilt), cos(tilt)) * n.yz;
    float spin = uTime * 0.035 + 0.6;
    n.xz = mat2(cos(spin), -sin(spin), sin(spin), cos(spin)) * n.xz;
    float lat = asin(clamp(n.y, -1.0, 1.0));
    float lonA = atan(n.x, n.z);
    float lonB = atan(-n.x, -n.z);
    float lon = fwidth(lonA) < fwidth(lonB) ? lonA : lonB;
    float grid = max(gridAA(lat / (PI / 36.0), 0.9), gridAA(lon / (PI / 36.0), 0.9));
    float major = max(gridAA(lat / (PI / 9.0), 1.2), gridAA(lon / (PI / 9.0), 1.2));
    float limb = smoothstep(0.0, 0.35, z);
    float land = noise(vec2(lon, lat) * 2.2 + 4.0) * 0.65 + noise(vec2(lon, lat) * 4.4 + 9.0) * 0.35;
    vec3 surface = uBg * 0.28 + uB1 * 0.03;
    surface += uB1 * (grid * 0.16 + major * 0.38) * limb;
    surface += uB1 * smoothstep(0.44, 0.62, land) * 0.07 * limb * limb;
    surface += uB1 * smoothstep(0.35, 0.0, z) * 0.12;
    return surface;
}

vec3 trajectory(vec3 col, vec2 f, float onPlanet) {
    vec2 c = vec2(1150.0, 975.0);
    vec2 rad = vec2(1050.0, 825.0);
    vec2 e = f - c;
    float v = length(e / rad) - 1.0;
    float phi = atan(e.y / rad.y, e.x / rad.x);
    float sat = -1.76 + 0.3 * fract(uTime * 0.02);
    float ahead = phi - sat;
    float line = lineAA(v, 1.4);
    float dash = step(0.45, fract(phi * 160.0));
    float past = step(ahead, 0.0) * smoothstep(-0.24, -0.02, ahead);
    float future = step(0.0, ahead) * dash * smoothstep(0.5, 0.15, ahead);
    col += uB2 * line * (past * 0.95 + future * 0.7) * (1.0 - 0.7 * onPlanet);
    vec2 sp = c + rad * vec2(cos(sat), sin(sat));
    float sd = length(f - sp);
    col += mix(uB2, uInk, 0.5) * (exp(-sd / 2.5) * 1.6 + exp(-sd / 10.0) * 0.45);
    vec2 tangent = normalize(rad * vec2(-sin(sat), cos(sat)));
    vec2 perp = vec2(-tangent.y, tangent.x);
    float wing = segment(f, sp - perp * 14.0, sp + perp * 14.0);
    col += uB2 * (1.0 - smoothstep(0.6, 1.6, wing)) * 0.8;
    col += uB2 * lineAA(sd - 16.0 - 3.0 * sin(uTime * 2.0), 1.0) * 0.45;
    return col;
}

vec3 scale(vec3 col, vec2 f) {
    float x = f.x - 1318.0;
    if (x < -2.0 || x > 30.0 || f.y < 34.0 || f.y > 392.0) {
        return col;
    }
    float minor = step(abs(fract((f.y - 34.0) / 12.0 + 0.5) - 0.5) * 12.0, 0.6) * step(x, 5.0) * step(0.0, x);
    float major = step(abs(fract((f.y - 34.0) / 60.0 + 0.5) - 0.5) * 60.0, 0.7) * step(x, 10.0) * step(0.0, x);
    col += uB2 * (minor * 0.45 + major * 0.8);
    col += uB2 * lineAA(x, 1.0) * 0.4;
    return col;
}

vec3 scene(vec2 f) {
    vec3 sky = uBg * 0.45;
    sky += uLine * stars(f, 7.0, 0.42) * (0.3 + 0.6 * uStars);
    sky += uLine * stars(f + 311.0, 13.0, 0.25) * (0.2 + 0.4 * uStars);

    float onPlanet;
    vec3 col = planet(sky, f, onPlanet);
    col = trajectory(col, f, onPlanet);

    col = scale(col, f);
    col *= 0.92 + 0.08 * sin(gl_FragCoord.y * 2.2);
    return col;
}

void main() {
    vec2 f = frameCoord();
    outColor = vec4(finish(scene(f), f, 0.045), 1.0);
}
`;

const BODIES: Record<WaveStyle, string> = {
    grid: GRID,
    blue: BLUE,
    glitch: GLITCH,
    spec: SPEC,
    scope: SCOPE,
};

export function waveFragmentShader(style: WaveStyle) {
    return PRELUDE + BODIES[style];
}
