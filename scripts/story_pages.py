"""
story_pages.py — a Gospel News Access page for every headline on the wire.

Plain English: tapping a wire story used to send the reader straight off to
another website. Now it opens our own short page first, at s/<slug>.html: the
headline, the photo (credited to its owner), the outlet's own short teaser, a
big button to read the full story at the outlet, then our reporting and more
headlines. World Newswire Press works the same way.

THE RULES
  - Only the outlet's own feed teaser is shown, credited to them. This script
    never fetches or copies an article.
  - Every page is noindex and appears in no sitemap or feed: it is a doorway
    to somebody else's reporting, not our article.
  - No BREAKING banner here. Pages are only rewritten when they change, so a
    banner could go stale.

TO SWITCH IT OFF: set STORY_PAGES = False and push. The next wire run makes
every card link straight out again and deletes the s/ folder.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import sys
import unicodedata

sys.path.insert(0, __file__.rsplit("/", 1)[0])
import gnalib as g  # noqa: E402

STORY_PAGES = True
FOLDER = "s"
MUSIC = ("gospel", "christian-music", "artist", "gospel-trade")

# Words too common to tell two stories apart, including the ones that appear
# in half of all faith headlines.
STOPWORDS = set("""
about above after again against all also amid and any are back been before being below between both
but can could did does down during each else ever few for from further get gets got had has have her
here hers him his how into its just last latest least like live made make makes many may more most
much must near new news nor not now off one only other our out over own per said same say says see
set she should since some still such take takes than that the their them then there these they this
those through told too two under until upon was watch way week were what when where which while who
why want happen morning night reveal share call help find someone please gone will with world would year years yet you your video day days today first big best
god lord jesus christ christian church faith gospel music song album artist pastor
""".split())


def slug(story: dict) -> str:
    """Short readable title plus a fingerprint of the link, so the address
    stays the same from one run to the next and never collides."""
    t = unicodedata.normalize("NFKD", story["title"]).encode("ascii", "ignore").decode().lower()
    base = ""
    for w in re.findall(r"[a-z0-9]+", t):
        if len(base) + len(w) + 1 > 60:
            break
        base = (base + "-" + w) if base else w
    return (base or "story") + "-" + hashlib.sha1(story["link"].encode("utf-8")).hexdigest()[:8]


def href(story: dict, depth: int = 0) -> str:
    """Where a tap on this wire story goes."""
    if not STORY_PAGES:
        return story["link"]
    return "../" * depth + "%s/%s.html" % (FOLDER, slug(story))


def attrs() -> str:
    """Our own page opens in the same tab; an outside site in a new one."""
    return "" if STORY_PAGES else ' rel="noopener" target="_blank"'


def outlet(story: dict) -> str:
    return (story.get("outlet") or story.get("source_feed") or "the publisher").strip()


def _plain(text: str) -> str:
    return re.sub(r"\W+", " ", text or "").strip().lower()


def teaser(story: dict) -> str:
    """The outlet's own teaser, without feed boilerplate. Empty when the feed
    only repeated the headline."""
    s = re.sub(r"\s*The post .{0,300}$", "", story.get("summary") or "", flags=re.S)
    s = re.sub(r"\s*Read all\s*$", "", s).strip()
    left = _plain(s)
    for part in (story["title"], outlet(story)):
        left = left.replace(_plain(part), "", 1).strip()
    return s if len(left) >= 20 else ""


def tokens(text: str) -> set:
    text = unicodedata.normalize("NFKD", (text or "").replace("’", "'")).encode("ascii", "ignore").decode().lower()
    out = set()
    for w in re.findall(r"[a-z0-9]+(?:'[a-z]+)?", text):
        w = re.sub(r"'s?$", "", w)
        if len(w) >= 3 and w not in STOPWORDS and not w.isdigit():
            if len(w) > 4 and w.endswith("s") and not w.endswith("ss"):
                w = w[:-1]
            out.add(w)
    return out


def _when(story: dict) -> str:
    """An exact time, never '2 hrs ago': these pages are not rebuilt hourly."""
    dt = g.parse_dt(story["published"]) or g.now_utc()
    return dt.astimezone(g.PACIFIC).strftime("%b %-d, %Y at %-I:%M %p Pacific")


def _ours(story: dict, ours: list[dict]):
    """Our own article whose headline shares the most words with this one (at
    least two); otherwise our newest article from when the story came in, so
    that publishing one article does not rewrite hundreds of pages."""
    ours = [a for a in ours if not a.get("sponsored")]
    want, best, n = tokens(story["title"]), None, 1
    for a in ours:
        k = len(want & tokens(a["title"]))
        if k > n:
            best, n = a, k
    if best or not ours:
        return best
    seen = story.get("first_seen") or story["published"]
    return next((a for a in ours if a["published"] <= seen), ours[0])


def _more(story: dict, pool: list[dict], toks: dict, limit: int = 5):
    """Related headlines, or the ones published just before this one."""
    mine, title = toks[story["id"]], _plain(story["title"])
    others = [s for s in pool if s["id"] != story["id"] and _plain(s["title"]) != title]
    hits = sorted(((len(mine & toks[s["id"]]), s["published"], s["id"], s) for s in others
                   if len(mine & toks[s["id"]]) >= 2), reverse=True)
    if hits:
        return "Related headlines", [h[3] for h in hits[:limit]]
    same = [s for s in others if s.get("category") == story.get("category")]
    older = [s for s in same if s["published"] <= story["published"]]
    return "More on the wire", (older or same)[:limit]


def _page(story: dict, pool: list[dict], toks: dict, ours: list[dict]) -> str:
    import layout as L
    src, link = g.esc(outlet(story)), g.esc(story["link"])
    img = story.get("image")
    blurb = teaser(story)
    music = story.get("category") in MUSIC
    sec = ("tech", "tech.html", "Faith & Tech") if story.get("category") == "tech" else \
          ("music", "music.html", "Music") if music else ("news", "news.html", "News")

    fig = ""
    if img:
        fig = ('<figure class="sp__fig"><img src="%s" alt="" referrerpolicy="no-referrer" '
               'onerror="this.parentNode.remove()"><figcaption>%s</figcaption></figure>'
               % (g.esc(img["url"]), g.esc(L._photo_credit(story))))
    brief = ('<div class="sp__brief"><h2>The short version, from %s</h2><p>%s</p></div>'
             % (src, g.esc(blurb))) if blurb else ""

    ours_html = ""
    a = _ours(story, ours)
    if a:
        pic = (a.get("image") or "").strip()
        pic = ('<img src="../%s" alt="%s" loading="lazy">' % (g.esc(pic), g.esc(a.get("image_alt", "")))
               if re.fullmatch(r"assets/img/[A-Za-z0-9._-]+\.(jpe?g|png|webp)", pic) else "")
        ours_html = ('%s<a class="sp__ours" href="../story/%s.html">%s<span><b>%s</b><em>%s</em></span></a>'
                     % (L.srule("From our newsroom"), g.esc(a["slug"]), pic, g.esc(a["title"]), g.esc(a.get("standfirst", ""))))

    head, more = _more(story, pool, toks)
    more_html = ""
    if more:
        more_html = L.srule(head, "../news.html", "Full wire") + '<ul class="sp__more">%s</ul>' % "".join(
            '<li><a href="%s">%s</a><span>%s &bull; %s</span></li>'
            % (g.esc(href(s, 1)), g.esc(s["title"]), g.esc(outlet(s)), g.esc(_when(s))) for s in more)

    url = "%s/%s/%s.html" % (g.SITE_URL, FOLDER, slug(story))
    desc = blurb or "%s: a headline from %s on the Gospel News Access wire." % (story["title"], outlet(story))
    return "".join([
        L.head(story["title"], desc, url, 1, None, img["url"] if img else None, robots="noindex, follow"),
        L.header(1), L.nav(sec[0], 1),
        f"""<main id="main" class="wrap"><article class="sp">
<p class="sp__crumb"><a href="../index.html">Front Page</a> &rsaquo; <a href="../{sec[1]}">{g.esc(sec[2])}</a> &rsaquo; On the wire</p>
<h1>{g.esc(story['title'])}</h1>
<p class="byline"><span class="byline__src">{src}</span><span class="byline__dot">&bull;</span><time datetime="{g.esc(story['published'])}">{g.esc(_when(story))}</time></p>
{fig}
{brief}
<p class="sp__cta"><a class="btn" href="{link}" rel="noopener" target="_blank">Read the full story at {src}&nbsp;&#8599;</a>
<small>Reported by {src}. Opens in a new tab, and Gospel News Access stays open here.</small></p>
{ours_html}
{more_html}
<p class="sp__ad">Reach gospel and faith readers here. <a href="../advertise.html">Advertise with Gospel News Access</a></p>
</article></main>
""",
        L.footer(1)])


_SIG = re.compile(r"<!-- sig:([0-9a-f]{40}) -->")
# The parts of a page that change with the clock, not with the story.
_CLOCK = re.compile(r'<p class="masthead__meta">.*?</p>|Page built .*? Pacific\.', re.S)


def render(pool: list[dict], ours: list[dict]) -> tuple[int, int, int]:
    """Write a page for every stored wire story; delete pages whose story has
    aged out. A page that has not changed is left alone, which keeps the
    half-hourly commits small. Returns (live, written, removed)."""
    root = os.path.join(g.ROOT, FOLDER)
    if not STORY_PAGES:
        n = len(os.listdir(root)) if os.path.isdir(root) else 0
        shutil.rmtree(root, ignore_errors=True)
        return 0, 0, n
    os.makedirs(root, exist_ok=True)
    toks = {s["id"]: tokens(s["title"]) for s in pool}
    want, written, removed = set(), 0, 0
    for s in pool:
        name = slug(s) + ".html"
        want.add(name)
        html = _page(s, pool, toks, ours)
        sig = hashlib.sha1(_CLOCK.sub("", html).encode("utf-8")).hexdigest()
        path = os.path.join(root, name)
        try:
            with open(path, encoding="utf-8") as fh:
                old = _SIG.search(fh.read())
        except OSError:
            old = None
        if old and old.group(1) == sig:
            continue
        g.write_text(path, html.replace("</body>", "<!-- sig:%s -->\n</body>" % sig))
        written += 1
    for name in os.listdir(root):
        if name not in want:
            os.remove(os.path.join(root, name))
            removed += 1
    return len(want), written, removed
