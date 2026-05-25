import hashlib
import logging
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Iterable

import feedparser
import httpx

log = logging.getLogger("sources")


@dataclass
class Item:
    item_id: str
    source: str
    category: str  # "tech" | "world" | "arxiv"
    title: str
    url: str
    summary: str


def _make_id(source: str, url: str) -> str:
    return hashlib.sha1(f"{source}|{url}".encode()).hexdigest()[:16]


def fetch_rss(url: str, category: str, max_items: int) -> list[Item]:
    try:
        feed = feedparser.parse(url)
    except Exception as e:
        log.warning("RSS fetch failed for %s: %s", url, e)
        return []
    source_name = feed.feed.get("title", url)
    items: list[Item] = []
    for entry in feed.entries[:max_items]:
        link = entry.get("link", "")
        title = entry.get("title", "").strip()
        summary = entry.get("summary", entry.get("description", "")).strip()
        if not title or not link:
            continue
        items.append(Item(
            item_id=_make_id(source_name, link),
            source=source_name,
            category=category,
            title=title,
            url=link,
            summary=summary[:1000],
        ))
    return items


def fetch_arxiv(query: str, max_items: int) -> list[Item]:
    api = "https://export.arxiv.org/api/query"
    params = {
        "search_query": query,
        "start": 0,
        "max_results": max_items,
        "sortBy": "submittedDate",
        "sortOrder": "descending",
    }
    try:
        r = httpx.get(api, params=params, timeout=20, follow_redirects=True)
        r.raise_for_status()
    except Exception as e:
        log.warning("arXiv fetch failed for %s: %s", query, e)
        return []
    ns = {"a": "http://www.w3.org/2005/Atom"}
    root = ET.fromstring(r.text)
    items: list[Item] = []
    for entry in root.findall("a:entry", ns):
        title = (entry.findtext("a:title", default="", namespaces=ns) or "").strip()
        link = ""
        for l in entry.findall("a:link", ns):
            if l.attrib.get("type") == "text/html":
                link = l.attrib.get("href", "")
                break
        if not link:
            link = entry.findtext("a:id", default="", namespaces=ns) or ""
        summary = (entry.findtext("a:summary", default="", namespaces=ns) or "").strip()
        if not title or not link:
            continue
        items.append(Item(
            item_id=_make_id(f"arxiv:{query}", link),
            source=f"arXiv {query}",
            category="arxiv",
            title=title,
            url=link,
            summary=summary[:1200],
        ))
    return items


def fetch_category(urls: Iterable[str], category: str, max_per_source: int) -> list[Item]:
    items: list[Item] = []
    for url in urls:
        url = url.strip()
        if url:
            items.extend(fetch_rss(url, category, max_per_source))
    return items
