"""Unbrowse-only SEO & web-search module for SEO Machine.

Replaces both DataForSEO and Exa AI Search with the vendored official
zero-dependency `unbrowse` Python SDK talking to a local Unbrowse node
(`UNBROWSE_NODE` / `UNBROWSE_URL`, default `http://127.0.0.1:7788`).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

_MOD_DIR = str(Path(__file__).resolve().parent)
if _MOD_DIR not in sys.path:
    sys.path.insert(0, _MOD_DIR)

from unbrowse import Unbrowse, UnbrowseError  # noqa: E402

DEFAULT_NODE_URL = "http://127.0.0.1:7788"
GOOGLE_ORGANIC_GOAL = (
    "Google organic search results for a keyword "
    "(titles, urls, snippets, people also ask)"
)
GOOGLE_AUTOCOMPLETE_GOAL = "Google search autocomplete suggestions for a keyword"
PAGE_CONTENT_GOAL = "Read page title, text content, headings, and links"

LOCATION_CODE_TO_GL = {
    2840: "us", 2826: "gb", 2124: "ca", 2036: "au", 2702: "sg",
    2276: "de", 2250: "fr", 2356: "in", 2392: "jp", 2076: "br",
}
_PREFERRED_KEYS = ("organic_results", "organic", "organicResults", "search_results", "results", "items", "links")
_SKIP_KEYS = {"people_also_ask", "peopleAlsoAsk", "related_questions", "relatedQuestions", "paa", "ads", "ad_results", "paid_results", "knowledge_graph", "state"}
_NOISE_TEXT = re.compile(
    r"^(read more|privacy policy|terms|about|settings|help|feedback|sign in|more results from |next|previous|images|videos|news|shopping|maps|books|flights|finance)$",
    re.IGNORECASE,
)
_CRUMB_RE = re.compile(r"(https?://[^\s›]+(?:\s*›\s*[^\s›]+)*)", re.IGNORECASE)
_REDDIT_CARD_RE = re.compile(r"^(.*?)\s+Reddit\s*·\s*(r/[A-Za-z0-9_]+)", re.IGNORECASE)
_DOM_EXTRACT_JS = (
    'JSON.stringify({'
    'title: document.title || "", '
    'description: (document.querySelector("meta[name=\\"description\\"]") || {}).content || "", '
    'headings: Array.from(document.querySelectorAll("h1,h2,h3,h4")).slice(0,80)'
    '.map(h => h.tagName + ": " + (h.innerText || "").replace(/\\s+/g, " ").trim()), '
    'text: (document.body ? document.body.innerText : "").slice(0,25000)'
    '})'
)


def _normalize_domain(value: str) -> str:
    s = (value or "").strip()
    for p in ("https://", "http://"):
        if s.lower().startswith(p):
            s = s[len(p):]
    s = s.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0].lower()
    return s[4:] if s.startswith("www.") else s


def _is_google_host(host: str) -> bool:
    h = (host or "").lower()
    return h == "google.com" or h.endswith(".google.com")


def _collapse_doubled(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", text).strip()
    words = cleaned.split(" ")
    if len(words) >= 2 and len(words) % 2 == 0:
        half = len(words) // 2
        if " ".join(words[:half]).lower() == " ".join(words[half:]).lower():
            return " ".join(words[:half])
    return cleaned


def _parse_dom_link(text: str) -> Optional[tuple[str, str]]:
    trimmed = re.sub(r"\s+", " ", text).strip()
    if not trimmed or _NOISE_TEXT.match(trimmed):
        return None
    m = _CRUMB_RE.search(trimmed)
    if m:
        before = trimmed[:m.start()].strip()
        parts = [p.strip() for p in re.split(r"\s*›\s*", m.group(1)) if p.strip()]
        base = re.sub(r"(\.\.\.|…)$", "", parts[0])
        u = urllib.parse.urlparse(base)
        if u.scheme in ("http", "https") and u.netloc and not _is_google_host(u.hostname or ""):
            segs = [s for s in parts[1:] if s and "..." not in s and "…" not in s]
            prefix = u.path.rstrip("/")
            path = prefix + "/" + "/".join(urllib.parse.quote(s, safe="-._~()") for s in segs) if segs else (u.path or "/")
            return _collapse_doubled(before or u.netloc), f"{u.scheme}://{u.netloc}{path}"
        return None
    rm = _REDDIT_CARD_RE.match(trimmed)
    if rm:
        return _collapse_doubled(rm.group(1) or rm.group(2)), f"https://www.reddit.com/{rm.group(2)}"
    return None


def extract_organic_results(data: Any) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []

    def from_list(lst: list) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        for item in lst:
            if not isinstance(item, dict):
                continue
            raw_title = item.get("title", "").strip() if isinstance(item.get("title"), str) else ""
            raw_text = item.get("text", "").strip() if isinstance(item.get("text"), str) else ""
            raw_url = next((item[k] for k in ("url", "link", "href", "uri") if isinstance(item.get(k), str)), "")
            url = raw_url
            if url:
                u = urllib.parse.urlparse(url)
                if _is_google_host(u.hostname or "") and u.path == "/url":
                    qs = urllib.parse.parse_qs(u.query)
                    url = (qs.get("q") or qs.get("url") or [url])[0]
                    u = urllib.parse.urlparse(url)
                if _is_google_host(u.hostname or "") and u.path not in ("/goto", "/url"):
                    continue
                if _is_google_host(u.hostname or "") and u.path in ("/goto", "/url"):
                    parsed = _parse_dom_link(raw_text or raw_title)
                    if not parsed:
                        continue
                    raw_title = raw_title or parsed[0]
                    url = parsed[1]
            title = raw_title
            if not title and raw_text:
                if _NOISE_TEXT.match(raw_text):
                    continue
                parsed = _parse_dom_link(raw_text)
                title = parsed[0] if parsed else _collapse_doubled(raw_text)
            if not title or not url.startswith(("http://", "https://")):
                continue
            desc = next((item[k] for k in ("description", "snippet", "summary") if isinstance(item.get(k), str)), "")
            rows.append({
                "position": len(rows) + 1,
                "url": url,
                "domain": _normalize_domain(url),
                "title": title,
                "description": desc,
            })
        return rows

    def walk(node: Any, key: str, depth: int) -> None:
        if depth > 8 or node is None or key in _SKIP_KEYS:
            return
        if isinstance(node, list):
            rows = from_list(node)
            if rows:
                out.extend(rows)
            else:
                for ch in node:
                    walk(ch, key, depth + 1)
            return
        if not isinstance(node, dict):
            return
        for pref in _PREFERRED_KEYS:
            if pref in node:
                before = len(out)
                walk(node[pref], pref, depth + 1)
                if len(out) > before:
                    return
        for k, v in node.items():
            if k not in _PREFERRED_KEYS:
                before = len(out)
                walk(v, k, depth + 1)
                if len(out) > before:
                    return

    walk(data, "", 0)
    seen = set()
    unique: List[Dict[str, Any]] = []
    for row in out:
        norm = row["url"].rstrip("/").lower()
        if norm in seen:
            continue
        seen.add(norm)
        row["position"] = len(unique) + 1
        unique.append(row)
    return unique


def _resolve_token(explicit: Optional[str] = None) -> str:
    tok = (explicit or os.getenv("UNBROWSE_AGENT_TOKEN") or "").strip()
    if tok:
        return tok
    for binary in ("unbrowse-node", "unbrowse"):
        exe = shutil.which(binary)
        if not exe:
            continue
        try:
            p = subprocess.run([exe, "agent", "token"], text=True, capture_output=True, timeout=5)
            if p.returncode == 0 and p.stdout.strip():
                return p.stdout.strip().splitlines()[-1].strip()
        except Exception:
            pass
    return ""


class UnbrowseSEO:
    """Unified Unbrowse client replacing DataForSEO and Exa AI Search."""

    def __init__(self, base_url: Optional[str] = None, token: Optional[str] = None, timeout: float = 180.0):
        raw = (base_url or os.getenv("UNBROWSE_NODE") or os.getenv("UNBROWSE_URL") or DEFAULT_NODE_URL).strip()
        p = urllib.parse.urlparse(raw)
        if p.scheme not in ("http", "https") or not p.netloc:
            raise ValueError(f"Invalid UNBROWSE_NODE URL: {raw!r}")
        self.base_url = f"{p.scheme}://{p.netloc}"
        self.token = _resolve_token(token)
        self._client = Unbrowse(token=self.token or None, base_url=self.base_url, timeout=timeout)

    def _do_retry(self, goal: str, url: str, wait_ms: int = 180000):
        for attempt in range(3):
            try:
                return self._client.do(goal, url=url, fields=["*"], wait_ms=wait_ms)
            except UnbrowseError as exc:
                if exc.code == "unavailable" and attempt < 2:
                    time.sleep(2.0 * (attempt + 1))
                    continue
                raise RuntimeError(f"Unbrowse error ({exc.code}): {exc}") from exc

    def whoami(self) -> Dict[str, Any]:
        w = self._client.whoami()
        return {"agent": w.agent, "node": w.node, "browser": w.browser}

    def get_serp_data(
        self,
        keyword: str,
        location_code: int = 2840,
        language_code: str = "en",
        depth: int = 10,
        **_: Any,
    ) -> Dict[str, Any]:
        gl = LOCATION_CODE_TO_GL.get(int(location_code), "us") if str(location_code).isdigit() else str(location_code).lower()[:2]
        hl = (language_code or "en").lower()
        pages = max(1, min((depth + 9) // 10, 5))
        organic: List[Dict[str, Any]] = []
        seen = set()
        paa: List[str] = []
        ai_overview: Optional[str] = None
        for idx in range(pages):
            params = {"q": keyword, "hl": hl, "gl": gl, "num": "10"}
            if idx > 0:
                params["start"] = str(idx * 10)
            url = "https://www.google.com/search?" + urllib.parse.urlencode(params)
            res = self._do_retry(GOOGLE_ORGANIC_GOAL, url)
            if res.how == "browse":
                raise RuntimeError(f"Google SERP requires interaction ({res.why or 'browse'})")
            if not res.result or not res.result.ok:
                raise RuntimeError(f"Unbrowse SERP call failed: {res.result.error if res.result else 'empty'}")
            data = res.result.data
            if idx == 0 and isinstance(data, dict) and isinstance(data.get("text"), str):
                txt = data["text"]
                if "AI Overview" in txt:
                    ai_overview = re.sub(r"\s+", " ", txt.split("AI Overview", 1)[1].strip())[:1200]
                if "People also ask" in txt:
                    for line in txt.split("People also ask", 1)[1][:2000].splitlines():
                        s = line.strip()
                        if s.endswith("?") and 10 <= len(s) <= 180 and s not in paa:
                            paa.append(s)
            rows = extract_organic_results(data)
            for row in rows:
                norm = row["url"].rstrip("/").lower()
                if norm in seen:
                    continue
                seen.add(norm)
                row["position"] = len(organic) + 1
                organic.append(row)
            if len(rows) < 5 or len(organic) >= depth:
                break
        features = []
        if ai_overview:
            features.append("ai_overview")
        if paa:
            features.append("people_also_ask")
        return {
            "keyword": keyword,
            "source": "unbrowse",
            "checked_at": datetime.now().isoformat(),
            "organic_results": organic[:depth],
            "people_also_ask": [{"question": q} for q in paa],
            "serp_features": features,
            "ai_overview": ai_overview,
            "featured_snippet": None,
            "total_results": len(organic[:depth]),
        }

    def get_rankings(
        self,
        domain: str,
        keywords: List[str],
        location_code: int = 2840,
        language_code: str = "en",
        depth: int = 10,
    ) -> List[Dict[str, Any]]:
        target = _normalize_domain(domain)
        out: List[Dict[str, Any]] = []
        for kw in keywords:
            serp = self.get_serp_data(kw, location_code=location_code, language_code=language_code, depth=depth)
            pos = None
            url = None
            title = None
            for r in serp["organic_results"]:
                d = _normalize_domain(r.get("domain") or r.get("url") or "")
                if d == target or d.endswith(f".{target}"):
                    pos = r["position"]
                    url = r["url"]
                    title = r["title"]
                    break
            out.append({
                "keyword": kw,
                "domain": target,
                "position": pos,
                "url": url,
                "title": title,
                "ranking": pos is not None,
                "source": "unbrowse",
                "checked_at": datetime.now().isoformat(),
            })
        return out

    def get_keyword_ideas(
        self,
        seed_keyword: str,
        location_code: int = 2840,
        language_code: str = "en",
        limit: int = 25,
        **_: Any,
    ) -> List[Dict[str, Any]]:
        gl = LOCATION_CODE_TO_GL.get(int(location_code), "us") if str(location_code).isdigit() else "us"
        hl = (language_code or "en").lower()
        url = "https://www.google.com/complete/search?" + urllib.parse.urlencode({
            "client": "firefox", "hl": hl, "gl": gl, "q": seed_keyword,
        })
        res = self._do_retry(GOOGLE_AUTOCOMPLETE_GOAL, url, wait_ms=60000)
        if not res or res.how == "browse" or not res.result or not res.result.ok:
            return []
        data = res.result.data
        raw: List[str] = []
        if isinstance(data, list) and len(data) >= 2 and isinstance(data[1], list):
            raw = [str(x).strip() for x in data[1] if isinstance(x, str) and x.strip()]
        elif isinstance(data, dict) and isinstance(data.get("text"), str):
            try:
                p = json.loads(data["text"].strip())
                if isinstance(p, list) and len(p) >= 2 and isinstance(p[1], list):
                    raw = [str(x).strip() for x in p[1] if isinstance(x, str) and x.strip()]
            except Exception:
                pass
        return [
            {"keyword": s, "source": "google_autocomplete"}
            for s in list(dict.fromkeys(raw))[:limit]
        ]

    def get_questions(self, seed_keyword: str, location_code: int = 2840, language_code: str = "en", limit: int = 20) -> List[Dict[str, Any]]:
        serp = self.get_serp_data(seed_keyword, location_code=location_code, language_code=language_code, depth=10)
        seen = set()
        out: List[Dict[str, Any]] = []
        for item in serp.get("people_also_ask") or []:
            q = item["question"]
            if q.lower() not in seen:
                seen.add(q.lower())
                out.append({"question": q, "keyword": q, "source": "people_also_ask"})
        for prefix in ("how", "what", "why"):
            if len(out) >= limit:
                break
            for idea in self.get_keyword_ideas(f"{prefix} {seed_keyword}", location_code, language_code, limit=10):
                q = idea["keyword"]
                if q.lower() not in seen:
                    seen.add(q.lower())
                    out.append({"question": q, "keyword": q, "source": f"autocomplete:{prefix}"})
        return out[:limit]

    def get_domain_metrics(self, domain: str) -> Dict[str, Any]:
        target = _normalize_domain(domain)
        indexed = self.get_serp_data(f"site:{target}", depth=10)
        mentions = self.get_serp_data(f'"{target}" -site:{target}', depth=10)
        return {
            "domain": target,
            "source": "unbrowse",
            "indexed_sample_count": len(indexed["organic_results"]),
            "indexed_pages": indexed["organic_results"],
            "public_mentions_sample_count": len(mentions["organic_results"]),
            "public_mentions": mentions["organic_results"],
        }

    def analyze_competitor(self, domain: str, limit: int = 20, **kwargs: Any) -> Dict[str, Any]:
        target = _normalize_domain(domain)
        indexed = self.get_serp_data(f"site:{target}", depth=min(limit, 30))
        return {
            "domain": target,
            "source": "unbrowse",
            "top_pages": indexed["organic_results"],
            "total_sampled": len(indexed["organic_results"]),
        }

    def check_ranking_history(self, domain: str, keyword: str, **kwargs: Any) -> List[Dict[str, Any]]:
        return self.get_rankings(domain, [keyword], **kwargs)

    # --- Semantic / web search surface (replaces ExaSearch) ---

    def fetch_page(self, url: str) -> Optional[Dict[str, Any]]:
        if not url.startswith(("http://", "https://")):
            return None
        host = urllib.parse.urlparse(url).hostname or ""
        try:
            res = self._client.do(PAGE_CONTENT_GOAL, url=url, fields=["*"], browser="never")
            if res.result and res.result.ok and isinstance(res.result.data, dict):
                return res.result.data
        except UnbrowseError:
            pass
        try:
            rep = self._client.browse(["open", url], site=host, goal=PAGE_CONTENT_GOAL, timeout=45)
            if getattr(rep, "needs_owner", False):
                return None
            ev = self._client.browse(["eval", _DOM_EXTRACT_JS], site=host, timeout=25)
            val: Any = getattr(ev, "output", "")
            for _ in range(3):
                if isinstance(val, dict):
                    return val
                if isinstance(val, str) and val.strip():
                    val = json.loads(val)
        except Exception:
            return None
        return None

    def search(
        self,
        query: str,
        num_results: int = 10,
        include_domains: Optional[List[str]] = None,
        exclude_domains: Optional[List[str]] = None,
        content_mode: str = "highlights",
        **_: Any,
    ) -> Dict[str, Any]:
        q = query
        if include_domains:
            q += " " + " OR ".join(f"site:{_normalize_domain(d)}" for d in include_domains)
        if exclude_domains:
            q += " " + " ".join(f"-site:{_normalize_domain(d)}" for d in exclude_domains)
        serp = self.get_serp_data(q.strip(), depth=num_results)
        results = serp["organic_results"]
        if content_mode == "text":
            for r in results[:3]:
                pg = self.fetch_page(r["url"])
                if pg and pg.get("text"):
                    r["text"] = pg["text"]
        return {"query": query, "source": "unbrowse", "results": results, "count": len(results)}

    def find_competitor_content(self, topic: str, competitor_domains: List[str], num_results: int = 10, **_: Any) -> Dict[str, Any]:
        return self.search(topic, num_results=num_results, include_domains=competitor_domains)

    def discover_content_ideas(self, topic: str, num_results: int = 10, **_: Any) -> Dict[str, Any]:
        return {
            "topic": topic,
            "source": "unbrowse",
            "ideas": self.get_keyword_ideas(topic, limit=num_results),
            "questions": self.get_questions(topic, limit=num_results),
        }

    def find_similar_content(self, url: str, num_results: int = 10, **_: Any) -> Dict[str, Any]:
        dom = _normalize_domain(url)
        return self.search(f"{dom} alternatives", num_results=num_results, exclude_domains=[dom])

    def research_topic(self, topic: str, num_results: int = 10, **_: Any) -> Dict[str, Any]:
        return {
            "topic": topic,
            "source": "unbrowse",
            "serp": self.get_serp_data(topic, depth=num_results),
            "ideas": self.get_keyword_ideas(topic, limit=num_results),
        }
