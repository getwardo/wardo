#!/usr/bin/env python3
"""Blog of getwardo.com: turns blog/*.md into static pages under site/blog/, plus the blog index, site/sitemap.xml
and the Sitemap line of site/robots.txt. No dependency (a small Markdown subset), no inline script in the pages (the site's
CSP only allows the site's own scripts and
Cloudflare Web Analytics; /blog/copy.js adds the Copy buttons on code blocks).

A post is a Markdown file blog/<slug>.md that starts with a front matter block:

    ---
    title: How to find money leaks in your bank statements with AI
    description: One or two sentences for Google and link previews (about 150 characters).
    date: 2026-12-12
    image: /blog/img/money-leaks.png      (optional, defaults to /og.png; file under site/)
    author: Jane Doe                       (optional, with author_url; defaults to Wardo)
    author_url: https://x.com/janedoe
    draft: true                            (optional: not built)
    ---

Supported Markdown: ## and ### headings, paragraphs, - and 1. lists, | tables |, > quotes, ``` code blocks, **bold**,
*italic*,
`code`, [links](url), ![alt](/path) images (own files only). Run: python3 scripts/build-blog.py [--check]
"""
import html
import json
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC, SITE = ROOT / "blog", ROOT / "site"
BASE = "https://getwardo.com"
CSS = "/style.css?v=12"


# --- markdown ----------------------------------------------------------------------------------------------------
def inline(t: str) -> str:
    t = html.escape(t, quote=False)
    t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
    t = re.sub(r"!\[([^\]]*)\]\((/[^)\s]+)\)", r'<img src="\2" alt="\1" loading="lazy">', t)
    t = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", lambda m: f'<a href="{html.escape(m[2])}">{m[1]}</a>', t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", t)
    return t


def slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def markdown(src: str) -> tuple[str, list[tuple[str, str]]]:
    """HTML of the body and its ## headings (id, text) for the table of contents."""
    out: list[str] = []
    toc: list[tuple[str, str]] = []
    para: list[str] = []
    lines = src.split("\n")
    i = 0

    def flush() -> None:
        if para:
            out.append(f"<p>{inline(' '.join(para))}</p>")
            para.clear()

    while i < len(lines):
        line = lines[i]
        if line.startswith("```"):
            flush()
            j = i + 1
            while j < len(lines) and not lines[j].startswith("```"):
                j += 1
            out.append('<div class="code"><button class="copy" type="button" hidden>Copy</button>'
                       f"<pre><code>{html.escape(chr(10).join(lines[i + 1:j]))}</code></pre></div>")
            i = j + 1
            continue
        m = re.match(r"^(#{2,3})\s+(.*)", line)
        if m:
            flush()
            level, text = len(m[1]), m[2].strip()
            hid = slugify(text)
            if level == 2:
                toc.append((hid, text))
            out.append(f'<h{level} id="{hid}">{inline(text)}</h{level}>')
        elif re.match(r"^(\s*[-*]|\s*\d+\.)\s+", line):
            flush()
            ordered = bool(re.match(r"^\s*\d+\.", line))
            items = []
            while i < len(lines) and re.match(r"^(\s*[-*]|\s*\d+\.)\s+", lines[i]):
                items.append(f"<li>{inline(re.sub(r'^(\s*[-*]|\s*\d+\.)\s+', '', lines[i]))}</li>")
                i += 1
            tag = "ol" if ordered else "ul"
            out.append(f"<{tag}>{''.join(items)}</{tag}>")
            continue
        elif line.startswith("|"):
            flush()
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells):  # ligne |---|---| ignoree
                    rows.append(cells)
                i += 1
            head = "".join(f"<th>{inline(c)}</th>" for c in rows[0])
            body_rows = "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>" for r in rows[1:])
            out.append(f'<div class="table"><table><thead><tr>{head}</tr></thead><tbody>{body_rows}</tbody></table></div>')
            continue
        elif line.startswith(">"):
            flush()
            quote = []
            while i < len(lines) and lines[i].startswith(">"):
                quote.append(lines[i].lstrip("> ").rstrip())
                i += 1
            out.append(f"<blockquote><p>{inline(' '.join(quote))}</p></blockquote>")
            continue
        elif not line.strip():
            flush()
        else:
            para.append(line.strip())
        i += 1
    flush()
    return "\n".join(out), toc


def front_matter(text: str, name: str) -> tuple[dict, str]:
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    if not m:
        sys.exit(f"{name}: front matter (--- title/description/date ---) missing")
    meta = {}
    for line in m[1].splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    for k in ("title", "description", "date"):
        if not meta.get(k):
            sys.exit(f"{name}: '{k}' missing in the front matter")
    date.fromisoformat(meta["date"])
    return meta, m[2]


# --- page shell --------------------------------------------------------------------------------------------------
SPRITE = """<svg class="sprite" aria-hidden="true" focusable="false"><symbol id="i-github" viewBox="0 0 24 24"><path fill="currentColor" d="M12 .297c-6.63 0-12 5.373-12 12 0 5.303 3.438 9.8 8.205 11.385.6.113.82-.258.82-.577 0-.285-.01-1.04-.015-2.04-3.338.724-4.042-1.61-4.042-1.61C4.422 18.07 3.633 17.7 3.633 17.7c-1.087-.744.084-.729.084-.729 1.205.084 1.838 1.236 1.838 1.236 1.07 1.835 2.809 1.305 3.495.998.108-.776.417-1.305.76-1.605-2.665-.3-5.466-1.332-5.466-5.93 0-1.31.465-2.38 1.235-3.22-.135-.303-.54-1.523.105-3.176 0 0 1.005-.322 3.3 1.23.96-.267 1.98-.399 3-.405 1.02.006 2.04.138 3 .405 2.28-1.552 3.285-1.23 3.285-1.23.645 1.653.24 2.873.12 3.176.765.84 1.23 1.91 1.23 3.22 0 4.61-2.805 5.625-5.475 5.92.42.36.81 1.096.81 2.22 0 1.606-.015 2.896-.015 3.286 0 .315.21.69.825.57C20.565 22.092 24 17.592 24 12.297c0-6.627-5.373-12-12-12"/></symbol><symbol id="i-sun" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4.2"/><path d="M12 2.5v1.8M12 19.7v1.8M4.6 4.6l1.3 1.3M18.1 18.1l1.3 1.3M2.5 12h1.8M19.7 12h1.8M4.6 19.4l1.3-1.3M18.1 5.9l1.3-1.3"/></g></symbol><symbol id="i-moon" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M19.5 14.5A8 8 0 0 1 9.5 4.5a8 8 0 1 0 10 10z"/></g><circle cx="17.5" cy="5.5" r="1.5"/></symbol></svg>"""


def page(*, title: str, description: str, path: str, body: str, og_type: str = "website", image: str = "/og.png",
         extra_head: str = "") -> str:
    url = BASE + path
    e = html.escape
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)}</title>
<meta name="description" content="{e(description)}">
<link rel="canonical" href="{url}">
<link rel="icon" href="/icon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/icon.png">
<link rel="alternate" type="application/rss+xml" title="Wardo blog" href="/blog/feed.xml">
<meta name="theme-color" content="#FFFFFF" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#09090B" media="(prefers-color-scheme: dark)">
<meta property="og:type" content="{og_type}">
<meta property="og:url" content="{url}">
<meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(description)}">
<meta property="og:image" content="{BASE}{image}">
<meta name="twitter:card" content="summary_large_image">
<link rel="preload" href="/fonts/funnel-display-latin-wght-normal.woff2" as="font" type="font/woff2" crossorigin>
<link rel="preload" href="/fonts/funnel-sans-latin-wght-normal.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="{CSS}">
<script src="/blog/copy.js" defer></script>
{extra_head}</head>
<body>
{SPRITE}
<input type="checkbox" id="theme" aria-label="Switch between light and dark theme">
<a class="skip" href="#main">Skip to content</a>

<header class="nav">
  <div class="wrap nav-in">
    <a class="brand" href="/" aria-label="Wardo home">
      <img class="logo-light" src="/logo.svg" alt="Wardo" width="106" height="28">
      <img class="logo-dark" src="/logo-dark.svg" alt="Wardo" width="106" height="28">
    </a>
    <nav class="links" aria-label="Main">
      <a href="/#features">Features</a>
      <a href="/#integrations">Integrations</a>
      <a href="/blog/">Blog</a>
      <a href="https://github.com/getwardo/wardo/blob/main/docs/INSTALL.md">Docs</a>
    </nav>
    <div class="nav-cta">
      <label class="theme-btn" for="theme" title="Switch theme"><svg class="to-dark" aria-hidden="true"><use href="#i-moon"/></svg><svg class="to-light" aria-hidden="true"><use href="#i-sun"/></svg></label>
      <a class="btn btn-ghost btn-sm" href="https://github.com/getwardo/wardo"><svg class="i" aria-hidden="true"><use href="#i-github"/></svg>GitHub</a>
      <a class="btn btn-sm" href="/#start">Get started</a>
    </div>
  </div>
</header>

<main id="main">
{body}
</main>

<footer class="foot">
  <div class="wrap foot-base">
    <p>© Xelys Limited. Wardo is free software under the GNU AGPL v3.0.</p>
    <p>No cookies. Anonymous visit counts with Cloudflare Web Analytics, nothing else.</p>
  </div>
</footer>
</body>
</html>
"""


def nice(d: str) -> str:
    x = date.fromisoformat(d)
    return f"{x:%B} {x.day}, {x.year}"


CTA = """<aside class="post-cta">
  <h2>Let an assistant watch it for you</h2>
  <p>Wardo is an open source AI assistant on your own server. It reads your email, calendar, documents and bank in
    read-only, follows up on what you are waiting for, and tells you on Telegram when something needs you.</p>
  <a class="btn" href="/">Discover Wardo</a>
</aside>"""


def build() -> list[dict]:
    posts = []
    for f in sorted(SRC.glob("*.md")):
        meta, text = front_matter(f.read_text(encoding="utf-8"), f.name)
        if meta.get("draft", "").lower() in ("true", "yes", "1"):
            continue
        slug = f.stem
        if slug != slugify(slug):
            sys.exit(f"{f.name}: the file name must be a slug (lowercase, digits, hyphens)")
        body, toc = markdown(text)
        image = meta.get("image") or "/og.png"
        if image.startswith("/") and not (SITE / image.lstrip("/")).is_file():
            sys.exit(f"{f.name}: image {image} not found under site/")
        path = f"/blog/{slug}/"
        ld = {"@context": "https://schema.org", "@type": "BlogPosting", "headline": meta["title"],
              "description": meta["description"], "datePublished": meta["date"],
              "dateModified": meta.get("updated", meta["date"]), "image": BASE + image,
              "mainEntityOfPage": BASE + path,
              "author": ({"@type": "Person", "name": meta["author"], **({"url": meta["author_url"]}
                         if meta.get("author_url") else {})} if meta.get("author")
                         else {"@type": "Organization", "name": "Wardo", "url": BASE}),
              "publisher": {"@type": "Organization", "name": "Wardo", "url": BASE}}
        head = ('<script type="application/ld+json">' + json.dumps(ld, ensure_ascii=False).replace("</", "<\\/")
                + "</script>\n")
        cover_html = ""
        if meta.get("image"):
            cover_html = (f'<img class="post-cover" src="{html.escape(image)}" alt="{html.escape(meta["title"])}" '
                          'width="1600" height="840">')
        toc_html = ""
        if len(toc) >= 3:
            toc_html = ('<nav class="post-toc" aria-label="Contents"><p>Contents</p><ol>'
                        + "".join(f'<li><a href="#{i}">{html.escape(t)}</a></li>' for i, t in toc) + "</ol></nav>")
        content = f"""<article class="post">
  <div class="wrap narrow">
    <p class="post-meta"><a href="/blog/">Blog</a> · <time datetime="{meta['date']}">{nice(meta['date'])}</time></p>
    <h1>{html.escape(meta['title'])}</h1>
    <p class="post-lead">{html.escape(meta['description'])}</p>
    {cover_html}
    {toc_html}
    <div class="prose">
{body}
    </div>
    {CTA}
  </div>
</article>"""
        out = SITE / "blog" / slug / "index.html"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(page(title=f"{meta['title']} · Wardo", description=meta["description"], path=path,
                            body=content, og_type="article", image=image, extra_head=head), encoding="utf-8")
        posts.append({**meta, "slug": slug, "path": path})
    posts.sort(key=lambda p: p["date"], reverse=True)
    return posts


def write_index(posts: list[dict]) -> None:
    items = "".join(f"""
      <li class="post-item">
        <a class="post-thumb" href="{p['path']}" tabindex="-1" aria-hidden="true"><img src="{html.escape(p.get('image') or '/og.png')}" alt="" width="1600" height="840" loading="lazy"></a>
        <div>
          <time datetime="{p['date']}">{nice(p['date'])}</time>
          <h2><a href="{p['path']}">{html.escape(p['title'])}</a></h2>
          <p>{html.escape(p['description'])}</p>
        </div>
      </li>""" for p in posts) or '\n      <li class="post-item"><p>First article coming soon.</p></li>'
    body = f"""<section class="section blog-index">
  <div class="wrap narrow">
    <p class="eyebrow">Blog</p>
    <h1>Notes from building an AI assistant you own</h1>
    <p class="post-lead">Practical guides on life admin, money and AI agents, from the person building Wardo.</p>
    <ol class="post-list">{items}
    </ol>
  </div>
</section>"""
    (SITE / "blog").mkdir(exist_ok=True)
    (SITE / "blog" / "index.html").write_text(page(
        title="Blog · Wardo", description="Practical guides on life admin, money and AI agents, from the person "
        "building Wardo, an open source AI assistant you own.", path="/blog/", body=body), encoding="utf-8")


def write_feed(posts: list[dict]) -> None:
    def rfc822(d: str) -> str:
        return date.fromisoformat(d).strftime("%a, %d %b %Y 00:00:00 +0000")
    items = "".join(f"""
  <item><title>{html.escape(p['title'])}</title><link>{BASE}{p['path']}</link><guid>{BASE}{p['path']}</guid>
    <pubDate>{rfc822(p['date'])}</pubDate><description>{html.escape(p['description'])}</description></item>"""
                    for p in posts)
    (SITE / "blog" / "feed.xml").write_text(f"""<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0"><channel><title>Wardo blog</title><link>{BASE}/blog/</link>
  <description>Practical guides on life admin, money and AI agents.</description>{items}
</channel></rss>
""", encoding="utf-8")


def write_sitemap(posts: list[dict]) -> None:
    today = max([p.get("updated", p["date"]) for p in posts] or [date.today().isoformat()])
    urls = [(f"{BASE}/", None), (f"{BASE}/blog/", today)]
    urls += [(BASE + p["path"], p.get("updated", p["date"])) for p in posts]
    rows = "".join(f"\n  <url><loc>{u}</loc>" + (f"<lastmod>{d}</lastmod>" if d else "") + "</url>" for u, d in urls)
    (SITE / "sitemap.xml").write_text(
        f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"{rows}\n</urlset>\n", encoding="utf-8")
    robots = SITE / "robots.txt"
    txt = robots.read_text(encoding="utf-8")
    if "Sitemap:" not in txt:
        robots.write_text(txt.rstrip("\n") + f"\n\nSitemap: {BASE}/sitemap.xml\n", encoding="utf-8")


if __name__ == "__main__":
    SRC.mkdir(exist_ok=True)
    built = build()
    write_index(built)
    write_feed(built)
    write_sitemap(built)
    print(f"blog: {len(built)} article(s) -> site/blog/, sitemap.xml")
