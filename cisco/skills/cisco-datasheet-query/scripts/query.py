#!/usr/bin/env python3
"""Search the persisted Cisco data sheet collection and return JSON evidence."""

import argparse
import fcntl
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import chromadb
import torch
from chromadb.errors import ChromaError


COLLECTION_NAME = "cisco_datasheets"
PROJECT_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_DB_DIR = PROJECT_ROOT / "cisco" / "chroma_db"
DEFAULT_AUDIT_LOG = PROJECT_ROOT / "cisco" / "query-audit.jsonl"


def query_collection(db_dir: Path, question: str, limit: int, file_name: str | None):
    if not (db_dir / "chroma.sqlite3").is_file():
        raise FileNotFoundError(f"No persisted Chroma database at {db_dir.resolve()}")

    threads = torch.get_num_threads()
    torch.set_num_threads(min(4, threads))
    client = chromadb.PersistentClient(path=str(db_dir))
    collection = client.get_collection(name=COLLECTION_NAME)
    where = {"file_name": file_name} if file_name else None
    result = collection.query(
        query_texts=[question],
        n_results=limit,
        where=where,
        include=["documents", "metadatas", "distances"],
    )

    matches = []
    documents = result["documents"][0]
    metadatas = result["metadatas"][0]
    distances = result["distances"][0]
    for text, metadata, distance in zip(documents, metadatas, distances, strict=True):
        matches.append({**metadata, "distance": distance, "text": text})
    return matches


def append_audit_entry(log_path, question, limit, file_name, matches, status):
    file_names = dict.fromkeys(match["file_name"] for match in matches)
    entry = {
        "timestamp": datetime.now(UTC).isoformat(),
        "collection": COLLECTION_NAME,
        "question": question,
        "requested_chunks": limit,
        "returned_chunks": len(matches),
        "file_name_filter": file_name,
        "file_names": list(file_names),
        "status": status,
    }
    line = json.dumps(entry, ensure_ascii=False) + "\n"
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
    descriptor = os.open(log_path, flags, 0o600)
    with os.fdopen(descriptor, "a", encoding="utf-8") as log:
        fcntl.flock(log, fcntl.LOCK_EX)
        log.write(line)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question", nargs="?", help="Search question (defaults to stdin)")
    parser.add_argument("--db-dir", type=Path, default=DEFAULT_DB_DIR)
    parser.add_argument("--limit", type=int, default=8, help="Number of matches")
    parser.add_argument("--file-name", help="Exact PDF filename to search within")
    parser.add_argument("--audit-log", type=Path, default=DEFAULT_AUDIT_LOG)
    args = parser.parse_args()

    if args.limit < 1:
        parser.error("--limit must be greater than zero")
    if args.question is None and sys.stdin.isatty():
        parser.error("supply a search question as an argument or via stdin")
    question = args.question if args.question is not None else sys.stdin.read()
    question = question.strip()
    if not question:
        parser.error("search question must not be empty")

    query_error = None
    matches = []
    try:
        db_dir = args.db_dir.expanduser()
        matches = query_collection(db_dir, question, args.limit, args.file_name)
    except (ChromaError, OSError, RuntimeError, ValueError) as error:
        query_error = error

    try:
        audit_log = args.audit_log.expanduser()
        status = "error" if query_error else "ok"
        append_audit_entry(audit_log, question, args.limit, args.file_name, matches, status)
    except (OSError, RuntimeError) as error:
        print(f"Cannot write Cisco query audit log: {error}", file=sys.stderr)
        return 1

    if query_error:
        print(f"Cisco data sheet query failed: {query_error}", file=sys.stderr)
        return 1
    print(json.dumps(matches, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
