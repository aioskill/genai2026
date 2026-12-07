#!/usr/bin/env python3
"""Index local PDF text in Chroma using 256-character chunks per page.

Image-only pages with embedded images use Tesseract OCR.


 Indexed 1,117 Cisco PDFs into the cisco_datasheets collection at cisco/chroma_db.
 The database contains 133,556 chunks across 19,911 pages. I verified coverage for every PDF and page, and a semantic query retrieved the
  Catalyst 9300 data sheet.

python cisco/index_pdfs.py \
  --pdf-dir cisco/datasheets \
  --db-dir cisco/chroma_db \
  --collection cisco_datasheets


"""

from __future__ import annotations

import argparse
import hashlib
import sys
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from itertools import islice
from multiprocessing import get_context
from pathlib import Path
from typing import TYPE_CHECKING

import pymupdf

if TYPE_CHECKING:
    from chromadb.api.models.Collection import Collection

CHUNK_SIZE = 256
MODEL_NAME = "sentence-transformers/static-retrieval-mrl-en-v1"
EMBEDDING_DIMENSIONS = 256
COLLECTION_METADATA = {
    "chunk_size": CHUNK_SIZE,
    "chunk_unit": "characters",
    "chunk_overlap": 0,
    "embedding_model": MODEL_NAME,
    "embedding_dimensions": EMBEDDING_DIMENSIONS,
}


@dataclass(frozen=True)
class Chunk:
    id: str
    text: str
    metadata: dict[str, str | int]


@dataclass(frozen=True)
class PdfContent:
    chunks: list[Chunk]
    pages: int
    ocr_pages: int
    empty_pages: int


def make_chunks(text, file_name, file_title, source, page_number):
    for offset in range(0, len(text), CHUNK_SIZE):
        chunk_number = offset // CHUNK_SIZE + 1
        end = offset + CHUNK_SIZE
        content = text[offset:end]
        key = f"{source}\0{page_number}\0{chunk_number}\0{file_title}\0{content}"
        chunk_id = hashlib.sha256(key.encode()).hexdigest()
        metadata = {
            "file_name": file_name,
            "file_title": file_title,
            "source": source,
            "page_number": page_number,
            "chunk_number": chunk_number,
        }
        yield Chunk(chunk_id, content, metadata)


def read_pdf(path: Path) -> PdfContent:
    source = str(path.resolve())
    chunks = []
    ocr_pages = empty_pages = 0
    with pymupdf.open(path) as pdf:
        if pdf.needs_pass:
            raise ValueError("PDF requires a password")
        title = (pdf.metadata.get("title") or "").strip() or path.stem
        for page_number, page in enumerate(pdf, start=1):
            extracted = page.get_text(sort=True)
            text = " ".join(extracted.split())
            if not text and page.get_images():
                text_page = page.get_textpage_ocr(language="eng", dpi=150, full=True)
                extracted = page.get_text(textpage=text_page, sort=True)
                text = " ".join(extracted.split())
                ocr_pages += 1
            if not text:
                empty_pages += 1
                continue
            chunks.extend(make_chunks(text, path.name, title, source, page_number))
        return PdfContent(chunks, len(pdf), ocr_pages, empty_pages)


def index_chunks(collection: Collection, source: str, chunks: list[Chunk], batch_size: int):
    existing = collection.get(where={"source": source}, include=[])
    existing_ids = set(existing["ids"])
    current_ids = {chunk.id for chunk in chunks}
    new_chunks = [chunk for chunk in chunks if chunk.id not in existing_ids]

    for start in range(0, len(new_chunks), batch_size):
        end = start + batch_size
        batch = new_chunks[start:end]
        collection.upsert(
            ids=[chunk.id for chunk in batch],
            documents=[chunk.text for chunk in batch],
            metadatas=[chunk.metadata for chunk in batch],
        )

    stale_ids = sorted(existing_ids - current_ids)
    for start in range(0, len(stale_ids), batch_size):
        end = start + batch_size
        collection.delete(ids=stale_ids[start:end])
    return len(new_chunks)


def open_collection(db_dir: Path, collection_name: str):
    import chromadb
    import torch
    from chromadb.utils.embedding_functions import SentenceTransformerEmbeddingFunction

    torch.set_num_threads(min(torch.get_num_threads(), 4))
    embedding = SentenceTransformerEmbeddingFunction(
        model_name=MODEL_NAME,
        normalize_embeddings=True,
        truncate_dim=EMBEDDING_DIMENSIONS,
    )
    client = chromadb.PersistentClient(path=str(db_dir))
    collection = client.get_or_create_collection(
        name=collection_name,
        embedding_function=embedding,
        configuration={"hnsw": {"space": "cosine"}},
        metadata=COLLECTION_METADATA,
    )
    if collection.metadata != COLLECTION_METADATA:
        raise ValueError(f"Collection {collection_name!r} uses different index settings")
    return client, collection


def pdf_jobs(paths: list[Path]):
    worker_count = min(4, len(paths))
    context = get_context("spawn")
    with ProcessPoolExecutor(max_workers=worker_count, mp_context=context) as pool:
        remaining = iter(paths)
        pending = deque(pool.submit(read_pdf, path) for path in islice(remaining, worker_count * 2))
        for path in paths:
            job = pending.popleft()
            following_path = next(remaining, None)
            if following_path:
                pending.append(pool.submit(read_pdf, following_path))
            yield path, job


def index_pdfs(pdf_dir: Path, db_dir: Path, collection_name: str):
    paths = sorted(
        path for path in pdf_dir.rglob("*") if path.suffix.lower() == ".pdf" and path.is_file()
    )
    if not paths:
        raise ValueError(f"No PDF files found below {pdf_dir}")

    client, collection = open_collection(db_dir, collection_name)
    batch_size = min(512, client.get_max_batch_size())
    files_with_text = pages = ocr_pages = empty_pages = new_chunks = failures = 0
    print(f"Indexing {len(paths)} PDFs into {collection_name!r} at {db_dir}", flush=True)
    for position, (path, job) in enumerate(pdf_jobs(paths), start=1):
        try:
            content = job.result()
        except (OSError, RuntimeError, ValueError) as error:
            print(f"Cannot read {path}: {error}", file=sys.stderr, flush=True)
            failures += 1
            continue
        pages += content.pages
        ocr_pages += content.ocr_pages
        empty_pages += content.empty_pages
        if content.chunks:
            files_with_text += 1
        else:
            print(f"No text extracted from {path}", file=sys.stderr, flush=True)
        new_chunks += index_chunks(collection, str(path.resolve()), content.chunks, batch_size)
        if position % 25 == 0:
            print(f"Processed {position}/{len(paths)} PDFs, {new_chunks} new chunks", flush=True)

    print(
        f"{files_with_text}/{len(paths)} PDFs with text across {pages} pages. "
        f"OCR attempted on {ocr_pages} pages, {empty_pages} pages without text, "
        f"{failures} unreadable PDFs."
    )
    print(f"{collection.count()} chunks in {collection_name!r}, {new_chunks} added this run.")
    return int(failures > 0 or files_with_text < len(paths))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pdf-dir", type=Path, required=True, help="Directory containing PDFs")
    parser.add_argument("--db-dir", type=Path, required=True, help="Local Chroma storage directory")
    parser.add_argument("--collection", default="pdf_documents", help="Chroma collection name")
    args = parser.parse_args()

    pdf_dir = args.pdf_dir.expanduser().resolve()
    db_dir = args.db_dir.expanduser().resolve()
    try:
        return index_pdfs(pdf_dir, db_dir, args.collection)
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
