from __future__ import annotations

import urllib.parse
from typing import Any, Dict, List

import httpx
from bs4 import BeautifulSoup

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )
}


def _parse_ddg_html(html: str, max_results: int = 5) -> List[Dict[str, str]]:
    soup = BeautifulSoup(html, "html.parser")
    results: List[Dict[str, str]] = []
    for node in soup.select(".result"):
        a = node.select_one(".result__a")
        if not a:
            continue
        title = a.get_text(" ", strip=True)
        href = a.get("href", "")
        if "uddg=" in href:
            parsed = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
            href = parsed.get("uddg", [href])[0]
        snip_el = node.select_one(".result__snippet")
        snippet = snip_el.get_text(" ", strip=True) if snip_el else ""
        if title and href:
            results.append({"title": title, "url": href, "snippet": snippet[:320]})
        if len(results) >= max_results:
            break
    return results


def web_search(query: str, max_results: int = 5) -> Dict[str, Any]:
    """Live 24/7 web search that runs on both Render Cloud Brain and Laptop."""
    q = query.strip()
    if not q:
        return {"ok": False, "results": [], "message": "Empty search query."}

    limit = max(1, min(int(max_results), 10))
    # Primary: ddgs library if installed
    try:
        from ddgs import DDGS

        with DDGS() as ddgs:
            raw = list(ddgs.text(q, max_results=limit))
        results = [
            {
                "title": str(r.get("title", "")),
                "url": str(r.get("href", "")),
                "snippet": str(r.get("body", ""))[:320],
            }
            for r in raw
            if r.get("title") or r.get("href")
        ]
        if results:
            return {"ok": True, "query": q, "results": results}
    except Exception:
        pass

    # Fallback: DuckDuckGo HTML endpoint
    try:
        with httpx.Client(timeout=12.0, follow_redirects=True, headers=_HEADERS) as client:
            resp = client.get("https://html.duckduckgo.com/html/", params={"q": q})
            resp.raise_for_status()
        results = _parse_ddg_html(resp.text, max_results=limit)
        return {"ok": True, "query": q, "results": results}
    except Exception as exc:
        return {"ok": False, "query": q, "results": [], "message": f"Web search failed: {exc}"}


def web_read_page(url: str, max_chars: int = 6000) -> Dict[str, Any]:
    """Fetch and extract clean readable text from an http/https web page."""
    clean_url = url.strip()
    if not clean_url.startswith(("http://", "https://")):
        return {"ok": False, "content": "", "message": "Only http:// and https:// URLs are allowed."}
    try:
        with httpx.Client(timeout=15.0, follow_redirects=True, headers=_HEADERS) as client:
            resp = client.get(clean_url)
            resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        for tag in soup(["script", "style", "noscript", "svg", "nav", "footer"]):
            tag.decompose()
        title = soup.title.get_text(" ", strip=True) if soup.title else clean_url
        text = " ".join(soup.get_text(" ", strip=True).split())
        return {"ok": True, "url": clean_url, "title": title, "content": text[:max_chars]}
    except Exception as exc:
        return {"ok": False, "url": clean_url, "content": "", "message": f"Page read failed: {exc}"}
