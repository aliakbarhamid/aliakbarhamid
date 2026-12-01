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
from PIL import Image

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
    ("q", "hey! who's this?"),
    ("a", "Ali Akbar Hamid. Management consultant and digital transformation lead, 15+ years in."),
    ("q", "what do you actually build?"),
    ("a", "Platforms, web apps and automations: Habitrec, Bizomatic Author, Bizomatic Exams, Prosender."),
    ("q", "and the background?"),
    ("a", "MBA from Golden Gate University and CA Finalist. Projects for teams in India and Dubai, discovery to rollout."),
    ("q", "what are you working on now?"),
    ("a", "Shipping Habitrec and wiring AI agents into everyday business workflows."),
]

# three rings of the tech-stack card: (title, accent, simple-icons slugs)
STACK = [
    ("BUILD · web apps & platforms", "#FF8A3D",
     ["nextdotjs", "react", "typescript", "javascript", "nodedotjs", "tailwindcss", "postgresql", "prisma", "redis", "html5", "css", "php"]),
    ("AUTOMATE · workflows, CRM & payments", "#FFD45C",
     ["n8n", "zapier", "make", "googleappsscript", "airtable", "googlesheets", "stripe", "razorpay", "zoho", "whatsapp", "calendly", "claude"]),
    ("SHIP · CMS, data & infrastructure", "#8FD694",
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
    {"value": "15+", "label": "Years of experience", "note": "Consulting, audit & digital services", "bar": 1.0, "bar_label": "2013 to today", "glyph": "calendar"},
    {"value": "30%", "label": "Operational efficiency", "note": "Winnerz Edusystems · operations & planning", "bar": 0.30, "bar_label": "+30%", "glyph": "gauge"},
    {"value": "50%", "label": "Consultancy growth", "note": "Skypath Consultancy · research & segmentation", "bar": 0.50, "bar_label": "+50%", "glyph": "growth"},
    {"value": "35%", "label": "Client base expanded", "note": "Skypath Consultancy · client growth strategy", "bar": 0.35, "bar_label": "+35%", "glyph": "users"},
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
TEXT, MUTED, DIM = "#F3EEE6", "#A29C94", "#6E6A64"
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
      nodes { name stargazerCount languages(first:12, orderBy:{field:SIZE, direction:DESC}) { edges { size node { name } } } }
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
    repos, stars, langs, after = [], 0, defaultdict(int), None
    while True:
        u = gql(token, QUERY, {"login": USER, "after": after})["user"]
        r = u["repositories"]
        for n in r["nodes"]:
            repos.append(n["name"])
            stars += n["stargazerCount"]
            for e in n["languages"]["edges"]:
                langs[e["node"]["name"]] += e["size"]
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
        "created": created, "years": (TODAY - created).days / 365.25, "languages": dict(langs), "avatar_url": u["avatarUrl"],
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
    """(tiles, photo_b64): ~450 colour tiles sampled from the photo, plus the photo itself as a small JPEG"""
    try:
        img = Image.open(io.BytesIO(http_get(url))).convert("RGB")
    except Exception:
        img = Image.new("RGB", (460, 460), (40, 42, 46))
    img = img.resize((236, 236), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=84, optimize=True, progressive=True)
    photo = base64.b64encode(buf.getvalue()).decode()
    step, r = 10.6, 118
    tiles, n = [], int(r // step) + 1
    small = img.resize((47, 47), Image.BOX)
    for gy in range(-n, n + 1):
        for gx in range(-n, n + 1):
            cx, cy = (gx + 0.5) * step, (gy + 0.5) * step
            if math.hypot(cx, cy) > r - step * 0.25:
                continue
            px, py = (cx + r) / (2 * r) * 46, (cy + r) / (2 * r) * 46
            rgb = small.getpixel((min(46, max(0, int(px))), min(46, max(0, int(py)))))
            tiles.append((cx - step / 2, cy - step / 2, step, "#%02X%02X%02X" % rgb))
    return tiles, photo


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


# ------------------------------------------------------------------------------------------------ 1 header
def card_header(d: dict) -> str:
    c = Card("header", W, 440, f"{PROFILE['name']} on GitHub", "Avatar mosaic with a contribution halo and orbiting tools; name, roles and headline stats.")
    c.sample = d["sample"]
    tiles, photo = d["avatar"]
    CX, CY, R = 222, 220, 118
    weeks = weekly(d["calendar"], 52)
    wmax = max(weeks) if weeks and max(weeks) else 0
    rnd = random.Random(11)
    tile_style = []
    for i, _ in enumerate(tiles):
        a = rnd.uniform(0, 2 * math.pi)
        dist = rnd.uniform(140, 320)
        tile_style.append((f2(math.cos(a) * dist), f2(math.sin(a) * dist), rnd.randint(-220, 220), f2(rnd.uniform(0, .7))))
    X0 = 478

    def build(static, p):
        o = [f'<defs><clipPath id="{p}av"><circle cx="{CX}" cy="{CY}" r="{R}"/></clipPath>'
             f'<linearGradient id="{p}ring" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{TANGERINE}"/>'
             f'<stop offset=".5" stop-color="{BUTTER}"/><stop offset="1" stop-color="{SAGE}"/></linearGradient>'
             f'<linearGradient id="{p}scan" x1="0" x2="1"><stop offset="0" stop-color="#fff" stop-opacity="0"/>'
             f'<stop offset=".5" stop-color="#fff" stop-opacity=".55"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>'
             f'<radialGradient id="{p}glow"><stop offset=".55" stop-color="{TANGERINE}" stop-opacity=".16"/><stop offset="1" stop-color="{TANGERINE}" stop-opacity="0"/></radialGradient></defs>']
        o.append(f'<circle cx="{CX}" cy="{CY}" r="210" fill="url(#{p}glow)"/>')
        o.append(f'<circle cx="{CX}" cy="{CY}" r="192" stroke="{BORDER}" stroke-width="1.4" stroke-dasharray="3 7"/>')
        # halo: one bar per week, heat-coloured
        for i, v in enumerate(weeks):
            ln = 5 + (24 * v / wmax if wmax else 0)
            col = HEAT[heat_level(v, wmax)] if v else "#2A2D33"
            a = i / len(weeks) * 360
            cls = "" if static else f' class="hb" style="animation-delay:{f2(i * .045)}s"'
            o.append(f'<g transform="rotate({f2(a)} {CX} {CY})"><rect x="{CX - 2}" y="{f2(CY - 148 - ln)}" width="4" height="{f2(ln)}" rx="2" fill="{col}"{cls}/></g>')
        o.append(f'<g class="{"" if static else "ring"}"><circle cx="{CX}" cy="{CY}" r="133" stroke="url(#{p}ring)" stroke-width="5" stroke-dasharray="64 6 30 6"/></g>')
        o.append(f'<circle cx="{CX}" cy="{CY}" r="{R + 3}" fill="{PANEL}"/>')
        img = f'<image href="data:image/jpeg;base64,{photo}" x="{CX - R}" y="{CY - R}" width="{2 * R}" height="{2 * R}" clip-path="url(#{p}av)"'
        if static:
            o.append(img + "/>")
        else:
            g = [f'<g transform="translate({CX} {CY})">']
            for (x, y, s, col), (dx, dy, r, dl) in zip(tiles, tile_style):
                g.append(f'<rect class="tl" x="{f2(x)}" y="{f2(y)}" width="{f2(s - .6)}" height="{f2(s - .6)}" rx="1.6" fill="{col}" '
                         f'style="--dx:{dx}px;--dy:{dy}px;--r:{r}deg;animation-delay:{dl}s"/>')
            g.append("</g>")
            o.append("".join(g))
            o.append(img + ' class="ph"/>')
            o.append(f'<g clip-path="url(#{p}av)"><rect class="scan" x="{CX - R - 70}" y="{CY - R}" width="70" height="{2 * R}" fill="url(#{p}scan)"/></g>')
        # orbiting tools
        orb = [f'<g class="{"" if static else "orb"}">']
        for i, slug in enumerate(ORBIT):
            a = i / len(ORBIT) * 2 * math.pi - math.pi / 2
            x, y = CX + 192 * math.cos(a), CY + 192 * math.sin(a)
            col = readable_on(brand(slug), PANEL, 3.2) if luminance(brand(slug)) < 0.06 else brand(slug)
            col = "#F3EEE6" if brand(slug) in ("#000000", "#181717") else col
            inner = (f'<circle cx="{f2(x)}" cy="{f2(y)}" r="19" fill="{PANEL}" stroke="{BORDER}"/>' + icon(slug, x - 10, y - 10, 20, col))
            orb.append(f'<g class="{"" if static else "orbi"}">{inner}</g>')
        orb.append("</g>")
        o.append("".join(orb))
        # status bubble
        sw = tw(PROFILE["status"], "mono", 12.5) + 40
        bx, by = CX + 52, CY + 92
        o.append(f'<g class="{"" if static else "bub"}"><rect x="{bx}" y="{by}" width="{f2(sw)}" height="30" rx="15" fill="{PANEL2}" stroke="{BORDER}"/>'
                 f'<circle cx="{bx + 16}" cy="{by + 15}" r="4.5" fill="{SAGE}"/>'
                 f'<circle class="{"" if static else "ping"}" cx="{bx + 16}" cy="{by + 15}" r="4.5" fill="none" stroke="{SAGE}"/>'
                 + c.t(bx + 28, by + 19.5, PROFILE["status"], "mono", 12.5, TEXT) + "</g>")
        # right column
        y = 92
        x = X0
        o.append(c.t(x, y, "~/github", "mono", 17, SAGE) + c.t(x + tw("~/github ", "mono", 17), y, "$", "mono", 17, MUTED)
                 + c.t(x + tw("~/github $ ", "mono", 17), y, "whoami", "mono", 17, TEXT))
        o.append(c.t(x - 3, 168, PROFILE["name"], "b8", 70, TEXT, ls=-2.2))
        o.append(c.t(x, 216, "›", "mono", 22, TANGERINE))
        o.append(typewriter(c, p, x + tw("› ", "mono", 22), 216, PROFILE["roles"], "mono", 22, TEXT, TANGERINE, static))
        for i, (g, line, col) in enumerate([("pin", PROFILE["location"], TANGERINE), ("cap", PROFILE["college"], BUTTER), ("spark", PROFILE["learning"], SAGE)]):
            yy = 262 + i * 30
            o.append(glyph(g, x, yy - 14, 18, col) + c.t(x + 28, yy, line, "mono", 15, MUTED))
        stats = [(fmt_num(d["followers"]), "followers"), (fmt_num(d["stars"]), "stars"), (fmt_num(d["repos"]), "repositories"),
                 (fmt_num(d["calendar"]["total"]), f"{unit(d)} · 1y")]
        sx = x
        for i, (v, label) in enumerate(stats):
            cls = "" if static else f' class="pop" style="animation-delay:{f2(.25 + i * .12)}s"'
            o.append(f"<g{cls}>" + c.t(sx, 384, v, "b7", 34, TEXT, ls=-0.8) + c.t(sx, 408, label, "mono", 12.5, MUTED) + "</g>")
            sx += max(tw(v, "b7", 34), tw(label, "mono", 12.5)) + 46
            if i < len(stats) - 1:
                o.append(f'<rect x="{f2(sx - 24)}" y="356" width="1" height="54" fill="{BORDER}"/>')
        o.append(c.sample_tag(W - 28, 40))
        return "".join(o)

    css = (BLINK
           + "@keyframes tl{0%{transform:translate(var(--dx),var(--dy)) rotate(var(--r)) scale(.2);opacity:0}"
             "15%,80%{transform:none;opacity:1}93%,100%{transform:translate(var(--dx),var(--dy)) rotate(var(--r)) scale(.2);opacity:0}}"
           ".mo .tl{transform-box:fill-box;transform-origin:center;animation:tl 14s cubic-bezier(.2,.75,.25,1) infinite}"
           + kf("ph", {0: "opacity:0", 30: "opacity:0", 38: "opacity:1", 72: "opacity:1", 78: "opacity:0", 100: "opacity:0"})
           + ".mo .ph{animation:ph 14s ease-in-out infinite}"
           + kf("scan", {0: "transform:translateX(0);opacity:0", 44: "transform:translateX(0);opacity:0", 46: "opacity:1",
                         60: "transform:translateX(306px);opacity:1", 62: "transform:translateX(306px);opacity:0", 100: "transform:translateX(306px);opacity:0"})
           + ".mo .scan{animation:scan 14s ease-in-out infinite}"
           "@keyframes spin{to{transform:rotate(360deg)}}@keyframes unspin{to{transform:rotate(-360deg)}}"
           f".mo .ring{{transform-origin:{CX}px {CY}px;animation:spin 12s linear infinite}}"
           f".mo .orb{{transform-origin:{CX}px {CY}px;animation:spin 60s linear infinite}}"
           ".mo .orbi{transform-box:fill-box;transform-origin:center;animation:unspin 60s linear infinite}"
           "@keyframes hb{0%,100%{transform:scaleY(1)}50%{transform:scaleY(.45)}}"
           ".mo .hb{transform-box:fill-box;transform-origin:50% 100%;animation:hb 2.6s ease-in-out infinite}"
           "@keyframes ping{0%{transform:scale(1);opacity:.9}100%{transform:scale(2.8);opacity:0}}"
           ".mo .ping{transform-box:fill-box;transform-origin:center;animation:ping 1.8s ease-out infinite}"
           "@keyframes pop{from{opacity:0;transform:translateY(10px)}to{opacity:1;transform:none}}"
           ".mo .pop{animation:pop .7s cubic-bezier(.2,.75,.25,1) both}"
           "@keyframes bub{0%,100%{transform:translateY(0)}50%{transform:translateY(-3px)}}.mo .bub{animation:bub 3.4s ease-in-out infinite}")
    return c.render(build, css)


# ------------------------------------------------------------------------------------------------ 2 about (chat)
def card_about(d: dict) -> str:
    _, photo = d["avatar"]
    PAD_X, LH, FS, MAXW = 18, 25, 17, 560
    layout, y = [], 118
    for side, text in CHAT:
        lines = wrap(text, "b5", FS, MAXW)
        bw = max(tw(s, "b5", FS) for s in lines) + PAD_X * 2
        bh = 26 + len(lines) * LH - 4
        bx = 48 if side == "q" else W - 48 - bw
        layout.append((side, lines, bx, y, bw, bh))
        y += bh + 14
    H = y + 22
    c = Card("about", W, H, "About me, as a chat", " ".join(t for _, t in CHAT))
    LOOP, STEP, FIRST = 22.0, 2.3, 1.3
    pct = lambda t: t / LOOP * 100  # noqa: E731

    def build(static, p):
        o = [f'<defs><clipPath id="{p}mini"><circle cx="66" cy="50" r="22"/></clipPath></defs>',
             f'<rect x="0" y="0" width="{W}" height="96" fill="{PANEL}"/><rect x="0" y="96" width="{W}" height="1" fill="{BORDER}"/>',
             f'<image href="data:image/jpeg;base64,{photo}" x="44" y="28" width="44" height="44" clip-path="url(#{p}mini)"/>',
             f'<circle cx="82" cy="66" r="7" fill="{SAGE}" stroke="{PANEL}" stroke-width="3"/>',
             c.t(104, 46, PROFILE["name"], "b7", 20, TEXT, ls=-0.3),
             c.t(104, 70, "online · usually replies in a commit", "mono", 13, SAGE),
             c.t(W - 40, 46, "// about me", "mono", 13, TANGERINE, "end"),
             c.t(W - 40, 70, "02", "mono", 13, DIM, "end")]
        for i, (side, lines, bx, by, bw, bh) in enumerate(layout):
            fill, ink = (PANEL2, TEXT) if side == "q" else (TANGERINE, INK)
            r_corner = f'<rect x="{f2(bx)}" y="{f2(by)}" width="{f2(bw)}" height="{f2(bh)}" rx="18" fill="{fill}"/>'
            tail = (f'<rect x="{f2(bx)}" y="{f2(by + bh - 18)}" width="18" height="18" rx="4" fill="{fill}"/>' if side == "q"
                    else f'<rect x="{f2(bx + bw - 18)}" y="{f2(by + bh - 18)}" width="18" height="18" rx="4" fill="{fill}"/>')
            txt = "".join(c.t(bx + PAD_X, by + 31 + k * LH, s, "b5", FS, ink) for k, s in enumerate(lines))
            if static:
                o.append(f"<g>{r_corner}{tail}{txt}</g>")
                continue
            o.append(f'<g class="b{i}" style="transform-origin:{f2(bx if side == "q" else bx + bw)}px {f2(by + bh)}px">{r_corner}{tail}{txt}</g>')
            # typing indicator in the same spot
            tx = bx if side == "q" else bx + bw - 76
            dots = "".join(f'<circle class="dt" cx="{f2(tx + 22 + k * 16)}" cy="{f2(by + 22)}" r="4.2" fill="{MUTED if side == "q" else INK}" '
                           f'style="animation-delay:{f2(k * .16)}s"/>' for k in range(3))
            o.append(f'<g class="ty{i}"><rect x="{f2(tx)}" y="{f2(by)}" width="76" height="44" rx="18" fill="{PANEL2 if side == "q" else mix(TANGERINE, BG, .35)}"/>{dots}</g>')
        return "".join(o)

    css = ["@keyframes dt{0%,60%,100%{transform:translateY(0)}30%{transform:translateY(-6px)}}"
           ".mo .dt{animation:dt 1s ease-in-out infinite}"]
    for i in range(len(layout)):
        t = FIRST + i * STEP
        css.append(kf(f"b{i}", {0: "opacity:0;transform:scale(.6)", pct(t): "opacity:0;transform:scale(.6)", pct(t + .28): "opacity:1;transform:scale(1.04)",
                                pct(t + .45): "opacity:1;transform:scale(1)", 93.5: "opacity:1;transform:scale(1)", 97.5: "opacity:0;transform:scale(1)", 100: "opacity:0"}))
        css.append(f".mo .b{i}{{animation:b{i} {LOOP}s ease-out infinite}}")
        css.append(kf(f"ty{i}", {0: "opacity:0", pct(t - 1.15): "opacity:0", pct(t - 1.0): "opacity:1", pct(t - .05): "opacity:1", pct(t + .05): "opacity:0", 100: "opacity:0"}))
        css.append(f".mo .ty{i}{{animation:ty{i} {LOOP}s linear infinite}}")
    css.append(".st [class^=ty]{display:none}")
    return c.render(build, "".join(css))


# ------------------------------------------------------------------------------------------------ 3 tech stack
def card_stack(d: dict) -> str:
    CY, RX, RY, BALL, K = 300, 170, 66, 28, 36
    centres = [218, 640, 1062]
    tilts = [-7, 0, 7]
    periods = [26, 30, 28]
    H = 520
    c = Card("stack", W, H, "Tech stack", "; ".join(f"{t}: " + ", ".join(title_of(s) for s in ring) for t, _, ring in STACK))
    ball_bg = "#EFE8DD"

    def pos(theta):
        depth = math.cos(theta)
        s = 0.6 + 0.4 * (depth + 1) / 2
        return math.sin(theta) * RX, math.cos(theta) * RY, s, 0.42 + 0.58 * (depth + 1) / 2

    def ball(p, slug):
        col = brand(slug)
        col = readable_on(col, ball_bg, 2.4)
        return (f'<ellipse cx="0" cy="{BALL + 7}" rx="{BALL * .78}" ry="4.5" fill="url(#{p}sh)"/>'
                f'<circle r="{BALL}" fill="url(#{p}ball)"/><circle r="{BALL - .8}" fill="none" stroke="url(#{p}rim)" stroke-width="1.6"/>'
                + icon(slug, -BALL * .52, -BALL * .52, BALL * 1.04, col)
                + f'<ellipse cx="{-BALL * .36}" cy="{-BALL * .46}" rx="{BALL * .3}" ry="{BALL * .17}" fill="#fff" opacity=".85" transform="rotate(-28 {f2(-BALL * .36)} {f2(-BALL * .46)})"/>')

    def build(static, p):
        o = [f'<defs><radialGradient id="{p}ball" cx=".36" cy=".3" r=".78"><stop offset="0" stop-color="#FFFFFF"/>'
             f'<stop offset=".55" stop-color="{ball_bg}"/><stop offset="1" stop-color="#B7AD9E"/></radialGradient>'
             f'<linearGradient id="{p}rim" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity=".7"/>'
             f'<stop offset=".6" stop-color="#8C8273" stop-opacity=".2"/><stop offset="1" stop-color="#5E5649" stop-opacity=".75"/></linearGradient>'
             f'<radialGradient id="{p}sh"><stop offset="0" stop-color="#000" stop-opacity=".55"/><stop offset="1" stop-color="#000" stop-opacity="0"/></radialGradient>'
             f'<clipPath id="{p}back" clipPathUnits="userSpaceOnUse"><rect x="-260" y="-200" width="520" height="200"/></clipPath>'
             f'<clipPath id="{p}front" clipPathUnits="userSpaceOnUse"><rect x="-260" y="0" width="520" height="200"/></clipPath></defs>',
             c.heading(40, 52, "03 — tech stack", "Tools I build, automate and ship with")]
        o.append(c.t(W - 40, 52, f"{sum(len(r) for _, _, r in STACK)} tools", "mono", 13, MUTED, "end"))
        for ri, (title, accent, ring) in enumerate(STACK):
            cx = centres[ri]
            n, T = len(ring), periods[ri]
            direction = 1 if ri % 2 == 0 else -1
            o.append(c.t(cx, 146, title, "mono", 12, accent, "middle", ls=0.4))
            g = [f'<g transform="translate({cx} {CY}) rotate({tilts[ri]})">']
            back_arc = f'<path d="M{-RX} 0A{RX} {RY} 0 0 1 {RX} 0" stroke="{BORDER}" stroke-width="2" stroke-dasharray="2 6"/>'
            front_arc = f'<path d="M{-RX} 0A{RX} {RY} 0 0 0 {RX} 0" stroke="{accent}" stroke-opacity=".55" stroke-width="2"/>'
            layers = {"back": [], "front": []}
            items = []
            for i, slug in enumerate(ring):
                th0 = i / n * 2 * math.pi
                items.append((th0, slug))
            if static:
                items.sort(key=lambda it: math.cos(it[0]))
            for th0, slug in items:
                for layer in ("back", "front"):
                    if static:
                        x, y, s, op = pos(th0)
                        layers[layer].append(f'<g transform="translate({f2(x)} {f2(y)}) scale({f2(s)})" opacity="{f2(op)}">{ball(p, slug)}</g>')
                        continue
                    pts = [pos(th0 + direction * k / K * 2 * math.pi) for k in range(K + 1)]
                    tr = ";".join(f"{f2(x)} {f2(y)}" for x, y, _, _ in pts)
                    sc = ";".join(f2(s) for _, _, s, _ in pts)
                    op = ";".join(f2(a) for _, _, _, a in pts)
                    common = f'dur="{T}s" repeatCount="indefinite"'
                    layers[layer].append(f'<g><animateTransform attributeName="transform" type="translate" values="{tr}" {common}/>'
                                         f'<g><animateTransform attributeName="transform" type="scale" values="{sc}" {common}/>'
                                         f'<animate attributeName="opacity" values="{op}" {common}/>{ball(p, slug)}</g></g>')
            g.append(back_arc + f'<g clip-path="url(#{p}back)">{"".join(layers["back"])}</g>')
            g.append(front_arc + f'<g clip-path="url(#{p}front)">{"".join(layers["front"])}</g>')
            g.append("</g>")
            o.append("".join(g))
            names = wrap_items([title_of(s) for s in ring], " · ", "mono", 11.5, 380)
            for k, line in enumerate(names):
                o.append(c.t(cx, 438 + k * 18, line, "mono", 11.5, MUTED, "middle"))
        return "".join(o)

    return c.render(build, "")


# ------------------------------------------------------------------------------------------------ 4a stats
def iso_box(x, base, w, h, dx, dy, col) -> str:
    top = mix(col, "#FFFFFF", .22)
    side = mix(col, "#000000", .38)
    yt = base - h
    return (f'<path d="M{f2(x + w)} {f2(yt)}L{f2(x + w + dx)} {f2(yt + dy)}V{f2(base + dy)}L{f2(x + w)} {f2(base)}Z" fill="{side}"/>'
            f'<rect x="{f2(x)}" y="{f2(yt)}" width="{f2(w)}" height="{f2(h)}" fill="{col}"/>'
            f'<path d="M{f2(x)} {f2(yt)}L{f2(x + dx)} {f2(yt + dy)}H{f2(x + w + dx)}L{f2(x + w)} {f2(yt)}Z" fill="{top}"/>')


def card_stats(d: dict) -> str:
    H = 420
    c = Card("stats", HALF, H, "GitHub stats", "")
    c.sample = d["sample"]
    commits_label = "Commits" if d["calendar_source"] != "commits" else "Commits"
    metrics = [(commits_label, d["commits"]), ("PRs", d["prs"]), ("Issues", d["issues"]), ("Stars", d["stars"]),
               ("Repos", d["repos"]), ("Contrib.", d["contributed"])]
    c.desc = "; ".join(f"{k}: {v}" for k, v in metrics)
    grade, pctl = stats_rank(d)
    vmax = max(v for _, v in metrics) or 1
    BASE, X0, PITCH, BW, DX, DY = 350, 40, 60, 32, 14, -9

    def build(static, p):
        o = [f'<defs><radialGradient id="{p}coin" cx=".38" cy=".32" r=".8"><stop offset="0" stop-color="#FFF1BF"/>'
             f'<stop offset=".45" stop-color="#F6C445"/><stop offset="1" stop-color="#B07A12"/></radialGradient>'
             f'<linearGradient id="{p}edge" x1="0" x2="1"><stop offset="0" stop-color="#7A520A"/><stop offset=".5" stop-color="#C08A1F"/><stop offset="1" stop-color="#6A4508"/></linearGradient></defs>',
             c.heading(32, 50, "04 — github stats", "Numbers so far")]
        o.append(c.sample_tag(HALF - 24, 40))
        # isometric floor
        fx0, fx1 = X0 - 14, X0 + PITCH * 6 - 10
        o.append(f'<path d="M{fx0} {BASE}H{fx1}L{fx1 + DX * 2} {BASE + DY * 2}H{fx0 + DX * 2}Z" fill="{PANEL}" stroke="{BORDER}"/>')
        for k in range(1, 6):
            xx = X0 - 14 + k * PITCH
            o.append(f'<path d="M{xx - 4} {BASE}L{xx - 4 + DX * 2} {BASE + DY * 2}" stroke="{BORDER}" stroke-width=".8"/>')
        for i, (label, v) in enumerate(metrics):
            x = X0 + i * PITCH
            h = 10 + (math.log10(v + 1) / math.log10(vmax + 1) * 176 if vmax > 0 else 0)
            col = SERIES[i % 6]
            box = iso_box(x, BASE, BW, h, DX, DY, col)
            cls = "" if static else f' class="gr" style="animation-delay:{f2(.2 + i * .14)}s"'
            o.append(f'<g{cls}>{box}</g>')
            val_cls = "" if static else f' class="vp" style="animation-delay:{f2(.9 + i * .14)}s"'
            o.append(f'<g{val_cls}>' + c.t(x + BW / 2 + DX / 2, BASE - h + DY - 10, fmt_num(v), "b7", 17, TEXT, "middle") + "</g>")
            o.append(c.t(x + BW / 2, BASE + 26, label, "mono", 11, MUTED, "middle"))
        # rank coin
        cx, cy, r = 506, 214, 64
        coin = (f'<ellipse cx="{cx + 5}" cy="{cy + 6}" rx="{r}" ry="{r}" fill="url(#{p}edge)"/>'
                f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="url(#{p}coin)"/>'
                f'<circle cx="{cx}" cy="{cy}" r="{r - 9}" stroke="#9A6A10" stroke-opacity=".55" stroke-width="2"/>'
                f'<circle cx="{cx}" cy="{cy}" r="{r - 14}" stroke="#FFF6D6" stroke-opacity=".5" stroke-width="1"/>'
                + c.t(cx + 1.5, cy + 19.5, grade, "b8", 54, "#FFF3C4", "middle", ls=-1.5)
                + c.t(cx, cy + 18, grade, "b8", 54, "#5A3A07", "middle", ls=-1.5))
        o.append(f'<g class="{"" if static else "coin"}" style="transform-origin:{cx}px {cy}px">{coin}</g>')
        o.append(c.t(cx, cy + r + 40, "GitHub rank", "mono", 12, MUTED, "middle"))
        o.append(c.t(cx, cy + r + 62, f"top {pctl:.0f}%", "b7", 16, BUTTER, "middle"))
        return "".join(o)

    css = ("@keyframes gr{from{transform:scaleY(0)}to{transform:scaleY(1)}}"
           ".mo .gr{transform-box:fill-box;transform-origin:50% 100%;animation:gr 1.1s cubic-bezier(.2,.8,.25,1.08) both}"
           "@keyframes vp{0%{opacity:0;transform:translateY(8px) scale(.6)}70%{opacity:1;transform:translateY(-3px) scale(1.12)}100%{opacity:1;transform:none}}"
           ".mo .vp{transform-box:fill-box;transform-origin:center;animation:vp .6s ease-out both}"
           + kf("coin", {0: "transform:scaleX(1)", 78: "transform:scaleX(1)", 86: "transform:scaleX(.04)", 94: "transform:scaleX(1)", 100: "transform:scaleX(1)"})
           + ".mo .coin{animation:coin 6s ease-in-out infinite}")
    return c.render(build, css)


# ------------------------------------------------------------------------------------------------ 4b languages
def card_languages(d: dict) -> str:
    H = 420
    c = Card("languages", HALF, H, "Most used languages", "")
    langs = sorted(d["languages"].items(), key=lambda kv: -kv[1])
    total = sum(v for _, v in langs) or 1
    top = langs[:6]
    rest = total - sum(v for _, v in top)
    if rest / total > 0.004:
        top.append(("Other", rest))
    shares = [(n, v / total) for n, v in top]
    c.sample = d["sample"] or d.get("languages_sample", False)
    c.desc = ", ".join(f"{n} {s * 100:.1f}%" for n, s in shares)
    CX, CY, RX, RY, IRX, IRY, DEPTH = 196, 236, 150, 82, 72, 39, 26

    def ept(rx, ry, a, dy=0.0):
        return CX + rx * math.cos(a), CY + ry * math.sin(a) + dy

    def arc(rx, ry, a0, a1, dy=0.0, rev=False):
        (x1, y1) = ept(rx, ry, a1 if rev else a0, dy)
        (x2, y2) = ept(rx, ry, a0 if rev else a1, dy)
        large = 1 if abs(a1 - a0) > math.pi else 0
        sweep = 0 if rev else 1
        return (x1, y1), f"A{f2(rx)} {f2(ry)} 0 {large} {sweep} {f2(x2)} {f2(y2)}"

    def slice_paths(a0, a1, col):
        out = []
        # far inner wall (seen through the hole): angles in (pi, 2pi)
        for (s0, s1) in [(max(a0, k * 2 * math.pi + math.pi), min(a1, k * 2 * math.pi + 2 * math.pi)) for k in (-1, 0, 1)]:
            if s1 > s0:
                (sx, sy), top_arc = arc(IRX, IRY, s0, s1)
                (_, _), bot_arc = arc(IRX, IRY, s0, s1, DEPTH, rev=True)
                ex, ey = ept(IRX, IRY, s1, DEPTH)
                out.append(("inner", f'M{f2(sx)} {f2(sy)}{top_arc}L{f2(ex)} {f2(ey)}{bot_arc}Z', mix(col, "#000", .55)))
        (ox, oy), outer = arc(RX, RY, a0, a1)
        ix, iy = ept(IRX, IRY, a1)
        (_, _), inner_rev = arc(IRX, IRY, a0, a1, rev=True)
        out.append(("top", f'M{f2(ox)} {f2(oy)}{outer}L{f2(ix)} {f2(iy)}{inner_rev}Z', col))
        # near outer wall: angles in (0, pi)
        for (s0, s1) in [(max(a0, k * 2 * math.pi), min(a1, k * 2 * math.pi + math.pi)) for k in (-1, 0, 1)]:
            if s1 > s0:
                (sx, sy), top_arc = arc(RX, RY, s0, s1)
                (_, _), bot_arc = arc(RX, RY, s0, s1, DEPTH, rev=True)
                ex, ey = ept(RX, RY, s1, DEPTH)
                out.append(("wall", f'M{f2(sx)} {f2(sy)}{top_arc}L{f2(ex)} {f2(ey)}{bot_arc}Z', mix(col, "#000", .32)))
        return out

    def build(static, p):
        o = [c.heading(32, 50, "05 — languages", "Most used languages"), c.sample_tag(HALF - 24, 40)]
        o.append(f'<ellipse cx="{CX}" cy="{CY + DEPTH + 18}" rx="{RX * .92}" ry="{RY * .5}" fill="#000" opacity=".35"/>')
        start = -math.pi / 2 - shares[0][1] * math.pi  # centre the top language at the front
        start = math.pi / 2 - shares[0][1] * math.pi
        segs, a = [], start
        for i, (n, s) in enumerate(shares):
            a1 = a + s * 2 * math.pi
            segs.append((i, n, s, a, a1))
            a = a1
        parts = {i: slice_paths(a0 + .004, a1 - .004, SERIES[i % len(SERIES)]) for i, _, _, a0, a1 in segs}
        for layer in ("inner", "top", "wall"):
            for i, *_ in segs:
                for kind, dpath, col in parts[i]:
                    if kind != layer:
                        continue
                    cls = ""
                    if not static:
                        cls = f' class="sl{" lift" if i == 0 else ""}" style="animation-delay:{f2(.15 + i * .12)}s{(",%ss" % f2(1.6)) if i == 0 else ""}"'
                    o.append(f'<path d="{dpath}" fill="{col}"{cls}/>')
        # legend
        lx, ly = 392, 128
        for i, n, s, *_ in segs:
            y = ly + i * 36
            col = SERIES[i % len(SERIES)]
            cls = "" if static else f' class="lg" style="animation-delay:{f2(.3 + i * .1)}s"'
            o.append(f'<g{cls}><rect x="{lx}" y="{y - 11}" width="12" height="12" rx="3" fill="{col}"/>'
                     + c.t(lx + 22, y, n, "b5", 15, TEXT) + c.t(HALF - 32, y, f"{s * 100:.1f}%", "mono", 13, MUTED, "end")
                     + f'<rect x="{lx + 22}" y="{y + 8}" width="{f2(HALF - 32 - lx - 22)}" height="3" rx="1.5" fill="{PANEL2}"/>'
                     f'<rect x="{lx + 22}" y="{y + 8}" width="{f2(max(2, (HALF - 32 - lx - 22) * s))}" height="3" rx="1.5" fill="{col}"/></g>')
        return "".join(o)

    css = ("@keyframes sl{from{opacity:0;transform:translateY(-46px)}to{opacity:1;transform:none}}"
           ".mo .sl{animation:sl .9s cubic-bezier(.2,.8,.25,1.1) both}"
           "@keyframes lift{0%,100%{transform:translateY(0)}50%{transform:translateY(-10px)}}"
           ".mo .lift{animation:sl .9s cubic-bezier(.2,.8,.25,1.1) both,lift 3.2s ease-in-out 1.6s infinite}"
           "@keyframes lg{from{opacity:0;transform:translateX(12px)}to{opacity:1;transform:none}}.mo .lg{animation:lg .6s ease-out both}")
    return c.render(build, css)


# ------------------------------------------------------------------------------------------------ 5 streak
FLAME = ("M0 -46C9 -34 26 -24 26 -2C26 16 14 28 0 28C-14 28-26 16-26-2C-26-14-18-22-14-30C-12-20-6-16-2-16C-4-26-6-36 0-46Z",
         "M0 -14C6 -8 13 -2 13 8C13 17 7 22 0 22C-7 22-13 17-13 8C-13 2-9-3-6-6C-5-1-2 1 1 1C0-5-1-9 0-14Z")


def card_streak(d: dict) -> str:
    st = calendar_stats(d["calendar"])
    H = 270
    c = Card("streak", W, H, "Contribution streak",
             f"{st['total']} contributions in the last year; current streak {st['current']} days; longest streak {st['longest']} days.")
    c.sample = d["sample"]
    cols = [213, 640, 1067]

    def rng(a, b):
        if not a or not b:
            return "no streak yet"
        return f"{fmt_day(a)} – {'Today' if b == TODAY else fmt_day(b)}"

    def build(static, p):
        o = [f'<defs><linearGradient id="{p}fl" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="{TANGERINE}"/><stop offset="1" stop-color="{BUTTER}"/></linearGradient>'
             f'<linearGradient id="{p}fi" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="{BUTTER}"/><stop offset="1" stop-color="#FFF6D8"/></linearGradient></defs>',
             c.t(28, 36, "06 — streak", "mono", 13, TANGERINE, ls=0.6), c.sample_tag(W - 24, 36)]
        for x in (427, 853):
            o.append(f'<rect x="{x}" y="58" width="1" height="170" fill="{BORDER}"/>')
        # total
        o.append(c.t(cols[0], 140, f"{st['total']:,}", "b8", 52, TEXT, "middle", ls=-1.5))
        o.append(c.t(cols[0], 178, f"Total {unit(d)}", "b5", 17, MUTED, "middle"))
        o.append(c.t(cols[0], 206, f"{fmt_day(st['first'])} – Today", "mono", 12.5, DIM, "middle"))
        # current streak with ring + flame
        cx, cy, r = cols[1], 128, 58
        circ = 2 * math.pi * r
        ratio = st["current"] / st["longest"] if st["longest"] else 0
        o.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" stroke="{PANEL2}" stroke-width="9"/>')
        dash = f'{f2(circ * ratio)} {f2(circ)}'
        prog_cls = "" if static else ' class="prog"'
        o.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" stroke="{TANGERINE}" stroke-width="9" stroke-linecap="round" stroke-dasharray="{dash}" '
                 f'transform="rotate(-90 {cx} {cy})"{prog_cls} style="--c:{f2(circ)}"/>' if ratio > 0 else "")
        o.append(f'<circle cx="{cx}" cy="{cy - r}" r="21" fill="{BG}"/>')
        fl = (f'<g transform="translate({cx} {cy - r + 9}) scale(.52)"><g class="{"" if static else "flame"}">'
              f'<path d="{FLAME[0]}" fill="url(#{p}fl)"/><path d="{FLAME[1]}" fill="url(#{p}fi)"/></g></g>')
        o.append(fl)
        o.append(c.t(cx, cy + 15, str(st["current"]), "b8", 44, TEXT, "middle", ls=-1.2))
        o.append(c.t(cx, 222, "Current streak", "b7", 17, TANGERINE, "middle"))
        o.append(c.t(cx, 246, rng(*st["current_range"]) if st["current"] else "start one today", "mono", 12.5, DIM, "middle"))
        # longest
        o.append(c.t(cols[2], 140, str(st["longest"]), "b8", 52, TEXT, "middle", ls=-1.5))
        o.append(c.t(cols[2], 178, "Longest streak", "b5", 17, MUTED, "middle"))
        o.append(c.t(cols[2], 206, rng(*st["longest_range"]), "mono", 12.5, DIM, "middle"))
        return "".join(o)

    css = ("@keyframes prog{from{stroke-dashoffset:var(--c)}to{stroke-dashoffset:0}}.mo .prog{animation:prog 1.8s cubic-bezier(.3,.8,.3,1) both}"
           "@keyframes flame{0%,100%{transform:scale(1,1) skewX(0)}25%{transform:scale(.94,1.08) skewX(-3deg)}50%{transform:scale(1.04,.95) skewX(2deg)}75%{transform:scale(.97,1.05) skewX(-1deg)}}"
           ".mo .flame{transform-box:fill-box;transform-origin:50% 100%;animation:flame 1.4s ease-in-out infinite}")
    return c.render(build, css)


# ------------------------------------------------------------------------------------------------ 6 contribution tetris
def card_tetris(d: dict) -> str:
    days = d["calendar"]["days"][-371:]
    # pad the front so the grid starts on a Sunday
    first = days[0][0]
    pad = (first.weekday() + 1) % 7
    cells = [(None, 0)] * pad + days
    ncol = math.ceil(len(cells) / 7)
    mx = max((v for _, v in days), default=0)
    st = calendar_stats(d["calendar"])
    H, CELL, GAP = 400, 16, 4
    PITCH = CELL + GAP
    GX, GY = 1240 - ncol * PITCH, 208
    LOOP, DROP_END = 16.0, 8.6
    c = Card("tetris", W, H, "Contribution Tetris", f"{st['total']} contributions in the last year, dropped in week by week.")
    c.sample = d["sample"]
    pct = lambda t: t / LOOP * 100  # noqa: E731
    col_t = [0.25 + k / max(ncol - 1, 1) * (DROP_END - .25) for k in range(ncol)]
    busiest_i = max(range(len(cells)), key=lambda i: cells[i][1]) if mx else None
    today_i = len(cells) - 1

    def build(static, p):
        title = f"{st['total']:,} contributions in the last year" if d["calendar_source"] != "commits" else f"{st['total']:,} commits in the last year"
        o = [f'<defs><linearGradient id="{p}sweep" x1="0" x2="1"><stop offset="0" stop-color="#fff" stop-opacity="0"/>'
             f'<stop offset=".5" stop-color="#fff" stop-opacity=".45"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>',
             f'<mask id="{p}cm">']
        for i, (dday, v) in enumerate(cells):
            if dday is None:
                continue
            o.append(f'<rect x="{GX + (i // 7) * PITCH}" y="{GY + (i % 7) * PITCH}" width="{CELL}" height="{CELL}" rx="3.5" fill="#fff"/>')
        o.append("</mask></defs>")
        o.append(c.heading(40, 52, "07 — contribution tetris", title))
        o.append(c.sample_tag(W - 28, 44))
        # rail + crane
        o.append(f'<rect x="{GX - 26}" y="112" width="{ncol * PITCH + 40}" height="8" rx="2" fill="{PANEL2}" stroke="{BORDER}"/>')
        o.append("".join(f'<circle cx="{GX - 18 + k * 52}" cy="116" r="1.6" fill="{DIM}"/>' for k in range(int((ncol * PITCH + 30) / 52) + 1)))
        park = (ncol - 1) * PITCH if static else 0
        crane = (f'<g class="{"" if static else "crane"}" transform="translate({park} 0)"><g transform="translate({GX + CELL / 2} 0)">'
                 f'<rect x="-19" y="102" width="38" height="16" rx="4" fill="{BUTTER}"/><circle cx="-10" cy="119" r="3.5" fill="{INK}"/><circle cx="10" cy="119" r="3.5" fill="{INK}"/>'
                 f'<rect x="-1" y="118" width="2" height="38" fill="{MUTED}"/>'
                 f'<path d="M-12 168V159H12V168M-12 159l3-4h18l3 4" stroke="{MUTED}" stroke-width="2.4" stroke-linejoin="round"/>'
                 f'<rect class="{"" if static else "held"}" x="-8" y="160" width="{CELL}" height="{CELL}" rx="3.5" fill="{TANGERINE}"/></g></g>')
        # month + weekday labels
        last_col, last_month = -9, None
        for k in range(ncol):
            week = [cells[i][0] for i in range(k * 7, min(k * 7 + 7, len(cells))) if cells[i][0] is not None]
            if not week:
                continue
            m = week[-1].month
            if m != last_month and k - last_col >= 3 and k < ncol - 2:
                o.append(c.t(GX + k * PITCH, GY - 12, week[-1].strftime("%b"), "mono", 11.5, MUTED))
                last_col = k
            last_month = m
        for r, label in ((1, "Mon"), (3, "Wed"), (5, "Fri")):
            o.append(c.t(GX - 12, GY + r * PITCH + 12, label, "mono", 11, DIM, "end"))
        # the grid, column by column
        for k in range(ncol):
            colcells = []
            for r in range(7):
                i = k * 7 + r
                if i >= len(cells) or cells[i][0] is None:
                    continue
                v = cells[i][1]
                fill = HEAT[heat_level(v, mx)]
                cell = f'<rect class="{"" if static else "cl"}" x="{GX + k * PITCH}" y="{GY + r * PITCH}" width="{CELL}" height="{CELL}" rx="3.5" fill="{fill}"/>'
                if i == today_i:
                    cell += (f'<g class="{"" if static else "cl"}"><rect class="{"" if static else "today"}" x="{GX + k * PITCH - 2.5}" y="{GY + r * PITCH - 2.5}" '
                             f'width="{CELL + 5}" height="{CELL + 5}" rx="5" stroke="{TANGERINE}" stroke-width="1.6"/></g>')
                colcells.append(cell)
            o.append(f'<g class="{"" if static else f"c{k}"}">{"".join(colcells)}</g>')
        o.append(crane)
        # light sweep through the squares
        if not static:
            o.append(f'<g mask="url(#{p}cm)"><rect class="sweep" x="{GX - 140}" y="{GY - 4}" width="120" height="{7 * PITCH + 8}" fill="url(#{p}sweep)"/></g>')
        # busiest day tooltip
        if busiest_i is not None:
            bd, bv = cells[busiest_i]
            bxc = GX + (busiest_i // 7) * PITCH + CELL / 2
            byc = GY + (busiest_i % 7) * PITCH
            label = f"{bv} on {bd.strftime('%a, %b')} {bd.day}"
            tw_ = tw(label, "mono", 12) + 24
            tx = min(max(bxc - tw_ / 2, GX - 20), W - 24 - tw_)
            if busiest_i % 7 <= 1:  # top rows: hang the tooltip below the cell so it clears the month labels
                ty, arrow = byc + CELL + 10, f'<path d="M{f2(bxc - 6)} {byc + CELL + 10.5}h12l-6 -6.5Z" fill="{TEXT}"/>'
            else:
                ty, arrow = byc - 40, f'<path d="M{f2(bxc - 6)} {byc - 12.5}h12l-6 6.5Z" fill="{TEXT}"/>'
            o.append(f'<g class="{"" if static else "tip"}"><rect x="{f2(tx)}" y="{ty}" width="{f2(tw_)}" height="28" rx="8" fill="{TEXT}"/>'
                     + arrow + c.t(tx + 12, ty + 18.5, label, "mono", 12, INK) + "</g>")
        # legend
        lx = W - 40 - 6 * 20 - tw("More", "mono", 11.5)
        o.append(c.t(lx - 10, GY + 7 * PITCH + 34, "Less", "mono", 11.5, MUTED, "end"))
        for k, col in enumerate(HEAT):
            o.append(f'<rect x="{lx + k * 20}" y="{GY + 7 * PITCH + 22}" width="{CELL}" height="{CELL}" rx="3.5" fill="{col}"/>')
        o.append(c.t(lx + 6 * 20 + 4, GY + 7 * PITCH + 34, "More", "mono", 11.5, MUTED))
        return "".join(o)

    css = ["@keyframes clr{0%,79%{transform:none;opacity:1}85%{transform:scale(1.55);opacity:0}100%{transform:scale(1.55);opacity:0}}",
           f".mo .cl{{transform-box:fill-box;transform-origin:center;animation:clr {LOOP}s ease-in infinite}}",
           kf("crane", {0: "transform:translateX(0)", pct(DROP_END): f"transform:translateX({(ncol - 1) * PITCH}px)",
                        66: f"transform:translateX({(ncol - 1) * PITCH}px)", 95: "transform:translateX(0)", 100: "transform:translateX(0)"}),
           f".mo .crane{{animation:crane {LOOP}s linear infinite}}",
           kf("held", {0: "opacity:1", pct(DROP_END): "opacity:1", pct(DROP_END) + .5: "opacity:0", 94: "opacity:0", 96: "opacity:1", 100: "opacity:1"}),
           f".mo .held{{animation:held {LOOP}s linear infinite}}",
           kf("sweep", {0: "transform:translateX(0)", 60: "transform:translateX(0)", 76: f"transform:translateX({ncol * PITCH + 160}px)", 100: f"transform:translateX({ncol * PITCH + 160}px)"}),
           f".mo .sweep{{animation:sweep {LOOP}s ease-in-out infinite}}",
           kf("tip", {0: "opacity:0;transform:translateY(6px)", pct(DROP_END) + 2: "opacity:0;transform:translateY(6px)", pct(DROP_END) + 5: "opacity:1;transform:none",
                      78: "opacity:1;transform:none", 81: "opacity:0", 100: "opacity:0"}),
           f".mo .tip{{animation:tip {LOOP}s ease-out infinite}}",
           "@keyframes today{0%,100%{opacity:1;transform:scale(1)}50%{opacity:.25;transform:scale(1.25)}}",
           ".mo .today{transform-box:fill-box;transform-origin:center;animation:today 1.4s ease-in-out infinite}"]
    for k in range(ncol):
        t = pct(col_t[k])
        css.append(kf(f"c{k}", {0: "transform:translateY(-58px);opacity:0", t: "transform:translateY(-58px);opacity:0",
                                t + 1.1: "transform:translateY(5px);opacity:1", t + 1.8: "transform:translateY(-2px);opacity:1",
                                t + 2.4: "transform:none;opacity:1", 100: "transform:none;opacity:1"}))
        css.append(f".mo .c{k}{{animation:c{k} {LOOP}s cubic-bezier(.5,0,.6,1) infinite}}")
    return c.render(build, "".join(css))


# ------------------------------------------------------------------------------------------------ 7 last 60 days ribbon
def card_activity(d: dict) -> str:
    days = d["calendar"]["days"][-60:]
    vals = [v for _, v in days]
    mx = max(vals) if vals else 0
    H, BASE, X0, X1, DX, DY, HMAX = 404, 332, 80, 1150, 34, -22, 150
    step = (X1 - X0) / (len(days) - 1)
    c = Card("activity", W, H, "Contribution activity, last 60 days", f"{sum(vals)} contributions in the last 60 days; busiest day {mx}.")
    c.sample = d["sample"]
    pts = [(X0 + i * step, BASE - (6 + (v / mx * HMAX if mx else 0))) for i, v in enumerate(vals)]
    peak_i = max(range(len(vals)), key=lambda i: vals[i]) if mx else None

    def build(static, p):
        o = [f'<defs><linearGradient id="{p}front" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{TANGERINE}" stop-opacity=".95"/>'
             f'<stop offset=".55" stop-color="#9A4A1C" stop-opacity=".75"/><stop offset="1" stop-color="#2A1A10" stop-opacity=".35"/></linearGradient>'
             f'<radialGradient id="{p}dot"><stop offset="0" stop-color="#fff"/><stop offset=".35" stop-color="{BUTTER}"/><stop offset="1" stop-color="{BUTTER}" stop-opacity="0"/></radialGradient></defs>',
             c.heading(40, 52, "08 — last 60 days", "Contribution activity"), c.sample_tag(W - 28, 44)]
        o.append(c.t(W - 40, 86, f"{sum(vals)} {unit(d)} · {fmt_day(days[0][0], False)} – {fmt_day(days[-1][0], False)}", "mono", 12.5, MUTED, "end"))
        # isometric floor grid
        o.append(f'<path d="M{X0} {BASE}H{X1}l{DX * 2} {DY * 2}H{X0 + DX * 2}Z" fill="{PANEL}" stroke="{BORDER}"/>')
        for i in range(0, len(days), 5):
            x = X0 + i * step
            o.append(f'<path d="M{f2(x)} {BASE}l{DX * 2} {DY * 2}" stroke="{BORDER}" stroke-width=".8"/>')
        o.append(f'<path d="M{X0 + DX} {BASE + DY}H{X1 + DX}" stroke="{BORDER}" stroke-width=".8"/>')
        for i in range(0, len(days), 10):
            o.append(c.t(X0 + i * step, BASE + 26, fmt_day(days[i][0], False), "mono", 11, DIM, "middle"))
        rib = []
        for i in range(len(pts) - 1):
            (x0, y0), (x1, y1) = pts[i], pts[i + 1]
            hh = ((BASE - y0) + (BASE - y1)) / 2 / (HMAX + 6)
            col = mix(mix(BUTTER, TANGERINE, min(1, hh * 1.4)), "#FFFFFF", .05)
            rib.append(f'<path d="M{f2(x0)} {f2(y0)}L{f2(x1)} {f2(y1)}l{DX} {DY}L{f2(x0 + DX)} {f2(y0 + DY)}Z" fill="{col}" stroke="{col}" stroke-width=".6"/>')
        front = "M" + " L".join(f"{f2(x)} {f2(y)}" for x, y in pts) + f" L{f2(pts[-1][0])} {BASE} L{f2(pts[0][0])} {BASE}Z"
        rib.append(f'<path d="{front}" fill="url(#{p}front)"/>')
        rib.append(f'<path d="M{f2(pts[-1][0])} {f2(pts[-1][1])}l{DX} {DY}V{BASE + DY}l{-DX} {-DY}Z" fill="{mix(TANGERINE, "#000", .45)}"/>')
        rib.append('<path d="M' + " L".join(f"{f2(x)} {f2(y)}" for x, y in pts) + f'" stroke="{BUTTER}" stroke-width="1.6" stroke-linejoin="round"/>')
        o.append(f'<g class="{"" if static else "rise"}" style="transform-origin:0 {BASE}px">{"".join(rib)}</g>')
        mid = "M" + " L".join(f"{f2(x + DX / 2)} {f2(y + DY / 2)}" for x, y in pts)
        if peak_i is not None:
            px, py = pts[peak_i]
            label = f"peak · {vals[peak_i]} on {fmt_day(days[peak_i][0], False)}"
            lw = tw(label, "mono", 12) + 22
            lx = min(max(px + DX / 2 - lw / 2, 40), W - 40 - lw)
            o.append(f'<g class="{"" if static else "tag"}"><path d="M{f2(px + DX / 2)} {f2(py + DY / 2 - 6)}V{f2(py + DY / 2 - 30)}" stroke="{TEXT}" stroke-dasharray="2 3"/>'
                     f'<rect x="{f2(lx)}" y="{f2(py + DY / 2 - 58)}" width="{f2(lw)}" height="26" rx="13" fill="{TEXT}"/>'
                     + c.t(lx + 11, py + DY / 2 - 40.5, label, "mono", 12, INK) + "</g>")
        if static:
            if peak_i is not None:
                o.append(f'<circle cx="{f2(pts[peak_i][0] + DX / 2)}" cy="{f2(pts[peak_i][1] + DY / 2)}" r="11" fill="url(#{p}dot)"/>')
        else:
            o.append(f'<circle r="11" fill="url(#{p}dot)" opacity="0"><animate attributeName="opacity" values="0;1" dur=".3s" begin="1.8s" fill="freeze"/>'
                     f'<animateMotion path="{mid}" dur="10s" begin="1.8s" repeatCount="indefinite"/></circle>')
        return "".join(o)

    css = ("@keyframes rise{from{transform:scaleY(0)}to{transform:scaleY(1)}}.mo .rise{animation:rise 1.6s cubic-bezier(.2,.8,.25,1) both}"
           "@keyframes tagin{0%,60%{opacity:0;transform:translateY(8px)}100%{opacity:1;transform:none}}.mo .tag{animation:tagin 2.4s ease-out both}")
    return c.render(build, css)


# ------------------------------------------------------------------------------------------------ 8 trophy cabinet
TROPHY_TIERS = {  # metric: (bronze, silver, gold)
    "Commits": (50, 500, 1000), "Stars": (1, 10, 50), "Pull requests": (5, 25, 100), "Repositories": (3, 10, 30),
    "Followers": (1, 10, 50), "Issues": (1, 10, 50), "Years on GitHub": (1, 3, 5),
}
METALS = {
    "gold": ("#7A4E06", "#FFE48A", "#D49A22", "GOLD"), "silver": ("#5C6168", "#F6F7F8", "#A2A8AF", "SILVER"),
    "bronze": ("#5E3018", "#F2B27E", "#A65B2C", "BRONZE"), "locked": ("#23262B", "#4A4E56", "#2E3238", "LOCKED"),
}


def card_trophies(d: dict) -> str:
    values = {"Commits": d["commits"], "Stars": d["stars"], "Pull requests": d["prs"], "Repositories": d["repos"],
              "Followers": d["followers"], "Issues": d["issues"], "Years on GitHub": d["years"]}
    rows = []
    for name, (b, s, g) in TROPHY_TIERS.items():
        v = values[name]
        tier = "gold" if v >= g else "silver" if v >= s else "bronze" if v >= b else "locked"
        nxt = {"locked": ("bronze", b), "bronze": ("silver", s), "silver": ("gold", g), "gold": (None, g)}[tier]
        prev = {"locked": 0, "bronze": b, "silver": s, "gold": g}[tier]
        prog = 1.0 if nxt[0] is None else max(0.0, min(1.0, (v - prev) / (nxt[1] - prev)))
        rows.append((name, v, tier, nxt, prog))
    rank_order = {"gold": 0, "silver": 1, "bronze": 2, "locked": 3}
    rows.sort(key=lambda r: (rank_order[r[2]], -r[4]))
    H = 470
    c = Card("trophies", W, H, "Trophy cabinet", "; ".join(f"{n}: {t}" for n, _, t, _, _ in rows))
    c.sample = d["sample"]
    pitch = (W - 80) / 7

    def cup(cx, top, p, tier):
        g = f"url(#{p}m{tier})"
        dark = METALS[tier][0]
        return (f'<path d="M{cx - 30} {top}H{cx + 30}V{top + 18}C{cx + 30} {top + 46} {cx + 16} {top + 62} {cx} {top + 64}C{cx - 16} {top + 62} {cx - 30} {top + 46} {cx - 30} {top + 18}Z" fill="{g}"/>'
                f'<path d="M{cx - 30} {top + 8}C{cx - 50} {top + 8} {cx - 50} {top + 38} {cx - 24} {top + 42}" stroke="{g}" stroke-width="6" fill="none"/>'
                f'<path d="M{cx + 30} {top + 8}C{cx + 50} {top + 8} {cx + 50} {top + 38} {cx + 24} {top + 42}" stroke="{g}" stroke-width="6" fill="none"/>'
                f'<ellipse cx="{cx}" cy="{top}" rx="30" ry="5" fill="{dark}"/>'
                f'<rect x="{cx - 5}" y="{top + 63}" width="10" height="14" fill="{g}"/>'
                f'<path d="M{cx - 20} {top + 88}L{cx - 14} {top + 76}H{cx + 14}L{cx + 20} {top + 88}Z" fill="{g}"/>')

    def build(static, p):
        o = ["<defs>"]
        for tier, (dk, lt, md, _) in METALS.items():
            anim = "" if static else (f'<animateTransform attributeName="gradientTransform" type="translate" values="-0.6 0;0.6 0;-0.6 0" dur="5s" repeatCount="indefinite"/>')
            o.append(f'<linearGradient id="{p}m{tier}" x1="0" x2="1" y1="0" y2="0" spreadMethod="reflect">'
                     f'<stop offset="0" stop-color="{dk}"/><stop offset=".38" stop-color="{md}"/><stop offset=".5" stop-color="{lt}"/>'
                     f'<stop offset=".62" stop-color="{md}"/><stop offset="1" stop-color="{dk}"/>{anim}</linearGradient>')
        o.append(f'<linearGradient id="{p}spot" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#FFF3D6" stop-opacity=".22"/><stop offset="1" stop-color="#FFF3D6" stop-opacity="0"/></linearGradient>'
                 f'<linearGradient id="{p}ped" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#2A2D33"/><stop offset="1" stop-color="#17191C"/></linearGradient></defs>')
        o.append(c.heading(40, 52, "09 — trophy cabinet", "Auto-ranked from my GitHub numbers"))
        o.append(c.sample_tag(W - 28, 44))
        for i, (name, v, tier, nxt, prog) in enumerate(rows):
            cx = 40 + pitch * i + pitch / 2
            o.append(f'<path d="M{f2(cx - 10)} 104H{f2(cx + 10)}L{f2(cx + 66)} 338H{f2(cx - 66)}Z" fill="url(#{p}spot)"/>')
            o.append(f'<rect x="{f2(cx - 4)}" y="98" width="8" height="8" rx="2" fill="{PANEL2}"/>')
            # pedestal
            o.append(f'<path d="M{f2(cx - 58)} 316H{f2(cx + 58)}V350H{f2(cx - 58)}Z" fill="url(#{p}ped)"/>'
                     f'<ellipse cx="{f2(cx)}" cy="316" rx="58" ry="10" fill="#33373E"/>'
                     f'<path d="M{f2(cx + 58)} 316l10 -6V344l-10 6Z" fill="#111214"/>')
            o.append(c.t(cx, 340, name, "mono", 11, MUTED, "middle"))
            # trophy
            dl = f2(i * .35)
            trophy = cup(cx, 190, p, tier) + c.t(cx + .8, 218.8, METALS[tier][3], "b7", 10, METALS[tier][1], "middle", ls=1.2) \
                + c.t(cx, 218, METALS[tier][3], "b7", 10, METALS[tier][0], "middle", ls=1.2)
            o.append(f'<ellipse cx="{f2(cx)}" cy="306" rx="30" ry="5" fill="#000" opacity=".4"/>')
            o.append(f'<g class="{"" if static else "float"}" style="animation-delay:-{dl}s">{trophy}</g>')
            # value + progress to next tier
            unit = f"{v:.1f}" if name == "Years on GitHub" else fmt_num(int(v))
            o.append(c.t(cx, 384, unit, "b7", 20, TEXT if tier != "locked" else MUTED, "middle"))
            bw = 120
            o.append(f'<rect x="{f2(cx - bw / 2)}" y="398" width="{bw}" height="5" rx="2.5" fill="{PANEL2}"/>')
            fillw = max(3, bw * prog)
            bar_col = {"gold": BUTTER, "silver": "#D9DDE2", "bronze": "#E39A62", "locked": DIM}[tier]
            o.append(f'<rect class="{"" if static else "bar"}" x="{f2(cx - bw / 2)}" y="398" width="{f2(fillw)}" height="5" rx="2.5" fill="{bar_col}" style="animation-delay:{f2(.4 + i * .1)}s"/>')
            nxt_txt = "top tier" if nxt[0] is None else f"{nxt[0]} at {nxt[1]:g}"
            o.append(c.t(cx, 424, nxt_txt, "mono", 10.5, DIM, "middle"))
        return "".join(o)

    css = ("@keyframes float{0%,100%{transform:translateY(0)}50%{transform:translateY(-9px)}}.mo .float{animation:float 3.6s ease-in-out infinite}"
           "@keyframes bar{from{transform:scaleX(0)}to{transform:scaleX(1)}}.mo .bar{transform-box:fill-box;transform-origin:0 50%;animation:bar 1.2s cubic-bezier(.2,.8,.3,1) both}")
    return c.render(build, css)


# ------------------------------------------------------------------------------------------------ 9 achievements
ACH_GLYPHS = {
    "Pull Shark": '<path d="M5 26c6-3 9-3 13 0s7 3 13 0"/><path d="M12 21c2-8 7-13 15-14-3 4-4 9-3 14"/>',
    "Quickdraw": '<circle cx="18" cy="19" r="9"/><path d="M18 14v5l3 2M15 6h6M18 6v4"/>',
    "YOLO": '<path d="M9 25c0-8 4-15 9-18 5 3 9 10 9 18Z"/><path d="M14 25l-3 5M22 25l3 5"/><circle cx="18" cy="15" r="2.5"/>',
    "Pair Extraordinaire": '<circle cx="13" cy="13" r="4"/><circle cx="23" cy="13" r="4"/><path d="M6 27c1-5 4-7 7-7s5 1 6 3M17 23c1-2 3-3 6-3 3 0 6 2 7 7"/>',
    "Starstruck": '<path d="M18 6l3.5 7.4 8 1-5.9 5.5 1.5 8L18 24l-7.1 3.9 1.5-8L6.5 14.4l8-1Z"/>',
    "Galaxy Brain": '<path d="M18 9c-4-3-10-1-10 4-3 1-3 6 0 7 0 4 5 6 8 4 1 2 3 2 4 0 3 2 8 0 8-4 3-1 3-6 0-7 0-5-6-7-10-4Z"/><path d="M18 9v15"/>',
    "Public Sponsor": '<path d="M18 28S7 21 7 13.5C7 10 9.5 8 12.5 8c2.4 0 4.2 1.4 5.5 3.4C19.3 9.4 21.1 8 23.5 8 26.5 8 29 10 29 13.5 29 21 18 28 18 28Z"/>',
    "Arctic Code Vault Contributor": '<path d="M18 6v24M8 12l20 12M8 24l20-12"/><path d="M15 8l3 3 3-3M15 28l3-3 3 3"/>',
    "Open Sourcerer": '<path d="M9 27 23 13"/><path d="M24 6l1.5 3.5L29 11l-3.5 1.5L24 16l-1.5-3.5L19 11l3.5-1.5Z"/>',
}
DEFAULT_ACH = ["Pull Shark", "Quickdraw", "YOLO", "Pair Extraordinaire", "Starstruck", "Galaxy Brain"]


def hexagon(cx, cy, r) -> str:
    pts = [(cx + r * math.cos(math.radians(60 * k - 90)), cy + r * math.sin(math.radians(60 * k - 90))) for k in range(6)]
    return "M" + "L".join(f"{f2(x)} {f2(y)}" for x, y in pts) + "Z"


def card_achievements(d: dict) -> str:
    earned = d["achievements"]
    slots = list(earned[:8])
    for name in DEFAULT_ACH:
        if len(slots) >= 6:
            break
        if name not in [n for n, _ in slots]:
            slots.append((name, 0))
    H = 330
    c = Card("achievements", W, H, "GitHub achievements",
             ("Earned: " + ", ".join(f"{n} x{t}" for n, t in earned)) if earned else "No public achievements yet; showing the common ones locked.")
    n = len(slots)
    pitch = min(170, (W - 120) / n)
    x0 = W / 2 - pitch * (n - 1) / 2
    fills = [TANGERINE, BUTTER, SAGE, BLUSH, "#E8C9A0", "#B8E3BC", "#FFC08F", "#FFD9A0"]

    def build(static, p):
        o = [c.heading(40, 52, "10 — achievements", "GitHub achievements")]
        o.append(c.t(W - 40, 52, f"{len(earned)} earned" if earned else "none public yet · locked below", "mono", 13, MUTED, "end"))
        for i, (name, tier) in enumerate(slots):
            cx, cy = x0 + i * pitch, 178
            got = tier > 0
            col = fills[i % len(fills)]
            if got:
                badge = (f'<path d="{hexagon(cx + 4, cy + 6, 58)}" fill="#000" opacity=".35"/>'
                         f'<path d="{hexagon(cx, cy, 58)}" fill="{mix(col, "#000", .25)}"/>'
                         f'<path d="{hexagon(cx, cy, 50)}" fill="{col}"/>'
                         f'<path d="{hexagon(cx, cy - 2, 44)}" fill="#fff" opacity=".18"/>'
                         f'<g transform="translate({f2(cx - 27)} {f2(cy - 27)}) scale(1.5)" fill="none" stroke="{INK}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">{ACH_GLYPHS.get(name, ACH_GLYPHS["Starstruck"])}</g>')
                if tier > 1:
                    badge += (f'<rect x="{f2(cx + 22)}" y="{f2(cy + 30)}" width="36" height="22" rx="11" fill="{INK}" stroke="{col}" stroke-width="1.5"/>'
                              + c.t(cx + 40, cy + 45.5, f"x{tier}", "b7", 13, col, "middle"))
            else:
                badge = (f'<path d="{hexagon(cx, cy, 56)}" fill="{PANEL}" stroke="{BORDER}" stroke-width="1.5" stroke-dasharray="5 5"/>'
                         f'<g transform="translate({f2(cx - 27)} {f2(cy - 27)}) scale(1.5)" fill="none" stroke="{DIM}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">{ACH_GLYPHS.get(name, ACH_GLYPHS["Starstruck"])}</g>'
                         f'<g transform="translate({f2(cx + 22)} {f2(cy + 26)})"><rect width="24" height="24" rx="7" fill="{PANEL2}" stroke="{BORDER}"/>'
                         f'<rect x="7" y="11" width="10" height="8" rx="2" fill="{MUTED}"/><path d="M9 11V9a3 3 0 0 1 6 0v2" stroke="{MUTED}" stroke-width="1.6"/></g>')
            spin = "" if static else f' class="spin" style="animation-delay:{f2(.15 + i * .12)}s"'
            flip = "" if static else f' class="flip" style="animation-delay:{f2(2.2 + i * 1.3)}s"'
            o.append(f'<g{spin}><g{flip}>{badge}</g></g>')
            names = wrap(name, "b5", 14, pitch - 18)
            for k, line in enumerate(names[:2]):
                o.append(c.t(cx, 266 + k * 18, line, "b5", 14, TEXT if got else MUTED, "middle"))
            if not got:
                o.append(c.t(cx, 266 + len(names[:2]) * 18, "not earned yet", "mono", 10.5, DIM, "middle"))
        return "".join(o)

    css = ("@keyframes spin{from{transform:rotate(-200deg) scale(.2);opacity:0}to{transform:none;opacity:1}}"
           ".mo .spin{transform-box:fill-box;transform-origin:center;animation:spin 1s cubic-bezier(.2,.8,.3,1.15) both}"
           "@keyframes flip{0%,90%,100%{transform:scaleX(1)}95%{transform:scaleX(-1)}}"
           ".mo .flip{transform-box:fill-box;transform-origin:center;animation:flip 9s ease-in-out infinite}")
    return c.render(build, css)


# ------------------------------------------------------------------------------------------------ 10 impact
def card_impact(d: dict) -> str:
    H, Y, CH, GAP = 360, 104, 222, 20
    cw = (W - 80 - GAP * 3) / 4
    cols = [TANGERINE, BLUSH, SAGE, BUTTER]
    c = Card("impact", W, H, "Impact by the numbers", "; ".join(f"{m['value']} {m['label']} ({m['note']})" for m in IMPACT))

    def build(static, p):
        o = ["<defs>"]
        for i in range(4):
            x = 40 + i * (cw + GAP)
            o.append(f'<clipPath id="{p}ic{i}"><rect x="{f2(x)}" y="{Y}" width="{f2(cw)}" height="{CH}" rx="18"/></clipPath>')
        o.append(f'<linearGradient id="{p}shine" x1="0" x2="1"><stop offset="0" stop-color="#fff" stop-opacity="0"/><stop offset=".5" stop-color="#fff" stop-opacity=".42"/>'
                 f'<stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient></defs>')
        o.append(c.heading(40, 52, "11 — impact", "Numbers from the work"))
        o.append(c.t(W - 40, 52, "from my résumé", "mono", 13, MUTED, "end"))
        for i, m in enumerate(IMPACT):
            x = 40 + i * (cw + GAP)
            col = cols[i]
            inner = [f'<rect x="{f2(x)}" y="{Y}" width="{f2(cw)}" height="{CH}" rx="18" fill="{col}"/>',
                     f'<g opacity=".1">{glyph(m["glyph"], x + cw - 128, Y + CH - 128, 140, INK, 2.2)}</g>',
                     c.t(x + 24, Y + 76, m["value"], "b8", 58, INK, ls=-2),
                     c.t(x + 24, Y + 108, m["label"], "b7", 18, INK, ls=-.2)]
            for k, line in enumerate(wrap(m["note"], "mono", 11.5, cw - 48)[:2]):
                inner.append(c.t(x + 24, Y + 134 + k * 17, line, "mono", 11.5, mix(INK, col, .3)))
            bw = cw - 48
            inner.append(c.t(x + 24 + bw, Y + CH - 34, m["bar_label"], "mono", 11, INK, "end"))
            inner.append(f'<rect x="{f2(x + 24)}" y="{Y + CH - 26}" width="{f2(bw)}" height="6" rx="3" fill="{INK}" fill-opacity=".14"/>')
            inner.append(f'<rect class="{"" if static else "fillbar"}" x="{f2(x + 24)}" y="{Y + CH - 26}" width="{f2(bw * m["bar"])}" height="6" rx="3" fill="{INK}" '
                         f'style="animation-delay:{f2(.3 + i * .15)}s"/>')
            if not static:
                inner.append(f'<g clip-path="url(#{p}ic{i})"><rect class="shine" x="{f2(x - 160)}" y="{Y - 40}" width="110" height="{CH + 80}" '
                             f'fill="url(#{p}shine)" transform="rotate(18 {f2(x)} {Y})" style="animation-delay:{f2(i * 1.1)}s"/></g>')
            o.append(f'<g class="{"" if static else "bob"}" style="animation-delay:-{f2(i * .8)}s">{"".join(inner)}</g>')
        return "".join(o)

    css = ("@keyframes bob{0%,100%{transform:translateY(0)}50%{transform:translateY(-6px)}}.mo .bob{animation:bob 4.2s ease-in-out infinite}"
           "@keyframes fillbar{from{transform:scaleX(0)}to{transform:scaleX(1)}}"
           ".mo .fillbar{transform-box:fill-box;transform-origin:0 50%;animation:fillbar 1.4s cubic-bezier(.2,.8,.3,1) both}"
           "@keyframes shine{0%,62%{transform:translateX(0)}84%,100%{transform:translateX(480px)}}.mo .shine{animation:shine 6s ease-in-out infinite}")
    return c.render(build, css)


# ------------------------------------------------------------------------------------------------ 11 projects
def card_project(d: dict, i: int, pr: dict) -> str:
    H = 212
    col = [TANGERINE, BLUSH, SAGE, BUTTER][i % 4]
    c = Card(f"project{i}", HALF, H, pr["repo"], f"{pr['desc']} Built with {', '.join(title_of(t) for t in pr['tech'])}. Live at {pr['url']}.", frame=False)
    host = pr["url"].split("//", 1)[1]

    def build(static, p):
        o = [f'<defs><clipPath id="{p}pc"><rect x="1" y="1" width="{HALF - 2}" height="{H - 2}" rx="18"/></clipPath>'
             f'<linearGradient id="{p}shine" x1="0" x2="1"><stop offset="0" stop-color="#fff" stop-opacity="0"/><stop offset=".5" stop-color="#fff" stop-opacity=".45"/>'
             f'<stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient></defs>',
             f'<rect x="1" y="1" width="{HALF - 2}" height="{H - 2}" rx="18" fill="{col}"/>']
        o.append(f'<g opacity=".11">{glyph(pr["mark"], HALF - 168, 40, 178, INK, 2.4)}</g>')
        o.append(glyph("repo", 26, 26, 22, INK, 1.8))
        o.append(c.t(58, 44, pr["repo"], "b7", 22, INK, ls=-.4))
        cx = 58 + tw(pr["repo"], "b7", 22, -.4) + 12
        chip_w = tw("Live", "mono", 11.5) + 30
        o.append(f'<rect x="{f2(cx)}" y="26" width="{f2(chip_w)}" height="22" rx="11" stroke="{INK}" stroke-opacity=".55"/>'
                 + c.t(cx + 11, 41, "Live", "mono", 11.5, INK)
                 + f'<path d="M{f2(cx + chip_w - 16)} 41.5l6-6M{f2(cx + chip_w - 15)} 35.5h5v5" stroke="{INK}" stroke-width="1.4" stroke-linecap="round"/>')
        o.append(c.t(58, 68, host, "mono", 12, mix(INK, col, .3)))
        for k, line in enumerate(wrap(pr["desc"], "b5", 15.5, HALF - 60)[:2]):
            o.append(c.t(28, 106 + k * 22, line, "b5", 15.5, INK))
        # language pill + tech chips
        lw = tw(pr["lang"], "mono", 12.5) + 34
        o.append(f'<rect x="26" y="160" width="{f2(lw)}" height="28" rx="14" fill="{INK}" fill-opacity=".1"/><circle cx="41" cy="174" r="5" fill="{INK}"/>'
                 + c.t(52, 178.5, pr["lang"], "mono", 12.5, INK))
        x = 26 + lw + 10
        for k, slug in enumerate(pr["tech"]):
            logo_col = readable_on(brand(slug), "#FFF8EF", 3.0)
            cls = "" if static else f' class="chip" style="animation-delay:{f2(.3 + k * .12)}s"'
            o.append(f'<g{cls}><circle cx="{f2(x + 14)}" cy="174" r="14" fill="#FFF8EF" fill-opacity=".82"/>{icon(slug, x + 5, 165, 18, logo_col)}</g>')
            x += 34
        if not static:
            o.append(f'<g clip-path="url(#{p}pc)"><rect class="shine" x="-180" y="-30" width="120" height="{H + 60}" fill="url(#{p}shine)" '
                     f'transform="rotate(16 0 0)" style="animation-delay:{f2(i * 1.4)}s"/></g>')
        return "".join(o)

    css = ("@keyframes shine{0%,60%{transform:translateX(0)}86%,100%{transform:translateX(900px)}}.mo .shine{animation:shine 6.5s ease-in-out infinite}"
           "@keyframes chip{0%{opacity:0;transform:scale(.3)}70%{opacity:1;transform:scale(1.12)}100%{opacity:1;transform:none}}"
           ".mo .chip{transform-box:fill-box;transform-origin:center;animation:chip .6s ease-out both}")
    return c.render(build, css)


# ------------------------------------------------------------------------------------------------ 12 links + footer
def card_button(label: str, slug: str, i: int) -> str:
    BW_, BH = 176, 60
    c = Card(f"btn{i}", BW_, BH, label, f"{label} link", frame=False)
    lw = tw(label, "b7", 15.5)
    total = 22 + 10 + lw
    x0 = (BW_ - total) / 2

    def build(static, p):
        col = brand(slug)
        if slug in ("ah",):
            col = None
        o = [f'<defs><linearGradient id="{p}ul" x1="0" x2="1"><stop offset="0" stop-color="{TANGERINE}"/><stop offset="1" stop-color="{BUTTER}"/></linearGradient></defs>',
             f'<rect x="1" y="1" width="{BW_ - 2}" height="{BH - 2}" rx="15" fill="{PANEL}" stroke="{BORDER}"/>',
             icon(slug, x0, 18, 22, col if slug not in ("ah", "habitrec", "bizomatic", "author", "resume") else None),
             c.t(x0 + 32, 35, label, "b7", 15.5, TEXT)]
        ul = f'M{f2(x0 + 32)} 45.5H{f2(x0 + 32 + lw)}'
        o.append(f'<path d="{ul}" stroke="url(#{p}ul)" stroke-width="6" stroke-linecap="round" opacity=".22" class="{"" if static else "glow"}" style="animation-delay:{f2(i * .3)}s"/>')
        o.append(f'<path d="{ul}" stroke="url(#{p}ul)" stroke-width="2" stroke-linecap="round" class="{"" if static else "line"}" '
                 f'pathLength="100" stroke-dasharray="100" style="animation-delay:{f2(i * .3)}s"/>')
        return "".join(o)

    css = ("@keyframes line{0%{stroke-dashoffset:100}40%,80%{stroke-dashoffset:0}100%{stroke-dashoffset:-100}}.mo .line{animation:line 3.6s ease-in-out infinite}"
           "@keyframes glow{0%,100%{opacity:.08}50%{opacity:.4}}.mo .glow{animation:glow 3.6s ease-in-out infinite}")
    return c.render(build, css)


def card_footer(d: dict) -> str:
    H = 124
    c = Card("footer", W, H, "Thanks for stopping by", FOOTER)
    size = 20
    prompt = "~ $ "
    full = tw(prompt + FOOTER, "mono", size)
    x0 = (W - full) / 2

    def build(static, p):
        o = [c.t(x0, 62, prompt, "mono", size, SAGE),
             typewriter(c, p, x0 + tw(prompt, "mono", size), 62, [FOOTER], "mono", size, TEXT, TANGERINE, static, each=11.0, cps=.06),
             c.t(W / 2, 96, f"{PROFILE['website'].split('//')[1]} · cards rendered {fmt_day(TODAY)}", "mono", 12, DIM, "middle")]
        return "".join(o)

    return c.render(build, BLINK)


# ------------------------------------------------------------------------------------------------ README
def link_file(label: str) -> str:
    return "link-" + label.lower().replace("é", "e") + ".svg"


def readme(d: dict, files: dict) -> str:
    def img(f, alt, width):
        return f'<img src="profile/cards/{f}" width="{width}" alt="{esc(alt)}"/>'
    views = (f'<img src="https://komarev.com/ghpvc/?username={USER}&amp;color=FF8A3D&amp;style=flat-square&amp;label=profile+views" alt="Profile views"/>')
    projects = "".join('<a href="' + esc(p["url"]) + '">' + img("project-" + p["repo"] + ".svg", p["repo"] + ": " + p["desc"], "49%") + "</a>"
                       + (" " if i % 2 == 0 else "<br/>\n") for i, p in enumerate(PROJECTS))
    buttons = "\n".join('<a href="' + esc(url) + '">' + img(link_file(label), label, "13.4%") + "</a>" for label, url, _ in LINKS)
    return f"""<!-- Generated by profile/render.py. Edit the script, not this file. -->
<div align="center">

{img("header.svg", f"{PROFILE['name']}: " + " · ".join(PROFILE['roles']), "100%")}

{views}

{img("about.svg", "About me, as a chat", "100%")}

{img("stack.svg", "Tech stack: 36 tools on three rings", "100%")}

{img("stats.svg", "GitHub stats and rank", "49%")} {img("languages.svg", "Most used languages", "49%")}

{img("streak.svg", "Contribution streak", "100%")}

{img("tetris.svg", "Contribution calendar, dropped in like Tetris", "100%")}

{img("activity.svg", "Contribution activity, last 60 days", "100%")}

{img("trophies.svg", "Trophy cabinet", "100%")}

{img("achievements.svg", "GitHub achievements", "100%")}

{img("impact.svg", "Impact by the numbers", "100%")}

{projects}
{buttons}

{img("footer.svg", FOOTER, "100%")}

</div>
"""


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
