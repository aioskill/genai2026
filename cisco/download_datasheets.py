#!/usr/bin/env python3
"""Download published data sheet PDFs from Cisco's A–Z product index."""

import argparse
import hashlib
import re
import sqlite3
import sys
import tempfile
from collections import Counter, deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import ExitStack, closing
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from time import sleep
from urllib.parse import unquote, urldefrag, urljoin, urlsplit

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter, Retry


INDEX_URL = "https://www.cisco.com/c/en/us/products/a-to-z-series-index.html#all"
OUTPUT_DIR = Path(__file__).resolve().parent / "datasheets"
DATA_SHEET = re.compile(r"\bdata[\s_-]*sheets?\b", re.IGNORECASE)
DATA_SHEET_PATH = re.compile(r"\b(?:data[\s_-]*sheets?|ds)(?=[_.-]|$)", re.IGNORECASE)
CISCO_DOMAINS = ("cisco.com", "meraki.com", "webex.com")
CISCO_SUBDOMAINS = tuple("." + domain for domain in CISCO_DOMAINS)
NON_PDF_SUFFIXES = (".doc", ".docx", ".ppt", ".pptx", ".xls", ".xlsx", ".zip", ".mp4")
WEBEX_MOVED_PATHS = {
    "/suite/collaboration-suite.html": "/us/en/products/suite.html",
    "/suite/meetings.html": "/us/en/products/suite/meetings.html",
    "/suite/webinar.html": "/us/en/products/suite/webinars.html",
    "/content/dam/wbx/us/documents/pdf/CM-1440_Webex_Contact_Center_Data_Sheet.pdf": (
        "/content/dam/www/us/en/documents/pdf/CM-1440_Webex_Contact_Center_Data_Sheet.pdf"
    ),
}
PRODUCT_DATA_SHEET_LINKS = {
    "/c/en/us/products/unified-communications/hosted-unified-communications-services/index.html": (
        "/c/en/us/products/collateral/unified-communications/"
        "hosted-unified-communications-services/product_data_sheet0900aecd80670040.pdf",
    )
}
PDF_CHUNK_SIZE = 64 * 1024
PDF_URL_SUFFIXES = (".pdf", ".pdf/index.html")
WORKERS = 4
PDF_LOCKS = tuple(Lock() for _ in range(32))


@dataclass(frozen=True)
class Page:
    url: str
    depth: int = 0
    expected_suffix: str = ""


@dataclass(frozen=True)
class CrawlResult:
    status: str = "checked"
    final_url: str = ""
    links: tuple = ()


def cisco_url(base, href):
    """Resolve links to Cisco product and documentation sites."""
    if not href or href.startswith("#"):
        return None
    url = urljoin(base, href)
    url, _ = urldefrag(url)
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.scheme == "https" and (host in CISCO_DOMAINS or host.endswith(CISCO_SUBDOMAINS)):
        return url
    return None


def product_urls(soup, page_url, product_filter):
    products = {}
    for anchor in soup.select("#res-listing-az .list-section a[href]"):
        label = anchor.get_text(" ", strip=True)
        if product_filter.casefold() in label.casefold():
            url = cisco_url(page_url, anchor["href"])
            if url:
                products[url] = label
    return products


def listing_url(product_url):
    path = urlsplit(product_url).path
    if path.endswith("/index.html"):
        return urljoin(product_url, "datasheet-listing.html")
    return None


def support_url(product_url):
    parts = urlsplit(product_url)
    prefix = "/c/en/us/products/"
    if parts.path.startswith(prefix) and parts.path.endswith("/index.html"):
        series = parts.path[len(prefix):-len("/index.html")]
        return urljoin(product_url, f"/c/en/us/support/{series}/series.html")
    return None


def document_url(page_url, href):
    url = cisco_url(page_url, href)
    if not url:
        return None
    parts = urlsplit(url)
    path = parts.path.lower()
    if path.endswith(NON_PDF_SUFFIXES):
        return None
    if parts.hostname in {"community.cisco.com", "communities.cisco.com"}:
        if not path.endswith(PDF_URL_SUFFIXES):
            return None
    return url


def datasheet_links(soup, page_url):
    path = urlsplit(page_url).path.lower()
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    is_listing = path.endswith("/datasheet-listing.html") or " - Data Sheets -" in title
    if path.startswith("/c/en/us/support/") and path.endswith("/series.html"):
        for section in soup.select("ul.doc-sublist"):
            heading = section.find("h4", recursive=False)
            if heading and heading.get_text(" ", strip=True).casefold() == "data sheets":
                for anchor in section.select("a[href]"):
                    url = document_url(page_url, anchor["href"])
                    if url:
                        yield url
        return
    download_panel = soup.select_one("#download-list-container")
    is_sheet = not is_listing and (
        DATA_SHEET.search(title) or DATA_SHEET_PATH.search(Path(path).name)
        or ("/collateral/" in path and download_panel is not None)
    )
    listed = set(soup.select(".low-level .listing a[href]")) if is_listing else set()
    downloads = set(download_panel.select("a[href]")) if is_sheet and download_panel else set()
    for anchor in soup.select("a[href]"):
        href = anchor["href"]
        url = document_url(page_url, href)
        if not url:
            continue
        link_path = urlsplit(url).path.lower()
        is_pdf = link_path.endswith(PDF_URL_SUFFIXES)
        filename = link_path.rsplit("/", 1)[-1]
        label = anchor.get_text(" ", strip=True)
        if "/" not in href and unquote(href).casefold() == f"{label.casefold()}.html":
            if label.casefold().startswith(("view ", "read ", "download ")):
                continue
        named_sheet = DATA_SHEET.search(label) or DATA_SHEET_PATH.search(filename)
        if is_sheet:
            if not is_pdf:
                continue
            same_name = Path(path).stem == Path(filename).stem
            pdf_label = label.casefold() in {"pdf", "download pdf", "download (pdf)"}
            if named_sheet or same_name or pdf_label or anchor in downloads:
                yield url
        elif anchor in listed or named_sheet:
            yield url


def pdf_destination(url):
    path = urlsplit(url).path
    if path.lower().endswith(".pdf/index.html"):
        path = path[:-len("/index.html")]
    filename = unquote(path.rsplit("/", 1)[-1])
    stem = Path(filename).stem if filename else "datasheet"
    stem = re.sub(r"[^a-zA-Z0-9_-]+", "-", stem).strip("-") or "datasheet"
    suffix = hashlib.sha256(url.encode()).hexdigest()[:16]
    return OUTPUT_DIR / f"{stem[:140]}-{suffix}.pdf"


def open_index():
    index = sqlite3.connect(OUTPUT_DIR / "index.sqlite3", timeout=30, check_same_thread=False)
    index.execute(
        """
        CREATE TABLE IF NOT EXISTS downloaded_pdfs (
            url TEXT PRIMARY KEY,
            filename TEXT NOT NULL,
            size_bytes INTEGER NOT NULL
        )
        """
    )
    return index


def indexed_pdf(index, url):
    row = index.execute(
        "SELECT filename, size_bytes FROM downloaded_pdfs WHERE url = ?", (url,)
    ).fetchone()
    if row:
        filename, size = row
        path = OUTPUT_DIR / filename
        try:
            if path.is_file() and path.stat().st_size == size:
                return path
        except FileNotFoundError:
            pass
    return None


def record_pdf(index, path, *urls):
    size = path.stat().st_size
    rows = [(url, path.name, size) for url in set(urls)]
    with index:
        index.executemany(
            "INSERT OR REPLACE INTO downloaded_pdfs (url, filename, size_bytes) VALUES (?, ?, ?)",
            rows,
        )


def complete_pdf(path):
    with path.open("rb") as saved:
        if b"%PDF-" not in saved.read(1024):
            return False
        size = path.stat().st_size
        saved.seek(-min(1024, size), 2)
        return b"%%EOF" in saved.read()


def save_pdf(response):
    destination = pdf_destination(response.url)
    chunks = response.iter_content(chunk_size=PDF_CHUNK_SIZE)
    first_bytes = bytearray()
    while len(first_bytes) < 1024:
        chunk = next(chunks, b"")
        if not chunk:
            break
        first_bytes.extend(chunk)
    if b"%PDF-" not in first_bytes[:1024]:
        raise ValueError("response has no PDF header")

    handle = tempfile.NamedTemporaryFile(dir=OUTPUT_DIR, suffix=".part", delete=False)
    temporary = Path(handle.name)
    try:
        with handle:
            handle.write(first_bytes)
            for chunk in chunks:
                handle.write(chunk)
        if not complete_pdf(temporary):
            raise ValueError("response has no PDF end marker")
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination


def known_pdf(index, url):
    path = indexed_pdf(index, url)
    if path:
        return path
    destination = pdf_destination(url)
    if destination.is_file() and complete_pdf(destination):
        record_pdf(index, destination, url)
        return destination
    return None


def open_session():
    retries = Retry(
        total=3,
        backoff_factor=1,
        allowed_methods={"GET"},
        status_forcelist=(429, 500, 502, 503, 504),
    )
    session = requests.Session()
    session.max_redirects = 12
    session.mount("https://", HTTPAdapter(max_retries=retries))
    return session


def download_pdf(index, response, url):
    final_url = response.url
    lock = PDF_LOCKS[hash(final_url) % len(PDF_LOCKS)]
    with lock:
        path = known_pdf(index, final_url)
        status = "already present"
        if path is None:
            path = save_pdf(response)
            status = "downloaded"
            print(f"Saved {path.name}", flush=True)
        record_pdf(index, path, url, final_url)
    return CrawlResult(status, final_url)


def request_page(session, page):
    try:
        response = session.get(page.url, timeout=(10, 35), stream=True)
    except requests.TooManyRedirects as error:
        if error.response is not None:
            error.response.close()
        parts = urlsplit(page.url)
        if parts.hostname == "www.cisco.com" and parts.path.lower().endswith(".pdf"):
            alternate = parts._replace(path=f"{parts.path}/index.html")
            return session.get(alternate.geturl(), timeout=(10, 35), stream=True)
        raise
    if page.expected_suffix or response.status_code not in {403, 404, 410}:
        return response
    endpoint = urlsplit(response.url)
    if endpoint.hostname != "www.webex.com":
        return response
    new_path = WEBEX_MOVED_PATHS.get(endpoint.path)
    if new_path:
        retry_url = urljoin(response.url, new_path)
    elif response.status_code == 403:
        retry_url = response.url
    else:
        return response
    response.close()
    return session.get(retry_url, timeout=(10, 35), stream=True)


def crawl_page(session, index, page):
    url = page.url
    try:
        if known_pdf(index, url):
            return CrawlResult("already present")
        sleep(0.1)
        with request_page(session, page) as response:
            final_url = response.url
            final_path = urlsplit(final_url).path
            if page.expected_suffix and (
                response.status_code in {404, 410}
                or not final_path.endswith(page.expected_suffix)
            ):
                return CrawlResult()
            is_pdf_url = final_path.lower().endswith(PDF_URL_SUFFIXES)
            if is_pdf_url and response.status_code >= 400:
                indexed = known_pdf(index, final_url)
                if indexed:
                    record_pdf(index, indexed, url, final_url)
                    return CrawlResult("already present", final_url)
            response.raise_for_status()
            content_type = response.headers.get("Content-Type", "").split(";")[0].lower()
            if is_pdf_url or content_type in {"application/pdf", "application/octet-stream"}:
                return download_pdf(index, response, url)
            if content_type == "text/html" and page.depth < 3:
                soup = BeautifulSoup(response.content, "html.parser")
                links = tuple(datasheet_links(soup, final_url))
                return CrawlResult(final_url=final_url, links=links)
    except requests.TooManyRedirects as error:
        if page.expected_suffix:
            print(f"Unavailable discovery page {url}: redirect loop or chain", file=sys.stderr,
                  flush=True)
            return CrawlResult()
        print(f"Failed {url}: {error}", file=sys.stderr, flush=True)
        return CrawlResult("failed")
    except (requests.RequestException, OSError, ValueError) as error:
        print(f"Failed {url}: {error}", file=sys.stderr, flush=True)
        return CrawlResult("failed")
    return CrawlResult()


def initial_pages(products):
    pending = deque()
    for product in products:
        pending.append(Page(product))
        listing = listing_url(product)
        if listing:
            pending.append(Page(listing, expected_suffix="/datasheet-listing.html"))
        path = urlsplit(product).path
        for link in PRODUCT_DATA_SHEET_LINKS.get(path, ()):
            pending.append(Page(urljoin(product, link)))
    return pending


def crawl(pool, workers, products):
    pending = initial_pages(products)
    available = list(workers)
    active = {}
    visited = set()
    counts = Counter()
    while pending or active:
        while pending and available:
            page = pending.popleft()
            if page.url in visited:
                continue
            visited.add(page.url)
            worker = available.pop()
            future = pool.submit(crawl_page, *worker, page)
            active[future] = (worker, page)

        done, _ = wait(active, return_when=FIRST_COMPLETED)
        for future in done:
            worker, page = active.pop(future)
            available.append(worker)
            result = future.result()
            counts[result.status] += 1
            if result.final_url:
                visited.add(result.final_url)
            pending.extend(Page(link, page.depth + 1) for link in result.links)
            if page.depth == 0 and not page.expected_suffix and not result.links:
                support = support_url(page.url)
                if support and result.status in {"checked", "failed"}:
                    pending.append(Page(support, expected_suffix="/series.html"))
            processed = sum(counts.values())
            if processed % 100 == 0:
                print(f"Processed {processed} URLs.", flush=True)
    return counts


def run_crawl(products):
    with ExitStack() as stack:
        workers = []
        for _ in range(WORKERS):
            session = stack.enter_context(open_session())
            index = stack.enter_context(closing(open_index()))
            workers.append((session, index))
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=WORKERS))
        counts = crawl(pool, workers, products)

    print(
        f"Downloaded {counts['downloaded']}, already present {counts['already present']}, "
        f"failed {counts['failed']}."
    )
    if counts["downloaded"] + counts["already present"] == 0:
        print("No published PDF data sheets found.", file=sys.stderr)
        return 1
    return int(counts["failed"] > 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--product", default="", help="Filter products by name (substring).")
    args = parser.parse_args()

    with open_session() as session:
        response = session.get(INDEX_URL, timeout=(10, 35))
        response.raise_for_status()
        soup = BeautifulSoup(response.content, "html.parser")
        page_url = response.url
    products = product_urls(soup, page_url, args.product)
    if not products:
        print("No matching products found on Cisco's index.", file=sys.stderr)
        return 1
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Checking {len(products)} products.", flush=True)
    return run_crawl(products)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except (requests.RequestException, OSError, sqlite3.Error) as error:
        sys.exit(str(error))
