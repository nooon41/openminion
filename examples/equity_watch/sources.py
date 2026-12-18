"""Bounded public-source discovery and readable document snapshots."""

from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
import ipaddress
import re
import socket
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit
import xml.etree.ElementTree as ET

import httpx

from .config import STOCKS


class SourceError(ValueError):
    pass


def validate_url(url):
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
    ):
        raise SourceError("Only public HTTPS sources without credentials are allowed")
    if parsed.port not in (None, 443):
        raise SourceError("Nonstandard source ports are not allowed")
    addresses = socket.getaddrinfo(parsed.hostname, 443, type=socket.SOCK_STREAM)
    if not addresses or any(
        not ipaddress.ip_address(item[4][0]).is_global for item in addresses
    ):
        raise SourceError("The source must resolve to public IP addresses")


def fetch(url, max_bytes=1_500_000):
    for _ in range(5):
        validate_url(url)
        with httpx.Client(
            timeout=18, follow_redirects=False, trust_env=False
        ) as client:
            with client.stream(
                "GET",
                url,
                headers={
                    "User-Agent": "EquityWatch/0.1 research prototype",
                    "Accept": "text/html,application/xml,application/json,text/plain;q=0.9",
                },
            ) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers.get("location", ""))
                    continue
                response.raise_for_status()
                data = bytearray()
                for chunk in response.iter_bytes():
                    data.extend(chunk)
                    if len(data) > max_bytes:
                        raise SourceError("The document exceeds the size limit")
                return bytes(data).decode(
                    response.encoding or "utf-8", errors="replace"
                )
    raise SourceError("Too many redirects")


class ArticleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript", "svg"}:
            self.hidden += 1
        if tag in {"p", "div", "h1", "h2", "li", "br"} and not self.hidden:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript", "svg"}:
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)

    def text(self):
        return "\n".join(
            line.strip() for line in "".join(self.parts).splitlines() if line.strip()
        )


def readable(html):
    parser = ArticleText()
    parser.feed(html)
    text = parser.text()
    if len(text) < 150:
        raise SourceError("Full text is unavailable or the page requires JavaScript")
    return text[:18000]


def parse_feed(xml):
    root = ET.fromstring(xml)
    items = []
    for item in root.findall(".//item"):
        url = item.findtext("link", "").strip()
        parsed = urlsplit(url)
        if parsed.hostname and parsed.hostname.endswith("bing.com"):
            url = parse_qs(parsed.query).get("url", [url])[0]
        published = item.findtext("pubDate", "")
        try:
            published = (
                parsedate_to_datetime(published).astimezone(timezone.utc).isoformat()
            )
        except (ValueError, TypeError):
            published = ""
        if url.startswith("https://"):
            items.append(
                {
                    "url": url,
                    "title": item.findtext("title", "").strip(),
                    "published": published,
                }
            )
    return items


class LiveSources:
    def __init__(self, store, settings, log):
        self.store, self.settings, self.log = store, settings, log
        self.company = STOCKS[settings.symbol]["company"]
        self.mode = "live"

    def search(self, query, limit=5):
        url = "https://www.bing.com/news/search?" + urlencode(
            {"q": query, "format": "rss"}
        )
        items = parse_feed(fetch(url))[:limit]
        return self._insert(items, "news")

    def _insert(self, items, kind):
        result = []
        for item in items:
            document_id = self.store.add_document(
                company=self.company, mode=self.mode, kind=kind, **item
            )
            result.append(
                {
                    "document_id": document_id,
                    **item,
                    "kind": kind,
                    "note": "Discovery metadata only. Call read_source for evidence.",
                }
            )
        return result

    def collect(self):
        tasks = []
        if self.settings.symbol == "NVDA":
            tasks.append(
                (
                    "NVIDIA newsroom",
                    lambda: self._insert(
                        parse_feed(fetch("https://nvidianews.nvidia.com/releases.xml"))[
                            : self.settings.max_documents
                        ],
                        "issuer",
                    ),
                )
            )
        tasks.extend(
            (
                (
                    "News search",
                    lambda: self.search(f"{self.company} {self.settings.symbol}", 12),
                ),
                ("SEC EDGAR", self._sec),
            )
        )
        for label, task in tasks:
            try:
                results = task()
                self.log("collection", {"source": label, "found": len(results)})
            except (
                httpx.HTTPError,
                SourceError,
                ET.ParseError,
                OSError,
                ValueError,
                KeyError,
            ) as exc:
                self.log(
                    "collection_error", {"source": label, "error": type(exc).__name__}
                )

    def _sec(self):
        import json

        cik = STOCKS[self.settings.symbol]["cik"]
        filings = json.loads(
            fetch(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json")
        )["filings"]["recent"]
        cutoff = (
            (datetime.now(timezone.utc) - timedelta(days=self.settings.history_days))
            .date()
            .isoformat()
        )
        items = []
        for index, form in enumerate(filings["form"]):
            if form not in {"8-K", "10-Q", "10-K"}:
                continue
            if filings["filingDate"][index] < cutoff and form != "10-K":
                continue
            accession = filings["accessionNumber"][index].replace("-", "")
            items.append(
                {
                    "url": f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession}/{filings['primaryDocument'][index]}",
                    "title": f"{self.company} SEC {form}",
                    "published": filings["filingDate"][index],
                }
            )
            if len(items) >= 6:
                break
        return self._insert(items, "filing")

    def read(self, document):
        return readable(fetch(document["url"]))


class FixtureSources:
    def __init__(self, store, settings, log):
        self.store, self.settings, self.log = store, settings, log
        self.company = "Aster Compute (fictional)"
        self.mode = "demo"

    def collect(self):
        from .fixtures import DOCUMENTS

        for doc in DOCUMENTS:
            self.store.add_document(company=self.company, mode=self.mode, **doc)
        self.log(
            "collection",
            {
                "source": "Synthetic fixture corpus",
                "found": len(DOCUMENTS),
                "mode": "demo",
            },
        )

    def search(self, query, limit=5):
        tokens = set(re.findall(r"[a-z]{4,}", query.lower()))
        docs = self.store.documents(self.company, self.mode)
        ranked = sorted(
            docs,
            key=lambda d: len(
                tokens & set(re.findall(r"[a-z]{4,}", (d["title"] + d["text"]).lower()))
            ),
            reverse=True,
        )
        return [
            {
                "document_id": d["id"],
                "title": d["title"],
                "url": d["url"],
                "published": d["published"],
                "kind": d["kind"],
                "note": "Synthetic search fixture; full text requires read_source.",
            }
            for d in ranked[:limit]
        ]

    def read(self, document):
        return document["text"]
