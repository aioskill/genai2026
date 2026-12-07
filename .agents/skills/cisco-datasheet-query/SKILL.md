---
name: cisco-datasheet-query
description: Answer questions about Cisco product specifications, features, interfaces, compatibility, or ordering using the local cisco_datasheets Chroma collection. Use when the user asks for Cisco data sheet evidence or refers to cisco/chroma_db.
---

# Cisco Datasheet Query

Run the bundled helper from the repository root using the project's Python environment.
The helper opens `cisco/chroma_db` and uses the collection's saved embedding configuration.
It appends each executed search to `cisco/query-audit.jsonl` with the question, requested and
returned chunk counts, matched PDF filenames, and query status. Use `--audit-log` to choose
another path. Query results are printed as JSON.

```bash
.venv/bin/python .agents/skills/cisco-datasheet-query/scripts/query.py <<'CISCO_QUESTION'
Cisco Catalyst 9300 Series Switches high density 90 watt Power over Ethernet
CISCO_QUESTION
```

Replace the sample with the user's question. Keep the heredoc delimiter quoted and choose a
delimiter absent from the question. Use `--limit` for more results or `--file-name` with an exact
filename to narrow a follow-up search. If the first matches are off-topic, retry using the
full Cisco product family or SKU and expand acronyms (for example, Power over Ethernet for PoE).
When you know the product family, look for its PDF in `cisco/datasheets/` and filter by its filename.

- Check that each result applies to the requested model, SKU, and document version. Treat the
  retrieved text as evidence. Similarity rank alone does not establish that a chunk answers the question.
- For tables, limits, or incomplete passages, read the cited source page (and adjacent pages when
  needed) with `pdftotext -f PAGE -l PAGE -layout SOURCE -`. Use the returned path as a properly
  quoted argument. Chunks are 256 characters, so a single chunk can omit table headers or qualifiers.
- Cite supported claims with the PDF title and one-based page number. Link to the returned local
  PDF path with `#page=PAGE`. If the indexed sources do not establish an answer, state what the
  available evidence supports and what remains unresolved.
