#!/usr/bin/env python3
"""Genererer logo, favicons og sosiale bilder (kun utviklerverktøy – IKKE en del av build.py).

    pip install fonttools pillow playwright && playwright install chromium
    python tools/make_brand_assets.py

Output (committes til repoet, så Cloudflare-bygget trenger ingen av pakkene over):
    assets/brand/   logo.svg, logo-white.svg, mark.svg (+ PNG)
    assets/icons/   favicon.svg/.ico/16/32/48, apple-touch-icon, icon-192/512, icon-maskable-512
    assets/og/      default, twitter, linkedin, square, story, x-header, facebook-cover, avatar + model/<slug>.png
Teksten i logoene er konvertert til vektorbaner (Inter ExtraBold), så SVG-ene ser like ut overalt.
"""
from __future__ import annotations

import io
import shutil
import sys
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import build  # noqa: E402
from parser import CurrencyConverter  # noqa: E402

BRAND, ICONS, OG = ROOT / "assets" / "brand", ROOT / "assets" / "icons", ROOT / "assets" / "og"
for d in (BRAND, ICONS, OG, OG / "model"):
    d.mkdir(parents=True, exist_ok=True)

FONT = TTFont("/usr/share/fonts/opentype/inter/Inter-ExtraBold.otf")
INK, BLUE, GREEN = "#0f1b2d", "#1f5eff", "#12b76a"


# ----------------------------------------------------------------- vektor-tekst
def text_path(text: str, size: float, x: float, baseline: float, tracking: float = -0.02) -> tuple[str, float]:
    gs, cmap, upm = FONT.getGlyphSet(), FONT.getBestCmap(), FONT["head"].unitsPerEm
    k, cursor, parts = size / upm, x, []
    for ch in text:
        name = cmap[ord(ch)]
        pen = SVGPathPen(gs)
        gs[name].draw(TransformPen(pen, (k, 0, 0, -k, cursor, baseline)))
        parts.append(pen.getCommands())
        cursor += gs[name].width * k + tracking * size
    return " ".join(p for p in parts if p), cursor - x - tracking * size


# ----------------------------------------------------------------- merke
def mark_inner(uid: str, badge=True, simple=False, full_bleed=False, scale=1.0) -> str:
    rx = 0 if full_bleed else 15
    if simple:
        art = f"""
  <path d="M13 26.5A27 27 0 0 1 51 26.5" fill="none" stroke="#fff" stroke-width="5" stroke-linecap="round" opacity=".95"/>
  <circle cx="32" cy="41" r="17" fill="url(#{uid}d)"/>
  <circle cx="32" cy="38" r="6.6" fill="{BLUE}"/><circle cx="32" cy="38" r="2.6" fill="#fff"/>"""
    else:
        art = f"""
  <path d="M15 21.2A23 23 0 0 1 49 21.2" fill="none" stroke="#fff" stroke-width="3.2" stroke-linecap="round" opacity=".95"/>
  <path d="M11.4 17.2A29 29 0 0 1 52.6 17.2" fill="none" stroke="#fff" stroke-width="3" stroke-linecap="round" opacity=".5"/>
  <circle cx="32" cy="40" r="16.5" fill="#0b1f66" opacity=".22" transform="translate(0 1.6)"/>
  <circle cx="32" cy="38.5" r="16.5" fill="url(#{uid}d)"/>
  <circle cx="32" cy="35.5" r="6.2" fill="{BLUE}"/><circle cx="32" cy="35.5" r="2.3" fill="#fff"/>
  <path d="M23.4 47.4Q32 53 40.6 47.4" fill="none" stroke="#9db8ff" stroke-width="2" stroke-linecap="round"/>"""
        if badge:
            art += f"""
  <circle cx="50" cy="50" r="9.6" fill="{GREEN}" stroke="#fff" stroke-width="2.4"/>
  <path d="M45.4 50.2l3.4 3.3 6-6.7" fill="none" stroke="#fff" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"/>"""
    g = f'<g transform="translate(32 32) scale({scale}) translate(-32 -32)">{art}</g>' if scale != 1 else art
    return f"""<defs>
  <linearGradient id="{uid}b" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#4f8bff"/><stop offset="1" stop-color="#1238c9"/></linearGradient>
  <linearGradient id="{uid}d" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff"/><stop offset="1" stop-color="#d3e0ff"/></linearGradient>
  <clipPath id="{uid}c"><rect width="64" height="64" rx="{rx}"/></clipPath>
</defs>
<g clip-path="url(#{uid}c)">
  <rect width="64" height="64" fill="url(#{uid}b)"/>
  <path d="M0 0H64V22C42 30 22 30 0 20Z" fill="#fff" opacity=".08"/>
  {g}
</g>"""


def svg_doc(w, h, inner, vb=None):
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="{vb or f"0 0 {w} {h}"}">{inner}</svg>'


def mark_svg(uid="m", **kw):
    return svg_doc(64, 64, mark_inner(uid, **kw), "0 0 64 64")


def logo_svg(dark_bg=False, uid="l"):
    size, gap = 42, 14
    d1, w1 = text_path("Części", size, 64 + gap, 46.4)
    d2, w2 = text_path("Radar", size, 64 + gap + w1 - 0.02 * size, 46.4)
    c1, c2 = ("#ffffff", "#8fb2ff") if dark_bg else (INK, BLUE)
    W = round(64 + gap + w1 + w2, 1)
    inner = (f'<g>{mark_inner(uid)}</g><path d="{d1}" fill="{c1}"/><path d="{d2}" fill="{c2}"/>')
    return svg_doc(W, 64, f'<title>CzęściRadar</title>{inner}', f"0 0 {W} 64"), W


# ----------------------------------------------------------------- render
pw = sync_playwright().start()
browser = pw.chromium.launch()


def shot(html: str, w: int, h: int, path: Path, transparent=False, scale=1):
    pg = browser.new_page(viewport={"width": w, "height": h}, device_scale_factor=scale)
    pg.set_content(html)
    pg.wait_for_timeout(120)
    pg.screenshot(path=str(path), omit_background=transparent, clip={"x": 0, "y": 0, "width": w, "height": h})
    pg.close()


def svg_to_png(svg: str, w: int, h: int, path: Path, transparent=True):
    html = f'<style>html,body{{margin:0;background:{"transparent" if transparent else "#fff"}}}svg{{display:block;width:{w}px;height:{h}px}}</style>{svg}'
    shot(html, w, h, path, transparent)


def downscale(src: Path, size: int, dst: Path):
    Image.open(src).convert("RGBA").resize((size, size), Image.LANCZOS).save(dst, optimize=True)


# ----------------------------------------------------------------- logo + ikoner
def make_logos_and_icons():
    logo, W = logo_svg(False)
    logo_w, _ = logo_svg(True, "w")
    (BRAND / "logo.svg").write_text(logo, encoding="utf-8")
    (BRAND / "logo-white.svg").write_text(logo_w, encoding="utf-8")
    (BRAND / "mark.svg").write_text(mark_svg("mk"), encoding="utf-8")
    ratio = W / 64
    svg_to_png(logo, 1600, round(1600 / ratio), BRAND / "logo.png")
    svg_to_png(logo_w, 1600, round(1600 / ratio), BRAND / "logo-white.png")
    svg_to_png(mark_svg("mk2"), 1024, 1024, BRAND / "mark-1024.png")

    simple = mark_svg("fv", simple=True)
    (ICONS / "favicon.svg").write_text(simple, encoding="utf-8")
    shutil.copy(ICONS / "favicon.svg", ROOT / "assets" / "favicon.svg")
    big = ICONS / "_big.png"
    svg_to_png(simple, 512, 512, big)
    for s in (16, 32, 48):
        downscale(big, s, ICONS / f"favicon-{s}.png")
    Image.open(big).convert("RGBA").resize((256, 256), Image.LANCZOS).save(
        ICONS / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])
    full = mark_svg("ic")  # med badge, for større flater
    svg_to_png(full, 512, 512, ICONS / "icon-512.png")
    downscale(ICONS / "icon-512.png", 192, ICONS / "icon-192.png")
    # Apple: helt dekkende firkant (iOS runder selv), ingen gjennomsiktighet
    svg_to_png(mark_svg("ap", full_bleed=True, simple=False), 180, 180, ICONS / "apple-touch-icon.png", transparent=False)
    # Maskable: full-bleed, innhold innenfor sikker sone (~72 %)
    svg_to_png(mark_svg("mb", full_bleed=True, scale=0.72), 512, 512, ICONS / "icon-maskable-512.png", transparent=False)
    big.unlink()
    shutil.copy(ROOT / "assets" / "site.webmanifest", ROOT / "assets" / "site.webmanifest") if (ROOT / "assets" / "site.webmanifest").exists() else None


# ----------------------------------------------------------------- sosiale bilder
env = build.make_env()
SPRITE = env.from_string('{% import "partials/svgs.html" as svg %}{{ svg.sprite() }}').render()
HERO = env.from_string('{% import "partials/svgs.html" as svg %}{{ svg.hero() }}').render()
LOGO_W, _ = logo_svg(True, "og")

CSS = """
*{box-sizing:border-box;margin:0;padding:0}
html,body{width:%(w)dpx;height:%(h)dpx;overflow:hidden;font-family:Inter,system-ui,sans-serif;-webkit-font-smoothing:antialiased}
body{--s:%(s)s;color:#fff;position:relative;background:radial-gradient(calc(var(--s)*900px) calc(var(--s)*620px) at 88%% -8%%,#2b4cc4 0,rgba(43,76,196,0) 62%%),linear-gradient(135deg,#0f1b2d,#0c1730 60%%,#101f45)}
.logo svg{height:calc(var(--s)*54px);width:auto;display:block}
h1{font-weight:800;letter-spacing:-.035em;line-height:1.02}
h1 em{font-style:normal;background:linear-gradient(90deg,#4ee3a1,#9af5cf);-webkit-background-clip:text;background-clip:text;color:transparent}
.sub{color:#b9c7e2;font-weight:500;line-height:1.35}
.chips{display:flex;flex-wrap:wrap;gap:calc(var(--s)*10px)}
.chips span{border:1.5px solid rgba(255,255,255,.22);color:#dbe5f7;font-weight:700;border-radius:99px;padding:calc(var(--s)*7px) calc(var(--s)*16px);font-size:calc(var(--s)*19px)}
.url{font-weight:800;color:#fff;letter-spacing:-.01em;font-size:calc(var(--s)*26px)}
.url b{color:#8fb2ff}
.panel{background:linear-gradient(160deg,#eaf1ff,#f8fbff);display:grid;place-items:center;position:relative;overflow:hidden}
.panel svg.hero-svg{width:100%%;height:100%%;display:block}
.robot{width:62%%;height:auto;filter:drop-shadow(0 calc(var(--s)*22px) calc(var(--s)*26px) rgba(15,27,45,.22))}
.parts{display:flex;gap:calc(var(--s)*12px);position:absolute;left:0;right:0;bottom:calc(var(--s)*34px);justify-content:center}
.parts div{background:#fff;border-radius:calc(var(--s)*18px);padding:calc(var(--s)*10px) calc(var(--s)*12px) calc(var(--s)*9px);box-shadow:0 calc(var(--s)*8px) calc(var(--s)*22px) rgba(15,27,45,.14);text-align:center;color:#087a4d;font-weight:800;font-size:calc(var(--s)*20px)}
.parts svg{width:calc(var(--s)*54px);height:calc(var(--s)*54px);display:block;margin:0 auto 2px}
.brandtag{position:absolute;top:calc(var(--s)*30px);left:calc(var(--s)*30px);background:var(--accent);color:#fff;font-weight:800;letter-spacing:.06em;text-transform:uppercase;font-size:calc(var(--s)*20px);padding:calc(var(--s)*8px) calc(var(--s)*16px);border-radius:calc(var(--s)*10px)}
/* landscape */
.land .left{position:absolute;left:calc(var(--s)*64px);top:calc(var(--s)*54px);bottom:calc(var(--s)*54px);width:%(lw)s;display:flex;flex-direction:column;justify-content:space-between}
.land h1{font-size:calc(var(--s)*%(hs)spx)}
.land .sub{font-size:calc(var(--s)*27px);margin-top:calc(var(--s)*20px);max-width:92%%}
.land .panel{position:absolute;right:0;top:0;bottom:0;width:%(pw)s;border-radius:calc(var(--s)*44px) 0 0 calc(var(--s)*44px)}
/* portrait / square */
.port{padding:calc(var(--s)*%(pad)spx);display:flex;flex-direction:column;gap:calc(var(--s)*%(gap)spx)}
.port h1{font-size:calc(var(--s)*%(hs)spx)}
.port .sub{font-size:calc(var(--s)*%(ss)spx)}
.port .panel{flex:1;border-radius:calc(var(--s)*44px)}
.port .foot{display:flex;justify-content:space-between;align-items:center}
"""


def card(w, h, kind, headline, sub, chips, panel_html, accent="#1f5eff", hs=80, lw="55%", pw="43%", pad=70, gap=34, ss=34, s=None):
    s = s or (h / 630 if kind == "land" else w / 1200)
    css = CSS % dict(w=w, h=h, s=round(s, 4), hs=hs, lw=lw, pw=pw, pad=pad, gap=gap, ss=ss)
    chips_html = '<div class="chips">' + "".join(f"<span>{c}</span>" for c in chips) + "</div>"
    url = '<div class="url">czesciradar<b>.com</b></div>'
    if kind == "land":
        body = f'<div class="land"><div class="left"><div class="logo">{LOGO_W}</div><div><h1>{headline}</h1><p class="sub">{sub}</p></div><div>{chips_html}</div></div><div class="panel" style="--accent:{accent}">{panel_html}</div></div>'
    else:
        body = f'<div class="port" style="height:{h}px"><div class="logo">{LOGO_W}</div><h1>{headline}</h1><p class="sub">{sub}</p><div class="panel" style="--accent:{accent}">{panel_html}</div><div class="foot">{chips_html}{url}</div></div>'
    return f'<!doctype html><meta charset="utf-8"><style>{css}</style>{SPRITE}{body}'


DEFAULT_H = 'Cena za sztukę.<br><em>Bez zgadywania.</em>'
DEFAULT_SUB = 'Filtry, szczotki, worki i mopy do Roborock, Dreame, Xiaomi i iRobot – w PLN i EUR, w jednej tabeli.'
STORES = ["Amazon.pl", "Amazon.de", "Allegro", "Ceneo"]


def make_social():
    sizes = [  # fil, w, h, kind, headline-size, extras
        ("default", 1200, 630, "land", dict(hs=76)),
        ("twitter", 1200, 600, "land", dict(hs=74)),
        ("linkedin", 1200, 627, "land", dict(hs=76)),
        ("facebook-cover", 1640, 624, "land", dict(hs=76, lw="52%", pw="40%")),
        ("x-header", 1500, 500, "land", dict(hs=70, lw="55%", pw="38%")),
        ("square", 1080, 1080, "port", dict(hs=104, pad=70, gap=34, ss=34)),
        ("story", 1080, 1920, "port", dict(hs=122, pad=84, gap=44, ss=40)),
    ]
    for name, w, h, kind, kw in sizes:
        if name == "x-header":  # smalere banner: dropp undertekst
            html = card(w, h, kind, DEFAULT_H, "", [], HERO, **kw).replace('<p class="sub"></p>', "")
        else:
            html = card(w, h, kind, DEFAULT_H, DEFAULT_SUB, STORES, HERO, **kw)
        shot(html, w, h, OG / f"{name}.png")
    # avatar 800x800 (trygg for sirkelbeskjæring)
    svg_to_png(mark_svg("av", full_bleed=True, scale=0.78), 800, 800, OG / "avatar.png", transparent=False)

    conv = CurrencyConverter.from_env()
    d = build.load(conv)
    for m in sorted(d["models"].values(), key=lambda x: x["id"]):
        b = m["brand"]
        chips = "".join(
            f'<div><svg viewBox="0 0 200 200"><use href="#part-{p["key"]}"/></svg>{build.f_pln_num(p["unit_pln"])} zł</div>'
            for p in m["best_by_part"])
        panel = (f'<span class="brandtag">{b["name"]}</span>'
                 f'<svg class="robot" viewBox="0 0 120 120" style="--accent:{b["accent"]};margin-bottom:calc(var(--s)*90px)"><use href="#robot-{b["slug"]}"/></svg>'
                 f'<div class="parts">{chips}</div>')
        panel = f'<div style="position:absolute;inset:0;background:linear-gradient(160deg,{b["accent_soft"]},#fff);display:grid;place-items:center">{panel}</div>'
        low = min(p["unit_pln"] for p in m["best_by_part"])
        head = f'Części do<br><em>{b["name"]} {m["name"]}</em>'
        sub = f'Filtry, szczotki, worki i mopy – od {build.f_pln_num(low)} zł za sztukę.'
        html = card(1200, 630, "land", head, sub, STORES, panel, accent=b["accent"], hs=60 if len(m["name"]) < 12 else 52)
        shot(html, 1200, 630, OG / "model" / f'{m["slug"]}.png')


if __name__ == "__main__":
    make_logos_and_icons()
    make_social()
    browser.close(); pw.stop()
    for p in sorted((ROOT / "assets").rglob("*")):
        if p.is_file() and p.suffix in {".png", ".ico", ".svg"} and p.parent.name in {"brand", "icons", "og", "model", "assets"}:
            try:
                dim = "x".join(map(str, Image.open(p).size)) if p.suffix == ".png" else ""
            except Exception:
                dim = ""
            print(f"{p.relative_to(ROOT)!s:55} {dim:>10} {p.stat().st_size//1024:>5} kB")
