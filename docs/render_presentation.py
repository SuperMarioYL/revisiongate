#!/usr/bin/env python3
"""Render RevisionGate presentation figures from authored facts and web/palette.json."""

from __future__ import annotations

import argparse
import json
import math
import random
import shutil
import textwrap
from html import escape
from pathlib import Path

BASE_CSS = (
    'text{font-family:"Helvetica Neue",Helvetica,Arial,"Noto Sans",sans-serif}'
    ".flow{stroke-dasharray:10 124;animation:flow 4.4s linear infinite}"
    "@keyframes flow{to{stroke-dashoffset:-134}}"
    ".pulse{animation:pulse 3.4s ease-in-out infinite}"
    "@keyframes pulse{0%,100%{opacity:.35}50%{opacity:1}}"
    ".twinkle{animation:twinkle 4.8s ease-in-out infinite}"
    "@keyframes twinkle{0%,100%{opacity:.25}50%{opacity:.95}}"
    ".scan{animation:scan 4.8s ease-in-out infinite alternate}"
    "@keyframes scan{to{transform:translateY(62px)}}"
    ".drift{animation:drift 5.6s ease-in-out infinite alternate}"
    "@keyframes drift{to{transform:translate(9px,-7px)}}"
    ".orbitflow{stroke-dasharray:5 17;animation:orbitflow 7s linear infinite}"
    "@keyframes orbitflow{to{stroke-dashoffset:-44}}"
    "@media(prefers-reduced-motion:reduce){*{animation:none!important;transform:none!important}"
    ".flow{display:none}}"
)
STATIC_CSS = "*{animation:none!important;transform:none!important}.flow{display:none}"


def local(value):
    if isinstance(value, dict):
        return str(value.get("en") or value.get("zh") or "")
    return str(value or "")


def render(repo: Path) -> None:
    facts = json.loads((repo / "docs/presentation.json").read_text())
    palette = json.loads((repo / "web/palette.json").read_text())
    site = json.loads((repo / "web/site.json").read_text())
    record = json.loads((repo / "docs/demo-results.json").read_text())
    name = facts["name"]
    folder = repo / "assets/presentation"
    web = repo / "web/assets/presentation"
    folder.mkdir(parents=True, exist_ok=True)
    web.mkdir(parents=True, exist_ok=True)

    def render_mode(mode: str) -> None:
        p = palette[mode]
        pid = palette["id"]

        def txt(x, y, s, size=16, color="ink", anchor="start", weight=400, opacity=None):
            op = f' opacity="{opacity}"' if opacity is not None else ""
            return (
                f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{p[color]}" '
                f'text-anchor="{anchor}" font-weight="{weight}"{op}>{escape(str(s))}</text>'
            )

        def brand_txt(x, y, s, size, anchor="start", weight=700):
            return (
                f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="url(#brand)" '
                f'text-anchor="{anchor}" font-weight="{weight}">{escape(s)}</text>'
            )

        def wrap_rows(value, width, size, limit):
            chars = max(8, int(width / (size * 0.56)))
            rows = textwrap.wrap(
                local(value),
                width=chars,
                break_long_words=True,
                break_on_hyphens=False,
            ) or [""]
            if len(rows) > limit:
                rows = rows[:limit]
                rows[-1] = rows[-1][:-1].rstrip(" ,.;:") + "…"
            return rows

        def para(
            x,
            y,
            value,
            width,
            size=16,
            color="muted",
            limit=3,
            anchor="start",
            weight=400,
            line=1.36,
        ):
            rows = wrap_rows(value, width, size, limit)
            return "".join(
                txt(x, y + i * size * line, row, size, color, anchor, weight)
                for i, row in enumerate(rows)
            )

        def card(x, y, w, h, title, detail, ts=17, ds=13, limit=3, accent=None):
            s = (
                f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="13" fill="{p["panel"]}" '
                f'stroke="{p["line"]}"/>'
            )
            pad = 16
            if accent:
                s += (
                    f'<rect x="{x}" y="{y + 14}" width="4" height="{h - 28}" rx="2" '
                    f'fill="{accent}"/>'
                )
                pad = 20
            avail = w - pad - 16
            trows = wrap_rows(title, avail, ts, 2)
            s += "".join(
                txt(x + pad, y + 27 + i * ts * 1.22, row, ts, "ink", weight=600)
                for i, row in enumerate(trows)
            )
            dy = y + 27 + (len(trows) - 1) * ts * 1.22 + ts * 0.72 + 6
            s += para(x + pad, dy, detail, avail, ds, "muted", limit)
            return s

        def stage_card(x, y, w, h, num, title, detail, ts=15.5, ds=12.5, limit=4):
            s = (
                f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="13" fill="{p["panel"]}" '
                f'stroke="{p["line"]}"/>'
            )
            s += txt(x + 16, y + 25, num, 11, "primary", weight=700)
            trows = wrap_rows(title, w - 32, ts, 2)
            s += "".join(
                txt(x + 16, y + 49 + i * ts * 1.22, row, ts, "ink", weight=600)
                for i, row in enumerate(trows)
            )
            dy = y + 49 + (len(trows) - 1) * ts * 1.22 + ts * 0.72 + 9
            s += para(x + 16, dy, detail, w - 32, ds, "muted", limit)
            return s

        def pill(x, y, w, h, label, size=13, color="muted"):
            s = (
                f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{h / 2:.1f}" '
                f'fill="{p["panel"]}" stroke="{p["line"]}"/>'
            )
            return s + txt(x + w / 2, y + h / 2 + size * 0.35, label, size, color, "middle")

        def link(d, arrow=True, active=True, dashed=False, pulse=True, color="primary"):
            marker = ' marker-end="url(#arrow)"' if arrow else ""
            dash = ' stroke-dasharray="4 6"' if dashed else ""
            base_color = p["muted"] if dashed else p["line"]
            s = (
                f'<path d="{d}" fill="none" stroke="{base_color}" stroke-width="1.4"'
                f"{dash}{marker}/>"
            )
            if active:
                s += (
                    f'<path d="{d}" fill="none" stroke="{p[color]}" stroke-width="1.8" '
                    f'opacity=".62"{dash}/>'
                )
            if pulse:
                s += (
                    f'<path d="{d}" class="flow" fill="none" stroke="{p["highlight"]}" '
                    'stroke-width="2.3"/>'
                )
            return s

        def particle_field(cx, cy, rx, ry, count, seed):
            rng = random.Random(seed)
            out = []
            for i in range(count):
                angle = rng.random() * math.tau
                radius = math.sqrt(rng.random())
                x = cx + rx * radius * math.cos(angle)
                y = cy + ry * radius * math.sin(angle)
                rad = rng.uniform(0.6, 1.9)
                fill = p["primary"] if i % 3 else p["secondary"]
                opacity = rng.uniform(0.2, 0.75)
                cls = ' class="twinkle"' if i % 23 == 0 else ""
                out.append(
                    f'<circle{cls} cx="{x:.1f}" cy="{y:.1f}" r="{rad:.2f}" fill="{fill}" '
                    f'opacity="{opacity:.2f}"/>'
                )
            return "".join(out)

        def gate(cx, top, width, height):
            x = cx - width / 2
            slit_w = max(12.0, width * 0.17)
            sx = cx - slit_w / 2
            sy = top + height * 0.18
            sh = height * 0.64
            beam_w = width * 0.86
            bx = cx - beam_w / 2
            by = top + height * 0.5
            out = [
                f'<rect x="{x:.1f}" y="{top:.1f}" width="{width:.1f}" height="{height:.1f}" '
                f'rx="{width * 0.22:.1f}" fill="{p["panel"]}" stroke="{p["primary"]}" '
                'stroke-width="1.6"/>',
                f'<rect x="{sx:.1f}" y="{sy:.1f}" width="{slit_w:.1f}" height="{sh:.1f}" '
                f'rx="{slit_w / 2:.1f}" fill="{p["highlight"]}" opacity=".26"/>',
                f'<rect x="{sx + slit_w * 0.28:.1f}" y="{sy + sh * 0.08:.1f}" '
                f'width="{slit_w * 0.44:.1f}" height="{sh * 0.84:.1f}" '
                f'rx="{slit_w * 0.22:.1f}" fill="{p["highlight"]}" opacity=".52"/>',
                f'<rect x="{bx:.1f}" y="{by:.1f}" width="{beam_w:.1f}" height="3" rx="1.5" '
                f'fill="{p["highlight"]}" opacity=".55"/>',
                f'<rect class="scan" x="{bx:.1f}" y="{by:.1f}" width="{beam_w:.1f}" '
                f'height="3" rx="1.5" fill="{p["highlight"]}" filter="url(#glow)"/>',
            ]
            for i in range(4):
                ty = top + height * (0.2 + i * 0.18)
                out.append(
                    f'<path d="M{x + 10:.1f} {ty:.1f}h{width * 0.08:.1f}'
                    f'M{x + width * 0.82:.1f} {ty:.1f}h{width * 0.08:.1f}" '
                    f'stroke="{p["line"]}" stroke-width="1.4" opacity=".85"/>'
                )
            return "".join(out)

        def open_svg(w, h, title, desc, slug, body, static=False):
            grid = 32 if w < 600 else 40
            css = BASE_CSS + (STATIC_CSS if static else "")
            return (
                f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
                f'viewBox="0 0 {w} {h}" data-palette="{pid}" role="img" '
                f'aria-labelledby="{slug}-title {slug}-desc">'
                f'<title id="{slug}-title">{escape(title)}</title>'
                f'<desc id="{slug}-desc">{escape(desc)}</desc>'
                "<defs>"
                f'<linearGradient id="brand" gradientUnits="userSpaceOnUse" x1="0" y1="0" '
                f'x2="{w}" y2="{h}"><stop stop-color="{p["primary"]}"/>'
                f'<stop offset=".55" stop-color="{p["secondary"]}"/>'
                f'<stop offset="1" stop-color="{p["highlight"]}"/></linearGradient>'
                f'<radialGradient id="halo"><stop stop-color="{p["primary"]}" '
                f'stop-opacity=".22"/><stop offset="1" stop-color="{p["bg"]}" '
                'stop-opacity="0"/></radialGradient>'
                '<filter id="glow" x="-60%" y="-60%" width="220%" height="220%">'
                '<feGaussianBlur stdDeviation="4.5"/></filter>'
                f'<pattern id="grid" width="{grid}" height="{grid}" '
                'patternUnits="userSpaceOnUse">'
                f'<path d="M{grid} 0H0V{grid}" fill="none" stroke="{p["line"]}" '
                'stroke-opacity=".4" stroke-width=".7"/></pattern>'
                '<marker id="arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" '
                f'markerHeight="6" orient="auto"><path d="m1 1 7 4-7 4" fill="none" '
                f'stroke="{p["primary"]}" stroke-width="1.6"/></marker>'
                f"</defs><style>{css}</style>"
                f'<rect width="{w}" height="{h}" rx="18" fill="{p["bg"]}"/>'
                f'<rect width="{w}" height="{h}" rx="18" fill="url(#grid)"/>'
                f"{body}</svg>\n"
            )

        def save(kind, w, h, title, desc, body, mobile=False, static=False):
            slug = f"{kind}{'-mobile' if mobile else ''}-{mode}"
            svg = open_svg(w, h, title, desc, slug, body, static=static)
            out = folder / f"{slug}.svg"
            out.write_text(svg)
            shutil.copy2(out, web / out.name)

        # ---- Brand hero: particles converge on a scanning quarantine gate ----
        for mobile in [False, True]:
            if mobile:
                w, h = 400, 500
                b = f'<ellipse cx="230" cy="382" rx="230" ry="140" fill="url(#halo)"/>'
                b += particle_field(238, 380, 176, 108, 150, "RevisionGate-hero")
                for d in [
                    "M42 326Q136 340 254 374",
                    "M60 398Q146 388 254 384",
                    "M96 456Q176 428 256 398",
                ]:
                    b += (
                        f'<path d="{d}" fill="none" stroke="{p["line"]}" stroke-width="1.2"/>'
                        f'<path class="flow" d="{d}" fill="none" stroke="{p["highlight"]}" '
                        'stroke-width="1.8"/>'
                    )
                b += gate(280, 296, 86, 168)
                b += txt(26, 44, facts["eyebrow"], 10.5, "muted", weight=600)
                b += brand_txt(24, 104, name, 47)
                b += para(26, 140, facts["tagline"], 348, 17, "ink", 3, weight=500)
                b += (
                    f'<rect x="26" y="184" width="348" height="68" rx="14" fill="{p["panel"]}" '
                    f'stroke="{p["line"]}"/>'
                    f'<rect x="26" y="196" width="4" height="44" rx="2" fill="{p["highlight"]}"/>'
                )
                b += para(44, 212, facts["advantage"], 314, 14, "ink", 2, weight=500)
                b += txt(26, 486, facts["meta"], 10.5, "muted")
                save(
                    "hero",
                    w,
                    h,
                    name,
                    f"{facts['tagline']} {facts['advantage']}",
                    b,
                    mobile=True,
                )
                continue
            w, h = 1000, 430
            b = f'<ellipse cx="790" cy="218" rx="300" ry="215" fill="url(#halo)"/>'
            b += particle_field(806, 218, 238, 164, 230, "RevisionGate-hero")
            for d in [
                "M566 112Q676 138 784 188",
                "M560 190Q660 198 784 205",
                "M572 270Q680 250 784 226",
                "M594 340Q700 302 792 240",
            ]:
                b += (
                    f'<path d="{d}" fill="none" stroke="{p["line"]}" stroke-width="1.2"/>'
                    f'<path class="flow" d="{d}" fill="none" stroke="{p["highlight"]}" '
                    'stroke-width="2"/>'
                )
            b += gate(818, 100, 112, 236)
            b += txt(818, 366, "scan · diff · canary", 11.5, "muted", "middle")
            b += txt(52, 56, facts["eyebrow"], 12, "muted", weight=600)
            b += brand_txt(50, 146, name, 72)
            b += para(52, 196, facts["tagline"], 480, 21, "ink", 2, weight=500)
            b += (
                f'<rect x="52" y="258" width="500" height="76" rx="14" fill="{p["panel"]}" '
                f'stroke="{p["line"]}"/>'
                f'<rect x="52" y="270" width="4" height="52" rx="2" fill="{p["highlight"]}"/>'
            )
            b += para(74, 288, facts["advantage"], 458, 16, "ink", 2, weight=500)
            b += txt(52, 396, facts["meta"], 12, "muted")
            save("hero", w, h, name, f"{facts['tagline']} {facts['advantage']}", b)

        # ---- Architecture: blueprint layers with the six real modules ----
        arch = facts["architecture"]
        mods = arch["modules"]
        for mobile in [False, True]:
            if mobile:
                w, h = 400, 950
                b = txt(26, 40, "ARCHITECTURE / DATA FLOW", 10.5, "muted", weight=600)
                b += txt(26, 72, arch["title"], 18, "ink", weight=600)
                b += para(26, 94, arch["subtitle"], 348, 11.5, "muted", 2)
                b += card(26, 132, 348, 64, mods["fixtures"]["title"], mods["fixtures"]["detail"], ts=14, ds=11.5, limit=1)
                b += link("M200 196V216", dashed=True, active=False, pulse=False)
                b += pill(26, 216, 166, 32, "old GGUF")
                b += pill(208, 216, 166, 32, "new GGUF")
                b += link("M109 248V278")
                b += link("M291 248V278")
                b += card(26, 278, 348, 88, mods["gguf"]["title"], mods["gguf"]["detail"], ts=16, ds=12.5, limit=2)
                b += link("M200 366V396")
                b += card(58, 396, 316, 88, mods["diff"]["title"], mods["diff"]["detail"], ts=16, ds=12.5, limit=2)
                b += link("M90 366V380H34V560H58")
                b += card(58, 516, 316, 88, mods["canary"]["title"], mods["canary"]["detail"], ts=16, ds=12.5, limit=2)
                b += link("M320 484V498H382V694H374")
                b += link("M200 604V646")
                b += card(58, 646, 316, 96, mods["report"]["title"], mods["report"]["detail"], ts=16, ds=12.5, limit=2)
                b += link("M200 742V766")
                b += (
                    f'<rect x="58" y="766" width="316" height="68" rx="13" fill="{p["code"]}" '
                    f'stroke="{p["line"]}"/>'
                    f'<rect x="58" y="778" width="4" height="44" rx="2" fill="{p["primary"]}"/>'
                )
                b += txt(76, 794, "OUTPUT", 10, "muted", weight=600)
                b += txt(76, 816, arch["output"]["title"], 14, "ink", weight=600)
                b += txt(240, 816, arch["output"]["detail"], 12.5, "primary", weight=600)
                b += (
                    f'<rect x="26" y="854" width="348" height="70" rx="13" fill="{p["panel"]}" '
                    f'stroke="{p["line"]}"/>'
                    f'<circle class="pulse" cx="42" cy="872" r="3" fill="{p["highlight"]}"/>'
                )
                b += txt(54, 877, mods["cli"]["title"], 14, "ink", weight=600)
                b += txt(54, 896, "typer entry · quarantine + fixtures init", 11.5, "muted")
                b += txt(54, 913, "orchestrates gguf, diff, canary, report, fixtures", 11, "muted")
                save("architecture", w, h, f"{name} architecture", arch["title"], b, mobile=True)
                continue
            w, h = 1000, 660
            b = txt(46, 44, "ARCHITECTURE / DATA FLOW", 12, "muted", weight=600)
            b += txt(46, 82, arch["title"], 28, "ink", weight=600)
            b += txt(46, 108, arch["subtitle"], 14, "muted")
            b += txt(60, 150, "INPUTS", 10.5, "muted", weight=700)
            b += pill(60, 160, 150, 34, "old GGUF")
            b += pill(226, 160, 150, 34, "new GGUF")
            b += txt(580, 150, "CANARY CONFIG", 10.5, "muted", weight=700)
            b += pill(580, 160, 210, 34, "probes + rules YAML")
            b += link("M135 194V246")
            b += link("M301 194V218H270V246")
            b += link("M720 194V238")
            b += card(60, 246, 220, 126, mods["gguf"]["title"], mods["gguf"]["detail"], ts=18, ds=13)
            b += card(350, 238, 240, 132, mods["diff"]["title"], mods["diff"]["detail"], ts=18, ds=13)
            b += card(690, 238, 240, 132, mods["canary"]["title"], mods["canary"]["detail"], ts=18, ds=13)
            b += link("M280 304H350")
            b += link("M280 340H316V400H664V350H690")
            b += card(60, 432, 220, 112, mods["fixtures"]["title"], mods["fixtures"]["detail"], ts=17, ds=12.5, limit=2)
            b += link("M170 432V372", dashed=True, active=False, pulse=False)
            b += txt(184, 410, "synthetic pair", 10.5, "muted")
            b += link("M470 370V424")
            b += link("M810 370V404H630V424")
            b += card(418, 424, 252, 132, mods["report"]["title"], mods["report"]["detail"], ts=18, ds=13)
            b += link("M670 490H718")
            b += (
                f'<rect x="718" y="438" width="212" height="112" rx="13" fill="{p["code"]}" '
                f'stroke="{p["line"]}"/>'
                f'<rect x="718" y="452" width="4" height="84" rx="2" fill="{p["primary"]}"/>'
            )
            b += txt(738, 466, "OUTPUT", 10.5, "muted", weight=700)
            b += txt(738, 496, arch["output"]["title"], 14, "ink", weight=600)
            b += txt(738, 524, arch["output"]["detail"], 14, "primary", weight=600)
            b += txt(738, 540, "JSON schema_version: 1", 10.5, "muted")
            b += (
                f'<rect x="60" y="576" width="870" height="54" rx="13" fill="{p["panel"]}" '
                f'stroke="{p["line"]}"/>'
                f'<circle class="pulse" cx="80" cy="603" r="3" fill="{p["highlight"]}"/>'
            )
            b += txt(94, 608, mods["cli"]["title"], 15, "ink", weight=600)
            b += txt(160, 608, "typer entry · quarantine + fixtures init · orchestrates all modules", 13, "muted")
            save("architecture", w, h, f"{name} architecture", arch["title"], b)

        # ---- Core process: ordered stages plus an unaffected-weights band ----
        proc = facts["process"]
        for mobile in [False, True]:
            if mobile:
                b = txt(26, 40, "PROCESS / QUARANTINE STAGES", 10.5, "muted", weight=600)
                b += txt(26, 72, proc["title"], 20, "ink", weight=600)
                b += para(26, 94, proc["subtitle"], 348, 11.5, "muted", 2)
                for i, step in enumerate(proc["steps"]):
                    y = 126 + i * 142
                    if i < len(proc["steps"]) - 1:
                        b += link(f"M200 {y + 118}V{y + 142}")
                    b += stage_card(26, y, 348, 118, f"{i + 1:02}", step["title"], step["detail"], ts=15, ds=12.5, limit=3)
                un = proc["unaffected"]
                by = 692
                b += (
                    f'<rect x="26" y="{by}" width="348" height="142" rx="14" fill="{p["panel"]}" '
                    f'stroke="{p["line"]}"/>'
                    f'<rect x="26" y="{by + 14}" width="4" height="114" rx="2" '
                    f'fill="{p["highlight"]}"/>'
                )
                b += txt(44, by + 24, un["title"], 10.5, "muted", weight=700)
                for j, part in enumerate(un["value"].split(" · ")[:2]):
                    b += txt(44, by + 50 + j * 18, part, 14, "ink", weight=600)
                b += para(44, by + 94, un["detail"], 312, 11.5, "muted", 3)
                oy = 852
                outcome_rows = []
                for outcome in proc["outcomes"]:
                    head, arrow, tail = outcome.partition("→")
                    row_set = [head.strip()]
                    if tail.strip():
                        row_set.append("→ " + tail.strip())
                    outcome_rows.append(row_set)
                cursor = oy + 48
                for rows in outcome_rows:
                    cursor += len(rows) * 12.5 * 1.36 + 6
                panel_h = int(cursor - oy + 8)
                w, h = 400, oy + panel_h + 24
                b += (
                    f'<rect x="26" y="{oy}" width="348" height="{panel_h}" rx="14" '
                    f'fill="{p["code"]}" stroke="{p["line"]}"/>'
                )
                b += txt(44, oy + 24, "RECORDED OUTCOMES", 10.5, "muted", weight=700)
                cursor = oy + 48
                for rows in outcome_rows:
                    b += "".join(
                        txt(44, cursor + j * 12.5 * 1.36, row, 12.5, "ink")
                        for j, row in enumerate(rows)
                    )
                    cursor += len(rows) * 12.5 * 1.36 + 6
                save("process", w, h, f"{name} process", proc["title"], b, mobile=True)
                continue
            w, h = 1000, 600
            b = txt(44, 44, "PROCESS / QUARANTINE STAGES", 12, "muted", weight=600)
            b += txt(44, 82, proc["title"], 28, "ink", weight=600)
            b += txt(44, 108, proc["subtitle"], 14, "muted")
            for i, step in enumerate(proc["steps"]):
                x = 38 + i * 238
                if i < len(proc["steps"]) - 1:
                    b += link(f"M{x + 210} 224H{x + 238}")
                b += stage_card(x, 148, 210, 150, f"{i + 1:02}", step["title"], step["detail"], ts=15.5, ds=12.5, limit=4)
            un = proc["unaffected"]
            by = 336
            b += (
                f'<rect x="38" y="{by}" width="924" height="96" rx="14" fill="{p["panel"]}" '
                f'stroke="{p["line"]}"/>'
                f'<rect x="38" y="{by + 14}" width="4" height="68" rx="2" '
                f'fill="{p["highlight"]}"/>'
            )
            b += txt(62, by + 26, un["title"], 10.5, "muted", weight=700)
            b += txt(62, by + 54, un["value"], 18, "ink", weight=600)
            b += txt(62, by + 80, un["detail"], 12.5, "muted")
            b += link("M732 386H944", arrow=False, pulse=True)
            for j in range(4):
                dot_cx = 744 + j * 66
                b += (
                    f'<circle class="pulse" cx="{dot_cx}" cy="386" r="3.6" '
                    f'fill="{p["primary"]}"/>'
                )
            oy = 456
            b += (
                f'<rect x="38" y="{oy}" width="924" height="110" rx="14" fill="{p["code"]}" '
                f'stroke="{p["line"]}"/>'
            )
            b += txt(62, oy + 26, "RECORDED OUTCOMES", 10.5, "muted", weight=700)
            for j, outcome in enumerate(proc["outcomes"]):
                b += txt(62, oy + 54 + j * 23, outcome, 13.5, "ink")
            save("process", w, h, f"{name} process", proc["title"], b)

        # ---- Capabilities and integration: orbital map of implemented routes ----
        integ = facts["integrations"]
        items = integ["items"]
        for mobile in [False, True]:
            if mobile:
                w, h = 400, 950
                b = txt(26, 40, "CAPABILITIES / IMPLEMENTED ROUTES", 10.5, "muted", weight=600)
                b += para(26, 72, integ["title"], 348, 17, "ink", 2, weight=600, line=1.22)
                b += para(26, 116, integ["subtitle"], 348, 11.5, "muted", 2)
                b += f'<ellipse cx="200" cy="205" rx="142" ry="52" fill="none" stroke="{p["line"]}"/>'
                b += (
                    f'<ellipse class="orbitflow" cx="200" cy="205" rx="142" ry="52" fill="none" '
                    f'stroke="{p["highlight"]}" stroke-width="1" opacity=".5"/>'
                )
                b += f'<ellipse cx="200" cy="205" rx="94" ry="33" fill="none" stroke="{p["line"]}" stroke-dasharray="2 8"/>'
                rng = random.Random("RevisionGate-orbit-mobile")
                for j in range(8):
                    angle = j * 0.83
                    ox = 200 + 142 * math.cos(angle)
                    oy = 205 + 52 * math.sin(angle)
                    b += (
                        f'<circle class="twinkle" style="animation-delay:-{rng.uniform(0, 3):.1f}s" '
                        f'cx="{ox:.1f}" cy="{oy:.1f}" r="2.4" fill="{p["highlight"]}" '
                        'opacity=".8"/>'
                    )
                b += f'<circle cx="200" cy="205" r="60" fill="{p["primary"]}" opacity=".14" filter="url(#glow)"/>'
                b += f'<circle cx="200" cy="205" r="48" fill="{p["panel"]}" stroke="{p["primary"]}" stroke-width="1.6"/>'
                b += brand_txt(200, 206, integ["core"], 11.2, "middle", 700)
                b += txt(200, 222, integ["core_sub"], 9.5, "muted", "middle")
                start_y = 286
                card_h = 88
                gap = 12
                last_cy = start_y + (len(items) - 1) * (card_h + gap) + card_h / 2
                b += link(f"M200 253V264H30V{last_cy:.0f}", arrow=False, pulse=True)
                for i, item in enumerate(items):
                    y = start_y + i * (card_h + gap)
                    cy = y + card_h / 2
                    b += link(f"M30 {cy:.0f}H52", arrow=False, pulse=False)
                    b += f'<circle class="pulse" cx="41" cy="{cy:.0f}" r="2.5" fill="{p["highlight"]}"/>'
                    b += card(52, y, 322, card_h, item["title"], item["detail"], ts=14.5, ds=12, limit=2)
                b += para(26, 910, integ["note"], 348, 11, "muted", 2)
                save("integrations", w, h, f"{name} capabilities", integ["title"], b, mobile=True)
                continue
            w, h = 1000, 630
            b = txt(44, 44, "CAPABILITIES / IMPLEMENTED ROUTES", 12, "muted", weight=600)
            b += txt(44, 82, integ["title"], 28, "ink", weight=600)
            b += txt(44, 108, integ["subtitle"], 14, "muted")
            b += f'<ellipse cx="500" cy="352" rx="262" ry="180" fill="none" stroke="{p["line"]}" stroke-dasharray="3 10"/>'
            b += (
                f'<ellipse class="orbitflow" cx="500" cy="352" rx="262" ry="180" fill="none" '
                f'stroke="{p["highlight"]}" stroke-width="1" opacity=".45"/>'
            )
            b += f'<ellipse cx="500" cy="352" rx="198" ry="128" fill="none" stroke="{p["line"]}" stroke-dasharray="2 9"/>'
            rng = random.Random("RevisionGate-orbit")
            for j in range(10):
                angle = j * 0.63 + 0.15
                ox = 500 + 262 * math.cos(angle)
                oy = 352 + 180 * math.sin(angle)
                b += (
                    f'<circle class="twinkle" style="animation-delay:-{rng.uniform(0, 3.5):.1f}s" '
                    f'cx="{ox:.1f}" cy="{oy:.1f}" r="2.6" fill="{p["highlight"]}" '
                    'opacity=".8"/>'
                )
            positions = [(44, 128), (24, 300), (44, 472), (704, 128), (724, 300), (704, 472)]
            card_w, card_h = 252, 88
            for (x, y), item in zip(positions, items, strict=True):
                left = x < 500
                sx = x + card_w if left else x
                sy = y + card_h / 2
                dx, dy = 500 - sx, 352 - sy
                dist = math.hypot(dx, dy)
                ex = 500 - dx / dist * 79
                ey = 352 - dy / dist * 79
                b += link(f"M{sx:.1f} {sy:.1f}L{ex:.1f} {ey:.1f}", pulse=True)
            b += f'<circle cx="500" cy="352" r="94" fill="{p["primary"]}" opacity=".14" filter="url(#glow)"/>'
            b += f'<circle cx="500" cy="352" r="78" fill="{p["panel"]}" stroke="{p["primary"]}" stroke-width="1.8"/>'
            b += brand_txt(500, 350, integ["core"], 16.5, "middle", 700)
            b += txt(500, 372, integ["core_sub"], 11, "muted", "middle")
            for (x, y), item in zip(positions, items, strict=True):
                b += card(x, y, card_w, card_h, item["title"], item["detail"], ts=15.5, ds=12.5, limit=2)
            b += txt(44, 604, integ["note"], 12, "muted")
            save("integrations", w, h, f"{name} capabilities", integ["title"], b)

        # ---- Static scene fallback: particles and gate with no motion at all ----
        b = f'<ellipse cx="640" cy="360" rx="470" ry="320" fill="url(#halo)"/>'
        b += particle_field(600, 360, 430, 280, 700, "RevisionGate-scene")
        for d in [
            "M140 280Q360 300 706 344",
            "M180 420Q420 390 708 358",
            "M260 540Q470 450 712 374",
        ]:
            b += (
                f'<path d="{d}" fill="none" stroke="{p["line"]}" stroke-width="1.3"/>'
                f'<path d="{d}" fill="none" stroke="{p["primary"]}" stroke-width="1.8" opacity=".55"/>'
            )
        b += gate(762, 205, 108, 286)
        b += f'<circle cx="762" cy="348" r="154" fill="none" stroke="{p["line"]}" stroke-dasharray="3 12" opacity=".7"/>'
        save(
            "scene",
            1000,
            700,
            f"{name} particle scene",
            "Illustrative project particle field and scanning gate; no live result is represented.",
            b,
            static=True,
        )

        # ---- Recorded demo step cards used by the website ----
        for i, step in enumerate(record["steps"]):
            site_step = site["demo"]["steps"][i]
            label = local(site_step["label"])
            body = local(site_step["body"])
            command = step["command"]
            exit_code = step["exit_code"]
            body_rows = wrap_rows(body, 688, 16.5, 4)
            body_top = 124
            body_bottom = body_top + (len(body_rows) - 1) * 16.5 * 1.36
            divider_y = int(body_bottom + 26)
            cmd_rows = wrap_rows(command, 688, 14.5, 3)
            cmd_top = divider_y + 32
            cmd_bottom = cmd_top + (len(cmd_rows) - 1) * 14.5 * 1.36
            exit_y = int(cmd_bottom + 30)
            dh = int(exit_y + 34)
            b = txt(36, 42, f"DEMO / STEP {i + 1:02}", 12, "muted", weight=600)
            b += txt(36, 86, label, 26, "ink", weight=600)
            b += "".join(
                txt(36, body_top + j * 16.5 * 1.36, row, 16.5, "muted")
                for j, row in enumerate(body_rows)
            )
            b += f'<path d="M36 {divider_y}H724" stroke="{p["line"]}"/>'
            b += "".join(
                txt(36, cmd_top + j * 14.5 * 1.36, f"$ {row}" if j == 0 else row, 14.5, "primary")
                for j, row in enumerate(cmd_rows)
            )
            b += txt(36, exit_y, f"observed exit code {exit_code}", 12.5, "muted", weight=600)
            b += txt(724, exit_y, f"{name} v{site['meta']['implementation_version']}", 12, "muted", "end")
            save(
                f"demo-{i}",
                760,
                dh,
                f"{name} demo step {i + 1}",
                body,
                b,
            )

    for mode in ["dark", "light"]:
        render_mode(mode)
    print(name, palette["id"], "SVG groups generated")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path, required=True)
    args = parser.parse_args()
    render(args.repo.resolve())
