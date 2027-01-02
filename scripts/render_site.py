#!/usr/bin/env python3
"""
render_site.py — turns stored data into the actual website.

Plain English: the other scripts go and FETCH things. This one takes what they
fetched and writes the HTML files a browser opens. It is the only script that
writes a .html file, so every page is guaranteed the same header, the same
navigation and the same footer.

It is safe to run at any time. It never fetches anything and never invents
anything: if a piece of data is missing, the block that would have shown it is
left out entirely.

Usage:  python3 scripts/render_site.py
"""

from __future__ import annotations

import json
import os
import sys
from datetime import timedelta

sys.path.insert(0, __file__.rsplit("/", 1)[0])
import gnalib as g          # noqa: E402
import story_pages as sp  # noqa: E402
import layout as L          # noqa: E402

SITE = g.SITE_URL
HERO_MAX_AGE_HOURS = 72


def _js(v) -> str:
    return json.dumps(v if v is not None else "", ensure_ascii=False)


def cfg() -> dict:
    return g.read_json("data/site-config.json", {}) or {}


def stories() -> list[dict]:
    doc = g.read_json("data/articles.json", {"items": []}) or {"items": []}
    items = doc.get("items", [])
    items.sort(key=lambda s: s.get("published", ""), reverse=True)
    return items


def live_breaking(items, now):
    return [
        s for s in items
        if s.get("breaking") and s.get("breaking_expires_at")
        and (g.parse_dt(s["breaking_expires_at"]) or now) > now
    ]


# ---------------------------------------------------------------------------
# Structured data (the machine-readable description search engines read)
# ---------------------------------------------------------------------------
def org_schema() -> str:
    """
    NewsMediaOrganization — tells Google this is a news publisher, who owns it
    and where to find its policies. This is the block that supports E-E-A-T.
    """
    c = cfg().get("organization", {})
    obj = {
        "@context": "https://schema.org",
        "@type": "NewsMediaOrganization",
        "name": c.get("name", "Gospel News Access"),
        "url": SITE + "/",
        "description": "An independent gospel, Christian and faith news wire.",
        "ethicsPolicy": SITE + "/corrections.html",
        "correctionsPolicy": SITE + "/corrections.html",
        "masthead": SITE + "/masthead.html",
        "publishingPrinciples": SITE + "/about.html",
    }
    # Only real, supplied facts are ever added.
    if c.get("legal_name"):
        obj["legalName"] = c["legal_name"]
    if c.get("founded_year"):
        obj["foundingDate"] = str(c["founded_year"])
    # The publication is owned by an entity, not by a person. Never emit a
    # "founder" claim for the Senior Editor — he does not own the publication.
    if c.get("parent_company_name"):
        parent = {"@type": "Organization", "name": c["parent_company_name"]}
        if c.get("parent_company_legal_name"):
            parent["legalName"] = c["parent_company_legal_name"]
        obj["parentOrganization"] = parent
    contact = {}
    if c.get("email_general"):
        contact["email"] = c["email_general"]
    if c.get("phone"):
        contact["telephone"] = c["phone"]
    if contact:
        contact["@type"] = "ContactPoint"
        contact["contactType"] = "newsroom"
        obj["contactPoint"] = contact
    sm = [v for v in (cfg().get("social") or {}).values() if isinstance(v, str) and v.startswith("http")]
    if sm:
        obj["sameAs"] = sm
    return '<script type="application/ld+json">%s</script>' % json.dumps(obj, ensure_ascii=False)


def wire_itemlist_schema(items: list[dict], name: str, page_url: str) -> str:
    """
    ItemList — the honest way to describe an aggregated wire.

    NOTE ON A DELIBERATE DEVIATION FROM THE ORIGINAL SPEC:
    The brief asked for NewsArticle JSON-LD on every story. We do NOT do that
    for wire items, and the reason matters. NewsArticle tells Google "this
    publication wrote this article." For a headline that links to Religion
    News Service, that claim is false. Google treats a site that marks up
    other people's reporting as its own as a spam signal, and the penalty
    lands on the whole domain — the exact opposite of search dominance.
    ItemList is the correct, truthful markup for a curated list of links.

    NewsArticle IS used, correctly, on our own original reporting — see
    article_schema() below.
    """
    elements = []
    for i, s in enumerate(items[:30], start=1):
        elements.append({
            "@type": "ListItem",
            "position": i,
            "url": s["link"],
            "name": s["title"],
        })
    obj = {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "name": name,
        "url": page_url,
        "numberOfItems": len(elements),
        "itemListElement": elements,
    }
    return '<script type="application/ld+json">%s</script>' % json.dumps(obj, ensure_ascii=False)


def article_schema(a: dict) -> str:
    """NewsArticle — used ONLY on original reporting that we actually wrote."""
    obj = {
        "@context": "https://schema.org",
        "@type": "AdvertiserContentArticle" if a.get("sponsored") else "NewsArticle",
        "headline": a["title"],
        "datePublished": a["published"],
        "dateModified": a.get("updated") or a["published"],
        "url": "%s/story/%s.html" % (SITE, a["slug"]),
        "mainEntityOfPage": {"@type": "WebPage", "@id": "%s/story/%s.html" % (SITE, a["slug"])},
        "author": {"@type": "Organization", "name": a.get("byline", "Gospel News Access Staff")},
        "publisher": {
            "@type": "NewsMediaOrganization",
            "name": "Gospel News Access",
            "url": SITE + "/",
        },
        "description": a.get("standfirst", ""),
    }
    if a.get("image"):
        obj["image"] = [a["image"]]
    return '<script type="application/ld+json">%s</script>' % json.dumps(obj, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Chart strip (front page) — reads chart history, never a stale week
# ---------------------------------------------------------------------------
def chart_strip(depth: int = 0) -> str:
    hist = g.read_json("data/charts/history.json", {}) or {}
    charts = hist.get("charts", {})
    published = hist.get("last_published")
    if not charts or not published:
        return L.empty(
            "The GNA charts have not published yet",
            '<p>The first chart publishes once the reporter panel and the '
            'submission window have produced a full tracking week. Charts are '
            'published every Tuesday at 12:00 noon Pacific. '
            '<a href="%scharts/methodology.html">Read the methodology</a>.</p>'
            % L.rel(depth, ""),
        )

    def rows(chart_key, limit):
        entries = (charts.get(chart_key) or {}).get("entries", [])[:limit]
        out = []
        for e in entries:
            last = e.get("last_week")
            pos = e.get("current_position")
            if e.get("debut"):
                mv = '<span class="mv mv--new">NEW</span>'
            elif e.get("re_entry"):
                mv = '<span class="mv mv--re">RE</span>'
            elif last is None:
                mv = '<span class="mv mv--same">&ndash;</span>'
            elif last > pos:
                mv = '<span class="mv mv--up">&#9650;%d</span>' % (last - pos)
            elif last < pos:
                mv = '<span class="mv mv--down">&#9660;%d</span>' % (pos - last)
            else:
                mv = '<span class="mv mv--same">&ndash;</span>'
            out.append(
                '<div class="chartrow"><div class="chartrow__pos">%d</div>'
                '<div class="chartrow__t"><span class="chartrow__title">%s</span>'
                '<span class="chartrow__artist">%s</span></div>%s</div>'
                % (pos, g.esc(e.get("title", "")), g.esc(e.get("artist", "")), mv)
            )
        return "".join(out)

    week = g.esc(published)
    g20 = rows("gospel_20", 5)
    hot = rows("whats_hot", 3)
    parts = []
    if g20:
        parts.append(
            '<div class="strip"><div class="strip__hd"><h3>GNA Gospel 20</h3>'
            '<span class="strip__wk">Week of %s</span></div>%s'
            '<p style="margin:12px 0 0"><a class="more" href="%s">Full chart &rarr;</a></p></div>'
            % (week, g20, L.rel(depth, "charts.html"))
        )
    if hot:
        parts.append(
            '<div class="strip"><div class="strip__hd"><h3>What&rsquo;s Hot</h3>'
            '<span class="strip__wk">Fastest movers</span></div>%s'
            '<p style="margin:12px 0 0"><a class="more" href="%s">All 10 &rarr;</a></p></div>'
            % (hot, L.rel(depth, "charts.html"))
        )
    return "".join(parts)


def video_row(depth: int = 0, limit: int = 3) -> str:
    doc = g.read_json("data/videos.json", {"items": []}) or {"items": []}
    items = doc.get("items", [])[:limit]
    if not items:
        return L.empty(
            "The video wall is ready and waiting on its first channel",
            "<p>No YouTube channel has been connected yet. Add one to "
            "<code>data/video-sources.json</code> and videos appear here "
            "automatically within six hours. See "
            "<a href=\"%s\">the video page</a>.</p>" % L.rel(depth, "video.html"),
        )
    cards = []
    for v in items:
        cards.append(
            '<article class="vcard"><div class="vframe">'
            '<iframe src="https://www.youtube-nocookie.com/embed/%s" title="%s" '
            'loading="lazy" allow="accelerometer; clipboard-write; encrypted-media; '
            'gyroscope; picture-in-picture" allowfullscreen></iframe></div>'
            '<div class="vcard__body"><h3 class="vcard__hd">%s</h3>'
            '<p class="byline"><span class="byline__src">%s</span></p></div></article>'
            % (g.esc(v["video_id"]), g.esc(v["title"]), g.esc(v["title"]),
               g.esc(v.get("channel", "")))
        )
    return '<div class="vgrid">%s</div>' % "".join(cards)


# ---------------------------------------------------------------------------
# PAGE: front page
# ---------------------------------------------------------------------------
def featured_html(ours: list[dict]) -> tuple[str, str]:
    """An editor-pinned story shown large at the very top of the front page.
    A story opts in with "feature": true. The wire's lead slot keeps its own
    rule (a fresh faith story); this is the publisher choosing to lead with
    something. Returns (html, slug) - the slug so the grid below can skip it.
    Image path and focal point are validated; everything is escaped."""
    import re as _re
    for a in ours:
        if not a.get("feature"):
            continue
        img = (a.get("feature_image") or a.get("image") or "").strip()
        if not _re.fullmatch(r"assets/img/[A-Za-z0-9._-]+\.(jpe?g|png|webp)", img):
            continue
        focus = (a.get("feature_focus") or "").strip()
        style = ' style="object-position:%s"' % focus if _re.fullmatch(r"\d{1,3}% \d{1,3}%", focus) else ""
        href = "story/%s.html" % g.esc(a["slug"])
        html = (
            '<section class="feature%s" aria-label="Featured story">'
            '<a class="feature__img" href="%s"><img src="%s"%s alt="%s"></a>'
            '<div class="feature__copy"><p class="feature__tag">%s</p>'
            '<h2><a href="%s">%s</a></h2><p class="feature__dek">%s</p>'
            '<p class="feature__by">%s</p></div></section>'
            % (" feature--portrait" if a.get("feature_layout") == "portrait" else "",
               href, g.esc(img), style, g.esc(a.get("image_alt", "")),
               "Sponsored feature" if a.get("sponsored") else "Featured", href,
               g.esc(a["title"]), g.esc(a.get("standfirst", "")), g.esc(a.get("byline", ""))))
        return html, a["slug"]
    return "", ""


def render_index() -> None:
    now = g.now_utc()
    all_items = stories()
    breaking = live_breaking(all_items, now)

    # WHAT BELONGS ON THE FRONT PAGE.
    # The wire arrives newest-first, which hands the lead slot to whichever
    # publisher posts most often — and one verified trade feed also carries
    # general showbusiness. Without this, the front page of a gospel news wire
    # led with "Merriam-Webster Just Made Rickrolling Official".
    #
    # So the front page is ranked for relevance the way a front-page editor
    # ranks it. NOTHING IS DELETED: every story, including the ones scored
    # zero, still appears on news.html in plain date order.
    artists = g.gospel_artist_names()
    mixed = g.mixed_content_sources()
    scored = [(g.relevance(s, artists, mixed), s) for s in all_items]
    items = [s for score, s in scored if score >= 1]

    # THE 72-HOUR HERO RULE. The lead slot must never hold an old story, even
    # if the wire has gone quiet. The lead must also be clearly a faith or
    # gospel story (score 2 or better), never merely tolerable.
    fresh_cut = now - timedelta(hours=HERO_MAX_AGE_HOURS)
    fresh = [(sc, s) for sc, s in scored
             if (g.parse_dt(s["published"]) or now) >= fresh_cut]
    lead = None
    for want_photo in (True, False):
        for sc, s in fresh:
            if sc >= 2 and (s.get("image") or not want_photo):
                lead = s
                break
        if lead:
            break
    if lead is None:                       # nothing strong enough; take the best fresh one
        for sc, s in fresh:
            if sc >= 1:
                lead = s
                break

    rest = [s for s in items if not lead or s["id"] != lead["id"]]

    if lead:
        hero_html = L.hero(lead, now)
        grid_html = '<div class="grid">%s</div>' % "".join(L.card(s, now) for s in rest[:18])
        desc = g.strip_html(lead.get("summary") or lead["title"], 155)
        og_img = (lead.get("image") or {}).get("url")
    else:
        hero_html = L.empty(
            "The wire has no story fresh enough to lead with",
            "<p>Nothing on the wire was published in the last 72 hours, so the "
            "lead slot is deliberately empty rather than showing you something "
            "stale. The wire checks for new stories every 30 minutes.</p>",
        )
        grid_html = ""
        desc = ("Gospel, Christian and faith news, updated continuously. "
                "Music, the GNA charts, video and community development.")
        og_img = None

    schema = [org_schema()]
    if items:
        schema.append(wire_itemlist_schema(items, "Gospel News Access front page", SITE + "/"))

    html = [
        L.head("Gospel News Access — Gospel, Christian and Faith News Wire",
               desc, SITE + "/", 0, schema, og_img),
        L.breaking_banner(items, 0),
        L.header(0),
        L.nav("home", 0),
        '<main id="main" class="wrap">',
    ]
    feat_html, feat_slug = featured_html(originals())
    if feat_html:
        html.append(feat_html)
    if breaking and len(breaking) > 1:
        html.append(L.srule("Breaking"))
        html.append('<div class="grid">%s</div>'
                    % "".join(L.card(s, now) for s in breaking[:3]))

    html.append('<div class="frontsplit"><div>')
    html.append(hero_html)

    # OUR OWN REPORTING GOES ABOVE THE WIRE.
    # Everything below this block was written by somebody else and is credited
    # to them. This block is the only part of the front page that Gospel News
    # Access wrote, so it leads the aggregated headlines rather than following
    # them. Empty until data/originals.json holds a published story, and an
    # empty list renders nothing at all — no heading over a void.
    ours = originals()
    if ours:
        html.append(L.srule("Our Reporting", "news.html", "All our reporting"))
        html.append('<div class="grid">%s</div>'
                    % "".join(L.original_card(a, 0, now) for a in [x for x in ours if x['slug'] != feat_slug][:4]))

    if grid_html:
        html.append(L.srule("The Wire", "news.html", "Full wire"))
        html.append(grid_html)
    html.append("</div><aside>")
    html.append(chart_strip(0))
    html.append("</aside></div>")

    html.append(L.srule("Video", "video.html", "Video wall"))
    html.append(video_row(0))

    music = [s for s in items if s.get("category") in ("gospel", "christian-music", "artist", "gospel-trade")]
    if music:
        html.append(L.srule("Music", "music.html", "Music news"))
        html.append('<div class="grid">%s</div>' % "".join(L.card(s, now) for s in music[:6]))

    html.append("</main>")
    html.append(L.footer(0))
    g.write_text("index.html", "".join(html))


# ---------------------------------------------------------------------------
# PAGE: the full wire
# ---------------------------------------------------------------------------
def render_news() -> None:
    now = g.now_utc()
    items = stories()
    crumbs = L.breadcrumbs([("Front Page", SITE + "/"), ("News", SITE + "/news.html")])
    schema = [crumbs]
    if items:
        schema.append(wire_itemlist_schema(items, "Gospel News Access news wire", SITE + "/news.html"))

    html = [
        L.head("News Wire",
               "Every gospel, Christian and faith story on the Gospel News Access "
               "wire, newest first, updated every 30 minutes.",
               SITE + "/news.html", 0, schema),
        L.breaking_banner(items, 0),
        L.header(0),
        L.nav("news", 0),
        '<main id="main" class="wrap">',
        '<h1 class="prose" style="font-family:var(--serif);font-size:34px;margin:22px 0 4px">The Wire</h1>',
    ]

    # Our own reporting, first and separated. A reader must never have to guess
    # which stories on this page we wrote and which we are pointing at.
    ours = originals()
    if ours:
        html.append(L.srule("Our Reporting"))
        html.append('<div class="grid">%s</div>'
                    % "".join(L.original_card(a, 0, now) for a in ours[:12]))

    if items:
        newest = g.parse_dt(items[0]["published"]) or now
        html.append('<p class="dateline">%d stories &middot; newest %s &middot; '
                    'checked every 30 minutes</p>'
                    % (len(items), g.esc(g.human_age(newest, now))))
        by_day: dict[str, list] = {}
        for s in items:
            d = (g.parse_dt(s["published"]) or now).astimezone(g.PACIFIC).strftime("%A, %B %-d")
            by_day.setdefault(d, []).append(s)
        for day, group in list(by_day.items())[:8]:
            html.append(L.srule(day))
            html.append('<div class="grid">%s</div>'
                        % "".join(L.card(s, now) for s in group))
    else:
        html.append(L.empty(
            "The wire has not run yet",
            "<p>No stories have been fetched yet. The wire runs every 30 minutes "
            "on a schedule; the first run fills this page automatically. If this "
            "message is still here after an hour, check that the feeds have been "
            "verified.</p>"))
    html.append("</main>")
    html.append(L.footer(0))
    g.write_text("news.html", "".join(html))


# ---------------------------------------------------------------------------
# PAGE: music
# ---------------------------------------------------------------------------
def render_music() -> None:
    now = g.now_utc()
    items = [s for s in stories()
             if s.get("category") in ("gospel", "christian-music", "artist", "gospel-trade")]
    crumbs = L.breadcrumbs([("Front Page", SITE + "/"), ("Music", SITE + "/music.html")])
    schema = [crumbs]
    if items:
        schema.append(wire_itemlist_schema(items, "Gospel and Christian music news", SITE + "/music.html"))
    html = [
        L.head("Music",
               "Gospel and Christian music news, new releases and artist coverage, "
               "plus the GNA charts.",
               SITE + "/music.html", 0, schema),
        L.breaking_banner(stories(), 0),
        L.header(0),
        L.nav("music", 0),
        '<main id="main" class="wrap">',
        '<h1 class="prose" style="font-family:var(--serif);font-size:34px;margin:22px 0 4px">Music</h1>',
        '<p class="dateline">Gospel and Christian music news, releases and artists</p>',
        chart_strip(0),
    ]
    if items:
        html.append(L.srule("Music News", "news.html", "Full wire"))
        html.append('<div class="grid">%s</div>' % "".join(L.card(s, now) for s in items[:30]))
    else:
        html.append(L.empty(
            "No music stories on the wire yet",
            "<p>Music coverage appears here automatically as soon as the wire "
            "picks it up from the gospel and Christian music trade feeds.</p>"))
    html.append("</main>")
    html.append(L.footer(0))
    g.write_text("music.html", "".join(html))


def render_tech() -> None:
    now = g.now_utc()
    items = [s for s in stories()
             if s.get("category") == "tech"]
    crumbs = L.breadcrumbs([("Front Page", SITE + "/"), ("Faith & Tech", SITE + "/tech.html")])
    schema = [crumbs]
    if items:
        schema.append(wire_itemlist_schema(items, "Faith and technology news", SITE + "/tech.html"))
    html = [
        L.head("Faith & Tech",
               "AI, technology and the church: how new tools are changing worship, "
               "ministry and faith communities.",
               SITE + "/tech.html", 0, schema),
        L.breaking_banner(stories(), 0),
        L.header(0),
        L.nav("tech", 0),
        '<main id="main" class="wrap">',
        '<h1 class="prose" style="font-family:var(--serif);font-size:34px;margin:22px 0 4px">Faith &amp; Tech</h1>',
        '<p class="dateline">AI, technology and the church</p>',
    ]
    if items:
        html.append(L.srule("Faith & Tech News", "news.html", "Full wire"))
        html.append('<div class="grid">%s</div>' % "".join(L.card(s, now) for s in items[:30]))
    else:
        html.append(L.empty(
            "No faith and tech stories on the wire yet",
            "<p>Faith and technology coverage appears here automatically once the "
            "new tech feeds pass their safety check.</p>"))
    html.append("</main>")
    html.append(L.footer(0))
    g.write_text("tech.html", "".join(html))


# ---------------------------------------------------------------------------
# PAGE: video wall
# ---------------------------------------------------------------------------
def render_video() -> None:
    doc = g.read_json("data/videos.json", {"items": []}) or {"items": []}
    items = doc.get("items", [])
    crumbs = L.breadcrumbs([("Front Page", SITE + "/"), ("Video", SITE + "/video.html")])
    schema = [crumbs]

    # VideoObject JSON-LD per video. This — not the embed — is what puts a
    # video thumbnail next to a result in Google.
    for v in items[:40]:
        obj = {
            "@context": "https://schema.org",
            "@type": "VideoObject",
            "name": v["title"],
            "description": v.get("summary") or v["title"],
            "thumbnailUrl": v.get("thumbnail"),
            "uploadDate": v.get("published"),
            "embedUrl": "https://www.youtube-nocookie.com/embed/%s" % v["video_id"],
            "contentUrl": v.get("link"),
            "publisher": {"@type": "Organization", "name": v.get("channel", "")},
        }
        obj = {k: val for k, val in obj.items() if val}
        schema.append('<script type="application/ld+json">%s</script>'
                      % json.dumps(obj, ensure_ascii=False))

    html = [
        L.head("Video",
               "Gospel and Christian video — worship, performance, interviews and "
               "sermons from the channels Gospel News Access follows.",
               SITE + "/video.html", 0, schema),
        L.breaking_banner(stories(), 0),
        L.header(0),
        L.nav("video", 0),
        '<main id="main" class="wrap">',
        '<h1 class="prose" style="font-family:var(--serif);font-size:34px;margin:22px 0 4px">Video</h1>',
    ]
    if items:
        html.append('<p class="dateline">%d videos &middot; refreshed every six hours</p>' % len(items))
        cards = []
        for v in items:
            cards.append(
                '<article class="vcard"><div class="vframe">'
                '<iframe src="https://www.youtube-nocookie.com/embed/%s" title="%s" '
                'loading="lazy" allow="accelerometer; clipboard-write; encrypted-media; '
                'gyroscope; picture-in-picture" allowfullscreen></iframe></div>'
                '<div class="vcard__body"><h3 class="vcard__hd">'
                '<a href="%s" rel="noopener" target="_blank">%s</a></h3>'
                '<p class="byline"><span class="byline__src">%s</span>'
                '<span class="byline__dot">&bull;</span><time datetime="%s">%s</time></p>'
                '</div></article>'
                % (g.esc(v["video_id"]), g.esc(v["title"]), g.esc(v.get("link", "")),
                   g.esc(v["title"]), g.esc(v.get("channel", "")),
                   g.esc(v.get("published", "")),
                   g.esc(g.human_age(g.parse_dt(v.get("published")) or g.now_utc()))))
        html.append('<div class="vgrid">%s</div>' % "".join(cards))
        html.append('<p class="prose" style="font-size:13px;color:var(--paper-3)">'
                    'Videos play from the original creator&rsquo;s own YouTube player. '
                    'Gospel News Access does not re-host, download or watermark '
                    'anyone&rsquo;s footage.</p>')
    else:
        html.append(L.empty(
            "No channels are connected yet",
            "<p>This page is built and working — it simply has no channels to show "
            "yet. The video wall reads <code>data/video-sources.json</code>, which "
            "is currently an empty list on purpose.</p>"
            "<p><strong>To switch it on:</strong> add a YouTube channel ID to that "
            "file. The video script runs every six hours and the wall fills itself "
            "in. Nothing else needs to change.</p>"
            "<p>Videos always play from the original creator&rsquo;s own player. "
            "Gospel News Access does not re-host or watermark anyone&rsquo;s "
            "footage.</p>"))
    html.append("</main>")
    html.append(L.footer(0))
    g.write_text("video.html", "".join(html))


# ---------------------------------------------------------------------------
# A small helper for the pages that are mostly words
# ---------------------------------------------------------------------------
def prose_page(path: str, nav_key: str, title: str, description: str,
               body: str, depth: int = 0, crumbs=None, extra_schema=None,
               ads: bool = True, image: str | None = None) -> None:
    url = SITE + "/" + path
    # The photo Facebook and others show when the page is shared.
    image = (SITE + "/" + image) if image and not image.startswith("http") else image
    schema = []
    if crumbs:
        schema.append(L.breadcrumbs(crumbs))
    if extra_schema:
        schema.extend(extra_schema)
    html = [
        L.head(title, description, url, depth, schema, image, ads=ads),
        L.breaking_banner(stories(), depth),
        L.header(depth),
        L.nav(nav_key, depth),
        '<main id="main" class="wrap"><div class="prose">',
        body,
        "</div></main>",
        L.footer(depth),
    ]
    g.write_text(path, "".join(html))


def disabled_form(intro_html: str, fields_html: str, endpoint, submit_label: str) -> str:
    """
    Render a form. If no endpoint is configured the form shows its fields but
    CANNOT be submitted, and says so plainly.

    Why: this is a static website. There is no server behind it to catch a
    submission. A form that quietly posts nowhere is worse than no form at
    all — somebody believes they have sent you their music, or asked for help,
    and nothing arrived. So it is visibly switched off until it is real.
    """
    if endpoint:
        return ('<form class="form" method="POST" action="%s">%s%s'
                '<button class="btn" type="submit">%s</button></form>'
                % (g.esc(endpoint), intro_html, fields_html, g.esc(submit_label)))
    return (
        '<div class="note note--warn"><p><strong>This form is not switched on yet.</strong> '
        'The fields below show exactly what will be asked for. Submission is '
        'disabled on purpose until the destination inbox is connected, so that '
        'nothing you type disappears into nowhere.</p></div>'
        '<form class="form" onsubmit="return false">%s<fieldset disabled style="border:0;padding:0;margin:0">%s'
        '<button class="btn btn--disabled" type="button" disabled>%s &mdash; not yet active</button>'
        '</fieldset></form>' % (intro_html, fields_html, g.esc(submit_label))
    )


def field(name, label, kind="text", required=False, hint="", options=None, rows=0) -> str:
    req = ' <span class="req">*</span>' if required else ""
    r = " required" if required else ""
    hint_html = '<p class="hint">%s</p>' % hint if hint else ""
    if options:
        opts = "".join('<option>%s</option>' % g.esc(o) for o in options)
        ctl = '<select id="%s" name="%s"%s><option value="">Choose…</option>%s</select>' % (name, name, r, opts)
    elif rows:
        ctl = '<textarea id="%s" name="%s" rows="%d"%s></textarea>' % (name, name, rows, r)
    else:
        ctl = '<input id="%s" name="%s" type="%s"%s>' % (name, name, kind, r)
    return ('<div class="field"><label for="%s">%s%s</label>%s%s</div>'
            % (name, g.esc(label), req, ctl, hint_html))


# ---------------------------------------------------------------------------
# PAGE: charts
# ---------------------------------------------------------------------------
CHART_META = [
    ("gospel_20", "GNA Gospel 20", 20,
     "The twenty biggest gospel records in the country this week."),
    ("christian_20", "GNA Christian 20", 20,
     "The twenty biggest Christian and worship records this week."),
    ("albums_20", "GNA Albums 20", 20,
     "The twenty biggest gospel and Christian albums this week."),
    ("whats_hot", "What's Hot", 10,
     "Ten slots, fastest movers only. Nothing sits here on reputation."),
]


def _chart_table(entries: list[dict]) -> str:
    rows = []
    for e in entries:
        pos, last = e.get("current_position"), e.get("last_week")
        if e.get("debut"):
            mv = '<span class="mv mv--new">NEW</span>'
        elif e.get("re_entry"):
            mv = '<span class="mv mv--re">RE</span>'
        elif last is None:
            mv = '<span class="mv mv--same">&ndash;</span>'
        elif last > pos:
            mv = '<span class="mv mv--up">&#9650;%d</span>' % (last - pos)
        elif last < pos:
            mv = '<span class="mv mv--down">&#9660;%d</span>' % (pos - last)
        else:
            mv = '<span class="mv mv--same">&ndash;</span>'
        bullet = ' <span title="upward mover" style="color:var(--gold)">&#9679;</span>' if e.get("bullet") else ""
        rows.append(
            '<tr><td class="pos">%d</td><td>%s</td>'
            '<td><span class="ttl">%s</span>%s<br><span class="art">%s</span></td>'
            '<td class="num">%s</td><td class="num">%d</td><td class="num">%d</td>'
            '<td class="art">%s</td></tr>'
            % (pos, mv, g.esc(e.get("title", "")), bullet, g.esc(e.get("artist", "")),
               last if last else "&ndash;", e.get("peak_position", pos),
               e.get("weeks_on_chart", 1), g.esc(e.get("label_or_independent", "")))
        )
    return (
        '<div class="tablewrap"><table class="charttable">'
        '<thead><tr><th style="text-align:right">#</th><th>Move</th><th>Title / Artist</th>'
        '<th style="text-align:right">Last</th><th style="text-align:right">Peak</th>'
        '<th style="text-align:right">Wks</th><th>Label</th></tr></thead>'
        '<tbody>%s</tbody></table></div>' % "".join(rows)
    )


def render_charts() -> None:
    hist = g.read_json("data/charts/history.json", {}) or {}
    charts = hist.get("charts", {})
    published = hist.get("last_published")
    body = ['<h1>The GNA Charts</h1>']

    if published:
        body.append('<p class="dateline">Chart week of %s &middot; published Tuesdays '
                    'at 12:00 noon Pacific</p>' % g.esc(published))
    body.append(
        '<p class="lede">Four weekly charts, measured by Gospel News Access. '
        'These are our own charts &mdash; our own measuring instrument. They are '
        'not derived from, licensed from, or dependent on any other '
        'publication&rsquo;s chart.</p>'
        '<p><a href="charts/methodology.html">How these charts are built</a> '
        '&middot; <a href="charts/panel.html">Who reports to us</a> '
        '&middot; <a href="submit-music.html">Submit your music</a></p>')

    if not charts:
        body.append(L.empty(
            "No chart has published yet",
            "<p>The chart engine is built, tested and scheduled &mdash; it runs "
            "every Tuesday at 12:00 noon Pacific. It has not yet published a "
            "chart because it has not yet received a full tracking week of "
            "data.</p>"
            "<p>We will not publish an invented chart to fill this space. A chart "
            "with no measurement behind it is not a chart. What appears here will "
            "be the real result of real reported spins, real streaming movement "
            "and real release activity.</p>"
            "<p>Two things start the clock: radio and streaming programmers "
            "joining the <a href=\"charts/panel.html\">reporter panel</a>, and "
            "artists and labels <a href=\"submit-music.html\">submitting "
            "music</a>.</p>"))
        # Bridge while the first GNA chart is measured (Terry, Nov 11 2026):
        # point readers to Billboard's gospel charts, linked, never copied.
        body.append(
            '<h2>While our first chart is measured</h2>'
            '<p>Until the first GNA Chart publishes later this month, follow the '
            'industry&rsquo;s weekly gospel rankings at Billboard. These are '
            'Billboard&rsquo;s charts, on Billboard&rsquo;s site; we link to them '
            'and report on them in our news coverage.</p><ul>'
            '<li><a href="https://www.billboard.com/charts/gospel-songs/" rel="noopener">Billboard Hot Gospel Songs</a></li>'
            '<li><a href="https://www.billboard.com/charts/gospel-albums/" rel="noopener">Billboard Top Gospel Albums</a></li>'
            '<li><a href="https://www.billboard.com/charts/gospel-airplay/" rel="noopener">Billboard Gospel Airplay</a></li>'
            '<li><a href="https://www.billboard.com/charts/gospel-streaming-songs/" rel="noopener">Billboard Gospel Streaming Songs</a></li>'
            '</ul>'
            '<div class="note"><h3>Artists and labels: be on the first GNA Chart</h3>'
            '<p>Submissions open this week through one secure form, reviewed by our '
            'music desk. <a href="submit-music.html">See what we ask for</a> and '
            '<a href="press/gna-charts-launch-music-submissions.html">read the announcement</a>.</p></div>')
    else:
        for key, name, size, blurb in CHART_META:
            entries = (charts.get(key) or {}).get("entries", [])
            body.append('<h2 id="%s">%s</h2>' % (key.replace("_", "-"), g.esc(name)))
            body.append("<p>%s</p>" % g.esc(blurb))
            if entries:
                body.append(_chart_table(entries))
            else:
                body.append(L.empty("This chart has no entries this week",
                                    "<p>Not enough measured activity to fill it. "
                                    "It is left empty rather than padded.</p>"))
        recurrents = hist.get("recurrents", [])
        if recurrents:
            body.append("<h2>Recurrents</h2>")
            body.append("<p>Titles that have spent more than 20 weeks on a chart and "
                        "remain popular move here, so long-running records do not "
                        "block new music from charting.</p>")
            body.append(_chart_table(recurrents))

    body.append(
        '<div class="declaration">Gospel News Access does not accept payment for '
        'chart consideration, chart position, or reporter panel membership. Any '
        'offer to buy placement will be declined and may be reported.</div>')

    prose_page("charts.html", "charts", "The GNA Charts",
               "The four Gospel News Access charts — GNA Gospel 20, GNA Christian 20, "
               "GNA Albums 20 and What's Hot. Published every Tuesday at noon Pacific.",
               "".join(body), 0,
               [("Front Page", SITE + "/"), ("Charts", SITE + "/charts.html")])


def render_methodology() -> None:
    c = cfg().get("charts", {})
    panel = c.get("editorial_panel") or []
    if panel:
        panel_html = "<ul>%s</ul>" % "".join("<li>%s</li>" % g.esc(p) for p in panel)
    else:
        panel_html = ('<p>The editorial desk is not yet seated. Until it is, the '
                      'editorial input is zero and the charts are produced entirely '
                      'by the three measured inputs above. This is stated here '
                      'rather than left vague, because a reader is entitled to know '
                      'exactly who can and cannot influence a position.</p>')

    body = f"""<h1>How the GNA Charts Are Built</h1>
<p class="lede">This page exists so that anyone &mdash; an artist, a label, a radio
programmer, a reader &mdash; can see exactly how a position on a Gospel News Access
chart is arrived at. Nothing here is hidden.</p>

<div class="declaration">Gospel News Access does not accept payment for chart
consideration, chart position, or reporter panel membership. Any offer to buy
placement will be declined and may be reported.</div>

<h2>What these charts are</h2>
<p>Four weekly charts: the <strong>GNA Gospel 20</strong>, the <strong>GNA
Christian 20</strong>, the <strong>GNA Albums 20</strong>, and <strong>What&rsquo;s
Hot</strong> (ten slots, fastest movers only).</p>
<p>They are Gospel News Access&rsquo;s own charts &mdash; our own measuring
instrument. They are <strong>not</strong> derived from, licensed from, or dependent
on any other publication&rsquo;s chart.</p>

<h2>What is measured, and how much each part counts</h2>
<table class="dtable">
<thead><tr><th>Input</th><th>Weight</th><th>What it actually is</th></tr></thead>
<tbody>
<tr><td><strong>Reporter panel</strong></td><td>40%</td>
<td>Gospel radio stations, syndicated shows, streaming programmers and DJs who
voluntarily report their weekly spin counts to us. Every reporter is named
publicly on the <a href="panel.html">reporter panel page</a>.</td></tr>
<tr><td><strong>Streaming and video momentum</strong></td><td>35%</td>
<td>Week-over-week <strong>change</strong>, never cumulative totals. This matters:
if you count total plays, a 20-year-old classic sits at number one forever and
no new record can ever chart. We measure movement, not accumulation.</td></tr>
<tr><td><strong>Release and submission activity</strong></td><td>15%</td>
<td>New releases, radio singles worked to programmers, and material submitted
through <a href="../submit-music.html">the submission form</a>.</td></tr>
<tr><td><strong>Editorial desk</strong></td><td>10%</td>
<td>Human judgement, applied last. Every single adjustment is written down with
a one-line reason in a public log.</td></tr>
</tbody></table>

<h2>The editorial desk cannot rescue a record</h2>
<p>The editorial input is capped at 10%, and the chart is built so that it
computes and publishes correctly <strong>with the editorial input at zero</strong>.
The three measured inputs alone produce a valid chart. If nobody touches it in a
given week, it still goes out on time.</p>
{panel_html}

<h2>The tracking week</h2>
<p>Friday 12:00 AM Pacific through Thursday 11:59 PM Pacific.</p>
<p>Submission cutoff is <strong>Thursday 11:59 PM Pacific</strong>. Anything
arriving after that is considered in the following week &mdash; it is not lost.</p>
<p>Charts publish every <strong>Tuesday at 12:00 noon Pacific</strong>, without
exception.</p>

<h2>How reporter spins are normalised</h2>
<p>A station reaching two million people and a station reaching eight thousand
cannot both count as &ldquo;one spin&rdquo;. Reported spins are weighted by station
tier:</p>
<table class="dtable">
<thead><tr><th>Tier</th><th>What it means</th><th>Weight</th></tr></thead>
<tbody>
<tr><td>Tier A</td><td>Major-market terrestrial radio and nationally syndicated shows</td><td>&times;1.00</td></tr>
<tr><td>Tier B</td><td>Regional and secondary-market terrestrial stations</td><td>&times;0.65</td></tr>
<tr><td>Tier C</td><td>Local, community, internet-only radio and individual programmers/DJs</td><td>&times;0.35</td></tr>
</tbody></table>
<p>A reporter&rsquo;s tier is recorded on the <a href="panel.html">panel page</a>
alongside their name. Tier is assigned on measurable reach, never on
relationship, and never on payment.</p>

<h2>How long a record stays</h2>
<ul>
<li>A title falls off after <strong>20 weeks</strong> on a chart, unless it is
still in the top 10.</li>
<li>Long-running titles move to a <strong>Recurrents</strong> list, so that a
record everybody already knows does not block a new one from charting.</li>
<li>A title returning after falling off is flagged <strong>RE</strong> and
<strong>resumes its previous peak</strong> &mdash; its history is not erased.</li>
<li>A first appearance is flagged <strong>NEW</strong>.</li>
<li>A title moving upward carries a <strong>bullet</strong>.</li>
</ul>
<p><strong>Weeks on chart</strong> and <strong>peak position</strong> are real
running totals kept in a file that persists from week to week. They are never
recalculated from scratch. A chart that recomputes its own history each week is
producing fiction, and we will not do that.</p>

<h2>Streaming sources, and a note on permission</h2>
<p>Before any platform is used as a chart input, we read that platform&rsquo;s own
developer terms on ranking and chart creation. If the terms do not permit it, the
source is dropped and its share of the weight is redistributed across the
remaining measured inputs. We do not use a source quietly and hope.</p>
<p>The current status of every candidate source &mdash; including which ones are
switched off and why &mdash; is recorded in
<code>data/chart-sources.json</code> in our public repository.</p>

<h2>If you think a position is wrong</h2>
<p>Tell us and we will check it. Send the chart name, the chart week, the title
and artist, and what you believe the correct figure is. Data errors are corrected
openly and the correction is noted on our
<a href="../corrections.html">corrections page</a>.</p>
{_contact_line('email_charts', 'Chart data questions')}

<h2>What will get you removed</h2>
<p>Falsified spin reports, or any attempt to buy a position, end a
reporter&rsquo;s participation permanently and the removal is stated publicly on
the panel page.</p>
"""
    prose_page("charts/methodology.html", "charts", "Chart Methodology",
               "Exactly how a position on a Gospel News Access chart is calculated: "
               "the four weighted inputs, the tracking week, and the rules.",
               body, 1,
               [("Front Page", SITE + "/"), ("Charts", SITE + "/charts.html"),
                ("Methodology", SITE + "/charts/methodology.html")])


def _contact_line(key: str, label: str) -> str:
    """Render a contact line only if a real address exists. Otherwise nothing."""
    addr = (cfg().get("organization") or {}).get(key)
    if not addr:
        return ('<div class="note"><p>A dedicated inbox for this is being set up. '
                'Until it is live we are not printing an address here, because an '
                'address that nobody reads is worse than none.</p></div>')
    return '<p><strong>%s:</strong> <a href="mailto:%s">%s</a></p>' % (
        g.esc(label), g.esc(addr), g.esc(addr))


def render_panel() -> None:
    reporters = g.read_json("data/reporters.json", {"reporters": []}) or {"reporters": []}
    rows = reporters.get("reporters", [])
    body = ["<h1>The GNA Reporter Panel</h1>",
            '<p class="lede">These are the radio stations, syndicated shows, '
            'streaming programmers and DJs who voluntarily report their weekly '
            'spin counts to Gospel News Access. Their reporting is 40% of every '
            'chart position.</p>',
            '<p>We name every reporter publicly. A chart whose panel is secret '
            'cannot be checked by anybody, and a chart nobody can check is just an '
            'opinion with numbers on it.</p>']

    if rows:
        trs = "".join(
            '<tr><td><strong>%s</strong></td><td>%s</td><td>%s</td><td>%s</td></tr>'
            % (g.esc(r.get("name", "")), g.esc(r.get("market", "")),
               g.esc(r.get("tier", "")), g.esc(r.get("reporting_since", "")))
            for r in rows)
        body.append('<table class="dtable"><thead><tr><th>Reporter</th><th>Market</th>'
                    '<th>Tier</th><th>Reporting since</th></tr></thead>'
                    '<tbody>%s</tbody></table>' % trs)
    else:
        body.append(L.empty(
            "The panel is being built now",
            "<p>No reporters have joined yet, so none are listed. We are not "
            "listing stations that have not agreed to report &mdash; naming a "
            "station that never signed up would be a lie about our own chart.</p>"
            "<p>This page fills in as real reporters join.</p>"))

    body.append("""<h2>Who can join</h2>
<p>Gospel and Christian radio stations, syndicated programmes, streaming
programmers, and working DJs who can report an honest weekly spin count.</p>

<h2>What reporting involves</h2>
<ul>
<li>One weekly report of what you actually played and how many times.</li>
<li>Submitted by Thursday 11:59 PM Pacific, covering Friday through Thursday.</li>
<li>Your station is named publicly on this page, with its market and tier.</li>
</ul>

<h2>What it costs</h2>
<div class="declaration">Gospel News Access does not accept payment for chart
consideration, chart position, or reporter panel membership. Any offer to buy
placement will be declined and may be reported.</div>
<p>Panel membership is free and always will be. Nobody buys their way onto this
page, and no reporter receives anything of value for reporting.</p>

<h2>How tiers are set</h2>
<p>Tier is assigned on measurable reach alone &mdash; never on relationship, never
on payment. The weighting is published in full on the
<a href="methodology.html">methodology page</a>.</p>

<h2>Falsified reports</h2>
<p>A falsified spin report ends participation permanently, and the removal is
stated publicly on this page. The charts are only worth something if the numbers
behind them are real.</p>
""")
    body.append(_contact_line("email_charts", "Reporter panel enquiries"))
    prose_page("charts/panel.html", "charts", "Reporter Panel",
               "The named radio stations, shows and programmers who report weekly "
               "spin counts to the Gospel News Access charts.",
               "".join(body), 1,
               [("Front Page", SITE + "/"), ("Charts", SITE + "/charts.html"),
                ("Reporter Panel", SITE + "/charts/panel.html")])


# ---------------------------------------------------------------------------
# PAGE: submit music
# ---------------------------------------------------------------------------
def render_submit_music() -> None:
    endpoint = (cfg().get("forms") or {}).get("music_submission_endpoint")
    fields = "".join([
        field("artist", "Artist name", required=True),
        field("track_title", "Track title", required=True),
        field("release_date", "Release date", "date", required=True),
        field("label_or_independent", "Label or independent", required=True,
              hint="Write the label name, or the word Independent."),
        field("isrc", "ISRC", hint="If you have one. Leave blank if not — it is not required."),
        field("streaming_links", "Streaming links", rows=3, required=True,
              hint="Spotify, Apple Music, YouTube, Audiomack — whatever is live."),
        field("radio_single", "Is this being worked to radio as a single?",
              required=True, options=["Yes", "No"]),
        field("contact_email", "Contact email", "email", required=True,
              hint="Where we reply. This is not published."),
        field("press_photo", "Press photo URL", required=True,
              hint="A link to a high-resolution photo we are permitted to use."),
        field("bio", "One-paragraph biography", rows=5, required=True),
    ])
    intro = ""
    tracking = _tracking_week_text()
    body = f"""<h1>Submit Music to the GNA Charts</h1>
<p class="lede">Any gospel or Christian artist, label, publicist or manager may
submit. Submission is free.</p>

<div class="declaration">Gospel News Access does not accept payment for chart
consideration, chart position, or reporter panel membership. Any offer to buy
placement will be declined and may be reported.</div>

<h2>Before you submit, two honest things</h2>
<ul>
<li><strong>Submitting does not guarantee charting.</strong> Submission counts
toward the release and submission input, which is 15% of a chart position. The
other 85% is reported radio spins and measured streaming movement. Nobody can
submit their way onto a chart.</li>
<li><strong>The current tracking week is {g.esc(tracking)}.</strong> Submissions
received after Thursday 11:59 PM Pacific are considered in the following week.
Nothing is thrown away.</li>
</ul>

{disabled_form(intro, fields, endpoint, "Submit music")}

<h2>What happens after you submit</h2>
<ol>
<li>You receive an automatic reply confirming which tracking week your
submission falls into, and restating that submission does not guarantee
charting.</li>
<li>Your record is added to the release and submission pool for that week.</li>
<li>If it charts, it appears on the following Tuesday at 12:00 noon Pacific.</li>
</ol>
<p>Submissions are stored in <code>data/submissions/</code>. Your contact email
and any private material are never published.</p>
<p>How positions are calculated is set out in full on the
<a href="charts/methodology.html">chart methodology page</a>.</p>
"""
    prose_page("submit-music.html", "submit", "Submit Music",
               "Submit gospel or Christian music for consideration on the GNA charts. "
               "Free to submit; submission does not guarantee charting.",
               body, 0,
               [("Front Page", SITE + "/"), ("Submit Music", SITE + "/submit-music.html")])


def _tracking_week_text() -> str:
    """The current Friday 12:00 AM – Thursday 11:59 PM Pacific window."""
    now = g.now_pacific()
    days_since_friday = (now.weekday() - 4) % 7  # Monday=0 ... Friday=4
    start = (now - timedelta(days=days_since_friday)).replace(
        hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=6)
    return "%s through %s Pacific" % (start.strftime("%A, %B %-d"), end.strftime("%A, %B %-d"))


# ---------------------------------------------------------------------------
# PAGES: the CDC
#
# SAFETY: people in crisis may act on what these pages say. A programme listed
# that does not exist, or a number that rings nowhere, does real harm to
# somebody already in trouble. So every fact is read from site-config.json and
# a missing fact renders as NOTHING — never a placeholder, never a guess.
# ---------------------------------------------------------------------------
def _cdc_facts(block: dict) -> str:
    """Render only the contact facts that genuinely exist."""
    out = []
    if block.get("address"):
        out.append("<p><strong>Address:</strong> %s</p>" % g.esc(block["address"]))
    if block.get("phone"):
        out.append('<p><strong>Phone:</strong> <a href="tel:%s">%s</a></p>'
                   % (g.esc(block["phone"]), g.esc(block["phone"])))
    if block.get("email"):
        out.append('<p><strong>Email:</strong> <a href="mailto:%s">%s</a></p>'
                   % (g.esc(block["email"]), g.esc(block["email"])))
    if block.get("hours"):
        out.append("<p><strong>Hours:</strong> %s</p>" % g.esc(block["hours"]))
    if not out:
        return ('<div class="note note--warn"><p><strong>We are not printing an '
                'address or phone number here yet.</strong> Publishing one that has '
                'not been confirmed would send somebody who needs help to a door '
                'that does not open or a number that does not ring. The details go '
                'up the moment they are confirmed.</p></div>')
    return "".join(out)


def _cdc_programs(block: dict, who: str) -> str:
    programs = block.get("programs") or []
    if not programs:
        return ('<div class="note note--warn"><p><strong>The programme list is '
                'being confirmed and is deliberately blank.</strong></p>'
                '<p>We will not list a service that %s cannot actually deliver '
                'today. If you are in need right now, please contact us directly '
                'rather than relying on this page &mdash; and if your need is urgent, '
                'contact your local emergency services or an established local '
                'agency, who can help immediately.</p></div>' % g.esc(who))
    out = []
    for p in programs:
        out.append("<h3>%s</h3><p>%s</p>" % (g.esc(p.get("name", "")), g.esc(p.get("description", ""))))
        if p.get("eligibility"):
            out.append("<p><strong>Who it is for:</strong> %s</p>" % g.esc(p["eligibility"]))
        if p.get("contact"):
            out.append("<p><strong>How to reach it:</strong> %s</p>" % g.esc(p["contact"]))
    return "".join(out)


def _donate_block() -> str:
    if (cfg().get("cdc") or {}).get("donations_enabled"):
        return ""  # a real processor would be wired in here
    return ('<h2>Giving</h2><div class="note note--warn">'
            '<p><strong>Online giving is not switched on yet.</strong> The button '
            'below is deliberately disabled. We will not take a card payment '
            'through a link that has no real payment processor behind it.</p>'
            '<p><button class="btn btn--disabled" type="button" disabled>'
            'Donate &mdash; not yet active</button></p></div>')


def render_cdc() -> None:
    conf = cfg().get("cdc") or {}
    crumbs = [("Front Page", SITE + "/"), ("CDC", SITE + "/cdc/index.html")]

    body = """<h1>Community Development</h1>
<p class="lede">Gospel News Access supports two community development centres.
This section is how to find them and what they actually do.</p>
<div class="note"><p>Everything on these pages is either confirmed or it is not
here. We do not list a programme, a partner, a phone number or an address that
has not been verified &mdash; because somebody in real need may act on what they
read on this page.</p></div>
<h2>The two centres</h2>
<h3><a href="gospel-news-access/index.html">Gospel News Access CDC</a></h3>
<p>The community development arm of Gospel News Access.</p>
<h3><a href="his-presence-fire/index.html">His Presence Fire Ministries CDC</a></h3>
<p>The community development arm of His Presence Fire Ministries.</p>
"""
    prose_page("cdc/index.html", "cdc", "Community Development",
               "The two community development centres supported by Gospel News Access.",
               body, 1, crumbs, ads=False)  # charity pages stay ad-free

    # --- Gospel News Access CDC ---
    b = conf.get("gospel_news_access") or {}
    body = f"""<h1>Gospel News Access CDC</h1>
<p class="lede">The community development arm of Gospel News Access.</p>
<h2>Contact</h2>
{_cdc_facts(b)}
<h2>Programmes and services</h2>
{_cdc_programs(b, 'this centre')}
{_partners_block(b)}
{_donate_block()}
<h2>Get in touch</h2>
{disabled_form('', ''.join([
    field('name', 'Your name', required=True),
    field('email', 'Email', 'email', required=True),
    field('phone', 'Phone', 'tel'),
    field('message', 'How can we help?', rows=5, required=True),
]), (cfg().get('forms') or {}).get('cdc_contact_endpoint'), 'Send')}
"""
    # The full CDC sites live in cdc/<slug>/ and are not generated
    # here. This used to rebuild a thin flat page every hour and
    # overwrite them.

    # --- His Presence Fire Ministries CDC ---
    b = conf.get("his_presence_fire") or {}
    services = ""
    if b.get("service_times_public"):
        services = "<h2>Service times</h2><p>%s</p>" % g.esc(b["service_times_public"])
    # THE ZOOM RULE: a meeting ID, dial-in number or password is NEVER printed
    # here or anywhere else on this site. The link is sent on request.
    zoom = ('<h2>Thursday service online</h2>'
            '<div class="note"><p>%s</p><p>Ask us for the link using the form below '
            'and we will send it to you directly.</p></div>'
            % g.esc(b.get("zoom_note") or
                    "Thursday service is held online. The link is sent on request — "
                    "it is never published on this site."))
    body = f"""<h1>His Presence Fire Ministries CDC</h1>
<p class="lede">The community development arm of His Presence Fire Ministries.</p>
<h2>Contact</h2>
{_cdc_facts(b)}
{services}
{zoom}
<h2>Programmes and services</h2>
{_cdc_programs(b, 'this ministry')}
{_partners_block(b)}
{_donate_block()}
<h2>Request the service link, or get in touch</h2>
{disabled_form('', ''.join([
    field('name', 'Your name', required=True),
    field('email', 'Email', 'email', required=True),
    field('reason', 'What are you contacting us about?', required=True,
          options=['Request the Thursday service link', 'Programmes and services',
                   'Volunteering', 'Something else']),
    field('message', 'Message', rows=5),
]), (cfg().get('forms') or {}).get('cdc_contact_endpoint'), 'Send')}
"""
    # The full CDC sites live in cdc/<slug>/ and are not generated
    # here. This used to rebuild a thin flat page every hour and
    # overwrite them.


def _partners_block(b: dict) -> str:
    partners = b.get("partners") or []
    if not partners:
        return ""   # renders as nothing — never a fake partner logo wall
    return ("<h2>Partners</h2><ul>%s</ul>"
            % "".join("<li>%s</li>" % g.esc(p) for p in partners))


# ---------------------------------------------------------------------------
# PAGE: church directory
#
# THE SOURCING RULE, enforced here in code:
#   An entry marked "Unverified" renders with NO contact detail at all —
#   no website, no service times, no social. Only the name and location.
#   A wrong detail sends somebody to the wrong church on a Sunday morning.
# ---------------------------------------------------------------------------
CONF_LABEL = {
    "confirmed": ("Confirmed current", "pill--confirmed"),
    "likely": ("Likely current", "pill--likely"),
    "unverified": ("Unverified", "pill--unverified"),
}


def render_churches() -> None:
    doc = g.read_json("data/churches-public.json", {"churches": []}) or {"churches": []}
    rows = doc.get("churches", [])
    body = ["<h1>Church Directory</h1>",
            '<p class="lede">A public directory of gospel and Christian churches. '
            'Everything listed here comes from the church&rsquo;s own public page or '
            'from a church that asked to be listed.</p>',
            '<p><a href="churches/join.html">Add your church &rarr;</a></p>']

    if rows:
        trs = []
        for ch in rows:
            conf = (ch.get("confidence") or "unverified").lower()
            label, cls = CONF_LABEL.get(conf, CONF_LABEL["unverified"])
            loc = ", ".join(x for x in [ch.get("city"), ch.get("state"), ch.get("country")] if x)

            # An unverified entry shows NO contact detail. This is the rule.
            if conf == "unverified":
                detail = ('<span style="color:var(--paper-3)">Contact details are '
                          'withheld until this entry is verified.</span>')
            else:
                bits = []
                if ch.get("website"):
                    bits.append('<a href="%s" rel="noopener nofollow" target="_blank">Website</a>'
                                % g.esc(ch["website"]))
                if ch.get("service_times"):
                    bits.append(g.esc(ch["service_times"]))
                for handle in (ch.get("social") or []):
                    bits.append('<a href="%s" rel="noopener nofollow" target="_blank">%s</a>'
                                % (g.esc(handle.get("url", "")), g.esc(handle.get("platform", "Social"))))
                detail = " &middot; ".join(bits) or "&mdash;"

            verified_note = ""
            if ch.get("verified_date"):
                verified_note = ('<br><span style="font-size:11px;color:var(--paper-3)">'
                                 'Verified %s%s</span>'
                                 % (g.esc(ch["verified_date"]),
                                    " &middot; " + g.esc(ch["verified_method"]) if ch.get("verified_method") else ""))
            trs.append(
                '<tr><td><strong>%s</strong>%s</td><td>%s</td><td>%s</td>'
                '<td><span class="pill %s">%s</span>%s</td><td>%s</td></tr>'
                % (g.esc(ch.get("name", "")),
                   "<br><span class='art'>%s</span>" % g.esc(ch["senior_pastor"]) if ch.get("senior_pastor") else "",
                   g.esc(loc), g.esc(ch.get("denomination", "")),
                   cls, g.esc(label), verified_note, detail))
        body.append('<div class="tablewrap"><table class="dtable"><thead><tr>'
                    '<th>Church / Senior Pastor</th><th>Location</th><th>Denomination</th>'
                    '<th>Confidence</th><th>Public details</th></tr></thead>'
                    '<tbody>%s</tbody></table></div>' % "".join(trs))
    else:
        body.append(L.empty(
            "The directory is open and has no entries yet",
            "<p>This directory is built and ready. It has no churches in it yet "
            "because we have not yet added one that meets the sourcing rule below "
            "&mdash; and we would rather show you nothing than show you a list we "
            "assembled by guesswork.</p>"
            "<p><a href=\"churches/join.html\">Add your church &rarr;</a></p>"))

    body.append("""<h2>How an entry gets here</h2>
<p>Two ways only:</p>
<ol>
<li>The church asked to be listed, through the form.</li>
<li>We took it from the church&rsquo;s own public page.</li>
</ol>
<p>We never publish a personal mobile number, a home address, or an email address
that we worked out from a pattern. A guessed address that bounces burns that
address permanently, and it is rude.</p>

<h2>What the confidence labels mean</h2>
<table class="dtable">
<thead><tr><th>Label</th><th>Meaning</th></tr></thead>
<tbody>
<tr><td><span class="pill pill--confirmed">Confirmed current</span></td>
<td>Checked within the last 90 days. The date and the method are shown on the entry.</td></tr>
<tr><td><span class="pill pill--likely">Likely current</span></td>
<td>From a public source we trust, but not re-checked within 90 days.</td></tr>
<tr><td><span class="pill pill--unverified">Unverified</span></td>
<td><strong>No contact details are shown at all</strong> &mdash; only the name and
location. We will not send you to a door we have not checked.</td></tr>
</tbody></table>

<h2>Corrections and removal</h2>
<p>If something here about your church is wrong, or you want the entry taken
down, tell us and we will fix or remove it. We do not require a reason.</p>
""")
    body.append(_contact_line("email_general", "Directory corrections"))
    prose_page("churches.html", "churches", "Church Directory",
               "A public directory of gospel and Christian churches, sourced from "
               "churches' own public pages and opt-in listings.",
               "".join(body), 0,
               [("Front Page", SITE + "/"), ("Churches", SITE + "/churches.html")])

    # --- the opt-in form ---
    endpoint = (cfg().get("forms") or {}).get("church_join_endpoint")
    fields = "".join([
        field("church_name", "Church name", required=True),
        field("senior_pastor", "Senior pastor's name", required=True,
              hint="Exactly as your church publishes it."),
        field("city", "City", required=True),
        field("state", "State / Province", required=True),
        field("country", "Country", required=True),
        field("denomination", "Denomination"),
        field("website", "Church website", "url"),
        field("service_times", "Public service times", rows=2),
        field("social", "Public social media links", rows=2),
        field("submitter_email", "Your email", "email", required=True,
              hint="So we can confirm the listing. This is never published."),
        field("consent", "Do you consent to this being listed publicly?",
              required=True, options=["Yes, list our church publicly"]),
    ])
    body = f"""<h1>Add Your Church</h1>
<p class="lede">Adding your church to the Gospel News Access directory is free.</p>
<h2>What we publish</h2>
<p>Only what you enter below, and only what a church would normally put on its own
website: the church name, city, state, country, denomination, public website,
public service times, public social handles, and your senior pastor&rsquo;s name
as your church itself publishes it.</p>
<h2>What we never publish</h2>
<ul>
<li>A personal mobile number.</li>
<li>A home address.</li>
<li>Your email address &mdash; we use it to confirm the listing, and that is all.</li>
</ul>
<p>You can ask us to change or remove your listing at any time, and we will, without
asking why.</p>
{disabled_form('', fields, endpoint, "Submit church listing")}
<p>Read the full sourcing and confidence rules on the
<a href="../churches.html">directory page</a>.</p>
"""
    prose_page("churches/join.html", "churches", "Add Your Church",
               "Add your church to the Gospel News Access public directory. Free, "
               "opt-in, and removable at any time.",
               body, 1,
               [("Front Page", SITE + "/"), ("Churches", SITE + "/churches.html"),
                ("Add Your Church", SITE + "/churches/join.html")])


# ---------------------------------------------------------------------------
# PAGES: about / masthead / contact / corrections / privacy  (E-E-A-T)
# ---------------------------------------------------------------------------
def render_eeat() -> None:
    c = cfg().get("organization") or {}

    # --- About ---
    own = c.get("ownership_disclosure")
    if own:
        own_html = "<p>%s</p>" % g.esc(own)
    else:
        own_html = ('<p>An ownership and funding statement is being prepared and '
                    'will be published here. We would rather leave this blank than '
                    'pad it with claims we have not checked.</p>')
    founded = ("<p>Gospel News Access has been publishing since %s.</p>"
               % g.esc(str(c["founded_year"]))) if c.get("founded_year") else ""

    body = f"""<h1>About Gospel News Access</h1>
<p class="lede">Gospel News Access is an independent gospel, Christian and faith
news wire. We aggregate the faith world&rsquo;s reporting, we produce our own
original reporting, and we publish our own music charts.</p>
{founded}

<h2>Who owns this publication</h2>
{own_html}

<h2>Who runs this publication</h2>
<p><strong>{g.esc(c.get('senior_editor_name',''))}</strong> &mdash; {g.esc(c.get('senior_editor_role',''))}</p>
<p>{g.esc(c.get('senior_editor_bio',''))}</p>

<h2>How the wire works</h2>
<p>Most of what you see on the front page is a <strong>news wire</strong>: headlines
from other publications, gathered automatically every 30 minutes. When you click
one, you go to the publication that reported it. The photograph shown is the
publisher&rsquo;s own image, credited to them, displayed from their servers. We do
not copy it, re-host it, crop out a credit or put our name on it. This is the same
model Google News and Flipboard use.</p>
<p>Our <strong>own reporting</strong> is always clearly bylined as Gospel News
Access and lives on our own pages.</p>

<h2>Our editorial standards</h2>
<ul>
<li>We do not invent anything &mdash; not a quote, a source, a statistic, a church,
a programme, an event or an outcome. Not once, not to fill a gap.</li>
<li>Every original story carries a real dateline and a real timestamp.</li>
<li>Where there is no named reporter, the byline is a desk byline &mdash;
<strong>the Gospel Desk, Gospel News Access</strong>, or
<strong>Gospel News Access Staff</strong>. We do not invent a journalist&rsquo;s
name to put on a story.</li>
<li>A story about a named individual&rsquo;s conduct requires either primary
documentation or an on-record source, <strong>and</strong> a genuine attempt to
reach that person for comment before we publish. If we have neither, the story
does not run.</li>
<li>When we get something wrong we correct it openly, on the story and on our
<a href="corrections.html">corrections page</a>. We do not quietly edit and
pretend it never happened.</li>
</ul>

<h2>Money</h2>
<div class="declaration">Gospel News Access does not accept payment for chart
consideration, chart position, or reporter panel membership. Any offer to buy
placement will be declined and may be reported.</div>
<p>We also do not accept payment for news coverage. If we ever carry advertising
or sponsored material it will be labelled as such, plainly, on the item itself.</p>

<h2>How we are built</h2>
<p>This site is deliberately simple: plain HTML served as static files, updated by
scheduled scripts rather than by a person clicking publish. The code that fetches
the news, extracts the photographs and calculates the charts is open for anyone to
read. Our chart method is published in full on the
<a href="charts/methodology.html">methodology page</a>.</p>

<h2>Contact</h2>
<p>See the <a href="contact.html">contact page</a> and the
<a href="masthead.html">masthead</a>.</p>
"""
    prose_page("about.html", "about", "About & Ownership",
               "Who owns Gospel News Access, how the wire works, and the editorial "
               "standards we hold ourselves to.",
               body, 0, [("Front Page", SITE + "/"), ("About", SITE + "/about.html")],
               [org_schema()])

    # --- Masthead ---
    body = f"""<h1>Masthead</h1>
<p class="lede">Who is responsible for Gospel News Access.</p>
<h2>Ownership</h2>
{own_html}
<h2>Editorial</h2>
<p><strong>{g.esc(c.get('senior_editor_name',''))}</strong> &mdash; {g.esc(c.get('senior_editor_role',''))}</p>
<p>{g.esc(c.get('senior_editor_bio',''))}</p>
<div class="note"><p>Editorial roles beyond the Senior Editor are not yet filled,
and so none are listed. We will not print a masthead of invented names or
borrowed titles &mdash; a masthead that cannot be checked is worth nothing.</p>
<p>Wire copy is aggregated automatically and always credited to the publication
that reported it. Original reporting carries a desk byline &mdash;
<strong>the Gospel Desk, Gospel News Access</strong> or
<strong>Gospel News Access Staff</strong> &mdash; unless a named reporter wrote
it. A desk byline never stands in for a person who does not exist.</p></div>
<h2>Corrections</h2>
<p>Our corrections policy lives at a permanent address:
<a href="corrections.html">{g.esc(SITE)}/corrections.html</a></p>
{_contact_line('email_general', 'General enquiries')}
"""
    prose_page("masthead.html", "about", "Masthead",
               "Who is responsible for Gospel News Access.",
               body, 0, [("Front Page", SITE + "/"), ("Masthead", SITE + "/masthead.html")])

    # --- Contact ---
    endpoint = (cfg().get("forms") or {}).get("contact_endpoint")
    fields = "".join([
        field("name", "Your name", required=True),
        field("email", "Email", "email", required=True),
        field("topic", "What is this about?", required=True,
              options=["A news tip", "A correction", "Chart data", "Reporter panel",
                       "Church directory", "Community development", "Something else"]),
        field("message", "Message", rows=6, required=True),
    ])
    addr_html = ""
    if c.get("mailing_address"):
        addr_html = "<h2>Post</h2><p>%s</p>" % g.esc(c["mailing_address"])
    phone_html = ""
    if c.get("phone"):
        phone_html = '<h2>Telephone</h2><p><a href="tel:%s">%s</a></p>' % (
            g.esc(c["phone"]), g.esc(c["phone"]))
    body = f"""<h1>Contact Gospel News Access</h1>
<p class="lede">News tips, corrections, chart questions and directory listings.</p>
{_contact_line('email_general', 'General enquiries')}
{_contact_line('email_corrections', 'Corrections')}
{_contact_line('email_charts', 'Chart data')}
{phone_html}
{addr_html}
<h2>Send us a message</h2>
{disabled_form('', fields, endpoint, "Send message")}
<h2>News tips</h2>
<p>If you are sending a tip about a named individual&rsquo;s conduct, please know
what we will need before we can publish: either primary documentation or a source
willing to go on the record, and we will always approach the person concerned for
comment first. We will not publish an allegation we cannot stand behind.</p>
"""
    prose_page("contact.html", "about", "Contact",
               "How to reach Gospel News Access with a news tip, a correction, or a "
               "chart question.",
               body, 0, [("Front Page", SITE + "/"), ("Contact", SITE + "/contact.html")])

    # --- Corrections (permanent URL) ---
    corr = g.read_json("data/corrections.json", {"corrections": []}) or {"corrections": []}
    rows = corr.get("corrections", [])
    if rows:
        items = "".join(
            '<article style="border-bottom:1px solid var(--line);padding:16px 0">'
            '<p class="dateline">%s</p><h3>%s</h3><p>%s</p>%s</article>'
            % (g.esc(x.get("date", "")), g.esc(x.get("headline", "")), g.esc(x.get("correction", "")),
               '<p><a href="%s">Read the corrected story</a></p>' % g.esc(x["url"]) if x.get("url") else "")
            for x in rows)
        listing = "<h2>Published corrections</h2>" + items
    else:
        listing = ("<h2>Published corrections</h2>" + L.empty(
            "No corrections have been issued",
            "<p>When we issue one it will be listed here permanently, with the date. "
            "This page is not cleared out.</p>"))
    body = f"""<h1>Corrections Policy</h1>
<p class="lede">We get things wrong sometimes. When we do, we say so plainly,
in public, and we leave the record standing.</p>

<h2>What we do when we get something wrong</h2>
<ul>
<li>The correction is added <strong>at the bottom of the story itself</strong>,
with the date it was made, so anyone reading the story sees it.</li>
<li>The correction is also listed <strong>on this page</strong>, permanently, at
this address: <code>{g.esc(SITE)}/corrections.html</code></li>
<li>We do not silently edit a story and pretend the error never happened. If the
substance changes, it is marked.</li>
</ul>

<h2>The difference between a correction and an update</h2>
<p>A <strong>correction</strong> means we published something that was wrong. An
<strong>update</strong> means the situation changed after we published. Both are
marked and dated; they are not the same thing and we do not use one word to hide
the other.</p>

<h2>Wire stories</h2>
<p>Most headlines on our front page are from other publications. Tapping one opens a short page here that credits the publication and links to its full story.
If one of those stories is wrong, the correction has to come from the publication
that wrote it &mdash; we cannot correct somebody else&rsquo;s reporting. Tell us
anyway: if a story is seriously wrong we will remove it from our wire.</p>

<h2>Chart data</h2>
<p>If you believe a chart position is wrong, send the chart name, the chart week,
the title and artist, and what you believe the correct figure is. Chart data
corrections are listed here like any other.</p>

<h2>How to request a correction</h2>
{_contact_line('email_corrections', 'Corrections')}
<p>Please include the headline, the date, and what specifically is wrong. You do
not have to be the subject of the story to ask.</p>

{listing}
"""
    prose_page("corrections.html", "about", "Corrections Policy",
               "How Gospel News Access corrects mistakes, and every correction we "
               "have issued.",
               body, 0, [("Front Page", SITE + "/"), ("Corrections", SITE + "/corrections.html")])

    # --- Privacy & ads, and the Advertise media kit: scripts/money.py ---
    import money
    money.render_money(cfg().get("organization", {}))


# ---------------------------------------------------------------------------
# ORIGINAL REPORTING
#
# The wire keeps the site alive; originals make it a publication.
# data/originals.json starts EMPTY and that is correct — we will not invent a
# story to demonstrate the feature. Each real story added there renders to
# /story/<slug>.html with proper NewsArticle markup, a real dateline, a real
# timestamp, and any corrections printed inline at the bottom.
# ---------------------------------------------------------------------------
def originals() -> list[dict]:
    doc = g.read_json("data/originals.json", {"articles": []}) or {"articles": []}
    arts = [a for a in doc.get("articles", []) if a.get("status") == "published"]
    arts.sort(key=lambda a: a.get("published", ""), reverse=True)
    return arts


def links_block(links, paid=False, heading="More information") -> str:
    """Outside links in a box. Links in paid content carry rel="sponsored"."""
    good = [l for l in (links or []) if str(l.get("url", "")).startswith("https://") and l.get("label")]
    if not good:
        return ""
    rel = "sponsored noopener" if paid else "noopener"
    return ('<div class="note note--rule"><h3>%s</h3><ul>%s</ul></div>'
            % (g.esc(heading), "".join('<li><a href="%s" rel="%s">%s</a></li>' % (g.esc(l["url"]), rel, g.esc(l["label"]))
                                       for l in good)))


def render_originals() -> list[dict]:
    arts = originals()
    for a in arts:
        now = g.now_utc()
        pub = g.parse_dt(a["published"]) or now
        byline = a.get("byline") or "Gospel News Access Staff"
        dateline_bits = [x for x in [a.get("dateline"), pub.astimezone(g.PACIFIC).strftime("%B %-d, %Y at %-I:%M %p Pacific")] if x]
        import re as _re
        depth_prefix = "../"   # story pages live one folder down

        def _src(path):
            # A relative asset path written in a story file must resolve from
            # story/, so it needs the step back up. Absolute URLs pass through.
            if path.startswith(("http://", "https://", "/", "../")):
                return path
            return depth_prefix + path

        photo_map = {}
        for ph in a.get("photos", []):
            pid = (ph.get("id") or "").strip()
            src = (ph.get("src") or "").strip()
            # ids and paths are validated, never trusted: a story file is copy.
            if (_re.fullmatch(r"[a-z0-9-]{1,40}", pid)
                    and _re.fullmatch(r"assets/img/[A-Za-z0-9._-]+\.(jpe?g|png|webp)", src)):
                photo_map[pid] = ph

        def _para(t):
            t = t.strip()
            # "{{photo:id}}" places a photo listed under "photos" right here.
            m = _re.fullmatch(r"\{\{photo:([a-z0-9-]{1,40})\}\}", t)
            if m:
                ph = photo_map.get(m.group(1))
                if not ph:
                    return ""     # unknown id - drop it rather than emit it
                return ('<figure class="story__photo"><img src="%s" alt="%s" loading="lazy">'
                        '<figcaption>%s</figcaption></figure>'
                        % (g.esc(_src(ph["src"])), g.esc(ph.get("alt", "")), g.esc(ph.get("caption", ""))))
            # "## Heading" gives a real subheading. Everything stays escaped:
            # a story body is copy, never markup.
            if t.startswith("## "):
                return "<h2>%s</h2>" % g.esc(t[3:].strip())
            return "<p>%s</p>" % g.esc(t)
        body_html = "".join(_para(p) for p in a.get("body", []))

        # Corrections print inline at the bottom of the corrected story, dated.
        corr_html = ""
        if a.get("corrections"):
            items = "".join(
                "<p><strong>Correction, %s:</strong> %s</p>"
                % (g.esc(x.get("date", "")), g.esc(x.get("text", "")))
                for x in a["corrections"])
            corr_html = ('<div class="note note--warn"><h3>Corrections</h3>%s'
                         '<p>Our full <a href="../corrections.html">corrections '
                         'policy</a>.</p></div>' % items)

        # "service_box": a clearly separate box under the story that says how to
        # work with us. Links may only go to our own pages or Stripe checkout.
        svc_html = ""
        sb = a.get("service_box") or {}
        if sb:
            btns = "".join(
                '<a class="btn%s" href="%s" rel="noopener" style="margin:6px 8px 0 0;text-decoration:none;color:#fff">%s</a>'
                % ("" if i == 0 else " btn--ghost", g.esc(_src(x["url"])), g.esc(x["label"]))
                for i, x in enumerate(sb.get("links", []))
                if _re.fullmatch(r"https://buy\.stripe\.com/[A-Za-z0-9]+(\?client_reference_id=[a-z-]+)?|[a-z-]+\.html(#[a-z]+)?", x.get("url", "")))
            svc_html = ('<div class="note note--rule"><h3>%s</h3><p>%s</p><p>%s</p><p><small>%s</small></p></div>'
                        % (g.esc(sb.get("title", "")), g.esc(sb.get("text", "")), btns, g.esc(sb.get("note", ""))))

        vid_html = ""
        if a.get("videos"):
            import re as _re
            frames = []
            for v in a["videos"]:
                # Our own clip hosted on this site: "src": "assets/video/<file>.mp4".
                src = (v.get("src") or "").strip()
                if _re.fullmatch(r"assets/video/[A-Za-z0-9._-]+\.mp4", src):
                    poster = (v.get("poster") or "").strip()
                    pa = (' poster="../%s"' % g.esc(poster)) if _re.fullmatch(r"assets/img/[A-Za-z0-9._-]+\.(jpe?g|png)", poster) else ""
                    frames.append(
                        '<figure class="story__vid story__vid--short"><video src="../%s"%s controls playsinline preload="metadata" '
                        'style="width:100%%;max-width:380px;display:block;margin:0 auto;border-radius:12px;background:#000"></video>'
                        '<figcaption>%s</figcaption></figure>' % (g.esc(src), pa, g.esc(v.get("caption", ""))))
                    continue
                vid = (v.get("id") or "").strip()
                if not _re.fullmatch(r"[A-Za-z0-9_-]{6,20}", vid):
                    continue   # not a YouTube id - drop it rather than emit it
                short = " story__vid--short" if v.get("short") else ""
                frames.append(
                    '<figure class="story__vid%s"><div class="story__frame">'
                    '<iframe src="https://www.youtube.com/embed/%s" title="%s" '
                    'loading="lazy" allowfullscreen '
                    'referrerpolicy="strict-origin-when-cross-origin"></iframe></div>'
                    '<figcaption>%s <a href="https://youtu.be/%s" rel="noopener">Watch on YouTube</a></figcaption></figure>'
                    % (short, vid, g.esc(v.get("title", "Video")),
                       g.esc(v.get("caption", "")), vid))
            if frames:
                vid_html = ('<section class="story__vids"><h2>Watch</h2>%s</section>'
                            % "".join(frames))

        credits_html = ""
        if a.get("credits"):
            rows = "".join("<dt>%s</dt><dd>%s</dd>" % (g.esc(c.get("role", "")), g.esc(c.get("names", "")))
                           for c in a["credits"] if c.get("role") and c.get("names"))
            if rows:
                credits_html = '<section class="story__credits"><h2>Credits</h2><dl>%s</dl></section>' % rows

        # "At a glance" fact box: who, what, when, where. Search and AI
        # answer engines quote these, so every event story should carry one.
        facts_html = ""
        if a.get("facts"):
            rows = "".join("<div><dt>%s</dt><dd>%s</dd></div>" % (g.esc(f.get("label", "")), g.esc(f.get("value", "")))
                           for f in a["facts"] if f.get("label") and f.get("value"))
            if rows:
                facts_html = '<section class="story__facts" aria-label="At a glance"><h2>At a glance</h2><dl>%s</dl></section>' % rows

        img_html = ""
        if a.get("image"):
            img_html = ('<figure class="hero__fig"><img src="%s" alt="%s">'
                        '<figcaption class="hero__credit">%s</figcaption></figure>'
                        % (g.esc(_src(a["image"])), g.esc(a.get("image_alt", "")),
                           g.esc(a.get("image_credit", ""))))

        # "sponsored": true = a client paid. The label sits above the headline and
        # the disclosure under it; the page carries no third-party ads and stays
        # out of the Google News sitemap and the feed.
        spon_top = '<p class="kicker"><strong>Sponsored</strong></p>' if a.get("sponsored") else ""
        spon_note = ('<p class="dateline">%s</p>' % g.esc(a.get("disclosure", "Sponsored content."))) if a.get("sponsored") else ""
        body = f"""{spon_top}<h1>{g.esc(a['title'])}</h1>
<p class="lede">{g.esc(a.get('standfirst',''))}</p>
<p class="dateline">{g.esc(' · '.join(dateline_bits))} · By {g.esc(byline)}</p>
{spon_note}
{img_html}
{facts_html}
{body_html}
{links_block(a.get('listen'), a.get('sponsored'), 'Listen now')}
{vid_html}
{svc_html}
{credits_html}
{corr_html}
"""
        prose_page("story/%s.html" % a["slug"], "news", a["title"],
                   a.get("standfirst") or a["title"], body, 1,
                   [("Front Page", SITE + "/"), ("News", SITE + "/news.html"),
                    (a["title"], "%s/story/%s.html" % (SITE, a["slug"]))],
                   [article_schema(a)], ads=not a.get("sponsored"), image=a.get("image"))
    return arts


# ---------------------------------------------------------------------------
# Sitemaps, robots, RSS, 404
# ---------------------------------------------------------------------------
STATIC_PAGES = [
    ("index.html", "hourly", "1.0"),
    ("news.html", "hourly", "0.9"),
    ("music.html", "hourly", "0.8"),
    ("tech.html", "hourly", "0.7"),
    ("charts.html", "weekly", "0.9"),
    ("charts/methodology.html", "monthly", "0.7"),
    ("charts/panel.html", "weekly", "0.6"),
    ("submit-music.html", "monthly", "0.7"),
    ("video.html", "daily", "0.7"),
    ("cdc/index.html", "monthly", "0.6"),
    ("cdc/gospel-news-access/index.html", "weekly", "0.8"),
    ("cdc/gospel-news-access/programs.html", "weekly", "0.7"),
    ("cdc/gospel-news-access/resources.html", "weekly", "0.7"),
    ("cdc/gospel-news-access/pressroom.html", "weekly", "0.7"),
    ("cdc/gospel-news-access/hub.html", "monthly", "0.6"),
    ("cdc/his-presence-fire/index.html", "weekly", "0.8"),
    ("cdc/his-presence-fire/programs.html", "weekly", "0.7"),
    ("cdc/his-presence-fire/resources.html", "weekly", "0.7"),
    ("cdc/his-presence-fire/pressroom.html", "weekly", "0.7"),
    ("cdc/his-presence-fire/hub.html", "monthly", "0.6"),
    ("churches.html", "weekly", "0.7"),
    ("churches/join.html", "monthly", "0.5"),
    ("about.html", "monthly", "0.6"),
    ("pressroom.html", "weekly", "0.6"),
    ("contact.html", "monthly", "0.5"),
    ("masthead.html", "monthly", "0.5"),
    ("corrections.html", "monthly", "0.5"),
    ("privacy.html", "yearly", "0.3"),
    ("advertise.html", "monthly", "0.5"),
]


def press_releases() -> list[dict]:
    """Published releases from data/press-releases.json. Missing file = none."""
    try:
        with open("data/press-releases.json", encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return []
    return [r for r in d.get("releases", []) if r.get("status") == "published"]


def render_press() -> list[dict]:
    """The press room, and one page per release. A release is copy, never
    markup: every field is escaped, and a contact line is printed only when
    the data actually holds one."""
    import re as _re
    rels = press_releases()

    def para(t):
        t = t.strip()
        if t.startswith("## "):
            return "<h2>%s</h2>" % g.esc(t[3:].strip())
        return "<p>%s</p>" % g.esc(t)

    for r in rels:
        img = ""
        src = r.get("image") or ""
        if _re.fullmatch(r"assets/img/[A-Za-z0-9._-]+\.(jpe?g|png|webp)", src):
            img = ('<figure class="hero__fig"><img src="../%s" alt="%s">'
                   '<figcaption class="hero__credit">%s</figcaption></figure>'
                   % (g.esc(src), g.esc(r.get("image_alt", "")), g.esc(r.get("image_caption", ""))))
        contact = ""
        if r.get("contact_name") or r.get("contact_phone") or r.get("contact_email"):
            bits = [x for x in (r.get("contact_name"), r.get("contact_phone"), r.get("contact_email")) if x]
            contact = '<div class="note"><h3>Media contact</h3><p>%s</p>' % " &middot; ".join(g.esc(b) for b in bits)
            if r.get("contact_note"):
                contact += "<p>%s</p>" % g.esc(r["contact_note"])
            if r.get("publicist"):
                contact += "<p>Publicity: %s</p>" % g.esc(r["publicist"])
            contact += "</div>"
        links = ""
        good = [l for l in r.get("links", [])
                if str(l.get("url", "")).startswith("https://") and l.get("label")]
        if good:
            links = ('<div class="note"><h3>More information</h3><ul>%s</ul></div>'
                     % "".join('<li><a href="%s" rel="%s">%s</a></li>' % (g.esc(l["url"]), "sponsored noopener" if r.get("paid") else "noopener", g.esc(l["label"]))
                               for l in good))
        if r.get("paid"):
            links += '<p class="dateline">%s</p>' % g.esc(r.get("disclosure", "Paid press release."))
        body = (
            '<p class="kicker">Press release</p>'
            '<h1>%s</h1><p class="lede">%s</p>'
            '<p class="dateline">FOR IMMEDIATE RELEASE &middot; %s &middot; %s</p>'
            '%s%s<p class="dateline">&mdash; ENDS &mdash;</p>%s%s'
            '<p><a href="../pressroom.html">All press releases</a></p>'
            % (g.esc(r["title"]), g.esc(r.get("subhead", "")), g.esc(r.get("dateline", "")),
               g.esc(r.get("date", "")), img, "".join(para(t) for t in r.get("body", [])), links, contact))
        # ads=False: a client paid for this page, so no third-party ads inside it.
        prose_page("press/%s.html" % r["slug"], "about", r["title"],
                   r.get("subhead") or r["title"], body, 1,
                   [("Front Page", SITE + "/"), ("Press Room", SITE + "/pressroom.html"),
                    (r["title"], SITE + "/press/%s.html" % r["slug"])], ads=False, image=r.get("image"))

    items = "".join(
        '<li><p class="dateline">%s</p><h3><a href="press/%s.html">%s</a></h3><p>%s</p></li>'
        % (g.esc(r.get("date", "")), g.esc(r["slug"]), g.esc(r["title"]), g.esc(r.get("subhead", "")))
        for r in rels) or "<li><p>No releases at the moment.</p></li>"
    prose_page("pressroom.html", "about", "Press Room",
               "Press releases from Gospel News Access.",
               '<h1>Press Room</h1><p class="lede">Announcements from Gospel News Access, '
               'for editors, publicists and partners.</p><ul class="press-list">%s</ul>' % items,
               0, [("Front Page", SITE + "/"), ("Press Room", SITE + "/pressroom.html")])
    return rels


def render_sitemaps(arts: list[dict]) -> None:
    today = g.now_utc().strftime("%Y-%m-%d")
    urls = []
    for path, freq, pri in STATIC_PAGES:
        loc = SITE + "/" + ("" if path == "index.html" else path)
        urls.append("  <url><loc>%s</loc><lastmod>%s</lastmod>"
                    "<changefreq>%s</changefreq><priority>%s</priority></url>"
                    % (g.esc(loc), today, freq, pri))
    # Client landing pages: hand-made pages at the site root, one per paid launch.
    for path in (g.read_json("data/client-pages.json", {"pages": []}) or {}).get("pages", []):
        urls.append("  <url><loc>%s/%s</loc><lastmod>%s</lastmod>"
                    "<changefreq>weekly</changefreq><priority>0.7</priority></url>" % (SITE, g.esc(path), today))
    for r in press_releases():
        urls.append("  <url><loc>%s/press/%s.html</loc><lastmod>%s</lastmod>"
                    "<changefreq>monthly</changefreq><priority>0.6</priority></url>"
                    % (SITE, g.esc(r["slug"]), today))
    for a in arts:
        urls.append("  <url><loc>%s/story/%s.html</loc><lastmod>%s</lastmod>"
                    "<changefreq>monthly</changefreq><priority>0.8</priority></url>"
                    % (SITE, g.esc(a["slug"]), g.esc((a.get("updated") or a["published"])[:10])))
    g.write_text("sitemap.xml",
                 '<?xml version="1.0" encoding="UTF-8"?>\n'
                 '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                 + "\n".join(urls) + "\n</urlset>\n")

    # --- Google News sitemap: ONLY our own articles, only the last 48 hours ---
    # A Google News sitemap describes pages WE published. Wire headlines belong
    # to other publishers and must never appear here — submitting somebody
    # else's reporting as our own is how a publisher gets removed from Google
    # News entirely.
    cutoff = g.now_utc() - timedelta(hours=48)
    recent = [a for a in arts if not a.get("sponsored") and (g.parse_dt(a["published"]) or g.now_utc()) >= cutoff]
    news_urls = []
    for a in recent:
        news_urls.append(
            "  <url><loc>%s/story/%s.html</loc>\n"
            "    <news:news><news:publication>"
            "<news:name>Gospel News Access</news:name>"
            "<news:language>en</news:language></news:publication>\n"
            "    <news:publication_date>%s</news:publication_date>\n"
            "    <news:title>%s</news:title></news:news></url>"
            % (SITE, g.esc(a["slug"]), g.esc(a["published"]), g.esc(a["title"])))
    g.write_text(
        "sitemap-news.xml",
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!-- Google News sitemap. Holds only Gospel News Access original\n'
        '     reporting published in the last 48 hours. Aggregated wire\n'
        '     headlines belong to their original publishers and are\n'
        '     deliberately never listed here. -->\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"\n'
        '        xmlns:news="http://www.google.com/schemas/sitemap-news/0.9">\n'
        + ("\n".join(news_urls) + "\n" if news_urls else "")
        + "</urlset>\n")

    g.write_text("robots.txt",
                 "# Gospel News Access\n"
                 "User-agent: *\n"
                 "Allow: /\n\n"
                 "# AI search engines are welcome: they cite and link our reporting.\n"
                 "User-agent: OAI-SearchBot\nUser-agent: ChatGPT-User\n"
                 "User-agent: PerplexityBot\nUser-agent: Perplexity-User\n"
                 "User-agent: Claude-SearchBot\nUser-agent: Claude-User\n"
                 "Allow: /\n\n"
                 "# Our own reporting, for Google News\n"
                 "Sitemap: %s/sitemap.xml\n"
                 "Sitemap: %s/sitemap-news.xml\n" % (SITE, SITE))


def render_feed(arts: list[dict]) -> None:
    """An RSS feed of our OWN reporting only, for the same reason."""
    items = []
    for a in [x for x in arts if not x.get("sponsored")][:40]:
        pub = g.parse_dt(a["published"]) or g.now_utc()
        items.append(
            "    <item><title>%s</title>"
            "<link>%s/story/%s.html</link>"
            "<guid isPermaLink=\"true\">%s/story/%s.html</guid>"
            "<pubDate>%s</pubDate>"
            "<dc:creator>%s</dc:creator>"
            "<description>%s</description>"
            "<content:encoded><![CDATA[%s]]></content:encoded>%s</item>"
            % (g.esc(a["title"]), SITE, g.esc(a["slug"]), SITE, g.esc(a["slug"]),
               pub.strftime("%a, %d %b %Y %H:%M:%S +0000"),
               g.esc(a.get("byline") or "Gospel News Access"),
               g.esc(a.get("standfirst", "")),
               # Full text: SmartNews, NewsBreak and Flipboard require it.
               "".join("<p>%s</p>" % g.esc(p) for p in a.get("body", []))
               .replace("]]>", "]]&gt;"),
               # The story photo, so the social poster can put it on Instagram.
               # Social gets the branded card; the site shows the clean photo (Dec 10 2026).
               ('<media:content url="%s/%s" medium="image"/>'
                % (SITE, g.esc((a.get("social_image") or a["image"]).lstrip("/"))) if a.get("image") else "")))
    g.write_text("feed.xml",
                 '<?xml version="1.0" encoding="UTF-8"?>\n'
                 '<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/" '
                 'xmlns:dc="http://purl.org/dc/elements/1.1/" '
                 'xmlns:media="http://search.yahoo.com/mrss/"><channel>\n'
                 '    <title>Gospel News Access</title>\n'
                 '    <link>%s/</link>\n'
                 '    <description>Original gospel, Christian and faith reporting '
                 'from Gospel News Access.</description>\n'
                 '    <language>en-us</language>\n'
                 '    <lastBuildDate>%s</lastBuildDate>\n%s\n'
                 '</channel></rss>\n'
                 % (SITE, g.now_utc().strftime("%a, %d %b %Y %H:%M:%S +0000"),
                    "\n".join(items)))


def render_404() -> None:
    body = """<h1>That page is not here</h1>
<p class="lede">The link may be old, or we may have moved something.</p>
<ul>
<li><a href="/gospel-news-access/">The front page</a></li>
<li><a href="/gospel-news-access/news.html">The news wire</a></li>
<li><a href="/gospel-news-access/charts.html">The GNA charts</a></li>
<li><a href="/gospel-news-access/contact.html">Contact us</a></li>
</ul>
"""
    html = [L.head("Page not found", "That page could not be found.", SITE + "/404.html", 0),
            L.header(0), L.nav("", 0),
            '<main id="main" class="wrap"><div class="prose">', body, "</div></main>",
            L.footer(0)]
    g.write_text("404.html", "".join(html))


# ---------------------------------------------------------------------------
def render_all() -> None:
    """Rebuild every page. Safe to run at any time."""
    render_index()
    render_news()
    render_music()
    render_tech()
    render_video()
    render_charts()
    render_methodology()
    render_panel()
    render_submit_music()
    render_cdc()
    render_churches()
    render_eeat()
    arts = render_originals()
    render_press()
    print("  story pages: %d live, %d written, %d removed" % sp.render(stories(), arts))
    render_sitemaps(arts)
    render_feed(arts)
    render_404()
    L.write_ads_txt()


if __name__ == "__main__":
    render_all()
    print("Rendered all pages.")
