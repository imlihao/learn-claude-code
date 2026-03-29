#!/usr/bin/env python3
"""
writing_memory.py - file-backed memory and lightweight RAG helpers

This module keeps the first version intentionally simple:
- Markdown files are the source of truth
- Frontmatter adds structured metadata
- Indexes are JSON files on disk
- Retrieval uses transparent lexical scoring
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


@dataclass
class MemoryDocument:
    path: str
    scope: str
    title: str
    aliases: list[str]
    tags: list[str]
    body: str


def _ensure_list(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item) for item in value]
    return [str(value)]


def _parse_frontmatter_value(raw: str):
    raw = raw.strip()
    if raw.startswith("[") and raw.endswith("]"):
        inner = raw[1:-1].strip()
        if not inner:
            return []
        return [item.strip().strip("'\"") for item in inner.split(",") if item.strip()]
    return raw.strip("'\"")


def parse_frontmatter(text: str) -> tuple[dict, str]:
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---\n", 4)
    if end == -1:
        return {}, text

    meta_block = text[4:end]
    body = text[end + 5 :]
    meta: dict[str, object] = {}
    for line in meta_block.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        meta[key.strip()] = _parse_frontmatter_value(value)
    return meta, body.lstrip()


def _scope_for_path(relative_path: Path) -> str:
    parts = relative_path.parts
    if len(parts) <= 1:
        return "root"
    return parts[0]


def _title_from_path(relative_path: Path) -> str:
    return relative_path.stem.replace("-", " ").replace("_", " ").title()


def load_memory_documents(vault_dir: Path) -> list[MemoryDocument]:
    documents: list[MemoryDocument] = []
    for path in sorted(vault_dir.rglob("*.md")):
        relative_path = path.relative_to(vault_dir)
        raw = path.read_text(encoding="utf-8")
        meta, body = parse_frontmatter(raw)
        documents.append(
            MemoryDocument(
                path=relative_path.as_posix(),
                scope=_scope_for_path(relative_path),
                title=str(meta.get("title") or _title_from_path(relative_path)),
                aliases=_ensure_list(meta.get("aliases")),
                tags=_ensure_list(meta.get("tags")),
                body=body,
            )
        )
    return documents


def _split_markdown_sections(body: str) -> list[tuple[str, str]]:
    sections: list[tuple[str, list[str]]] = []
    current_heading = "Overview"
    current_lines: list[str] = []

    for line in body.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            if current_lines:
                sections.append((current_heading, current_lines))
            current_heading = stripped.lstrip("#").strip() or "Overview"
            current_lines = []
            continue
        if stripped:
            current_lines.append(stripped)

    if current_lines:
        sections.append((current_heading, current_lines))

    normalized: list[tuple[str, str]] = []
    for heading, lines in sections:
        text = " ".join(lines).strip()
        if text:
            normalized.append((heading, text))
    return normalized


def _chunk_document(doc: MemoryDocument) -> list[dict]:
    chunks: list[dict] = []
    for index, (heading, text) in enumerate(_split_markdown_sections(doc.body), start=1):
        chunks.append(
            {
                "chunk_id": f"{doc.path}#chunk-{index}",
                "path": doc.path,
                "scope": doc.scope,
                "title": doc.title,
                "heading": heading,
                "aliases": doc.aliases,
                "tags": doc.tags,
                "text": f"{heading}: {text}",
            }
        )
    if not chunks:
        summary_bits = [doc.title]
        if doc.aliases:
            summary_bits.append("aliases: " + ", ".join(doc.aliases))
        if doc.tags:
            summary_bits.append("tags: " + ", ".join(doc.tags))
        chunks.append(
            {
                "chunk_id": f"{doc.path}#chunk-1",
                "path": doc.path,
                "scope": doc.scope,
                "title": doc.title,
                "heading": "Overview",
                "aliases": doc.aliases,
                "tags": doc.tags,
                "text": " | ".join(summary_bits),
            }
        )
    return chunks


def build_memory_index(vault_dir: Path, index_path: Path) -> dict:
    vault_dir = Path(vault_dir)
    index_path = Path(index_path)
    documents = load_memory_documents(vault_dir)

    chunks: list[dict] = []
    for doc in documents:
        chunks.extend(_chunk_document(doc))

    index = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "vault_root": str(vault_dir),
        "documents": [
            {
                "path": doc.path,
                "scope": doc.scope,
                "title": doc.title,
                "aliases": doc.aliases,
                "tags": doc.tags,
            }
            for doc in documents
        ],
        "chunks": chunks,
    }

    index_path.parent.mkdir(parents=True, exist_ok=True)
    index_path.write_text(json.dumps(index, indent=2, ensure_ascii=False), encoding="utf-8")
    return index


def load_memory_index(index_path: Path) -> dict:
    return json.loads(Path(index_path).read_text(encoding="utf-8"))


def _normalize_terms(query: str) -> list[str]:
    ascii_terms = re.findall(r"[a-zA-Z0-9_]+", query.lower())
    non_ascii_terms = [part for part in re.split(r"\s+", query) if part and not re.fullmatch(r"[a-zA-Z0-9_]+", part)]
    terms = ascii_terms + [term.strip() for term in non_ascii_terms]
    return [term for term in terms if term]


def _score_chunk(query: str, terms: list[str], chunk: dict) -> int:
    haystack = " ".join(
        [
            chunk["title"],
            chunk["heading"],
            " ".join(chunk.get("aliases", [])),
            " ".join(chunk.get("tags", [])),
            chunk["text"],
        ]
    ).lower()
    score = 0

    for alias in chunk.get("aliases", []):
        if alias and alias.lower() in query.lower():
            score += 8
    for tag in chunk.get("tags", []):
        if tag and tag.lower() in query.lower():
            score += 4
    if chunk["title"].lower() in query.lower():
        score += 6
    for term in terms:
        if term.lower() in haystack:
            score += 2
    if query.lower() in haystack:
        score += 4
    return score


def search_memory(
    query: str,
    index_path: Path,
    scopes: list[str] | None = None,
    top_k: int = 5,
) -> list[dict]:
    index = load_memory_index(index_path)
    terms = _normalize_terms(query)
    selected_scopes = {scope.lower() for scope in scopes or []}

    best_by_path: dict[str, dict] = {}
    for chunk in index["chunks"]:
        if selected_scopes and chunk["scope"].lower() not in selected_scopes:
            continue
        score = _score_chunk(query, terms, chunk)
        if score <= 0:
            continue
        result = {
            "path": chunk["path"],
            "scope": chunk["scope"],
            "title": chunk["title"],
            "heading": chunk["heading"],
            "aliases": chunk.get("aliases", []),
            "tags": chunk.get("tags", []),
            "text": chunk["text"],
            "score": score,
        }
        current = best_by_path.get(chunk["path"])
        if current is None or result["score"] > current["score"]:
            best_by_path[chunk["path"]] = result

    ordered = sorted(best_by_path.values(), key=lambda item: (-item["score"], item["path"]))
    return ordered[:top_k]


def get_canon(topic: str, index_path: Path, scopes: list[str] | None = None, top_k: int = 3) -> str:
    matches = search_memory(topic, index_path=index_path, scopes=scopes, top_k=top_k)
    if not matches:
        return f"Canon for {topic}\n- No canon found."

    lines = [f"Canon for {topic}"]
    for match in matches:
        lines.append(f"- {match['title']} [{match['scope']}] {match['text']}")
    return "\n".join(lines)


def slugify(value: str) -> str:
    lowered = value.lower()
    lowered = re.sub(r"[^a-z0-9]+", "-", lowered)
    lowered = re.sub(r"-+", "-", lowered).strip("-")
    return lowered or "story-fragment"


def save_story_fragment(
    snippets_dir: Path,
    title: str,
    content: str,
    refs: list[str] | None = None,
    tags: list[str] | None = None,
) -> str:
    snippets_dir = Path(snippets_dir)
    snippets_dir.mkdir(parents=True, exist_ok=True)

    slug = slugify(title)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    path = snippets_dir / f"{timestamp}-{slug}.md"

    refs = refs or []
    tags = tags or []
    payload = "\n".join(
        [
            "---",
            f"title: {title}",
            f"refs: [{', '.join(refs)}]",
            f"tags: [{', '.join(tags)}]",
            f"created_at: {datetime.now(timezone.utc).isoformat()}",
            "---",
            "",
            content.strip(),
            "",
        ]
    )
    path.write_text(payload, encoding="utf-8")
    return str(path)
