"""Flask web app for browsing and tweeting BigQuery release notes."""

from __future__ import annotations

import hashlib
import html
import re
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urlparse

from flask import Flask, jsonify, render_template, request

FEED_URL = "https://docs.cloud.google.com/feeds/bigquery-release-notes.xml"
ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}
CACHE_TTL_SECONDS = 300
REQUEST_TIMEOUT_SECONDS = 15
X_URL_LENGTH = 23
MAX_TWEET_LENGTH = 280

ALLOWED_TAGS = {
    "p",
    "ul",
    "ol",
    "li",
    "code",
    "pre",
    "strong",
    "b",
    "em",
    "i",
    "a",
    "br",
}
VOID_TAGS = {"br"}
SKIP_CONTENT_TAGS = {"script", "style"}

app = Flask(__name__)

_cache_lock = threading.Lock()
_feed_cache: dict[str, object] = {
    "data": None,
    "expires_at": 0.0,
}


def _is_safe_url(raw_url: str) -> bool:
    try:
        parsed = urlparse(raw_url.strip())
    except ValueError:
        return False
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


class _SafeHTMLSanitizer(HTMLParser):
    """Allowlist HTML sanitizer implemented with the Python standard library."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._skip_depth = 0
        self._open_tags: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in SKIP_CONTENT_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth > 0 or tag not in ALLOWED_TAGS:
            return

        if tag == "a":
            href = ""
            for key, value in attrs:
                if key.lower() == "href" and value and _is_safe_url(value):
                    href = html.escape(value.strip(), quote=True)
                    break
            if href:
                self._parts.append(
                    f'<a href="{href}" target="_blank" rel="noopener noreferrer">'
                )
            else:
                self._parts.append("<a>")
            self._open_tags.append(tag)
        elif tag in VOID_TAGS:
            self._parts.append(f"<{tag}>")
        else:
            self._parts.append(f"<{tag}>")
            self._open_tags.append(tag)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in SKIP_CONTENT_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if self._skip_depth > 0 or tag not in ALLOWED_TAGS or tag in VOID_TAGS:
            return

        if tag in self._open_tags:
            while self._open_tags:
                popped = self._open_tags.pop()
                self._parts.append(f"</{popped}>")
                if popped == tag:
                    break

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        self._parts.append(html.escape(data))

    def get_html(self) -> str:
        while self._open_tags:
            self._parts.append(f"</{self._open_tags.pop()}>")
        return "".join(self._parts).strip()


def sanitize_html(raw_html: str) -> str:
    sanitizer = _SafeHTMLSanitizer()
    sanitizer.feed(raw_html)
    sanitizer.close()
    return sanitizer.get_html()


def html_to_plain_text(raw_html: str) -> str:
    without_tags = re.sub(r"<[^>]+>", " ", raw_html)
    unescaped = html.unescape(without_tags)
    return re.sub(r"\s+", " ", unescaped).strip()


def _extract_first_link(raw_html: str) -> str | None:
    match = re.search(r'<a\s[^>]*href=["\']([^"\']+)["\']', raw_html, re.IGNORECASE)
    if match:
        candidate = html.unescape(match.group(1).strip())
        if _is_safe_url(candidate):
            return candidate
    return None


def _trim_to_sentence_or_word(text: str, max_len: int) -> str:
    text = text.strip()
    if len(text) <= max_len:
        return text
    if max_len <= 1:
        return text[:max_len]
    truncated = text[: max_len - 1].rsplit(" ", 1)[0].rstrip(" ,;:-")
    if not truncated:
        truncated = text[: max_len - 1]
    return f"{truncated}…"


def build_default_tweet(category: str, date_label: str, summary: str, url: str) -> str:
    hashtags = "#BigQuery #GoogleCloud"
    prefix = f"BigQuery {category} ({date_label}): "
    reserved = len(prefix) + len(hashtags) + 2  # space before hashtags
    if url:
        reserved += X_URL_LENGTH + 1  # space before URL
    budget = max(40, MAX_TWEET_LENGTH - reserved)
    body = _trim_to_sentence_or_word(summary, budget)
    return f"{prefix}{body} {hashtags}"


def _split_entry_sections(content_html: str) -> list[tuple[str, str]]:
    """Split a release-note day's HTML into (category, section_html) pairs."""
    pattern = re.compile(r"<h3[^>]*>(.*?)</h3>", re.IGNORECASE | re.DOTALL)
    matches = list(pattern.finditer(content_html))
    if not matches:
        cleaned = content_html.strip()
        return [("Update", cleaned)] if cleaned else []

    sections: list[tuple[str, str]] = []
    preamble = content_html[: matches[0].start()].strip()
    if preamble:
        sections.append(("Update", preamble))

    for index, match in enumerate(matches):
        category = html_to_plain_text(match.group(1)) or "Update"
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(content_html)
        section_html = content_html[start:end].strip()
        if section_html:
            sections.append((category, section_html))

    return sections


def _parse_feed(xml_bytes: bytes) -> dict[str, object]:
    root = ET.fromstring(xml_bytes)

    feed_title = (root.findtext("atom:title", default="BigQuery - Release notes", namespaces=ATOM_NS) or "").strip()
    feed_updated = (root.findtext("atom:updated", default="", namespaces=ATOM_NS) or "").strip()

    entries: list[dict[str, object]] = []
    category_counts: dict[str, int] = {}
    total_updates = 0

    for entry_el in root.findall("atom:entry", ATOM_NS):
        entry_id = (entry_el.findtext("atom:id", default="", namespaces=ATOM_NS) or "").strip()
        title = (entry_el.findtext("atom:title", default="", namespaces=ATOM_NS) or "").strip()
        updated = (entry_el.findtext("atom:updated", default="", namespaces=ATOM_NS) or "").strip()

        link_el = entry_el.find("atom:link[@rel='alternate']", ATOM_NS)
        if link_el is None:
            link_el = entry_el.find("atom:link", ATOM_NS)
        entry_url = (link_el.attrib.get("href", "") if link_el is not None else "").strip()
        if entry_url and not _is_safe_url(entry_url):
            entry_url = ""

        content_el = entry_el.find("atom:content", ATOM_NS)
        content_html = (content_el.text or "") if content_el is not None else ""

        items: list[dict[str, object]] = []
        for idx, (category, section_html) in enumerate(_split_entry_sections(content_html)):
            safe_html = sanitize_html(section_html)
            summary = html_to_plain_text(safe_html)
            if not summary:
                continue

            item_url = entry_url or (_extract_first_link(safe_html) or "")
            raw_key = f"{entry_id}:{idx}:{category}:{summary[:80]}"
            item_id = hashlib.sha1(raw_key.encode("utf-8")).hexdigest()[:12]

            items.append(
                {
                    "id": item_id,
                    "category": category,
                    "date": title,
                    "updated": updated,
                    "html": safe_html,
                    "summary": summary,
                    "url": item_url,
                    "doc_link": _extract_first_link(safe_html),
                    "tweet_text": build_default_tweet(category, title, summary, item_url),
                }
            )
            category_counts[category] = category_counts.get(category, 0) + 1
            total_updates += 1

        if items:
            entries.append(
                {
                    "id": entry_id or hashlib.sha1(title.encode("utf-8")).hexdigest()[:12],
                    "date": title,
                    "updated": updated,
                    "url": entry_url,
                    "items": items,
                }
            )

    categories = [
        {"name": name, "count": count}
        for name, count in sorted(category_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    return {
        "feed_title": feed_title,
        "feed_updated": feed_updated,
        "source_url": FEED_URL,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "total_days": len(entries),
        "total_updates": total_updates,
        "categories": categories,
        "entries": entries,
    }


def fetch_feed(force_refresh: bool = False) -> tuple[dict[str, object], bool]:
    now = time.monotonic()
    with _cache_lock:
        cached_data = _feed_cache["data"]
        expires_at = float(_feed_cache["expires_at"])  # type: ignore[arg-type]
        if not force_refresh and cached_data is not None and now < expires_at:
            return cached_data, True  # type: ignore[return-value]

    req = urllib.request.Request(
        FEED_URL,
        headers={
            "User-Agent": "BigQueryReleaseNotesViewer/1.0 (+Flask)",
            "Accept": "application/atom+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SECONDS) as response:
        xml_bytes = response.read()

    parsed = _parse_feed(xml_bytes)
    with _cache_lock:
        _feed_cache["data"] = parsed
        _feed_cache["expires_at"] = time.monotonic() + CACHE_TTL_SECONDS
    return parsed, False


@app.get("/")
def index() -> str:
    return render_template("index.html", source_url=FEED_URL)


@app.get("/api/release-notes")
def api_release_notes():
    force_refresh = request.args.get("refresh", "").lower() in {"1", "true", "yes"}
    try:
        data, from_cache = fetch_feed(force_refresh=force_refresh)
        return jsonify({**data, "cached": from_cache})
    except (urllib.error.URLError, TimeoutError, ET.ParseError, OSError) as exc:
        with _cache_lock:
            stale = _feed_cache["data"]
        if stale is not None:
            return (
                jsonify(
                    {
                        **stale,  # type: ignore[arg-type]
                        "cached": True,
                        "stale": True,
                        "warning": f"Could not refresh live feed ({exc}). Showing cached release notes.",
                    }
                ),
                200,
            )
        return (
            jsonify(
                {
                    "error": "Failed to fetch or parse BigQuery release notes.",
                    "details": str(exc),
                }
            ),
            502,
        )


if __name__ == "__main__":
    app.run(debug=True, host="127.0.0.1", port=5000)
