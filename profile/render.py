#!/usr/bin/env python3
"""
Renders the animated SVG cards of the github.com/aliakbarhamid profile README.

    python profile/render.py                  # fetch data, write profile/cards/*.svg and README.md
    STATIC=1 python profile/render.py         # final frame only, no animation (for checks and screenshots)
    SAMPLE=1 python profile/render.py         # ignore the API, use the labelled sample data
    python profile/render.py --refresh-icons  # rebuild profile/icons.json from simple-icons

Every card has to survive GitHub's image sandbox (the README shows it through <img>): no JavaScript, no external
requests. So fonts are subset to the characters each card uses and inlined as base64 WOFF, the avatar and brand marks
are inlined too, and motion is CSS keyframes + SMIL only. Text widths come from the fonts' hmtx tables (kerning is
switched off in CSS and stripped from the subsets, so the measured width is the drawn width).

Data: GitHub GraphQL with $GITHUB_TOKEN (or $GH_TOKEN). With the Actions token only public repos are visible; set a
PROFILE_TOKEN secret (classic PAT, "repo" + "read:user") to count private repos as well. If the token is missing or a
request fails, every card falls back to sample data and says so on the card; with REQUIRE_LIVE=1 (set in the Action)
the script exits with an error instead, so a broken token never replaces real cards with sample ones.
"""
from __future__ import annotations

import base64
import datetime as dt
import html
import io
import json
import math
import os
import random
import re
import sys
import urllib.error
import urllib.request
from collections import defaultdict
from pathlib import Path

from fontTools import subset as ftsubset
from fontTools.ttLib import TTFont
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
CARDS = ROOT / "cards"
FONTS = ROOT / "fonts"
ICONS_FILE = ROOT / "icons.json"
STATIC = os.environ.get("STATIC") == "1"
FORCE_SAMPLE = os.environ.get("SAMPLE") == "1"
REQUIRE_LIVE = os.environ.get("REQUIRE_LIVE") == "1"  # CI: fail instead of committing sample data over real cards
TODAY = dt.date.today()

# ------------------------------------------------------------------------------------------------ who I am
USER = "aliakbarhamid"
PROFILE = {
    "name": "Ali Akbar Hamid",
    "roles": ["Management Consultant", "Digital Transformation Lead", "Automation & CRM Architect", "Web & Platform Builder"],
    "location": "Indore, India · projects across India & Dubai",
    "college": "MBA, Golden Gate University (2025) · CA Finalist, ICAI",
    "learning": "Learning: AI agents & agentic workflow automation",
    "status": "building Habitrec",
    "email": "aliakbarhhamid@gmail.com",
    "linkedin": "https://www.linkedin.com/in/aliakbar-hamid",
    "website": "https://aliakbar.bizomatic.in",
}

CHAT = [
    ("q", "Hey! Quick intro?"),
    ("a", "Hi, I’m Ali, a management consultant and digital transformation lead."),
    ("q", "What do you build?"),
    ("a", "Platforms and automations: Habitrec, Bizomatic Author & Exams, Prosender."),
    ("q", "Tools you reach for?"),
    ("a", "Next.js · TypeScript · n8n · Zoho · WordPress · Google Apps Script"),
    ("q", "And right now?"),
    ("a", "Shipping Habitrec and wiring AI agents into everyday business workflows."),
]

# three rings of the tech-stack card: (title, accent, simple-icons slugs)
STACK = [
    ("BUILD · WEB APPS & PLATFORMS", "#FF8A3D",
     ["nextdotjs", "react", "typescript", "javascript", "nodedotjs", "tailwindcss", "postgresql", "prisma", "redis", "html5", "css", "php"]),
    ("AUTOMATE · WORKFLOWS, CRM & PAYMENTS", "#FFD45C",
     ["n8n", "zapier", "make", "googleappsscript", "airtable", "googlesheets", "stripe", "razorpay", "zoho", "whatsapp", "calendly", "claude"]),
    ("SHIP · CMS, DATA & INFRASTRUCTURE", "#8FD694",
     ["wordpress", "woocommerce", "elementor", "framer", "python", "mysql", "docker", "nginx", "ubuntu", "github", "zoom", "vimeo"]),
]
ORBIT = ["nextdotjs", "typescript", "postgresql", "n8n", "python", "wordpress", "zapier", "docker"]

PROJECTS = [
    {"repo": "habitrec", "mark": "target", "url": "https://habitrec.com", "lang": "TypeScript",
     "desc": "Capture-first planner: one inbox for everything on your mind, routed to goals, calendar, money and habits.",
     "tech": ["nextdotjs", "postgresql", "prisma", "tailwindcss"]},
    {"repo": "bizomatic-author-app", "mark": "book", "url": "https://author.bizomatic.in", "lang": "TypeScript",
     "desc": "Writing studio for authors: distraction-free editor, a Story Bible, AI help and one-click EPUB and print-ready PDF.",
     "tech": ["nextdotjs", "react", "typescript"]},
    {"repo": "bizomatic-exams", "mark": "cert", "url": "https://exam.bizomatic.in", "lang": "TypeScript",
     "desc": "Timed, randomised online exams, then Ed25519-signed certificates anyone can verify online without an account.",
     "tech": ["nextdotjs", "postgresql", "prisma", "redis"]},
    {"repo": "ali-akbar-portfolio", "mark": "atom", "url": "https://aliakbar.bizomatic.in", "lang": "TypeScript",
     "desc": "My portfolio: a periodic table of my stack, a gallery of live sites and platforms, and a scripted hero video.",
     "tech": ["nextdotjs", "react", "tailwindcss", "python"]},
]

# résumé numbers (the competitive-programming slot of the template: I don't do coding contests, so it shows impact)
IMPACT = [
    {"value": "15+", "name": "Experience", "note": "years in consulting & digital", "bar": .75, "glyph": "calendar"},
    {"value": "30%", "name": "Efficiency", "note": "operations · Winnerz Edusystems", "bar": .30, "glyph": "gauge"},
    {"value": "50%", "name": "Growth", "note": "consultancy growth · Skypath", "bar": .50, "glyph": "growth"},
    {"value": "35%", "name": "Clients", "note": "client base · Skypath", "bar": .35, "glyph": "users"},
]

LINKS = [
    ("Email", f"mailto:{PROFILE['email']}", "gmail"),
    ("LinkedIn", PROFILE["linkedin"], "linkedin"),
    ("Portfolio", PROFILE["website"], "ah"),
    ("Résumé", PROFILE["website"] + "/Ali_Akbar_Hamid_Resume.pdf", "resume"),
    ("Bizomatic", "https://bizomatic.in", "bizomatic"),
    ("Habitrec", "https://habitrec.com", "habitrec"),
    ("Author", "https://author.bizomatic.in", "author"),
]
FOOTER = "Thanks for stopping by — let's build something that scales."

# ------------------------------------------------------------------------------------------------ palette
BG, BORDER, PANEL, PANEL2 = "#0F1012", "#26292E", "#16181B", "#1D2024"
TEXT, MUTED, DIM = "#F3EEE6", "#A29C94", "#5E5A55"
BG2 = "#17191C"
TANGERINE, BUTTER, SAGE, BLUSH = "#FF8A3D", "#FFD45C", "#8FD694", "#FF9EB1"
INK = "#14110F"  # dark text on the solid-colour cards
HEAT = ["#1C1E22", "#2E4429", "#4C7A38", "#8FD694", "#FFD45C", "#FF8A3D"]
SERIES = [TANGERINE, BUTTER, SAGE, BLUSH, "#E8C9A0", "#B8AFA4", "#6F6A64"]
W, HALF = 1280, 630

# ------------------------------------------------------------------------------------------------ fonts
FONT_FILES = {
    "b5": "bricolage-grotesque-latin-500-normal.woff",
    "b7": "bricolage-grotesque-latin-700-normal.woff",
    "b8": "bricolage-grotesque-latin-800-normal.woff",
    "mono": "fragment-mono-latin-400-normal.woff",
}
FONT_URL = "https://cdn.jsdelivr.net/npm/@fontsource/{pkg}@5.3.0/files/{file}"
FAMILY = {"b5": "bg5", "b7": "bg7", "b8": "bg8", "mono": "fm"}


class Font:
    def __init__(self, key: str):
        path = FONTS / FONT_FILES[key]
        if not path.exists():
            pkg = "fragment-mono" if key == "mono" else "bricolage-grotesque"
            FONTS.mkdir(parents=True, exist_ok=True)
            path.write_bytes(http_get(FONT_URL.format(pkg=pkg, file=FONT_FILES[key])))
        self.path = path
        tt = TTFont(str(path))
        self.cmap = tt.getBestCmap()
        self.hmtx = tt["hmtx"].metrics
        self.upm = tt["head"].unitsPerEm
        self.ascent = tt["hhea"].ascent / self.upm
        self.cap = getattr(tt["OS/2"], "sCapHeight", 0) / self.upm or 0.7
        space = self.cmap.get(32)
        self.fallback = self.hmtx[space][0] if space else self.upm // 2

    def advance(self, ch: str) -> int:
        g = self.cmap.get(ord(ch))
        return self.hmtx[g][0] if g in self.hmtx else self.fallback

    def width(self, s: str, size: float, ls: float = 0) -> float:
        return sum(self.advance(c) for c in s) * size / self.upm + ls * max(len(s) - 1, 0)


_FONTS: dict = {}


def font(key: str) -> Font:
    if key not in _FONTS:
        _FONTS[key] = Font(key)
    return _FONTS[key]


def tw(s: str, key: str, size: float, ls: float = 0) -> float:
    """drawn width of s in px"""
    return font(key).width(s, size, ls)


def wrap(s: str, key: str, size: float, max_w: float) -> list:
    lines, cur = [], ""
    for word in s.split():
        test = (cur + " " + word).strip()
        if cur and tw(test, key, size) > max_w:
            lines.append(cur)
            cur = word
        else:
            cur = test
    if cur:
        lines.append(cur)
    return lines


def wrap_items(items: list, sep: str, key: str, size: float, max_w: float) -> list:
    """wrap a separated list only between items"""
    lines, cur = [], ""
    for it in items:
        test = cur + sep + it if cur else it
        if cur and tw(test, key, size) > max_w:
            lines.append(cur)
            cur = it
        else:
            cur = test
    return lines + ([cur] if cur else [])


def font_face(key: str, chars: set) -> str:
    opts = ftsubset.Options()
    opts.flavor = "woff"
    opts.layout_features = []  # no kerning/ligatures: the hmtx width is the drawn width
    opts.name_IDs = []
    opts.hinting = False
    opts.notdef_outline = True
    opts.desubroutinize = True
    f = ftsubset.load_font(str(font(key).path), opts)
    s = ftsubset.Subsetter(opts)
    s.populate(text="".join(sorted(chars | {" "})))
    s.subset(f)
    buf = io.BytesIO()
    ftsubset.save_font(f, buf, opts)
    b64 = base64.b64encode(buf.getvalue()).decode()
    return f"@font-face{{font-family:{FAMILY[key]};src:url(data:font/woff;base64,{b64}) format('woff')}}"


# ------------------------------------------------------------------------------------------------ helpers
def esc(s) -> str:
    """XML-escape text and attribute values (every & becomes &amp;)"""
    return html.escape(str(s), quote=True)


def f2(v: float) -> str:
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def http_get(url: str, headers: dict | None = None, data: bytes | None = None, timeout: int = 30) -> bytes:
    req = urllib.request.Request(url, data=data, headers={"User-Agent": "profile-cards/1.0", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _hex6(c: str) -> str:
    return "#" + "".join(ch * 2 for ch in c[1:]) if len(c) == 4 else c


def mix(c1: str, c2: str, t: float) -> str:
    c1, c2 = _hex6(c1), _hex6(c2)
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02X}" for x, y in zip(a, b))


def luminance(c: str) -> float:
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (int(c[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast(a: str, b: str) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def readable_on(color: str, bg: str, need: float = 2.6) -> str:
    """darken very light brand colours until they read on a light background"""
    c, t = color, 0.0
    while contrast(c, bg) < need and t < 0.9:
        t += 0.06
        c = mix(color, "#000000", t)
    return c


def fmt_num(n: int) -> str:
    if n >= 10000:
        return f"{n / 1000:.0f}k"
    if n >= 1000:
        return f"{n / 1000:.1f}k".replace(".0k", "k")
    return str(n)


def fmt_day(d: dt.date, year: bool = True) -> str:
    return d.strftime("%b %-d, %Y" if year else "%b %-d") if os.name != "nt" else d.strftime("%b %d, %Y")


# ------------------------------------------------------------------------------------------------ icons
SI_VERSION = "16.39.0"
SI_LEGACY = {"linkedin": "10.4.0"}  # removed from simple-icons at LinkedIn's request; path kept from the last CC0 release
HABITREC_MARK = (
    '<g fill="none" stroke="{c}" stroke-width="2" stroke-linecap="round">'
    '<circle cx="12" cy="12" r="7.2"/><circle cx="12" cy="12" r="3.6"/>'
    '<path d="M12 1.5v4.2M12 18.3v4.2M1.5 12h4.2M18.3 12h4.2"/></g><circle cx="12" cy="12" r="1.5" fill="{c}"/>'
)


def refresh_icons():
    slugs = sorted({s for _, _, ring in STACK for s in ring} | set(ORBIT) | {t for p in PROJECTS for t in p["tech"]} | {"gmail", "linkedin"})
    meta = json.loads(http_get(f"https://cdn.jsdelivr.net/npm/simple-icons@{SI_VERSION}/data/simple-icons.json"))
    meta = meta if isinstance(meta, list) else meta.get("icons", [])
    by_title = {m["title"]: m for m in meta}
    out = {}
    for slug in slugs:
        ver = SI_LEGACY.get(slug, SI_VERSION)
        svg = http_get(f"https://cdn.jsdelivr.net/npm/simple-icons@{ver}/icons/{slug}.svg").decode()
        title = html.unescape(re.search(r"<title>(.*?)</title>", svg).group(1))
        path = re.search(r' d="([^"]+)"', svg).group(1)
        hexv = by_title.get(title, {}).get("hex") or {"linkedin": "0A66C2"}.get(slug, "A29C94")
        out[slug] = {"title": title, "hex": "#" + hexv.upper(), "path": path, "source": f"simple-icons@{ver}"}
    # own marks (not in simple-icons): vector where the brand has one, a cropped favicon otherwise
    out["ah"] = {"title": "Ali Akbar Hamid", "hex": "#F4F2EE", "source": "aliakbar.bizomatic.in/favicon.svg",
                 "svg": http_get(PROFILE["website"] + "/favicon.svg").decode().split(">", 1)[1].rsplit("</svg>", 1)[0],
                 "viewBox": "0 0 64 64"}
    out["habitrec"] = {"title": "Habitrec", "hex": "#5BC08A", "source": "habitrec.com logo, redrawn", "svg": HABITREC_MARK.replace("{c}", "#5BC08A"), "viewBox": "0 0 24 24"}
    png = Image.open(io.BytesIO(http_get("https://bizomatic.in/wp-content/uploads/2020/12/cropped-Bizomatic-Logo-Verticle-01-180x180.png"))).convert("RGBA")
    mark = png.crop((22, 6, 158, 124)).resize((96, 84), Image.LANCZOS)
    buf = io.BytesIO()
    mark.save(buf, "PNG", optimize=True)
    out["bizomatic"] = {"title": "Bizomatic", "hex": "#F5A623", "source": "bizomatic.in favicon, cropped", "png": base64.b64encode(buf.getvalue()).decode(), "ratio": 96 / 84}
    out["author"] = {"title": "Bizomatic Author", "hex": "#FF8A3D", "source": "drawn",
                     "svg": '<g fill="none" stroke="#FF8A3D" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round">'
                            '<path d="M12 6.5C9.8 4.9 6.6 4.4 3 4.9v13.4c3.6-.5 6.8 0 9 1.6 2.2-1.6 5.4-2.1 9-1.6V4.9c-3.6-.5-6.8 0-9 1.6Z"/>'
                            '<path d="M12 6.5v13.4"/></g>', "viewBox": "0 0 24 24"}
    out["resume"] = {"title": "Résumé", "hex": "#F3EEE6", "source": "drawn",
                     "svg": '<g fill="none" stroke="#F3EEE6" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round">'
                            '<path d="M6 2.8h8.2L19 7.6v13.6H6z"/><path d="M14 2.8v5h5M9 12.4h7M9 15.6h7M9 18.6h4.4"/></g>', "viewBox": "0 0 24 24"}
    ICONS_FILE.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    print(f"icons.json: {len(out)} icons")


ICONS: dict = json.loads(ICONS_FILE.read_text()) if ICONS_FILE.exists() else {}


def icon(slug: str, x: float, y: float, size: float, color: str | None = None, extra: str = "") -> str:
    """brand mark with its top-left at (x, y), size px square"""
    ic = ICONS.get(slug)
    if not ic:
        return ""
    if "path" in ic:
        return f'<path transform="translate({f2(x)} {f2(y)}) scale({f2(size / 24)})" d="{ic["path"]}" fill="{color or ic["hex"]}"{extra}/>'
    if "svg" in ic:
        vb = ic["viewBox"].split()
        return f'<svg x="{f2(x)}" y="{f2(y)}" width="{f2(size)}" height="{f2(size)}" viewBox="{ic["viewBox"]}"{extra}>{ic["svg"]}</svg>' if vb else ""
    if "png" in ic:
        h = size / ic.get("ratio", 1) if ic.get("ratio", 1) > 1 else size
        w = h * ic.get("ratio", 1)
        return f'<image x="{f2(x + (size - w) / 2)}" y="{f2(y + (size - h) / 2)}" width="{f2(w)}" height="{f2(h)}" href="data:image/png;base64,{ic["png"]}"{extra}/>'
    return ""


def brand(slug: str) -> str:
    return ICONS.get(slug, {}).get("hex", MUTED)


def title_of(slug: str) -> str:
    return ICONS.get(slug, {}).get("title", slug)


# ------------------------------------------------------------------------------------------------ card shell
REDUCED = "@media (prefers-reduced-motion:reduce){.mo{display:none}.st{display:inline}}"


class Card:
    """Collects the characters each font draws, then wraps the body in the shared card shell."""

    def __init__(self, name: str, w: int, h: int, title: str, desc: str, frame: bool = True):
        self.name, self.w, self.h, self.title, self.desc, self.frame = name, w, h, title, desc, frame
        self.chars = defaultdict(set)
        self.sample = False

    def t(self, x, y, s, key="b5", size=16, fill=TEXT, anchor="start", cls="", attrs="", ls=0.0) -> str:
        s = str(s)
        self.chars[key].update(s)
        a = f' text-anchor="{anchor}"' if anchor != "start" else ""
        c = f' class="{cls}"' if cls else ""
        l = f' letter-spacing="{f2(ls)}"' if ls else ""
        return f'<text x="{f2(x)}" y="{f2(y)}" font-family="{FAMILY[key]}" font-size="{f2(size)}" fill="{fill}"{a}{c}{l}{attrs}>{esc(s)}</text>'

    def heading(self, x, y, kicker, title, accent=TANGERINE) -> str:
        return self.t(x, y, kicker, "mono", 13, accent, ls=0.6) + self.t(x, y + 34, title, "b7", 30, TEXT, ls=-0.6)

    def sample_tag(self, x, y, anchor="end") -> str:
        if not self.sample:
            return ""
        label = "SAMPLE DATA"
        wd = tw(label, "mono", 11, 0.8) + 20
        x0 = x - wd if anchor == "end" else x
        return (f'<rect x="{f2(x0)}" y="{f2(y - 15)}" width="{f2(wd)}" height="22" rx="11" fill="none" stroke="{BLUSH}" stroke-dasharray="3 3"/>'
                + self.t(x0 + wd / 2, y, label, "mono", 11, BLUSH, "middle", ls=0.8))

    def render(self, build, css: str = "") -> str:
        """build(static: bool, p: str) -> body markup; p prefixes ids so both copies can live in one file"""
        if STATIC:
            body = build(True, "s")
        else:
            body = f'<g class="mo">{build(False, "a")}</g><g class="st">{build(True, "s")}</g>'
        faces = "".join(font_face(k, v) for k, v in sorted(self.chars.items()) if v)
        base = (f"text{{font-kerning:none;font-feature-settings:'kern' 0,'liga' 0;white-space:pre}}"
                f".st{{display:none}}{REDUCED}")
        style = faces + base + ("" if STATIC else css)
        frame = ""
        clip = ""
        if self.frame:
            clip = f'<clipPath id="cardclip"><rect width="{self.w}" height="{self.h}" rx="18"/></clipPath>'
            frame = f'<rect x="0.5" y="0.5" width="{self.w - 1}" height="{self.h - 1}" rx="18" fill="{BG}" stroke="{BORDER}"/>'
            body = f'<g clip-path="url(#cardclip)">{body}</g>'
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" viewBox="0 0 {self.w} {self.h}" '
                f'role="img" aria-labelledby="title desc" fill="none">'
                f'<title id="title">{esc(self.title)}</title><desc id="desc">{esc(self.desc)}</desc>'
                f"<style>{style}</style><defs>{clip}</defs>{frame}{body}</svg>")


def kf(name: str, frames: dict) -> str:
    """@keyframes from {percent: 'css;...'}"""
    return f"@keyframes {name}{{" + "".join(f"{f2(p)}%{{{v}}}" for p, v in sorted(frames.items())) + "}"


# ------------------------------------------------------------------------------------------------ data
GQL = "https://api.github.com/graphql"
QUERY = """
query($login:String!, $after:String) {
  user(login:$login) {
    id createdAt followers { totalCount } avatarUrl(size: 460)
    contributionsCollection {
      totalCommitContributions restrictedContributionsCount totalPullRequestContributions totalIssueContributions
      contributionCalendar { totalContributions weeks { contributionDays { date contributionCount } } }
    }
    repositoriesContributedTo(contributionTypes:[COMMIT, PULL_REQUEST, ISSUE, REPOSITORY]) { totalCount }
    pullRequests { totalCount }
    issues { totalCount }
    repositories(first:100, after:$after, ownerAffiliations:OWNER, isFork:false) {
      totalCount pageInfo { hasNextPage endCursor }
      nodes { name stargazerCount languages(first:12, orderBy:{field:SIZE, direction:DESC}) { edges { size node { name color } } } }
    }
  }
}"""
HISTORY = """
query($login:String!, $id:ID!, $since:GitTimestamp!, $repo:String!, $after:String) {
  repository(owner:$login, name:$repo) { defaultBranchRef { target { ... on Commit {
    history(first:100, after:$after, since:$since, author:{id:$id}) { pageInfo { hasNextPage endCursor } nodes { committedDate } }
  } } } }
}"""


def gql(token: str, query: str, variables: dict) -> dict:
    body = json.dumps({"query": query, "variables": variables}).encode()
    res = json.loads(http_get(GQL, {"Authorization": f"bearer {token}", "Content-Type": "application/json"}, body, 60))
    if res.get("errors"):
        raise RuntimeError(res["errors"][0].get("message"))
    return res["data"]


def calendar_from_days(days: list) -> dict:
    """days: [(date, count)] for the last year, oldest first (GitHub's calendar starts on a Sunday)"""
    return {"days": days, "total": sum(c for _, c in days)}


def commit_calendar(token: str, user_id: str, repos: list) -> dict:
    """Fallback when the profile hides private contributions: count my commits per day across the repos the token sees."""
    start = TODAY - dt.timedelta(days=364 + (TODAY.weekday() + 1) % 7)
    counts = defaultdict(int)
    for repo in repos:
        after = None
        while True:
            d = gql(token, HISTORY, {"login": USER, "id": user_id, "since": f"{start}T00:00:00Z", "repo": repo, "after": after})
            ref = (d.get("repository") or {}).get("defaultBranchRef")
            if not ref:
                break
            hist = ref["target"]["history"]
            for n in hist["nodes"]:
                counts[dt.date.fromisoformat(n["committedDate"][:10])] += 1
            if not hist["pageInfo"]["hasNextPage"]:
                break
            after = hist["pageInfo"]["endCursor"]
    days, d = [], start
    while d <= TODAY:
        days.append((d, counts.get(d, 0)))
        d += dt.timedelta(days=1)
    return calendar_from_days(days)


def fetch_github() -> dict:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not token or FORCE_SAMPLE:
        raise RuntimeError("no token")
    repos, stars, langs, colors, after = [], 0, defaultdict(int), {}, None
    while True:
        u = gql(token, QUERY, {"login": USER, "after": after})["user"]
        r = u["repositories"]
        for n in r["nodes"]:
            repos.append(n["name"])
            stars += n["stargazerCount"]
            for e in n["languages"]["edges"]:
                langs[e["node"]["name"]] += e["size"]
                colors[e["node"]["name"]] = e["node"]["color"]
        if not r["pageInfo"]["hasNextPage"]:
            break
        after = r["pageInfo"]["endCursor"]
    cc = u["contributionsCollection"]
    days = [(dt.date.fromisoformat(d["date"]), d["contributionCount"])
            for w in cc["contributionCalendar"]["weeks"] for d in w["contributionDays"]]
    cal, source = calendar_from_days(days), "calendar"
    commits = cc["totalCommitContributions"] + cc["restrictedContributionsCount"]
    if cal["total"] == 0 and repos:
        cal, source = commit_calendar(token, u["id"], repos), "commits"
        commits = cal["total"]
    created = dt.date.fromisoformat(u["createdAt"][:10])
    return {
        "calendar": cal, "calendar_source": source, "commits": commits,
        "prs": u["pullRequests"]["totalCount"], "issues": u["issues"]["totalCount"], "stars": stars,
        "followers": u["followers"]["totalCount"], "repos": r["totalCount"], "contributed": u["repositoriesContributedTo"]["totalCount"],
        "created": created, "years": (TODAY - created).days / 365.25, "languages": dict(langs), "lang_colors": colors, "avatar_url": u["avatarUrl"],
    }


def sample_github() -> dict:
    rnd = random.Random(7)
    start = TODAY - dt.timedelta(days=364 + (TODAY.weekday() + 1) % 7)
    days, d = [], start
    while d <= TODAY:
        busy = 0.55 + 0.45 * math.sin(d.toordinal() / 23)
        c = 0 if rnd.random() > 0.78 * busy + 0.12 else int(rnd.expovariate(0.32) * busy) + 1
        days.append((d, c if d.weekday() < 5 or rnd.random() < 0.35 else 0))
        d += dt.timedelta(days=1)
    cal = calendar_from_days(days)
    return {
        "calendar": cal, "calendar_source": "sample", "commits": cal["total"], "prs": 47, "issues": 12, "stars": 18,
        "followers": 24, "repos": 9, "contributed": 4, "created": dt.date(2024, 2, 27), "years": (TODAY - dt.date(2024, 2, 27)).days / 365.25,
        "languages": {"TypeScript": 9300000, "JavaScript": 700000, "CSS": 450000, "Shell": 160000, "HTML": 160000, "Python": 72000},
        "lang_colors": {**LANG_COLORS, "Shell": "#89e051"},
        "avatar_url": f"https://avatars.githubusercontent.com/{USER}?s=460",
    }


def fetch_achievements() -> list:
    """[(name, tier)] from the public achievements tab; a 404 there just means none are public yet"""
    try:
        page = http_get(f"https://github.com/{USER}?tab=achievements", {"Accept": "text/html", "User-Agent": "Mozilla/5.0"}).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return []
        raise
    found, order = {}, []
    parts = re.split(r'alt="Achievement: ', page)[1:]
    for part in parts:
        name = html.unescape(part.split('"', 1)[0])
        tier = re.search(r"achievement-tier-label[^>]*>\s*x(\d)\s*<", part[:3000])
        if name not in found:
            order.append(name)
            found[name] = int(tier.group(1)) if tier else 1
        elif tier:
            found[name] = max(found[name], int(tier.group(1)))
    return [(n, found[n]) for n in order]


def load_avatar(url: str):
    """the profile photo as a 440px square (a neutral placeholder if it can't be fetched)"""
    try:
        img = Image.open(io.BytesIO(http_get(url))).convert("RGB")
    except Exception:
        return Image.new("RGB", (440, 440), (40, 42, 46))
    side = min(img.size)
    return ImageOps.fit(img, (side, side)).resize((440, 440), Image.LANCZOS)


def stats_rank(d: dict) -> tuple:
    """github-readme-stats' rank model; grades below B are shown as B"""
    def exp_cdf(x):
        return 1 - 2 ** -x

    def log_cdf(x):
        return x / (1 + x)
    w = {"c": 2, "p": 3, "i": 1, "s": 4, "f": 1}
    score = (w["c"] * exp_cdf(d["commits"] / 250) + w["p"] * exp_cdf(d["prs"] / 50) + w["i"] * exp_cdf(d["issues"] / 25)
             + w["s"] * log_cdf(d["stars"] / 50) + w["f"] * log_cdf(d["followers"] / 10)) / sum(w.values())
    pct = (1 - score) * 100
    for limit, grade in [(1, "S"), (12.5, "A+"), (25, "A"), (37.5, "A-"), (50, "B+")]:
        if pct <= limit:
            return grade, pct
    return "B", pct


def calendar_stats(cal: dict) -> dict:
    days = cal["days"]
    longest = cur = 0
    best = (None, None)
    run_start = None
    for d, c in days:
        if c > 0:
            if cur == 0:
                run_start = d
            cur += 1
            if cur > longest:
                longest, best = cur, (run_start, d)
        else:
            cur = 0
    # current streak: ends today, or yesterday if today has nothing yet
    i = len(days) - 1
    if i >= 0 and days[i][1] == 0:
        i -= 1
    current, c_end = 0, days[i][0] if i >= 0 else TODAY
    while i >= 0 and days[i][1] > 0:
        current += 1
        i -= 1
    c_start = c_end - dt.timedelta(days=max(current - 1, 0))
    busiest = max(days, key=lambda x: x[1]) if days else (TODAY, 0)
    return {"total": cal["total"], "first": days[0][0] if days else TODAY, "last": days[-1][0] if days else TODAY,
            "current": current, "current_range": (c_start, c_end), "longest": longest, "longest_range": best, "busiest": busiest}


def unit(d: dict) -> str:
    """the calendar counts commits only when it was rebuilt from commit history"""
    return "commits" if d.get("calendar_source") == "commits" else "contributions"


def weekly(cal: dict, n: int = 52) -> list:
    days = cal["days"][-n * 7:]
    return [sum(c for _, c in days[i:i + 7]) for i in range(0, len(days), 7)][-n:]


def heat_level(c: int, mx: int) -> int:
    if c <= 0 or mx <= 0:
        return 0
    return min(5, max(1, math.ceil(c / mx * 5)))


# ================================================================================================ cards
GLYPHS = {
    "pin": '<path d="M12 21s-6.5-6.2-6.5-11a6.5 6.5 0 0 1 13 0c0 4.8-6.5 11-6.5 11Z"/><circle cx="12" cy="10" r="2.4"/>',
    "cap": '<path d="M2.5 9 12 4.5 21.5 9 12 13.5Z"/><path d="M6.5 11.2v4.4c1.6 1.6 3.4 2.4 5.5 2.4s3.9-.8 5.5-2.4v-4.4M21.5 9v5.2"/>',
    "spark": '<path d="M12 3.5c.6 4.1 2.4 6 6.5 6.6-4.1.6-5.9 2.4-6.5 6.5-.6-4.1-2.4-5.9-6.5-6.5 4.1-.6 5.9-2.5 6.5-6.6Z"/><path d="M19 15.5c.3 1.6 1 2.3 2.5 2.5-1.5.3-2.2 1-2.5 2.5-.3-1.5-1-2.2-2.5-2.5 1.5-.2 2.2-.9 2.5-2.5Z"/>',
    "calendar": '<rect x="3.5" y="5" width="17" height="15.5" rx="2.5"/><path d="M3.5 10h17M8 3v4M16 3v4"/>',
    "gauge": '<path d="M3.8 17.5a8.2 8.2 0 1 1 16.4 0"/><path d="M12 17.5l4.3-5.6"/><circle cx="12" cy="17.5" r="1.3"/>',
    "growth": '<path d="M3.5 20h17"/><path d="M5 15.8l4.6-4.6 3.6 3.1 6-6.6"/><path d="M15.2 7.7h4v4"/>',
    "users": '<circle cx="9" cy="8.6" r="3.2"/><path d="M3.4 19.2c.6-3.3 2.8-5.1 5.6-5.1s5 1.8 5.6 5.1"/><circle cx="16.9" cy="9.4" r="2.6"/><path d="M15.7 14.3c2.6-.2 4.4 1.3 5 4.4"/>',
    "repo": '<path d="M5.5 18.5V5a2 2 0 0 1 2-2h11v14.5h-11a2 2 0 0 0-2 2Zm0 0a2 2 0 0 0 2 2h11"/><path d="M9.5 3v7l1.8-1.3L13 10V3"/>',
    "target": '<circle cx="12" cy="12" r="7.2"/><circle cx="12" cy="12" r="3.6"/><circle cx="12" cy="12" r=".6"/><path d="M12 1.5v4.2M12 18.3v4.2M1.5 12h4.2M18.3 12h4.2"/>',
    "book": '<path d="M12 6.5C9.8 4.9 6.6 4.4 3 4.9v13.4c3.6-.5 6.8 0 9 1.6 2.2-1.6 5.4-2.1 9-1.6V4.9c-3.6-.5-6.8 0-9 1.6Z"/><path d="M12 6.5v13.4"/>',
    "cert": '<circle cx="12" cy="9.5" r="5.5"/><path d="M9.5 9.6l1.7 1.7 3.4-3.6"/><path d="M8.6 14l-1.6 7 5-2.6 5 2.6-1.6-7"/>',
    "atom": '<ellipse cx="12" cy="12" rx="9.5" ry="3.8"/><ellipse cx="12" cy="12" rx="9.5" ry="3.8" transform="rotate(60 12 12)"/><ellipse cx="12" cy="12" rx="9.5" ry="3.8" transform="rotate(120 12 12)"/><circle cx="12" cy="12" r="1.3"/>',
}


def glyph(name: str, x: float, y: float, size: float, color: str, sw: float = 1.7, extra: str = "") -> str:
    k = size / 24
    return (f'<g transform="translate({f2(x)} {f2(y)}) scale({f2(k)})" fill="none" stroke="{color}" stroke-width="{f2(sw / k)}" '
            f'stroke-linecap="round" stroke-linejoin="round"{extra}>{GLYPHS[name]}</g>')


def discrete(attr: str, events: list, total: float, begin: str = "0s") -> str:
    """SMIL discrete animation from [(time_s, value)] (first event at t=0)"""
    ev = sorted(events)
    times, vals = [], []
    for t, v in ev:
        kt = round(t / total, 5)
        if times and kt <= times[-1]:
            vals[-1] = v
            continue
        times.append(kt)
        vals.append(v)
    return (f'<animate attributeName="{attr}" dur="{f2(total)}s" begin="{begin}" repeatCount="indefinite" calcMode="discrete" '
            f'keyTimes="{";".join(f2(t) if t else "0" for t in times)}" values="{";".join(f2(v) for v in vals)}"/>')


def typewriter(c: Card, p: str, x: float, y: float, lines: list, key: str, size: float, color: str, cur_color: str,
               static: bool, each: float = 4.0, cps: float = 0.065, loop: bool = True) -> str:
    """mono-font typewriter: each line is typed, held, deleted; a block cursor follows. SMIL-only."""
    cw = tw("M", key, size)
    ch = size * 1.18
    cur_y = y - size * 0.86
    if static:
        s = lines[0]
        return c.t(x, y, s, key, size, color) + f'<rect x="{f2(x + len(s) * cw + 2)}" y="{f2(cur_y)}" width="{f2(cw * .62)}" height="{f2(ch)}" rx="1.5" fill="{cur_color}"/>'
    total = each * len(lines)
    out, cursor = [], [(0, x + 2)]
    for i, s in enumerate(lines):
        n, t0 = len(s), i * each
        t_del = t0 + each - 0.35 - n * 0.022
        ev = [(0, 0)] if i else []
        ev += [(t0, 0)] + [(t0 + k * cps, k * cw) for k in range(1, n + 1)]
        ev += [(t_del + k * 0.022, (n - k) * cw) for k in range(1, n + 1)]
        if i == 0 and not loop:
            ev = [(0, 0)] + [(k * cps, k * cw) for k in range(1, n + 1)]
        cursor += [(t, x + 2 + v) for t, v in ev if t > 0 or i == 0]
        cid = f"{p}tw{c.name}{i}"
        out.append(f'<clipPath id="{cid}"><rect x="{f2(x - 2)}" y="{f2(y - size)}" height="{f2(size * 1.5)}" width="0">'
                   f'{discrete("width", [(t, w + (2 if w else 0)) for t, w in ev], total)}</rect></clipPath>')
        out.append(c.t(x, y, s, key, size, color, attrs=f' clip-path="url(#{cid})"'))
    out.append(f'<rect class="blink" x="{f2(x + 2)}" y="{f2(cur_y)}" width="{f2(cw * .62)}" height="{f2(ch)}" rx="1.5" fill="{cur_color}">'
               f'{discrete("x", cursor, total)}</rect>')
    return "".join(out)


BLINK = "@keyframes blink{0%,49%{opacity:1}50%,100%{opacity:0}}.mo .blink{animation:blink 1s steps(1) infinite}"

# entrance and idle motion shared by the cards; scoped to the animated copy (.mo) so the reduced-motion copy stays still
BASE_CSS = (
    "@keyframes rise{from{opacity:0;transform:translateY(16px)}}.mo .rise{animation:rise .9s cubic-bezier(.16,1,.3,1) both}"
    "@keyframes fade{from{opacity:0}}.mo .fade{animation:fade 1s ease both}"
    "@keyframes pop{from{opacity:0;transform:scale(.3)}}"
    ".mo .pop{transform-box:fill-box;transform-origin:center;animation:pop .7s cubic-bezier(.34,1.56,.64,1) both}"
    "@keyframes breathe{50%{opacity:.35}}.mo .breathe{animation:breathe 2.4s ease-in-out infinite}"
    "@keyframes grow{from{transform:scaleX(0)}}"
    ".mo .grow{transform-box:fill-box;transform-origin:left;animation:grow 1.3s cubic-bezier(.16,1,.3,1) both}"
    "@keyframes shine{0%,55%{transform:translateX(-120%)}85%,100%{transform:translateX(220%)}}.mo .shine{animation:shine 6s ease-in-out infinite}"
    + BLINK
)


def shade(c: str, f: float) -> str:
    """f < 1 darkens, f > 1 lightens toward white"""
    c = _hex6(c)
    v = [int(c[i:i + 2], 16) for i in (1, 3, 5)]
    v = [min(255, int(x * f)) if f <= 1 else int(x + (255 - x) * (f - 1)) for x in v]
    return "#" + "".join(f"{x:02X}" for x in v)


def lum(c: str) -> float:
    """perceived lightness 0..1 (plain sRGB weights)"""
    c = _hex6(c)
    r, g, b = (int(c[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return .2126 * r + .7152 * g + .0722 * b


def poly(pts) -> str:
    return "M" + "L".join(f"{f2(x)} {f2(y)}" for x, y in pts) + "Z"


def dl(t: float) -> str:
    return f' style="animation-delay:{f2(t)}s"'


def md(d) -> str:
    return d.strftime("%b %d") if d else "—"


def chip_icon(slug: str, x: float, y: float, size: float) -> str:
    """brand mark that stays visible on a dark chip (near-black marks are drawn in the text colour)"""
    ic = ICONS.get(slug, {})
    dark = "path" in ic and lum(ic.get("hex", "#888888")) < .18
    return icon(slug, x, y, size, TEXT if dark else None)


def jpeg_b64(img, size: int, quality: int = 86) -> str:
    buf = io.BytesIO()
    img.resize((size, size), Image.LANCZOS).save(buf, "JPEG", quality=quality, optimize=True, progressive=True)
    return base64.b64encode(buf.getvalue()).decode()


def shell(c: Card, p: str, title: str = "", sub: str = "") -> str:
    """soft top glow, the title at the top left and a small caps label at the top right"""
    o = (f'<defs><linearGradient id="{p}tg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity=".045"/>'
         f'<stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient></defs>'
         f'<rect x="1" y="1" width="{c.w - 2}" height="80" rx="18" fill="url(#{p}tg)" opacity=".5"/>')
    if title:
        o += c.t(32, 48, title, "b7", 21, TEXT, cls="fade")
    if sub:
        o += c.t(c.w - 32, 47, sub, "mono", 11.5, DIM, "end", cls="fade", ls=1)
    return o


def sample_note(c: Card, y: float = 0) -> str:
    if not c.sample:
        return ""
    return c.t(c.w - 32, y or c.h - 12, "sample data · the GitHub Action fills in the real numbers", "mono", 9, BLUSH, "end")


# ------------------------------------------------------------------------------------------------ 1 header
def card_header(d: dict) -> str:
    H = 560
    c = Card("header", W, H, f"{PROFILE['name']} on GitHub",
             "Photo that assembles itself from pixel tiles, ringed by a year of weekly activity and orbiting tools; name, roles and headline stats.")
    c.sample = d["sample"]
    img = d["avatar"]
    photo = jpeg_b64(img, 440)
    CX, CY, R, LOOP, N = 300, 288, 150, 14, 24
    cell = 2 * R / N
    small = img.resize((N, N), Image.BOX)
    rnd = random.Random(9)
    tiles = []
    for j in range(N):
        for i in range(N):
            x, y = CX - R + i * cell, CY - R + j * cell
            dc = math.hypot(x + cell / 2 - CX, y + cell / 2 - CY)
            if dc > R - 1:
                continue
            rgb = small.getpixel((i, j))
            ang = math.atan2(y - CY, x - CX) + rnd.uniform(-.6, .6)
            dist = rnd.uniform(160, 420)
            tiles.append(f'<rect class="px" x="{f2(x + .7)}" y="{f2(y + .7)}" width="{f2(cell - 1.4)}" height="{f2(cell - 1.4)}" rx="2" '
                         f'fill="#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}" style="--dx:{dist * math.cos(ang):.0f}px;--dy:{dist * math.sin(ang):.0f}px;'
                         f'--r:{rnd.uniform(-220, 220):.0f}deg;animation-delay:{f2(dc / R * .7 + rnd.uniform(0, .25))}s"/>')
    weeks = weekly(d["calendar"], 52)
    wmax = max(weeks) if weeks and max(weeks) else 1
    RO, X0 = R + 82, 610
    name_size = 70
    while tw(PROFILE["name"], "b8", name_size, -2.5) > W - 60 - X0 and name_size > 40:
        name_size -= 2
    stats = [(d["followers"], "followers"), (d["stars"], "stars"), (d["repos"], "repositories"), (d["calendar"]["total"], f"{unit(d)} / yr")]

    def build(static, p):
        o = [f'<defs><clipPath id="{p}pc"><circle cx="{CX}" cy="{CY}" r="{R}"/></clipPath>'
             f'<linearGradient id="{p}ring" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{TANGERINE}"/>'
             f'<stop offset=".5" stop-color="{BUTTER}"/><stop offset="1" stop-color="{SAGE}"/></linearGradient>'
             f'<radialGradient id="{p}glow"><stop offset="0" stop-color="{TANGERINE}" stop-opacity=".28"/>'
             f'<stop offset="1" stop-color="{TANGERINE}" stop-opacity="0"/></radialGradient>'
             f'<linearGradient id="{p}scan" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity="0"/>'
             f'<stop offset=".9" stop-color="{BUTTER}" stop-opacity=".25"/><stop offset="1" stop-color="#fff" stop-opacity=".8"/></linearGradient></defs>',
             shell(c, p),
             f'<circle cx="{CX}" cy="{CY}" r="{R + 120}" fill="url(#{p}glow)"/>']
        # orbit: a dashed track of tools; the ring turns slowly while each tool stays upright
        orb = [f'<circle cx="{CX}" cy="{CY}" r="{RO}" stroke="{BORDER}" stroke-dasharray="2 7"/>']
        for k, slug in enumerate(ORBIT):
            a = math.radians(-90 + k * 360 / len(ORBIT) + 22)
            x, y = CX + RO * math.cos(a), CY + RO * math.sin(a)
            upright = "" if static else '<animateTransform attributeName="transform" type="rotate" from="0" to="-360" dur="60s" repeatCount="indefinite"/>'
            orb.append(f'<g transform="translate({f2(x)} {f2(y)})"><g>{upright}<circle r="23" fill="{BG2}" stroke="{BORDER}"/>'
                       f'{chip_icon(slug, -11, -11, 22)}</g></g>')
        turn = "" if static else f'<animateTransform attributeName="transform" type="rotate" from="0 {CX} {CY}" to="360 {CX} {CY}" dur="60s" repeatCount="indefinite"/>'
        o.append("<g>" + turn + "".join(orb) + "</g>")
        # halo: one bar per week of the last year, longer and warmer for busier weeks
        for k, v in enumerate(weeks):
            lvl = 0 if v == 0 else min(5, 1 + int(v / wmax * 4.999))
            fill = HEAT[lvl] if lvl else "#2A2D32"
            o.append(f'<g transform="rotate({f2(-90 + k * 360 / len(weeks))} {CX} {CY})"><rect class="bar" x="{CX + R + 20}" y="{CY - 4}" '
                     f'width="{f2(8 + 30 * v / wmax)}" height="8" rx="3" fill="{fill}"{dl(.6 + k * .02)}/></g>')
        o.append(f'<circle cx="{CX}" cy="{CY}" r="{R}" fill="{BG2}"/>')
        image = (f'<image href="data:image/jpeg;base64,{photo}" x="{CX - R}" y="{CY - R}" width="{2 * R}" height="{2 * R}" '
                 f'clip-path="url(#{p}pc)" preserveAspectRatio="xMidYMid slice"/>')
        if static:
            o.append(image)
        else:
            o.append(f'<g class="photo">{image}<g clip-path="url(#{p}pc)"><rect class="scan" x="{CX - R}" y="{CY - R - 60}" '
                     f'width="{2 * R}" height="60" fill="url(#{p}scan)"/></g></g>')
            o.append("".join(tiles))
        circ = 2 * math.pi * (R + 7)
        o.append(f'<circle cx="{CX}" cy="{CY}" r="{R + 7}" stroke="url(#{p}ring)" stroke-width="4" class="ringspin" '
                 f'stroke-dasharray="{circ * .78:.0f} {circ * .22:.0f}" stroke-linecap="round"/>')
        sx, sy = round(CX + R * .72), round(CY + R * .72)
        o.append(f'<g class="pop"{dl(1.4)}><circle cx="{sx}" cy="{sy}" r="26" fill="{BG2}" stroke="{BG}" stroke-width="4"/>'
                 f'<circle cx="{sx}" cy="{sy}" r="12" stroke="{TANGERINE}" stroke-width="3"/>'
                 f'<circle cx="{sx}" cy="{sy}" r="4" fill="{TANGERINE}" class="breathe"/></g>')
        # right column
        x = X0
        w1 = tw("~/github ", "mono", 15)
        o.append('<g class="rise">' + c.t(x, 132, "~/github ", "mono", 15, MUTED) + c.t(x + w1, 132, "$", "mono", 15, SAGE)
                 + c.t(x + w1 + tw("$ ", "mono", 15), 132, "whoami", "mono", 15, MUTED) + "</g>")
        o.append(c.t(x - 3, 212, PROFILE["name"], "b8", name_size, TEXT, cls="rise", attrs=dl(.15), ls=-2.5))
        o.append(typewriter(c, p, x, 262, PROFILE["roles"], "mono", 22, BUTTER, TANGERINE, static, each=3.5))
        for k, (g, line, col) in enumerate([("pin", PROFILE["location"], TANGERINE), ("cap", PROFILE["college"], BUTTER),
                                            ("spark", PROFILE["learning"], SAGE)]):
            y = 322 + k * 34
            o.append(f'<g class="rise"{dl(.4 + k * .08)}>' + glyph(g, x, y - 16, 20, col, 1.8) + c.t(x + 30, y, line, "b5", 17, MUTED) + "</g>")
        o.append(f'<rect x="{x}" y="420" width="{W - 60 - x}" height="1" fill="{BORDER}"/>')
        for k, (v, lab) in enumerate(stats):
            o.append(f'<g class="rise"{dl(.7 + k * .08)}>' + c.t(x, 472, f"{v:,}", "b8", 34, TEXT, ls=-1) + c.t(x, 496, lab, "mono", 12, DIM) + "</g>")
            x += max(tw(f"{v:,}", "b8", 34, -1), tw(lab, "mono", 12)) + 44
        o.append(sample_note(c, H - 22))
        return "".join(o)

    css = (BASE_CSS
           + "@keyframes bar{from{transform:scaleX(0)}}"
             ".mo .bar{transform-box:fill-box;transform-origin:left center;animation:bar 1s cubic-bezier(.34,1.56,.64,1) both}"
           + f".mo .px{{opacity:0;transform-box:fill-box;transform-origin:center;animation:px {LOOP}s cubic-bezier(.2,.8,.2,1) infinite}}"
             "@keyframes px{0%{opacity:0;transform:translate(var(--dx),var(--dy)) rotate(var(--r)) scale(.2)}3%{opacity:1}"
             "17%{opacity:1;transform:none}27%{opacity:1;transform:none}33%,84%{opacity:0;transform:none}88%{opacity:1;transform:none}"
             "92%{opacity:1;transform:scale(1.15)}100%{opacity:0;transform:translate(var(--dx),var(--dy)) rotate(var(--r)) scale(.2)}}"
           + f".mo .photo{{animation:photo {LOOP}s ease infinite}}@keyframes photo{{0%,22%{{opacity:0}}31%,85%{{opacity:1}}89%,100%{{opacity:0}}}}"
           + f".mo .scan{{animation:scan {LOOP}s linear infinite}}@keyframes scan{{0%,33%{{transform:translateY(0);opacity:0}}34%{{opacity:1}}"
             f"50%{{transform:translateY({2 * R + 60}px);opacity:1}}51%,100%{{opacity:0}}}}"
           + f".mo .ringspin{{transform-box:view-box;transform-origin:{CX}px {CY}px;animation:rs 9s linear infinite}}@keyframes rs{{to{{transform:rotate(360deg)}}}}")
    return c.render(build, css)


# ------------------------------------------------------------------------------------------------ 2 about (chat)
def card_about(d: dict) -> str:
    mini = jpeg_b64(d["avatar"], 96, 84)
    LOOP = 22.0
    layout, y, t = [], 112, .6
    for side, text in CHAT:
        lines = wrap(text, "b5", 17, 640)
        bw = max(tw(s, "b5", 17) for s in lines) + 36
        bh = 22 * len(lines) + 22
        out = side == "a"
        layout.append((out, lines, W - 40 - bw if out else 40, y, bw, bh, t))
        y += bh + 14
        t += 1.1 + len(text) * .025
    H = max(600, y + 4)
    c = Card("about", W, H, "About me, as a chat", " ".join(s for _, s in CHAT))

    def build(static, p):
        o = [shell(c, p),
             f'<rect x="0" y="0" width="{W}" height="77" fill="{BG2}"/><rect x="0" y="77" width="{W}" height="1" fill="{BORDER}"/>',
             f'<defs><clipPath id="{p}av"><circle cx="58" cy="39" r="22"/></clipPath></defs>'
             f'<image href="data:image/jpeg;base64,{mini}" x="36" y="17" width="44" height="44" clip-path="url(#{p}av)"/>',
             f'<circle cx="76" cy="56" r="6" fill="{SAGE}" stroke="{BG2}" stroke-width="3"/>',
             c.t(96, 36, PROFILE["name"], "b7", 18, TEXT),
             c.t(96, 57, "online · usually replies in a commit", "mono", 12, SAGE),
             c.t(W - 32, 45, "ABOUT ME", "mono", 12, DIM, "end")]
        for k, (out, lines, bx, by, bw, bh, _) in enumerate(layout):
            fill, ink = (TANGERINE, INK) if out else (BG2, TEXT)
            tail = (f'<path d="M{f2(bx + bw - 14)} {f2(by + bh - 2)}l16 6l-6 -14z" fill="{fill}"/>' if out
                    else f'<path d="M{f2(bx + 14)} {f2(by + bh - 2)}l-16 6l6 -14z" fill="{fill}"/>')
            txt = "".join(c.t(bx + 18, by + 27 + i * 22, s, "b5", 17, ink) for i, s in enumerate(lines))
            o.append(f'<g class="m{k}"><rect x="{f2(bx)}" y="{f2(by)}" width="{f2(bw)}" height="{f2(bh)}" rx="20" fill="{fill}"/>{tail}{txt}</g>')
            if not static:  # typing indicator in the same spot, just before the bubble lands
                dots = "".join(f'<circle cx="{f2((W - 96 if out else 72) + i * 14)}" cy="{f2(by + 20)}" r="4" fill="{INK if out else MUTED}" '
                               f'class="dj"{dl(i * .15)}/>' for i in range(3))
                o.append(f'<g class="d{k}"><rect x="{W - 120 if out else 48}" y="{f2(by)}" width="72" height="40" rx="20" fill="{fill}"/>{dots}</g>')
        return "".join(o)

    css = [BASE_CSS, "@keyframes dj{50%{transform:translateY(-5px);opacity:.4}}.mo .dj{animation:dj .9s ease-in-out infinite}"]
    for k, (out, lines, bx, by, bw, bh, t) in enumerate(layout):
        pd, ps = max(0.0, (t - .9) / LOOP * 100), t / LOOP * 100
        side = "right" if out else "left"
        css.append(f".mo .d{k}{{opacity:0;animation:d{k} {LOOP}s infinite}}"
                   f"@keyframes d{k}{{0%,{f2(pd)}%{{opacity:0}}{f2(pd + .5)}%,{f2(ps - .3)}%{{opacity:1}}{f2(ps)}%,100%{{opacity:0}}}}")
        css.append(f".mo .m{k}{{opacity:0;transform-box:fill-box;transform-origin:{side} bottom;animation:m{k} {LOOP}s cubic-bezier(.34,1.56,.64,1) infinite}}"
                   f"@keyframes m{k}{{0%,{f2(ps)}%{{opacity:0;transform:scale(.6) translateY(10px)}}{f2(ps + 2.5)}%,93%{{opacity:1;transform:none}}"
                   f"97%,100%{{opacity:0;transform:none}}}}")
    return c.render(build, "".join(css))


# ------------------------------------------------------------------------------------------------ 3 tech stack
def card_stack(d: dict) -> str:
    H = 720
    total = sum(len(r) for _, _, r in STACK)
    c = Card("stack", W, H, "Tech stack", "; ".join(f"{t}: " + ", ".join(title_of(s) for s in ring) for t, _, ring in STACK))
    CXs, RX, RY, STEPS = 640, 520, 38, 36

    def ball(p, slug):
        col = brand(slug)
        if lum(col) > .62:  # very light brand colours would vanish on the light ball
            col = shade(col, .62)
        return (f'<g id="{p}i-{slug}"><ellipse cy="36" rx="24" ry="5" fill="#000" opacity=".45"/><circle r="32" fill="url(#{p}ball)"/>'
                + icon(slug, -16, -16, 32, col)
                + f'<circle r="32" fill="url(#{p}rim)"/><ellipse cx="-11" cy="-16" rx="13" ry="7" fill="#fff" opacity=".75" transform="rotate(-30 -11 -16)"/>'
                  f'<circle cx="12" cy="-20" r="2.2" fill="#fff" opacity=".8"/></g>')

    def build(static, p):
        defs = [f'<radialGradient id="{p}ball" cx=".38" cy=".32" r=".75"><stop offset="0" stop-color="#FFFFFF"/><stop offset=".55" stop-color="#F4EFE6"/>'
                f'<stop offset=".85" stop-color="#D9D1C4"/><stop offset="1" stop-color="#B7AD9E"/></radialGradient>'
                f'<radialGradient id="{p}rim" cx=".5" cy=".5" r=".5"><stop offset=".78" stop-color="#000" stop-opacity="0"/>'
                f'<stop offset="1" stop-color="#5A5145" stop-opacity=".35"/></radialGradient>']
        defs += [ball(p, s) for s in sorted({s for _, _, r in STACK for s in r})]
        back, mid, front = [], [], []
        for ri, (label, accent, items) in enumerate(STACK):
            cy = 200 + ri * 185
            dur, dirn, n = 30 + ri * 6, (1 if ri % 2 == 0 else -1), len(items)
            defs.append(f'<clipPath id="{p}cb{ri}"><rect x="0" y="{cy - 110}" width="{W}" height="110"/></clipPath>'
                        f'<clipPath id="{p}cf{ri}"><rect x="0" y="{cy}" width="{W}" height="110"/></clipPath>')
            mid.append(f'<ellipse cx="{CXs}" cy="{cy}" rx="{RX}" ry="{RY}" stroke="{accent}" stroke-opacity=".35" stroke-dasharray="3 6"/>'
                       f'<ellipse cx="{CXs}" cy="{cy + 2}" rx="90" ry="10" fill="{accent}" opacity=".18"/>'
                       + c.t(CXs, cy - 74, label, "mono", 12, accent, "middle", ls=1.6))
            for k, slug in enumerate(items):
                pts = []
                for j in range(STEPS + 1):
                    a = 2 * math.pi * (dirn * j / STEPS + k / n)
                    dpt = (math.cos(a) + 1) / 2
                    pts.append((CXs + RX * math.sin(a), cy + RY * math.cos(a), .62 + .5 * dpt, .6 + .4 * dpt))
                use = f'<use href="#{p}i-{slug}"/>'
                if static:  # frozen at the first frame, painted back to front
                    x, y, s, op = pts[0]
                    node = f'<g transform="translate({f2(x)} {f2(y)}) scale({f2(s)})" opacity="{f2(op)}">{use}</g>'
                    (front if y >= cy else back).append((y, node))
                    continue
                common = f'dur="{dur}s" repeatCount="indefinite"'
                tr = ";".join(f2(x) + " " + f2(y) for x, y, _, _ in pts)
                sc = ";".join(f2(s) for _, _, s, _ in pts)
                op = ";".join(f2(o_) for _, _, _, o_ in pts)
                node = (f'<g><animateTransform attributeName="transform" type="translate" values="{tr}" {common}/>'
                        f'<g><animateTransform attributeName="transform" type="scale" values="{sc}" {common}/>'
                        f'<animate attributeName="opacity" values="{op}" {common}/>{use}</g></g>')
                back.append((0, f'<g clip-path="url(#{p}cb{ri})">{node}</g>'))
                front.append((0, f'<g clip-path="url(#{p}cf{ri})">{node}</g>'))
        back.sort(key=lambda it: it[0])
        front.sort(key=lambda it: it[0])
        return ("<defs>" + "".join(defs) + "</defs>" + shell(c, p, "Tech Stack", f"{total} TOOLS · ALWAYS SPINNING")
                + f'<g class="fade"{dl(.2)}>' + "".join(nd for _, nd in back) + "".join(mid) + "".join(nd for _, nd in front) + "</g>")

    return c.render(build, BASE_CSS)


# ------------------------------------------------------------------------------------------------ 4a stats
def iso_bar(x, y, w, dpt, h, col) -> str:
    """isometric prism standing on (x, y): left, right and top faces"""
    a = [(x, y), (x + w, y + w * .5), (x + w, y + w * .5 - h), (x, y - h)]
    b = [(x + w, y + w * .5), (x + w + dpt, y + w * .5 - dpt * .5), (x + w + dpt, y + w * .5 - dpt * .5 - h), (x + w, y + w * .5 - h)]
    t = [(x, y - h), (x + w, y + w * .5 - h), (x + w + dpt, y + w * .5 - dpt * .5 - h), (x + dpt, y - dpt * .5 - h)]
    return (f'<path d="{poly(a)}" fill="{shade(col, .62)}"/><path d="{poly(b)}" fill="{shade(col, .42)}"/>'
            f'<path d="{poly(t)}" fill="{shade(col, 1.15)}"/>')


def card_stats(d: dict) -> str:
    H = 380
    first = PROFILE["name"].split()[0]
    grade, _ = stats_rank(d)
    rows = [("Stars", d["stars"], BUTTER), ("Commits", d["commits"], TANGERINE), ("PRs", d["prs"], SAGE),
            ("Issues", d["issues"], BLUSH), ("Contrib.", d["contributed"], "#C9B8FF")]
    c = Card("stats", HALF, H, "GitHub stats", ", ".join(f"{n}: {v:,}" for n, v, _ in rows) + f". GitHub rank {grade}.")
    c.sample = d["sample"]
    mxl = max(math.log10(v + 1) for _, v, _ in rows) or 1
    base, gx, gy, r = 312, 500, 196, 66

    def build(static, p):
        o = [shell(c, p, f"{first}’s GitHub Stats"),
             f'<path d="{poly([(34, base + 4), (364, base + 4), (404, base - 16), (74, base - 16)])}" fill="{BG2}"/>']
        for k, (lab, v, col) in enumerate(rows):
            x = 44 + k * 66
            h = 26 + 150 * math.log10(v + 1) / mxl
            o.append(f'<g class="bar3"{dl(.25 + k * .1)}>{iso_bar(x, base, 30, 22, h, col)}</g>'
                     + c.t(x + 26, base - h - 20, f"{v:,}", "b8", 17, TEXT, "middle", cls="pop", attrs=dl(.9 + k * .1))
                     + c.t(x + 26, base + 40, lab, "mono", 11, MUTED, "middle"))
        o.append(f'<defs><linearGradient id="{p}cg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{shade(BUTTER, 1.3)}"/>'
                 f'<stop offset=".5" stop-color="{BUTTER}"/><stop offset="1" stop-color="{shade(TANGERINE, .8)}"/></linearGradient>'
                 f'<radialGradient id="{p}cg2" cx=".35" cy=".3" r=".8"><stop offset="0" stop-color="#fff" stop-opacity=".55"/>'
                 f'<stop offset=".6" stop-color="#fff" stop-opacity="0"/></radialGradient></defs>'
                 f'<ellipse cx="{gx}" cy="{gy + 92}" rx="58" ry="10" fill="#000" opacity=".45" class="shadow"/>'
                 f'<g class="coin"><circle cx="{gx}" cy="{gy}" r="{r}" fill="url(#{p}cg)"/>'
                 f'<circle cx="{gx}" cy="{gy}" r="{r - 9}" stroke="{shade(BUTTER, .6)}" stroke-width="2"/>'
                 f'<circle cx="{gx}" cy="{gy}" r="{r - 9}" fill="url(#{p}cg2)"/>'
                 + c.t(gx, gy + 17, grade, "b8", 48, INK, "middle") + "</g>"
                 + c.t(gx, gy + 124, "GITHUB RANK", "mono", 11, DIM, "middle", ls=1.5))
        o.append(sample_note(c))
        return "".join(o)

    css = (BASE_CSS
           + "@keyframes b3{from{transform:scaleY(0)}}"
             ".mo .bar3{transform-box:fill-box;transform-origin:bottom;animation:b3 1.2s cubic-bezier(.34,1.4,.64,1) both}"
           + f".mo .coin{{transform-box:view-box;transform-origin:{gx}px {gy}px;"
             "animation:coinin 1s .3s cubic-bezier(.34,1.56,.64,1) both,flip 6s 1.5s ease-in-out infinite}"
             "@keyframes coinin{from{transform:scale(0)}}@keyframes flip{0%,70%,100%{transform:scaleX(1)}80%{transform:scaleX(.06)}90%{transform:scaleX(1)}}"
             ".mo .shadow{transform-box:fill-box;transform-origin:center;animation:sh 6s 1.5s ease-in-out infinite}"
             "@keyframes sh{0%,70%,100%{transform:scaleX(1)}80%{transform:scaleX(.3)}90%{transform:scaleX(1)}}")
    return c.render(build, css)


# ------------------------------------------------------------------------------------------------ 4b languages
def card_languages(d: dict) -> str:
    H = 380
    items = sorted(d["languages"].items(), key=lambda kv: -kv[1])
    total = sum(v for _, v in items) or 1
    colors = d.get("lang_colors", {})
    count = len(items)
    if len(items) > 7:
        items = items[:6] + [("Other", sum(v for _, v in items[6:]))]
    langs = [(n, v, colors.get(n) or ("#6F6A64" if n == "Other" else "#8B8B8B")) for n, v in items]
    c = Card("languages", HALF, H, "Most used languages", ", ".join(f"{n} {100 * v / total:.1f}%" for n, v, _ in langs))
    c.sample = d["sample"] or d["languages_sample"]
    cx, cy, rx, ry, th, kin = 180, 220, 140, 70, 26, .52

    def arc_pts(rr_x, rr_y, a0, a1, steps):
        return [(cx + rr_x * math.cos(a0 + (a1 - a0) * i / steps), cy + rr_y * math.sin(a0 + (a1 - a0) * i / steps)) for i in range(steps + 1)]

    def build(static, p):
        walls, tops = [], []
        a = -math.pi / 2
        for k, (n, v, col) in enumerate(langs):
            a1 = a + 2 * math.pi * v / total
            steps = max(3, int((a1 - a) / .08))
            top = poly(arc_pts(rx, ry, a, a1, steps) + arc_pts(rx * kin, ry * kin, a, a1, steps)[::-1])
            wall = ""
            for kk in (-1, 0, 1):  # the outer wall shows only where the rim faces the viewer
                l0, l1 = max(a, 2 * math.pi * kk), min(a1, math.pi + 2 * math.pi * kk)
                if l1 > l0:
                    edge = arc_pts(rx, ry, l0, l1, max(2, int((l1 - l0) / .08)))
                    wall += f'<path d="{poly(edge + [(x, y + th) for x, y in edge[::-1]])}" fill="{shade(col, .55)}"/>'
            attrs = ' class="seg lift"' if k == 0 else f' class="seg"{dl(.2 + k * .12)}'
            walls.append(f"<g{attrs}>{wall}</g>")
            tops.append(f'<g{attrs}><path d="{top}" fill="{col}" stroke="{BG}" stroke-width="1.5"/></g>')
            a = a1
        o = [shell(c, p, "Most Used Languages"),
             f'<ellipse cx="{cx}" cy="{cy + th + 16}" rx="{rx + 6}" ry="{f2(ry * .5)}" fill="#000" opacity=".4"/>',
             "".join(walls), "".join(tops),
             f'<ellipse cx="{cx}" cy="{cy}" rx="{f2(rx * kin - 1)}" ry="{f2(ry * kin - 1)}" fill="{BG}"/>',
             c.t(cx, cy + 7, f"{count} langs", "b8", 20, TEXT, "middle", cls="pop", attrs=dl(1))]
        for k, (n, v, col) in enumerate(langs):
            ly = 110 + k * 36
            o.append(f'<g class="rise"{dl(.5 + k * .07)}><rect x="372" y="{ly - 13}" width="14" height="14" rx="4" fill="{col}"/>'
                     + c.t(396, ly, n, "b5", 16, TEXT) + c.t(HALF - 34, ly, f"{100 * v / total:.1f}%", "mono", 13, MUTED, "end") + "</g>")
        o.append(sample_note(c))
        return "".join(o)

    css = (BASE_CSS
           + "@keyframes seg{from{opacity:0;transform:translateY(-40px)}}.mo .seg{animation:seg 1s cubic-bezier(.34,1.56,.64,1) both}"
             ".mo .lift{animation:seg 1s .2s cubic-bezier(.34,1.56,.64,1) both,lift 4s 1.5s ease-in-out infinite}"
             "@keyframes lift{0%,100%{transform:none}50%{transform:translateY(-12px)}}")
    return c.render(build, css)


# ------------------------------------------------------------------------------------------------ 5 streak
FLAME = ("M0 -46C9 -34 26 -24 26 -2C26 16 14 28 0 28C-14 28-26 16-26-2C-26-14-18-22-14-30C-12-20-6-16-2-16C-4-26-6-36 0-46Z",
         "M0 -14C6 -8 13 -2 13 8C13 17 7 22 0 22C-7 22-13 17-13 8C-13 2-9-3-6-6C-5-1-2 1 1 1C0-5-1-9 0-14Z")


def card_streak(d: dict) -> str:
    H = 250
    s = calendar_stats(d["calendar"])
    u = unit(d)
    cur, longest = s["current"], s["longest"]
    lr = s["longest_range"]
    cols = [(f"{s['total']:,}", f"Total {u.title()}", f"{md(s['first'])} – Present"),
            (str(cur), "Current Streak", f"{md(s['current_range'][0])} – {md(s['current_range'][1])}" if cur else "start one today"),
            (str(longest), "Longest Streak", f"{md(lr[0])} – {md(lr[1])}" if longest else "—")]
    c = Card("streak", W, H, "Contribution streak", ". ".join(f"{lab}: {v} ({sub})" for v, lab, sub in cols))
    c.sample = d["sample"]

    def build(static, p):
        o = [shell(c, p)]
        for k, (v, lab, sub) in enumerate(cols):
            cx = 213 + k * 427
            if k == 1:
                C = 2 * math.pi * 60
                frac = max(.03, min(1, cur / max(longest, 1)))
                o.append(f'<circle cx="{cx}" cy="114" r="60" stroke="{BG2}" stroke-width="7"/>'
                         f'<circle cx="{cx}" cy="114" r="60" stroke="{TANGERINE}" stroke-width="7" stroke-linecap="round" '
                         f'stroke-dasharray="{f2(C * frac)} {f2(C)}" transform="rotate(-90 {cx} 114)" class="arc" style="--c:{f2(C)}px"/>'
                         f'<g transform="translate({cx} 60) scale(.72)"><g class="flame"><path d="{FLAME[0]}" fill="{TANGERINE}" stroke="{BG}" stroke-width="7"/>'
                         f'<path d="{FLAME[1]}" fill="{BUTTER}"/></g></g>'
                         + c.t(cx, 132, v, "b8", 46, TEXT, "middle", cls="pop", attrs=dl(.8))
                         + c.t(cx, 208, lab, "b7", 18, TANGERINE, "middle")
                         + c.t(cx, 230, sub, "mono", 12, DIM, "middle"))
            else:
                o.append(f'<g class="rise"{dl(.2 + k * .1)}>' + c.t(cx, 118, v, "b8", 50, TEXT, "middle", ls=-1.5)
                         + c.t(cx, 156, lab, "b7", 18, TEXT, "middle") + c.t(cx, 180, sub, "mono", 12, DIM, "middle") + "</g>")
            if k < 2:
                o.append(f'<rect x="{cx + 213}" y="50" width="1" height="150" fill="{BORDER}"/>')
        o.append(sample_note(c))
        return "".join(o)

    css = (BASE_CSS
           + "@keyframes arc{from{stroke-dashoffset:var(--c)}}.mo .arc{animation:arc 1.6s .3s cubic-bezier(.16,1,.3,1) both}"
             "@keyframes flame{50%{transform:scale(1.08,.94)}}.mo .flame{transform-box:fill-box;transform-origin:bottom;animation:flame 1.2s ease-in-out infinite}")
    return c.render(build, css)


# ------------------------------------------------------------------------------------------------ 6 contribution tetris
def card_tetris(d: dict) -> str:
    H = 470
    days = d["calendar"]["days"][-371:]
    u = unit(d)
    total = d["calendar"]["total"]
    pad = (days[0][0].weekday() + 1) % 7
    nz = sorted(n for _, n in days if n)
    q = [nz[min(len(nz) - 1, int(len(nz) * pp))] for pp in (.25, .5, .75, .93)] if nz else [1, 2, 3, 4]

    def lvl(n):
        return 0 if n == 0 else 1 + sum(n > t for t in q)
    cs, gap = 17, 4
    ncols = (pad + len(days) + 6) // 7
    gx = round((W - ncols * (cs + gap) + gap) / 2)
    gy, LOOP, step, ry = 184, 16, .045, 92
    gh, gw = 7 * (cs + gap), ncols * (cs + gap)
    busiest = max(range(len(days)), key=lambda i: days[i][1])
    bn = days[busiest][1]
    tip_label = f"{bn} {u if bn != 1 else u[:-1]} on {md(days[busiest][0])}"
    c = Card("tetris", W, H, f"{total:,} {u} in the last year", f"Contribution calendar for the last year; busiest day: {tip_label}.")
    c.sample = d["sample"]

    def build(static, p):
        o = [shell(c, p, f"{total:,} {u} in the last year", "CONTRIBUTION TETRIS")]
        # the crane: gantry rail with posts, and a trolley whose claw drops each day into place
        o.append(f'<rect x="{gx - 30}" y="{ry - 3}" width="{gw + 60}" height="6" rx="3" fill="{BG2}" stroke="{BORDER}"/>'
                 + "".join(f'<rect x="{gx - 30 + k * 40}" y="{ry - 1}" width="18" height="2" fill="{BORDER}"/>' for k in range(int((gw + 60) / 40)))
                 + f'<rect x="{gx - 38}" y="{ry - 10}" width="12" height="{gy + gh - ry + 10}" rx="3" fill="{BG2}" stroke="{BORDER}"/>'
                 + f'<rect x="{gx + gw + 26}" y="{ry - 10}" width="12" height="{gy + gh - ry + 10}" rx="3" fill="{BG2}" stroke="{BORDER}"/>')
        o.append(f'<g class="trolley"><rect x="{gx - 14}" y="{ry - 12}" width="46" height="18" rx="5" fill="{BUTTER}"/>'
                 f'<circle cx="{gx - 4}" cy="{ry + 6}" r="4" fill="{INK}"/><circle cx="{gx + 22}" cy="{ry + 6}" r="4" fill="{INK}"/>'
                 f'<rect x="{gx - 6}" y="{ry - 8}" width="30" height="5" rx="2" fill="{INK}" opacity=".25"/>'
                 f'<path d="M{gx + 9} {ry + 6}V{ry + 34}" stroke="{MUTED}" stroke-width="2"/>'
                 f'<path d="M{gx + 9} {ry + 34}l-10 8v8M{gx + 9} {ry + 34}l10 8v8" stroke="{TANGERINE}" stroke-width="3" '
                 f'stroke-linecap="round" stroke-linejoin="round" class="claw"/>'
                 + ("" if static else f'<rect x="{gx + 1}" y="{ry + 40}" width="16" height="16" rx="4" fill="{SAGE}" class="held"/>')
                 + f'<circle cx="{gx + 9}" cy="{ry - 3}" r="3" fill="{TANGERINE}" class="blink"/></g>')
        cells, mask, labels = [], [], []
        last_m, last_x, bxy = None, -999, None
        for i, (day, n) in enumerate(days):
            col, row = (i + pad) // 7, (i + pad) % 7
            x, y = gx + col * (cs + gap), gy + row * (cs + gap)
            if day.day <= 7 and day.month != last_m and x - last_x >= 3 * (cs + gap):
                labels.append(c.t(x, gy - 12, day.strftime("%b"), "mono", 12, MUTED))
                last_m, last_x = day.month, x
            cells.append(f'<rect class="c" x="{x}" y="{y}" width="{cs}" height="{cs}" rx="4" fill="{HEAT[lvl(n)]}"{dl(col * step + (6 - row) * .05)}/>')
            mask.append(f'<rect x="{x}" y="{y}" width="{cs}" height="{cs}" rx="4"/>')
            if i == busiest:
                bxy = (x + cs / 2, y + cs)
            if i == len(days) - 1:
                cells.append(f'<rect x="{x - 2}" y="{y - 2}" width="{cs + 4}" height="{cs + 4}" rx="5" stroke="{TEXT}" stroke-width="1.5" class="breathe"/>')
        for k, lab in ((1, "Mon"), (3, "Wed"), (5, "Fri")):
            labels.append(c.t(gx - 12, gy + k * (cs + gap) + 13, lab, "mono", 11, DIM, "end"))
        o += labels + cells
        if not static:  # a glint sweeps across the finished year
            o.append(f'<defs><mask id="{p}cm"><g fill="#fff">{"".join(mask)}</g></mask>'
                     f'<linearGradient id="{p}sw" x1="0" x2="1"><stop offset="0" stop-color="#FFF6D6" stop-opacity="0"/>'
                     f'<stop offset=".5" stop-color="#FFF6D6" stop-opacity=".8"/><stop offset="1" stop-color="#FFF6D6" stop-opacity="0"/></linearGradient></defs>'
                     f'<g mask="url(#{p}cm)"><rect class="sweep" x="{gx - 160}" y="{gy}" width="160" height="{gh}" fill="url(#{p}sw)"/></g>')
        if bxy and bn:
            bx, by = bxy
            lw = tw(tip_label, "mono", 12) + 24
            lx = min(max(bx - lw / 2, 30), W - 30 - lw)
            ty = gy + gh + 16
            o.append(f'<g class="tip"><path d="M{f2(bx)} {f2(by + 2)}V{ty}" stroke="{TEXT}" stroke-width="1.2" stroke-dasharray="2 3"/>'
                     f'<rect x="{f2(lx)}" y="{ty}" width="{f2(lw)}" height="28" rx="8" fill="{TEXT}"/>'
                     + c.t(lx + 12, ty + 18, tip_label, "mono", 12, BG) + "</g>")
        lx = W - 32 - 6 * 21 - 82
        o.append(c.t(lx, H - 26, "Less", "mono", 12, DIM))
        o += [f'<rect x="{lx + 40 + k * 21}" y="{H - 39}" width="16" height="16" rx="4" fill="{HEAT[k]}"/>' for k in range(6)]
        o.append(c.t(lx + 46 + 6 * 21, H - 26, "More", "mono", 12, DIM))
        o.append(c.t(32, H - 26, "the crane drops each day into place, then the year clears like a finished line", "mono", 12, DIM))
        o.append(sample_note(c, H - 8))
        return "".join(o)

    t_end = ncols * step / LOOP * 100
    css = (BASE_CSS
           + f".mo .c{{transform-box:fill-box;transform-origin:center;animation:drop {LOOP}s cubic-bezier(.3,.6,.4,1) infinite backwards}}"
             "@keyframes drop{0%{transform:translateY(-110px);opacity:0}2%{opacity:1}6%{transform:translateY(0)}7.5%{transform:translateY(-5px)}"
             "9%{transform:translateY(0)}85%{transform:none;opacity:1}87%{transform:scale(1.3);opacity:1}91%,100%{transform:scale(0);opacity:0}}"
           + f".mo .trolley{{animation:trolley {LOOP}s linear infinite}}"
             f"@keyframes trolley{{0%{{transform:translateX(0)}}{f2(t_end)}%,84%{{transform:translateX({gw - cs}px)}}96%,100%{{transform:translateX(0)}}}}"
             ".mo .held{animation:held .72s steps(1) infinite}@keyframes held{50%{opacity:0}}"
             ".mo .claw{transform-box:fill-box;transform-origin:top;animation:claw .72s ease-in-out infinite}@keyframes claw{50%{transform:scaleX(1.35)}}"
           + f".mo .sweep{{animation:sweep 5s 3s linear infinite}}@keyframes sweep{{from{{transform:translateX(0)}}to{{transform:translateX({gw + 320}px)}}}}"
           + f".mo .tip{{animation:tip {LOOP}s infinite}}@keyframes tip{{0%,22%{{opacity:0}}27%,82%{{opacity:1}}86%,100%{{opacity:0}}}}")
    return c.render(build, css)


# ------------------------------------------------------------------------------------------------ 7 activity
def card_activity(d: dict) -> str:
    H = 400
    days = d["calendar"]["days"][-60:]
    vals = [n for _, n in days]
    mx = max(vals) or 1
    x0, x1, y1, ht, dx, dy = 90, W - 110, H - 70, 210, 42, -30
    pts = [(x0 + (x1 - x0) * i / (len(vals) - 1), y1 - ht * v / mx) for i, v in enumerate(vals)]
    pk = max(range(len(vals)), key=lambda i: vals[i])
    c = Card("activity", W, H, "Contribution activity, last 60 days",
             f"{sum(vals)} {unit(d)} from {md(days[0][0])} to {md(days[-1][0])}; peak {vals[pk]} on {md(days[pk][0])}.")
    c.sample = d["sample"]

    def build(static, p):
        o = [shell(c, p, "Contribution Activity", "LAST 60 DAYS · 3D")]
        for k in range(0, 61, 5):  # isometric floor
            o.append(f'<path d="M{f2(x0 + (x1 - x0) * k / 60)} {y1}l{dx} {dy}" stroke="{BORDER}"/>')
        for k in range(4):
            o.append(f'<path d="M{f2(x0 + dx * k / 3)} {f2(y1 + dy * k / 3)}H{f2(x1 + dx * k / 3)}" stroke="{BORDER}"/>')
        for k in range(1, 5):
            y = y1 - ht * k / 4
            o.append(f'<path d="M{x0 + dx} {f2(y + dy)}H{x1 + dx}" stroke="{BORDER}" stroke-dasharray="3 6"/>'
                     + c.t(x1 + dx + 10, y + dy + 4, str(round(mx * k / 4)), "mono", 11, DIM))
        roofs = []
        for i in range(len(pts) - 1):
            (xa, ya), (xb, yb) = pts[i], pts[i + 1]
            hgt = (vals[i] + vals[i + 1]) / 2 / mx
            col = (shade(BUTTER, .35 + .65 * hgt) if hgt < .5 else shade(TANGERINE, .6 + .4 * hgt)) if hgt > 0 else "#24272B"
            roofs.append(f'<path d="{poly([(xa, ya), (xb, yb), (xb + dx, yb + dy), (xa + dx, ya + dy)])}" fill="{col}" stroke="{BG}" stroke-width=".6"/>')
        front = "M" + "L".join(f"{f2(x)} {f2(y)}" for x, y in pts) + f"L{x1} {y1}L{x0} {y1}Z"
        side = poly([pts[-1], (pts[-1][0] + dx, pts[-1][1] + dy), (x1 + dx, y1 + dy), (x1, y1)])
        ridge = "M" + "L".join(f"{f2(x)} {f2(y)}" for x, y in pts)
        o.append(f'<defs><linearGradient id="{p}fr" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{TANGERINE}" stop-opacity=".55"/>'
                 f'<stop offset="1" stop-color="{TANGERINE}" stop-opacity=".05"/></linearGradient></defs>'
                 '<g class="up3">' + "".join(roofs) + f'<path d="{side}" fill="{shade(TANGERINE, .35)}"/><path d="{front}" fill="url(#{p}fr)"/>'
                 f'<path d="{ridge}" stroke="{BUTTER}" stroke-width="2.2" stroke-linejoin="round"/></g>')
        if not static:  # a marker rides the ridge once the ribbon has risen
            o.append(f'<circle r="7" fill="{TEXT}" stroke="{TANGERINE}" stroke-width="3" opacity="0"><set attributeName="opacity" to="1" begin="1.6s" fill="freeze"/>'
                     f'<animateMotion path="{ridge}" dur="8s" begin="1.6s" repeatCount="indefinite"/></circle>')
        for i in range(0, len(days), 7):
            o.append(c.t(pts[i][0], y1 + 26, days[i][0].strftime("%d %b"), "mono", 11, DIM, "middle"))
        if vals[pk]:
            px_, py_ = pts[pk]
            lab = f"peak · {vals[pk]}"
            lw = tw(lab, "mono", 12) + 26
            o.append(f'<g class="pop"{dl(1.6)}><path d="M{f2(px_)} {f2(py_ - 8)}V{f2(py_ - 34)}" stroke="{TEXT}" stroke-width="1.2"/>'
                     f'<rect x="{f2(px_ - lw / 2)}" y="{f2(py_ - 62)}" width="{f2(lw)}" height="28" rx="8" fill="{TEXT}"/>'
                     + c.t(px_, py_ - 43, lab, "mono", 12, BG, "middle") + "</g>")
        o.append(sample_note(c))
        return "".join(o)

    css = (BASE_CSS + "@keyframes up3{from{transform:scaleY(0)}}"
           ".mo .up3{transform-box:fill-box;transform-origin:bottom;animation:up3 1.6s .2s cubic-bezier(.34,1.3,.64,1) both}")
    return c.render(build, css)


# ------------------------------------------------------------------------------------------------ 8 trophies
TROPHIES = [("Commits", "commits", [1000, 500, 200, 100, 50, 10]), ("Stars", "stars", [200, 100, 50, 20, 10, 1]),
            ("Pull Requests", "prs", [200, 100, 50, 20, 10, 1]), ("Repositories", "repos", [80, 50, 30, 20, 10, 1]),
            ("Followers", "followers", [500, 200, 100, 50, 20, 1]), ("Issues", "issues", [100, 50, 30, 20, 10, 1]),
            ("On GitHub", "years", [6, 5, 4, 3, 2, 1])]
RANKS = ["SSS", "SS", "S", "AAA", "AA", "A"]
METAL = {"S": ("#FFE58A", "#D9A520", "#8A5A00"), "A": ("#FFFFFF", "#C9C4BC", "#6E6962"), "B": ("#FFC9A3", "#C9774A", "#6E3A1C")}


def card_trophies(d: dict) -> str:
    H = 360
    vals = []
    for name, key, th in TROPHIES:
        v = int(d[key]) if key == "years" else d[key]
        vals.append((name, v, th, next((RANKS[i] for i, t in enumerate(th) if v >= t), "B")))
    c = Card("trophies", W, H, "Trophy cabinet", ", ".join(f"{n}: {v:,} (rank {r})" for n, v, _, r in vals))
    c.sample = d["sample"]
    w = (W - 64) / len(vals)

    def build(static, p):
        defs, o = [], [shell(c, p, "Trophy Cabinet", "AUTO-RANKED DAILY · 3D")]
        for k, (name, v, th, r) in enumerate(vals):
            hi, mid, lo = METAL[r[0]]
            cx = 32 + w * k + w / 2
            turn = "" if static else (f'<animateTransform attributeName="gradientTransform" type="translate" values="-.25 0;.25 0;-.25 0" '
                                      f'dur="5s" begin="{f2(k * .3)}s" repeatCount="indefinite"/>')
            defs.append(f'<linearGradient id="{p}m{k}" x1="0" x2="1"><stop offset="0" stop-color="{lo}"/><stop offset=".25" stop-color="{mid}"/>'
                        f'<stop offset=".42" stop-color="{hi}"/><stop offset=".6" stop-color="{mid}"/><stop offset="1" stop-color="{lo}"/>{turn}</linearGradient>'
                        f'<radialGradient id="{p}sp{k}" cx=".5" cy="0" r="1"><stop offset="0" stop-color="{hi}" stop-opacity=".22"/>'
                        f'<stop offset="1" stop-color="{hi}" stop-opacity="0"/></radialGradient>')
            m = f"url(#{p}m{k})"
            val = f"{v:,} yrs" if name == "On GitHub" else f"{v:,}"
            o.append(f'<g class="rise"{dl(.15 + k * .08)}>'
                     f'<path d="M{f2(cx - 44)} 70L{f2(cx - 18)} 70L{f2(cx - 70)} 300H{f2(cx + 70)}L{f2(cx + 18)} 70H{f2(cx + 44)}" fill="url(#{p}sp{k})" opacity=".8"/>'
                     f'<g class="float"{dl(-k * .5)}>'
                     f'<path d="M{f2(cx - 40)} 120c-22 0 -24 34 6 40M{f2(cx + 40)} 120c22 0 24 34 -6 40" stroke="{m}" stroke-width="6" stroke-linecap="round"/>'
                     f'<path d="M{f2(cx - 40)} 112h80c0 46 -16 70 -40 76c-24 -6 -40 -30 -40 -76z" fill="{m}"/>'
                     f'<ellipse cx="{f2(cx)}" cy="112" rx="40" ry="9" fill="{hi}"/><ellipse cx="{f2(cx)}" cy="113" rx="33" ry="6" fill="{lo}"/>'
                     f'<path d="M{f2(cx - 6)} 186h12l4 26h-20z" fill="{m}"/><ellipse cx="{f2(cx)}" cy="214" rx="24" ry="6" fill="{m}"/>'
                     + c.t(cx, 152, r, "b8", 15 if len(r) > 2 else 19, lo, "middle", attrs=' opacity=".9"') + "</g>"
                     f'<path d="M{f2(cx - 52)} 232h104v50h-104z" fill="{BG2}"/><path d="M{f2(cx - 52)} 232l14 -12h104l-14 12z" fill="#22252A"/>'
                     f'<path d="M{f2(cx + 52)} 232l14 -12v50l-14 12z" fill="#121315"/>'
                     + c.t(cx, 252, name, "b7", 14, TEXT, "middle") + c.t(cx, 272, val, "mono", 12, mid, "middle")
                     + f'<rect x="{f2(cx - 40)}" y="306" width="80" height="4" rx="2" fill="{BORDER}"/>'
                       f'<rect x="{f2(cx - 40)}" y="306" width="{f2(max(4, 80 * min(1, v / th[0])))}" height="4" rx="2" fill="{mid}" class="grow"{dl(.6 + k * .08)}/>'
                     "</g>")
        o.append(sample_note(c))
        return "<defs>" + "".join(defs) + "</defs>" + "".join(o)

    return c.render(build, BASE_CSS + "@keyframes float{50%{transform:translateY(-6px)}}.mo .float{animation:float 4s ease-in-out infinite}")


# ------------------------------------------------------------------------------------------------ 9 achievements
DEFAULT_ACH = ["Pull Shark", "Quickdraw", "YOLO", "Pair Extraordinaire", "Starstruck", "Galaxy Brain"]


def ach_glyph(name: str, cx: float, cy: float, col: str) -> str:
    k = name.lower()
    if "shark" in k:
        return (f'<path d="M{cx - 20} {cy + 8}Q{cx - 4} {cy - 4} {cx + 3} {cy - 20}Q{cx + 7} {cy - 2} {cx + 20} {cy + 8}Z" fill="{col}"/>'
                f'<path d="M{cx - 24} {cy + 14}q6 -5 12 0t12 0t12 0t12 0" stroke="{col}" stroke-width="2.4"/>')
    if "yolo" in k:
        return f'<path d="M{cx + 4} {cy - 22}L{cx - 11} {cy + 3}H{cx}L{cx - 5} {cy + 22}L{cx + 12} {cy - 4}H{cx + 1}Z" fill="{col}"/>'
    if "quickdraw" in k:
        return (f'<circle cx="{cx}" cy="{cy}" r="14" stroke="{col}" stroke-width="2.4"/><circle cx="{cx}" cy="{cy}" r="4" fill="{col}"/>'
                f'<path d="M{cx} {cy - 24}V{cy - 10}M{cx} {cy + 10}V{cy + 24}M{cx - 24} {cy}H{cx - 10}M{cx + 10} {cy}H{cx + 24}" stroke="{col}" stroke-width="2.4"/>')
    if "pair" in k:
        return f'<circle cx="{cx - 8}" cy="{cy}" r="14" stroke="{col}" stroke-width="2.4"/><circle cx="{cx + 8}" cy="{cy}" r="14" fill="{col}" fill-opacity=".85"/>'
    if "star" in k or "sourcerer" in k:
        pts = [(cx + (22 if i % 2 == 0 else 10) * math.cos(math.pi * i / 5 - math.pi / 2),
                cy + (22 if i % 2 == 0 else 10) * math.sin(math.pi * i / 5 - math.pi / 2)) for i in range(10)]
        return f'<path d="{poly(pts)}" fill="{col}"/>'
    if "galaxy" in k:
        return f'<path d="M{cx} {cy}m-3 0a3 3 0 1 1 6 0a8 8 0 1 1 -16 0a13 13 0 1 1 26 0a18 18 0 1 1 -36 0" stroke="{col}" stroke-width="2.4"/>'
    if "heart" in k or "sponsor" in k:
        return f'<path d="M{cx} {cy + 16}C{cx - 28} {cy - 2} {cx - 13} {cy - 24} {cx} {cy - 9}C{cx + 13} {cy - 24} {cx + 28} {cy - 2} {cx} {cy + 16}Z" fill="{col}"/>'
    if "arctic" in k:
        return "".join(f'<path d="M{cx} {cy}L{f2(cx + 22 * math.cos(math.radians(a)))} {f2(cy + 22 * math.sin(math.radians(a)))}" stroke="{col}" stroke-width="2.4"/>'
                       for a in range(0, 360, 60))
    return f'<path d="M{cx} {cy - 18}L{cx + 15} {cy - 9}V{cy + 9}L{cx} {cy + 18}L{cx - 15} {cy + 9}V{cy - 9}Z" stroke="{col}" stroke-width="2.4"/>'


def card_achievements(d: dict) -> str:
    H = 300
    earned = d["achievements"][:8]
    locked = not earned
    shown = [(n, 1) for n in DEFAULT_ACH] if locked else earned
    sub = "NONE UNLOCKED YET" if locked else f"{len(earned)} UNLOCKED"
    c = Card("achievements", W, H, "GitHub achievements",
             "No public GitHub achievements yet." if locked else ", ".join(f"{n}" + (f" x{t}" if t > 1 else "") for n, t in earned))
    c.sample = d["sample"] and not locked
    n = len(shown)
    w = (W - 64) / max(n, 4)
    off = (W - 64 - w * n) / 2

    def hexp(cx, cy, r):
        return poly([(cx + r * math.cos(math.radians(a - 90)), cy + r * math.sin(math.radians(a - 90))) for a in range(0, 360, 60)])

    def build(static, p):
        o = [shell(c, p, "GitHub Achievements", sub)]
        for k, (name, tier) in enumerate(shown):
            cx, cy = 32 + off + w * k + w / 2, 150 if locked else 158
            if locked:
                b = (f'<path d="{hexp(cx, cy, 62)}" fill="{BG2}" stroke="{BORDER}" stroke-width="1.5" stroke-linejoin="round"/>'
                     f'<path d="{hexp(cx, cy, 50)}" stroke="{BORDER}" stroke-dasharray="3 4"/><g opacity=".55">{ach_glyph(name, cx, cy, DIM)}</g>'
                     f'<circle cx="{f2(cx + 40)}" cy="{cy + 38}" r="13" fill="{BG}" stroke="{BORDER}"/>'
                     f'<rect x="{f2(cx + 34.5)}" y="{cy + 37}" width="11" height="8" rx="2" fill="{MUTED}"/>'
                     f'<path d="M{f2(cx + 36.5)} {cy + 37}v-3a3.5 3.5 0 0 1 7 0v3" stroke="{MUTED}" stroke-width="1.6"/>')
            else:
                rc = {2: "#C98A5B", 3: "#D6D2CB", 4: BUTTER}.get(min(tier, 4), BORDER)
                b = (f'<path d="{hexp(cx, cy, 62)}" fill="{BG2}" stroke="{rc}" stroke-width="{3 if tier > 1 else 1.5}" stroke-linejoin="round"/>'
                     f'<path d="{hexp(cx, cy, 50)}" stroke="{BORDER}" stroke-dasharray="3 4"/>{ach_glyph(name, cx, cy, [TANGERINE, BUTTER, SAGE, BLUSH][k % 4])}')
                if tier > 1:
                    b += (f'<rect x="{f2(cx + 26)}" y="{cy - 66}" width="38" height="24" rx="12" fill="{rc}"/>'
                          + c.t(cx + 45, cy - 49, f"x{tier}", "mono", 12, BG, "middle"))
            o.append(f'<g class="flip" style="animation-delay:{f2(.3 + k * .12)}s,{f2(2.5 + k * 1.3)}s;transform-origin:{f2(cx)}px {cy}px">{b}</g>')
            o.append(c.t(cx, cy + 96, name, "b7", 15, MUTED if locked else TEXT, "middle", cls="rise", attrs=dl(.5 + k * .12)))
            if locked:
                o.append(c.t(cx, cy + 116, "not earned yet", "mono", 11, DIM, "middle", cls="rise", attrs=dl(.5 + k * .12)))
        o.append(sample_note(c))
        return "".join(o)

    css = (BASE_CSS + ".mo .flip{animation:fin 1s cubic-bezier(.34,1.56,.64,1) both,spin 12s ease-in-out infinite}"
           "@keyframes fin{from{opacity:0;transform:scale(.3) rotate(-40deg)}}"
           "@keyframes spin{0%,90%,100%{transform:scaleX(1)}93%{transform:scaleX(-1)}96%{transform:scaleX(1)}}")
    return c.render(build, css)


# ------------------------------------------------------------------------------------------------ 10 impact (in place of competitive programming)
def card_impact(d: dict) -> str:
    H = 300
    c = Card("impact", W, H, "Impact by the numbers", "; ".join(f"{it['value']} {it['name']} ({it['note']})" for it in IMPACT))
    w = (W - 64 - 3 * 16) / 4

    def build(static, p):
        o = [shell(c, p, "Impact by the Numbers", "FROM MY RÉSUMÉ"),
             f'<defs><linearGradient id="{p}sh" x1="0" x2="1"><stop offset="0" stop-color="#fff" stop-opacity="0"/>'
             f'<stop offset=".5" stop-color="#fff" stop-opacity=".45"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient></defs>']
        for k, it in enumerate(IMPACT):
            col = [TANGERINE, BLUSH, SAGE, BUTTER][k % 4]
            x = 32 + k * (w + 16)
            o.append(f'<defs><linearGradient id="{p}cc{k}" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{shade(col, 1.15)}"/>'
                     f'<stop offset="1" stop-color="{col}"/></linearGradient>'
                     f'<clipPath id="{p}ck{k}"><rect x="{f2(x)}" y="78" width="{f2(w)}" height="196" rx="18"/></clipPath></defs>'
                     f'<g class="rise"{dl(.15 + k * .1)}><g class="hover"{dl(-k * .7)}>'
                     f'<rect x="{f2(x)}" y="78" width="{f2(w)}" height="196" rx="18" fill="url(#{p}cc{k})"/>'
                     f'<g clip-path="url(#{p}ck{k})"><g opacity=".14" transform="rotate(-14 {f2(x + w - 50)} 200)">{glyph(it["glyph"], x + w - 128, 122, 136, INK, 2.2)}</g>'
                     f'<rect x="{f2(x)}" y="78" width="{f2(w * .5)}" height="196" fill="url(#{p}sh)" class="shine"{dl(k * .8)}/></g>'
                     f'<rect x="{f2(x + 20)}" y="98" width="46" height="46" rx="12" fill="{INK}"/>{glyph(it["glyph"], x + 31, 109, 24, col, 2)}'
                     + c.t(x + 80, 127, it["name"], "b8", 18, INK)
                     + c.t(x + 20, 210, it["value"], "b8", 54, INK, ls=-2)
                     + c.t(x + 22, 234, it["note"], "mono", 12, INK, attrs=' opacity=".75"')
                     + f'<rect x="{f2(x + 20)}" y="250" width="{f2(w - 40)}" height="7" rx="3.5" fill="{INK}" opacity=".18"/>'
                       f'<rect x="{f2(x + 20)}" y="250" width="{f2((w - 40) * it["bar"])}" height="7" rx="3.5" fill="{INK}" class="grow"{dl(.6 + k * .1)}/></g></g>')
        return "".join(o)

    return c.render(build, BASE_CSS + "@keyframes hover{50%{transform:translateY(-5px)}}.mo .hover{animation:hover 5s ease-in-out infinite}")


# ------------------------------------------------------------------------------------------------ 11 projects
LANG_COLORS = {"TypeScript": "#3178c6", "JavaScript": "#f1e05a", "Python": "#3572A5", "HTML": "#e34c26", "CSS": "#663399", "PHP": "#4F5D95"}


def card_project(d: dict, i: int, pr: dict) -> str:
    H = 230
    col = [TANGERINE, BUTTER, SAGE, BLUSH][i % 4]
    c = Card(f"project{i}", HALF, H, pr["repo"], f"{pr['desc']} Built with {', '.join(title_of(t) for t in pr['tech'])}. Live at {pr['url']}.", frame=False)
    lines = wrap(pr["desc"], "b5", 16, HALF - 80)
    if len(lines) > 2:
        print(f"! project {pr['repo']}: description needs {len(lines)} lines, only 2 fit", file=sys.stderr)
    lang_col = d.get("lang_colors", {}).get(pr["lang"]) or LANG_COLORS.get(pr["lang"], "#8B8B8B")

    def build(static, p):
        nw = tw(pr["repo"], "b8", 22)
        o = [f'<defs><linearGradient id="{p}rg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{shade(col, 1.18)}"/><stop offset="1" stop-color="{col}"/></linearGradient>'
             f'<clipPath id="{p}rc"><rect width="{HALF}" height="{H}" rx="20"/></clipPath>'
             f'<linearGradient id="{p}sh" x1="0" x2="1"><stop offset="0" stop-color="#fff" stop-opacity="0"/><stop offset=".5" stop-color="#fff" stop-opacity=".4"/>'
             f'<stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient></defs>',
             f'<rect width="{HALF}" height="{H}" rx="20" fill="url(#{p}rg)"/>',
             f'<g clip-path="url(#{p}rc)"><circle cx="{HALF - 40}" cy="-10" r="120" fill="#fff" opacity=".12"/>'
             f'<circle cx="{HALF - 120}" cy="{H + 40}" r="90" fill="{INK}" opacity=".06"/>'
             f'<rect width="{f2(HALF * .4)}" height="{H}" fill="url(#{p}sh)" class="shine"{dl(i * .9)}/></g>',
             glyph("repo", 32, 33, 24, INK, 2),
             c.t(64, 53, pr["repo"], "b8", 22, INK),
             f'<rect x="{f2(76 + nw)}" y="35" width="58" height="24" rx="12" stroke="{INK}" stroke-opacity=".4"/>'
             + c.t(105 + nw, 52, "Live", "mono", 11, INK, "middle"),
             f'<circle cx="{HALF - 46}" cy="46" r="18" fill="{INK}"/><path d="M{HALF - 52} 52l12 -12M{HALF - 49} 40h9v9" stroke="{col}" stroke-width="2.2" class="nudge"/>']
        for k, ln in enumerate(lines[:2]):
            o.append(c.t(34, 100 + k * 24, ln, "b5", 16, INK, attrs=' opacity=".8"'))
        o.append(f'<rect x="28" y="{H - 58}" width="{f2(tw(pr["lang"], "mono", 13) + 44)}" height="30" rx="15" fill="{INK}"/>'
                 f'<circle cx="46" cy="{H - 43}" r="6" fill="{lang_col}"/>' + c.t(60, H - 38.5, pr["lang"], "mono", 13, TEXT))
        x = HALF - 34 - len(pr["tech"]) * 38 + 8
        for k, s in enumerate(pr["tech"]):
            o.append(f'<g class="pop"{dl(.3 + k * .08)}><rect x="{x}" y="{H - 62}" width="32" height="32" rx="9" fill="{INK}"/>{chip_icon(s, x + 7, H - 55, 18)}</g>')
            x += 38
        return "".join(o)

    return c.render(build, BASE_CSS + "@keyframes ng{0%,60%,100%{transform:none}30%{transform:translate(3px,-3px)}}.mo .nudge{animation:ng 2.4s ease-in-out infinite}")


# ------------------------------------------------------------------------------------------------ 12 links + footer
def card_button(label: str, slug: str, i: int) -> str:
    BW_, BH = 180, 56
    c = Card(f"btn{i}", BW_, BH, label, f"{label} link", frame=False)

    def build(static, p):
        return (f'<rect x=".5" y=".5" width="{BW_ - 1}" height="{BH - 1}" rx="14" fill="{BG}" stroke="{BORDER}"/>'
                + chip_icon(slug, 18, 16, 24) + c.t(54, 34, label, "b7", 16, TEXT)
                + f'<rect x="14" y="{BH - 4}" width="{BW_ - 28}" height="3" rx="1.5" fill="{[TANGERINE, BUTTER, SAGE, BLUSH][i % 4]}" class="glow"{dl(i * .3)}/>')

    return c.render(build, "@keyframes glow{0%,100%{opacity:.25}50%{opacity:1}}.mo .glow{animation:glow 2.1s ease-in-out infinite}")


def card_footer(d: dict) -> str:
    H = 110
    c = Card("footer", W, H, "Thanks for stopping by", FOOTER, frame=False)
    wpx = tw(FOOTER, "mono", 18)
    x = (W - wpx) / 2

    def build(static, p):
        if static:
            return c.t(x, 62, FOOTER, "mono", 18, MUTED)
        return (f'<clipPath id="{p}ft"><rect x="{f2(x - 2)}" y="36" width="{f2(wpx + 4)}" height="40" class="type"/></clipPath>'
                + c.t(x, 62, FOOTER, "mono", 18, MUTED, attrs=f' clip-path="url(#{p}ft)"'))

    return c.render(build, f".mo .type{{transform-box:fill-box;transform-origin:left;animation:type 4s steps({len(FOOTER)}) infinite alternate}}"
                           "@keyframes type{from{transform:scaleX(0)}55%,to{transform:scaleX(1)}}")


# ------------------------------------------------------------------------------------------------ README
def link_file(label: str) -> str:
    return "link-" + label.lower().replace("é", "e") + ".svg"


def readme(d: dict, files: dict) -> str:
    def img(f, alt, width):
        return '<img src="./profile/cards/' + f + '" width="' + width + '" alt="' + esc(alt) + '" />'

    def link(url, inner):
        return '<a href="' + esc(url) + '">' + inner + "</a>"

    def row(*items):
        return '<p align="center">\n  ' + "\n  ".join(items) + "\n</p>"
    views = ('<img src="https://komarev.com/ghpvc/?username=' + USER
             + '&amp;label=PROFILE%20VIEWS&amp;color=FF8A3D&amp;style=flat-square" alt="Profile views" />')
    rows = [
        row(img("header.svg", PROFILE["name"] + ": " + " · ".join(PROFILE["roles"]), "100%")),
        row(views),
        row(img("about.svg", "About me, written as a chat", "100%")),
        row(img("stack.svg", "Tech stack", "100%")),
        row(img("stats.svg", "GitHub stats", "49%"), img("languages.svg", "Most used languages", "49%")),
        row(img("streak.svg", "Contribution streak", "100%")),
        row(img("tetris.svg", "Contribution graph: Contribution Tetris", "100%")),
        row(img("activity.svg", "Contribution activity, last 60 days", "100%")),
        row(img("trophies.svg", "GitHub trophies", "100%")),
        row(img("achievements.svg", "GitHub achievements", "100%")),
        row(img("impact.svg", "Impact by the numbers", "100%")),
        row(*[link(p["url"], img("project-" + p["repo"] + ".svg", p["repo"] + ": " + p["desc"], "49%")) for p in PROJECTS]),
        row(*[link(url, img(link_file(label), label, "13.4%")) for label, url, _ in LINKS]),
        row(img("footer.svg", FOOTER, "100%")),
    ]
    return ("\n\n".join(rows) + "\n\n<!-- Every card is an animated SVG drawn by profile/render.py and refreshed daily by "
            ".github/workflows/profile-cards.yml. Edit the script, not this file. -->\n")


# ------------------------------------------------------------------------------------------------ main
def load_data() -> dict:
    sample = False
    try:
        d = fetch_github()
    except Exception as e:  # no token, rate limit, network: render the labelled sample instead
        if REQUIRE_LIVE:
            sys.exit(f"GitHub API unavailable ({e}); REQUIRE_LIVE=1, so no cards were written")
        print(f"! GitHub API unavailable ({e}); rendering sample data", file=sys.stderr)
        d, sample = sample_github(), True
    d["sample"] = sample
    d["languages_sample"] = False
    if not d["languages"] and REQUIRE_LIVE and not sample:
        sys.exit("No repository languages visible (does the token have the \"repo\" scope?); REQUIRE_LIVE=1, so no cards were written")
    if not d["languages"]:
        d["languages"], d["languages_sample"] = sample_github()["languages"], True
    try:
        d["achievements"] = [] if sample and FORCE_SAMPLE else fetch_achievements()
    except Exception as e:
        print(f"! achievements unavailable ({e})", file=sys.stderr)
        d["achievements"] = []
    if sample and FORCE_SAMPLE:
        d["achievements"] = [("Pull Shark", 2), ("Quickdraw", 1), ("YOLO", 1)]
    d["avatar"] = load_avatar(d["avatar_url"])
    return d


def main():
    if "--refresh-icons" in sys.argv:
        refresh_icons()
        return
    if not ICONS:
        refresh_icons()
        ICONS.update(json.loads(ICONS_FILE.read_text()))
    d = load_data()
    out = {
        "header.svg": card_header(d), "about.svg": card_about(d), "stack.svg": card_stack(d),
        "stats.svg": card_stats(d), "languages.svg": card_languages(d), "streak.svg": card_streak(d),
        "tetris.svg": card_tetris(d), "activity.svg": card_activity(d), "trophies.svg": card_trophies(d),
        "achievements.svg": card_achievements(d), "impact.svg": card_impact(d), "footer.svg": card_footer(d),
    }
    for i, pr in enumerate(PROJECTS):
        out[f"project-{pr['repo']}.svg"] = card_project(d, i, pr)
    for i, (label, _, slug) in enumerate(LINKS):
        out[link_file(label)] = card_button(label, slug, i)
    target = Path(os.environ.get("CARDS_DIR", CARDS))
    target.mkdir(parents=True, exist_ok=True)
    for name, svg in out.items():
        (target / name).write_text(svg, encoding="utf-8")
    if not os.environ.get("CARDS_DIR"):
        (REPO / "README.md").write_text(readme(d, out), encoding="utf-8")
    src = "sample" if d["sample"] else d["calendar_source"]
    print(f"rendered {len(out)} cards ({'static' if STATIC else 'animated'}, data: {src}) → {target}")
    for name, svg in out.items():
        print(f"  {name:32s} {len(svg.encode()) / 1024:7.1f} KB")


if __name__ == "__main__":
    main()
