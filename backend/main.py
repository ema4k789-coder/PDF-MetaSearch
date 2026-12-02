from __future__ import annotations

import asyncio
import logging
import os
import re
import xml.etree.ElementTree as ET
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import quote, urlparse

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("pdf-metasearch")

TIMEOUT_SECONDS = 8.0
MAX_RESULTS = 15
USER_AGENT = "PDFMetaSearch/1.0 (public research search)"
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "").strip()
HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "application/json, application/atom+xml, application/xml, */*",
}


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.http = httpx.AsyncClient(
        timeout=httpx.Timeout(TIMEOUT_SECONDS, connect=4.0),
        headers=HEADERS,
        follow_redirects=True,
        limits=httpx.Limits(max_connections=40, max_keepalive_connections=15),
    )
    yield
    await app.state.http.aclose()


app = FastAPI(title="PDF MetaSearch", version="1.0.0", lifespan=lifespan)


class SearchRequest(BaseModel):
    titulo: str = Field(min_length=2, max_length=250)


def clean(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return ", ".join(str(x) for x in value if x)
    return re.sub(r"\\s+", " ", str(value)).strip()


def looks_like_pdf(url: Any) -> bool:
    if not isinstance(url, str):
        return False
    try:
        p = urlparse(url.strip())
        if p.scheme not in ("http", "https") or not p.netloc:
            return False
        if p.hostname in ("localhost", "127.0.0.1"):
            return False
        path, query, host = p.path.lower(), p.query.lower(), p.netloc.lower()
        trusted_hosts = (
            "arxiv.org", "doi.org", "openalex.org", "semanticscholar.org",
            "archive.org", "core.ac.uk", "doaj.org", "pmc.ncbi.nlm.nih.gov",
        )
        return (
            path.endswith(".pdf") or "/pdf/" in path or "pdf=" in query
            or "download" in path or any(h in host for h in trusted_hosts)
        )
    except Exception:
        return False


def result(title: Any, source: str, url: Any, kind: str,
           authors: Any = "", year: Any = "") -> dict | None:
    link = clean(url)
    if not looks_like_pdf(link):
        return None
    return {
        "titulo": clean(title) or "Sin título",
        "autores": clean(authors),
        "anio": clean(year),
        "fuente": source,
        "url_pdf": link,
        "tipo": kind,
    }


async def json_get(client: httpx.AsyncClient, url: str, **kwargs) -> Any:
    response = await client.get(url, **kwargs)
    response.raise_for_status()
    return response.json()


async def text_get(client: httpx.AsyncClient, url: str, **kwargs) -> str:
    response = await client.get(url, **kwargs)
    response.raise_for_status()
    return response.text


async def ddg_query(query: str, source: str) -> list[dict]:
    def sync_search():
        try:
            from ddgs import DDGS
        except ImportError:
            from duckduckgo_search import DDGS
        with DDGS() as ddgs:
            return list(ddgs.text(query, max_results=MAX_RESULTS))
    raw = await asyncio.wait_for(asyncio.to_thread(sync_search), TIMEOUT_SECONDS)
    found = []
    for item in raw:
        value = result(item.get("title"), source, item.get("href") or item.get("url"), "Web")
        if value:
            found.append(value)
    return found


async def duckduckgo(client, title):
    return await ddg_query(f'"{title}" filetype:pdf', "DuckDuckGo")


async def duckduckgo_intitle(client, title):
    return await ddg_query(f'intitle:"{title}" ext:pdf', "DuckDuckGo (intitle)")


async def openalex(client, title):
    data = await json_get(client, "https://api.openalex.org/works", params={
        "search": title, "per-page": MAX_RESULTS,
        "select": "display_name,publication_year,authorships,open_access,best_oa_location,locations",
    })
    found = []
    for work in data.get("results", []):
        best = work.get("best_oa_location") or {}
        oa = work.get("open_access") or {}
        locations = work.get("locations") or []
        pdf = best.get("pdf_url") or oa.get("oa_url")
        if not pdf:
            pdf = next((x.get("pdf_url") for x in locations if x.get("pdf_url")), None)
        authors = [(x.get("author") or {}).get("display_name")
                   for x in work.get("authorships", []) if (x.get("author") or {}).get("display_name")]
        value = result(work.get("display_name"), "OpenAlex", pdf, "Repositorio",
                       authors, work.get("publication_year"))
        if value:
            found.append(value)
    return found


async def semantic_scholar(client, title):
    data = await json_get(client, "https://api.semanticscholar.org/graph/v1/paper/search", params={
        "query": title, "limit": MAX_RESULTS, "fields": "title,year,authors,openAccessPdf",
    })
    found = []
    for paper in data.get("data", []):
        authors = [x.get("name") for x in paper.get("authors", []) if x.get("name")]
        pdf = (paper.get("openAccessPdf") or {}).get("url")
        value = result(paper.get("title"), "Semantic Scholar", pdf, "Repositorio",
                       authors, paper.get("year"))
        if value:
            found.append(value)
    return found


async def arxiv(client, title):
    xml = await text_get(client, "https://export.arxiv.org/api/query", params={
        "search_query": f'all:"{title}"', "start": 0, "max_results": MAX_RESULTS,
    }, headers={"Accept": "application/atom+xml"})
    root = ET.fromstring(xml)
    ns = {"a": "http://www.w3.org/2005/Atom"}
    found = []
    for entry in root.findall("a:entry", ns):
        name = clean(entry.findtext("a:title", "", ns))
        authors = [clean(x.findtext("a:name", "", ns)) for x in entry.findall("a:author", ns)]
        published = clean(entry.findtext("a:published", "", ns))
        pdf = None
        for link in entry.findall("a:link", ns):
            if link.attrib.get("title") == "pdf" or link.attrib.get("type") == "application/pdf":
                pdf = link.attrib.get("href")
                break
        if not pdf:
            abstract = entry.findtext("a:id", "", ns)
            if abstract:
                pdf = abstract.replace("/abs/", "/pdf/") + ".pdf"
        value = result(name, "arXiv", pdf, "Repositorio", authors, published[:4])
        if value:
            found.append(value)
    return found


async def crossref(client, title):
    data = await json_get(client, "https://api.crossref.org/works",
                          params={"query.title": title, "rows": MAX_RESULTS})
    found = []
    for work in (data.get("message") or {}).get("items", []):
        pdf = next((x.get("URL") for x in work.get("link", [])
                    if "application/pdf" in (x.get("content-type") or "").lower()), None)
        authors = [" ".join(filter(None, [x.get("given"), x.get("family")]))
                   for x in work.get("author", [])]
        dates = ((work.get("published-print") or {}).get("date-parts")
                 or (work.get("published-online") or {}).get("date-parts") or [])
        year = dates[0][0] if dates and dates[0] else ""
        titles = work.get("title") or [""]
        value = result(titles[0], "Crossref", pdf, "Repositorio", authors, year)
        if value:
            found.append(value)
    return found


async def doaj(client, title):
    url = "https://doaj.org/api/search/articles/" + quote(title, safe="")
    data = await json_get(client, url, params={"page": 1, "pageSize": MAX_RESULTS})
    found = []
    for row in data.get("results", []):
        bib = row.get("bibjson") or {}
        pdf = next((x.get("url") for x in bib.get("link", [])
                    if "fulltext" in (x.get("type") or "").lower()
                    and looks_like_pdf(x.get("url"))), None)
        authors = [x.get("name") for x in bib.get("author", []) if x.get("name")]
        value = result(bib.get("title"), "DOAJ", pdf, "Repositorio", authors, bib.get("year"))
        if value:
            found.append(value)
    return found


async def internet_archive(client, title):
    data = await json_get(client, "https://archive.org/advancedsearch.php", params={
        "q": f'title:("{title}") AND mediatype:texts',
        "fl[]": ["identifier", "title", "creator", "year"],
        "rows": MAX_RESULTS, "page": 1, "output": "json",
    })
    docs = (data.get("response") or {}).get("docs", [])

    async def inspect(doc):
        identifier = doc.get("identifier")
        if not identifier:
            return None
        meta = await json_get(client, f"https://archive.org/metadata/{quote(identifier, safe='')}")
        pdf = next((f.get("name") for f in meta.get("files", [])
                    if (f.get("name") or "").lower().endswith(".pdf")
                    and f.get("private") != "true"), None)
        if not pdf:
            return None
        link = (f"https://archive.org/download/{quote(identifier, safe='')}/"
                f"{quote(pdf, safe='/')}")
        return result(doc.get("title"), "Internet Archive", link, "Repositorio",
                      doc.get("creator"), doc.get("year"))

    values = await asyncio.gather(*(inspect(x) for x in docs), return_exceptions=True)
    return [x for x in values if isinstance(x, dict)]


async def github(client, title):
    headers = {"Accept": "application/vnd.github+json"}
    if GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"
    response = await client.get("https://api.github.com/search/code", params={
        "q": f'"{title}" extension:pdf', "per_page": MAX_RESULTS,
    }, headers=headers)
    if response.status_code == 200:
        found = []
        for item in response.json().get("items", []):
            page = item.get("html_url") or ""
            raw = page.replace("https://github.com/", "https://raw.githubusercontent.com/").replace("/blob/", "/")
            value = result(item.get("name"), "GitHub", raw, "Web")
            if value:
                found.append(value)
        return found

    # GitHub code search often requires authentication. Fallback: inspect the
    # default-branch trees of matching public repositories for actual PDF files.
    repos = await json_get(client, "https://api.github.com/search/repositories", params={
        "q": f'"{title}" in:name,description,readme', "per_page": 8,
    }, headers=headers)
    found = []
    for repo in repos.get("items", []):
        branch = repo.get("default_branch") or "main"
        tree = await json_get(client,
            f"https://api.github.com/repos/{repo['full_name']}/git/trees/{quote(branch, safe='')}",
            params={"recursive": "1"}, headers=headers)
        for node in tree.get("tree", []):
            path = node.get("path", "")
            if path.lower().endswith(".pdf"):
                raw = (f"https://raw.githubusercontent.com/{repo['full_name']}/"
                       f"{quote(branch, safe='')}/{quote(path, safe='/')}")
                value = result(path, "GitHub", raw, "Web")
                if value:
                    found.append(value)
                if len(found) >= MAX_RESULTS:
                    return found
    return found


PROVIDERS = [
    ("DuckDuckGo", duckduckgo, "Web"),
    ("DuckDuckGo (intitle)", duckduckgo_intitle, "Web"),
    ("OpenAlex", openalex, "Repositorio"),
    ("Semantic Scholar", semantic_scholar, "Repositorio"),
    ("arXiv", arxiv, "Repositorio"),
    ("Crossref", crossref, "Repositorio"),
    ("DOAJ", doaj, "Repositorio"),
    ("Internet Archive", internet_archive, "Repositorio"),
    ("GitHub", github, "Web"),
]


@app.get("/", response_class=HTMLResponse)
async def index():
    with open("index.html", "r", encoding="utf-8") as page:
        return page.read()


@app.get("/health")
async def health():
    return {"status": "ok", "app": "PDF MetaSearch"}


@app.post("/api/search")
async def search(request: SearchRequest):
    title = request.titulo.strip()
    if len(title) < 2:
        raise HTTPException(status_code=422, detail="Ingresá un título de al menos 2 caracteres.")

    client: httpx.AsyncClient = app.state.http

    async def run_provider(name, fn, kind):
        try:
            values = await asyncio.wait_for(fn(client, title), timeout=TIMEOUT_SECONDS)
            return name, values, None
        except asyncio.TimeoutError:
            return name, [], f"Tiempo agotado (>{TIMEOUT_SECONDS:.0f} s)"
        except Exception as exc:
            log.warning("Provider %s failed: %s", name, exc)
            return name, [], f"{type(exc).__name__}: {str(exc)[:160]}"

    outcomes = await asyncio.gather(
        *(run_provider(name, fn, kind) for name, fn, kind in PROVIDERS),
        return_exceptions=True,
    )
    all_results = []
    sources = {}
    for item in outcomes:
        if isinstance(item, Exception):
            continue
        name, values, error = item
        sources[name] = {"count": len(values), "error": error}
        all_results.extend(values)

    unique = {}
    for item in all_results:
        p = urlparse(item["url_pdf"])
        key = f"{p.scheme.lower()}://{p.netloc.lower()}{p.path.rstrip('/')}"
        if p.query:
            key += "?" + p.query
        unique.setdefault(key, item)

    results = list(unique.values())
    results.sort(key=lambda x: (x["tipo"] != "Repositorio", x["titulo"].lower()))
    return {
        "query": title,
        "total": len(results),
        "results": results,
        "sources": sources,
        "nota": (
            "Se consultan fuentes públicas en paralelo. Los enlaces se filtran por "
            "patrones de URL y metadatos; algún repositorio puede ofrecer una página "
            "de acceso o descarga en lugar de un PDF directo."
        ),
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
