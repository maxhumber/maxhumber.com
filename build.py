#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["markdown==3.10.2", "pygments==2.20.0"]
# ///

from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import format_datetime
from functools import partial
from html import escape
from pathlib import Path
from shutil import copytree, rmtree
from textwrap import dedent
from xml.etree import ElementTree as ET

import http.server
import re
import sys
import webbrowser

import markdown
from pygments.styles import get_style_by_name
from pygments.token import STANDARD_TYPES

INPUT = Path("input")
OUTPUT = Path("output")
SITE = "https://maxhumber.com"

MARKDOWN_EXTENSIONS = [
    "extra",  # fenced code, tables, footnotes, attributes, and Markdown in HTML
    "meta",
    "codehilite",
    "sane_lists",
    "smarty",  # curly quotes, proper dashes
]
CODEHILITE_CONFIG = {
    "css_class": "highlight",
    "use_pygments": True,
    "guess_lang": False,
}


@dataclass(frozen=True, slots=True)
class Post:
    title: str
    date: str
    tags: list[str]
    content: str
    slug: str


def markdown_parser() -> markdown.Markdown:
    """Create a fresh parser for one post."""
    return markdown.Markdown(
        extensions=MARKDOWN_EXTENSIONS,
        extension_configs={"codehilite": CODEHILITE_CONFIG},
    )


def clean_html(content: str) -> str:
    """Remove Pygments noise and make horizontal regions keyboard reachable."""
    content = content.replace("<pre>", '<pre tabindex="0">')
    content = content.replace("<table>", '<table tabindex="0">')
    return re.sub(r'<span class="w">(\s*)</span>', r"\1", content)


def read_post(path: Path) -> Post:
    """Parse one Markdown post and its frontmatter."""
    parser = markdown_parser()
    content = clean_html(parser.convert(path.read_text(encoding="utf-8")))
    meta = {key: values[0] for key, values in parser.Meta.items()}
    tags = [tag.strip() for tag in meta.get("tags", "").split(",") if tag.strip()]
    return Post(
        title=meta.get("title", ""),
        date=meta.get("date", ""),
        tags=tags,
        content=content,
        slug=meta.get("slug", path.stem),
    )


def render_feed_links(tags: list[str], include_all: bool = True) -> str:
    """Render RSS <link> tags for the site feed and any tag feeds."""
    links = [
        '<link rel="alternate" type="application/rss+xml" title="Max Humber" href="/feed.xml">'
    ] if include_all else []
    links.extend(
        f'<link rel="alternate" type="application/rss+xml" title="#{escape(tag)}" href="/feed/{escape(tag)}.xml">'
        for tag in tags
    )
    return "\n".join(links)


def render_page(
    content: str,
    feeds: str,
    title: str = "Max Humber",
    path: str | None = None,
) -> str:
    """Wrap body HTML in the shared site shell."""
    head_links = [
        '<link rel="stylesheet" href="/static/highlight.css">',
        '<link rel="stylesheet" href="/static/style.css">',
    ]
    if path is not None:
        head_links.append(f'<link rel="canonical" href="{SITE}{escape(path)}">')
    head_links.extend(feeds.splitlines())
    return dedent("""\
        <!DOCTYPE html>
        <html lang="en">
        <head>
            <meta charset="UTF-8">
            <meta name="viewport" content="width=device-width, initial-scale=1.0">
            <title>{title}</title>
            {head}
            <script defer src="https://cloud.umami.is/script.js" data-website-id="49865e68-5a7e-4e56-9ff3-4f1719b00f03" data-domains="maxhumber.com" data-do-not-track="true"></script>
        </head>
        <body>
            <header>
                <nav aria-label="Site">
                    <a href="/">
                        <picture>
                            <source media="(prefers-color-scheme: dark)" srcset="/static/signature-dark.png">
                            <img src="/static/signature.png" alt="Max Humber">
                        </picture>
                    </a>
                    <ul>
                        <li><a href="https://bracket.ltd/">Apps</a></li>
                        <li><a href="https://github.com/maxhumber">GitHub</a></li>
                        <li><a href="https://linkedin.com/in/maxhumber">LinkedIn</a></li>
                    </ul>
                </nav>
            </header>
            <main>
                {content}
            </main>
        </body>
        </html>""").format(
        title=escape(title),
        head="\n    ".join(head_links),
        content=content,
    )


def render_post_list(posts: list[Post]) -> str:
    """Render an unordered list of post links and dates."""
    items = "\n".join(
        f'    <li><a href="/{escape(post.slug)}">{escape(post.title)}</a> <time datetime="{escape(post.date)}">{escape(post.date)}</time></li>'
        for post in posts
    )
    return f"<ul>\n{items}\n</ul>"


def render_post(post: Post, feeds: str) -> str:
    """Render one post page."""
    tags = " ".join(
        f'<a href="/{escape(tag)}">#{escape(tag)}</a>' for tag in post.tags
    )
    content = dedent("""\
        <article>
            <header>
                <h1>{title}</h1>
                <time datetime="{date}">{date}</time>
                <div class="tags">{tags}</div>
            </header>
            {body}
        </article>""").format(
        title=escape(post.title),
        date=escape(post.date),
        tags=tags,
        body=post.content,
    )
    return render_page(
        content,
        feeds=feeds,
        title=f"{post.title} - Max Humber",
        path=f"/{post.slug}",
    )


def render_tag(tag: str, posts: list[Post]) -> str:
    """Render a tag archive page."""
    rss_path = f"/feed/{escape(tag)}.xml"
    content = (
        f'<h1>#{escape(tag)} <a href="{rss_path}">'
        f'<img src="/static/rss.svg" width="14" height="14" alt="RSS"></a></h1>\n'
        f"{render_post_list(posts)}"
    )
    return render_page(
        content,
        feeds=render_feed_links([tag], include_all=False),
        title=f"#{tag} - Max Humber",
        path=f"/{tag}",
    )


def render_404(feeds: str) -> str:
    """Render the 404 page."""
    content = '<h1>Not Found</h1>\n<p>That page does not exist. Try the <a href="/">index</a>.</p>'
    return render_page(content, feeds=feeds, title="Not Found - Max Humber")


def add_feed_item(channel: ET.Element, post: Post) -> None:
    """Append one post to an RSS channel."""
    item = ET.SubElement(channel, "item")
    ET.SubElement(item, "title").text = post.title
    ET.SubElement(item, "link").text = f"{SITE}/{post.slug}"
    content = re.sub(r"""(src=["'])images/""", rf"\1{SITE}/images/", post.content)
    ET.SubElement(item, "description").text = content
    published = datetime.fromisoformat(post.date).replace(tzinfo=timezone.utc)
    ET.SubElement(item, "pubDate").text = format_datetime(published, usegmt=True)
    ET.SubElement(item, "guid").text = f"{SITE}/{post.slug}"


def render_rss(posts: list[Post], tag: str | None = None) -> bytes:
    """Build an RSS feed for all posts or one tag."""
    rss = ET.Element(
        "rss",
        version="2.0",
        attrib={"xmlns:atom": "http://www.w3.org/2005/Atom"},
    )
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = f"Max Humber's #{tag} Posts" if tag else "Max Humber"
    ET.SubElement(channel, "link").text = f"{SITE}/{tag}" if tag else SITE
    ET.SubElement(channel, "description").text = (
        f"Posts tagged with #{tag} by Max Humber" if tag else "Posts by Max Humber"
    )
    ET.SubElement(channel, "language").text = "en"
    ET.SubElement(
        channel,
        "atom:link",
        href=f"{SITE}/feed/{tag}.xml" if tag else f"{SITE}/feed.xml",
        rel="self",
        type="application/rss+xml",
    )
    for post in posts:
        add_feed_item(channel, post)
    return ET.tostring(rss, encoding="utf-8", xml_declaration=True)


def prepare_output() -> None:
    """Recreate the output directory with static assets."""
    rmtree(OUTPUT, ignore_errors=True)
    OUTPUT.mkdir()
    copytree("assets", OUTPUT, dirs_exist_ok=True)
    copytree(INPUT / "images", OUTPUT / "images", dirs_exist_ok=True)


def build() -> None:
    """Build the entire static site."""
    prepare_output()
    posts = [read_post(path) for path in INPUT.glob("*.md")]
    tagged = sorted(
        (post for post in posts if post.tags),
        key=lambda post: post.date,
        reverse=True,
    )
    tags = sorted({tag for post in tagged for tag in post.tags})
    feeds = render_feed_links(tags)
    for post in posts:
        (OUTPUT / f"{post.slug}.html").write_text(
            render_post(post, feeds), encoding="utf-8"
        )
    feed_dir = OUTPUT / "feed"
    feed_dir.mkdir()
    (OUTPUT / "feed.xml").write_bytes(render_rss(tagged))
    for tag in tags:
        tag_posts = [post for post in tagged if tag in post.tags]
        (OUTPUT / f"{tag}.html").write_text(render_tag(tag, tag_posts), encoding="utf-8")
        (feed_dir / f"{tag}.xml").write_bytes(render_rss(tag_posts, tag))
    (OUTPUT / "index.html").write_text(
        render_page(render_post_list(tagged), feeds, path="/"), encoding="utf-8"
    )
    (OUTPUT / "404.html").write_text(render_404(feeds), encoding="utf-8")


def input_signature() -> tuple[tuple[str, int], ...]:
    """Snapshot Markdown filenames and mtimes to detect edits during preview."""
    return tuple(sorted((path.name, path.stat().st_mtime_ns) for path in INPUT.glob("*.md")))


class Handler(http.server.SimpleHTTPRequestHandler):
    """Resolve extensionless URLs the way GitHub Pages does, rebuilding on edits."""

    last_signature: tuple[tuple[str, int], ...] = ()

    def do_GET(self) -> None:
        signature = input_signature()
        if signature != Handler.last_signature:
            build()
            Handler.last_signature = signature
        super().do_GET()

    def translate_path(self, path: str) -> str:
        local = super().translate_path(path)
        if not Path(local).exists() and Path(local + ".html").exists():
            return local + ".html"
        return local


def preview(port: int = 8000) -> None:
    """Serve output locally."""
    Handler.last_signature = input_signature()
    handler = partial(Handler, directory=str(OUTPUT))
    with http.server.ThreadingHTTPServer(("", port), handler) as server:
        print(f"Serving at http://localhost:{port}")
        webbrowser.open(f"http://localhost:{port}")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print()


def token_color(style, token) -> str:
    """Return a token's hex color from a Pygments style, or currentColor."""
    value = style.style_for_token(token)["color"]
    return f"#{value}" if value else "currentColor"


def highlight() -> None:
    """Print highlight.css by merging two Pygments themes into light-dark() colors."""
    light = get_style_by_name("lovelace")
    dark = get_style_by_name("github-dark")
    print("/* lovelace (light) + github-dark (dark), see build.py */")
    for token, name in STANDARD_TYPES.items():
        if not name or name in ("hll", "lineno", "w"):
            continue
        light_hex, dark_hex = token_color(light, token), token_color(dark, token)
        if light_hex == dark_hex == "currentColor":
            continue
        rules = [f"color: light-dark({light_hex}, {dark_hex})"]
        if light.style_for_token(token)["bold"]:
            rules.append("font-weight: bold")
        if light.style_for_token(token)["italic"]:
            rules.append("font-style: italic")
        print(f".highlight .{name} {{ {'; '.join(rules)} }}")


if __name__ == "__main__":
    if "highlight" in sys.argv[1:]:
        highlight()
    else:
        build()
        if "preview" in sys.argv[1:]:
            preview()
