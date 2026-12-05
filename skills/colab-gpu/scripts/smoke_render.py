#!/usr/bin/env python3
"""Smoke test for the colab-gpu skill: a small animation drawn with OpenGL, one PNG per frame.

  python smoke_render.py --out out/frames                      # 150 frames, 1280x720, 30 fps
  python smoke_render.py --out out/frames --start 0 --end 30   # a section; frames that already exist are skipped

It prints the device it draws on first (RENDERER: ...), then a line for the first frame drawn and every 30th, then DONE.
It writes each frame under a temporary name and renames it when complete, so it can be started again at any time.
Needs: moderngl, numpy, pillow. It sets up nothing about the GPU by itself; that is the caller's job.
"""
import argparse, os, sys, time
from pathlib import Path

VERT = """
#version 330
in vec2 p;
void main() { gl_Position = vec4(p, 0.0, 1.0); }
"""

FRAG = """
#version 330
uniform vec2 res;
uniform float t;
out vec4 color;

float sd_scene(vec3 p) {
    float d = p.y + 1.0;                                             // ground
    for (int i = 0; i < 7; i++) {
        float a = 6.2831853 * float(i) / 7.0 + 0.35 * t;
        vec3 c = vec3(2.2 * cos(a), -0.35 + 0.45 * sin(1.7 * t + float(i)), 2.2 * sin(a));
        d = min(d, length(p - c) - 0.55);
    }
    return min(d, length(p - vec3(0.0, 0.25 * sin(t), 0.0)) - 0.9);
}

vec3 normal(vec3 p) {
    vec2 e = vec2(0.001, 0.0);
    return normalize(vec3(sd_scene(p + e.xyy) - sd_scene(p - e.xyy),
                          sd_scene(p + e.yxy) - sd_scene(p - e.yxy),
                          sd_scene(p + e.yyx) - sd_scene(p - e.yyx)));
}

float shadow(vec3 ro, vec3 rd) {
    float res_ = 1.0, d = 0.05;
    for (int i = 0; i < 48; i++) {
        float h = sd_scene(ro + rd * d);
        res_ = min(res_, 12.0 * h / d);
        d += clamp(h, 0.02, 0.4);
        if (h < 0.001 || d > 12.0) break;
    }
    return clamp(res_, 0.0, 1.0);
}

void main() {
    vec3 acc = vec3(0.0);
    for (int s = 0; s < 4; s++) {                                    // 4 samples per pixel
        vec2 off = vec2(float(s % 2), float(s / 2)) * 0.5 + 0.25;
        vec2 uv = (gl_FragCoord.xy - 0.5 + off - 0.5 * res) / res.y;
        float ang = 0.2 * t;
        vec3 ro = vec3(6.0 * sin(ang), 1.6, 6.0 * cos(ang));
        vec3 f = normalize(-ro + vec3(0.0, -0.2, 0.0));
        vec3 r = normalize(cross(f, vec3(0.0, 1.0, 0.0)));
        vec3 u = cross(r, f);
        vec3 rd = normalize(f + uv.x * r + uv.y * u);
        float d = 0.0; bool hit = false;
        for (int i = 0; i < 96; i++) {
            float h = sd_scene(ro + rd * d);
            if (h < 0.001) { hit = true; break; }
            d += h;
            if (d > 30.0) break;
        }
        vec3 col = mix(vec3(0.05, 0.07, 0.12), vec3(0.45, 0.55, 0.75), 0.5 + 0.5 * rd.y);
        if (hit) {
            vec3 p = ro + rd * d, n = normal(p);
            vec3 l = normalize(vec3(0.6, 0.8, 0.3));
            float diff = max(dot(n, l), 0.0) * shadow(p + n * 0.01, l);
            vec3 base = p.y < -0.99 ? vec3(0.35) + 0.08 * step(0.0, sin(3.0 * p.x) * sin(3.0 * p.z))
                                    : 0.5 + 0.5 * cos(vec3(0.0, 2.1, 4.2) + 0.9 * p.x + 0.4 * t);
            col = mix(base * (0.12 + 0.95 * diff), col, 1.0 - exp(-0.02 * d * d));
        }
        acc += col;
    }
    color = vec4(pow(acc / 4.0, vec3(0.4545)), 1.0);
}
"""


def main():
    ap = argparse.ArgumentParser(description="The colab-gpu smoke test: a small OpenGL animation, one PNG per frame. "
                                             "Run it on the runtime; it needs moderngl, numpy and pillow there.")
    ap.add_argument("--out", required=True, help="folder for the frames")
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=720)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--seconds", type=float, default=5.0)
    ap.add_argument("--start", type=int, default=0, help="first frame to draw")
    ap.add_argument("--end", type=int, default=None, help="draw up to this frame, not including it")
    a = ap.parse_args()

    import moderngl                                              # after the options, so that --help works where these are not installed
    import numpy as np
    from PIL import Image

    kw = {"backend": "egl"} if sys.platform.startswith("linux") else {}
    ctx = moderngl.create_standalone_context(require=330, **kw)
    print("RENDERER: %s | %s" % (ctx.info["GL_RENDERER"], ctx.info["GL_VENDOR"]), flush=True)

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    total = int(round(a.fps * a.seconds))
    end = total if a.end is None else min(a.end, total)
    prog = ctx.program(vertex_shader=VERT, fragment_shader=FRAG)
    prog["res"].value = (a.width, a.height)
    quad = ctx.buffer(np.array([-1, -1, 1, -1, -1, 1, 1, 1], dtype="f4").tobytes())
    vao = ctx.simple_vertex_array(prog, quad, "p")
    fbo = ctx.simple_framebuffer((a.width, a.height), components=3)
    fbo.use()

    drawn, t_run = 0, time.time()
    for i in range(a.start, end):
        path = out / ("f%05d.png" % i)
        if path.exists():
            continue
        t0 = time.time()
        prog["t"].value = (i + 0.5) / a.fps                      # the centre of the frame's time
        vao.render(moderngl.TRIANGLE_STRIP)
        ctx.finish()
        draw_ms = (time.time() - t0) * 1000.0
        img = Image.frombytes("RGB", (a.width, a.height), fbo.read(components=3, alignment=1)).transpose(Image.FLIP_TOP_BOTTOM)
        tmp = path.with_suffix(".tmp.png")
        img.save(tmp, compress_level=1)
        os.replace(tmp, path)
        drawn += 1
        if drawn == 1 or drawn % 30 == 0:
            print("frame %d: draw %.1f ms, with save %.0f ms" % (i, draw_ms, (time.time() - t0) * 1000.0), flush=True)
    present = sum(1 for i in range(a.start, end) if (out / ("f%05d.png" % i)).exists())
    print("DONE drew %d frames, %d present of %d, %.1f s" % (drawn, present, end - a.start, time.time() - t_run), flush=True)


if __name__ == "__main__":
    main()
