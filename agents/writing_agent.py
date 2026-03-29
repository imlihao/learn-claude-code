#!/usr/bin/env python3
"""
writing_agent.py - a writing-focused reference agent built from s_full ideas

This keeps the tutorial spirit:
- Tool loop from s01/s02
- TodoWrite support from s03
- Skill loading from s05
- Context compaction from s06

It trims team-oriented tools and adds file-backed writing memory + RAG tools.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any

from agents.writing_memory import build_memory_index, get_canon, save_story_fragment, search_memory


TOKEN_THRESHOLD = 100000


def safe_path(workdir: Path, relative_path: str) -> Path:
    root = workdir.resolve()
    path = (root / relative_path).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"Path escapes workspace: {relative_path}")
    return path


def run_bash(workdir: Path, command: str) -> str:
    normalized = " ".join(command.split())
    dangerous = [
        "sudo",
        "shutdown",
        "reboot",
        "> /dev/",
        "rm -rf",
        "rm -fr",
    ]
    if any(snippet in normalized for snippet in dangerous):
        return "Error: Dangerous command blocked"
    try:
        result = subprocess.run(
            command,
            shell=True,
            cwd=workdir,
            capture_output=True,
            text=True,
            timeout=120,
        )
    except subprocess.TimeoutExpired:
        return "Error: Timeout (120s)"
    output = (result.stdout + result.stderr).strip()
    return output[:50000] if output else "(no output)"


def run_read(workdir: Path, path: str, limit: int | None = None) -> str:
    try:
        lines = safe_path(workdir, path).read_text(encoding="utf-8").splitlines()
    except Exception as exc:
        return f"Error: {exc}"
    if limit and limit < len(lines):
        lines = lines[:limit] + [f"... ({len(lines) - limit} more)"]
    return "\n".join(lines)[:50000]


def run_write(workdir: Path, path: str, content: str) -> str:
    try:
        file_path = safe_path(workdir, path)
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(content, encoding="utf-8")
        return f"Wrote {len(content)} bytes to {path}"
    except Exception as exc:
        return f"Error: {exc}"


def run_edit(workdir: Path, path: str, old_text: str, new_text: str) -> str:
    try:
        file_path = safe_path(workdir, path)
        content = file_path.read_text(encoding="utf-8")
        if old_text not in content:
            return f"Error: Text not found in {path}"
        file_path.write_text(content.replace(old_text, new_text, 1), encoding="utf-8")
        return f"Edited {path}"
    except Exception as exc:
        return f"Error: {exc}"


class TodoManager:
    def __init__(self):
        self.items: list[dict] = []

    def update(self, items: list[dict]) -> str:
        validated = []
        in_progress_count = 0
        for index, item in enumerate(items):
            content = str(item.get("content", "")).strip()
            status = str(item.get("status", "pending")).lower()
            active_form = str(item.get("activeForm", "")).strip()
            if not content:
                raise ValueError(f"Item {index}: content required")
            if status not in ("pending", "in_progress", "completed"):
                raise ValueError(f"Item {index}: invalid status '{status}'")
            if not active_form:
                raise ValueError(f"Item {index}: activeForm required")
            if status == "in_progress":
                in_progress_count += 1
            validated.append({"content": content, "status": status, "activeForm": active_form})
        if in_progress_count > 1:
            raise ValueError("Only one in_progress allowed")
        self.items = validated
        return self.render()

    def render(self) -> str:
        if not self.items:
            return "No todos."
        rendered = []
        for item in self.items:
            marker = {"completed": "[x]", "in_progress": "[>]", "pending": "[ ]"}[item["status"]]
            suffix = f" <- {item['activeForm']}" if item["status"] == "in_progress" else ""
            rendered.append(f"{marker} {item['content']}{suffix}")
        return "\n".join(rendered)

    def has_open_items(self) -> bool:
        return any(item["status"] != "completed" for item in self.items)


class SkillLoader:
    def __init__(self, skills_dir: Path):
        self.skills = {}
        if not skills_dir.exists():
            return
        for file_path in sorted(skills_dir.rglob("SKILL.md")):
            text = file_path.read_text(encoding="utf-8")
            match = re.match(r"^---\n(.*?)\n---\n(.*)", text, re.DOTALL)
            meta, body = {}, text
            if match:
                for line in match.group(1).strip().splitlines():
                    if ":" in line:
                        key, value = line.split(":", 1)
                        meta[key.strip()] = value.strip()
                body = match.group(2).strip()
            name = meta.get("name", file_path.parent.name)
            self.skills[name] = {"meta": meta, "body": body}

    def descriptions(self) -> str:
        if not self.skills:
            return "(no skills)"
        return "\n".join(
            f"  - {name}: {skill['meta'].get('description', '-')}"
            for name, skill in self.skills.items()
        )

    def load(self, name: str) -> str:
        skill = self.skills.get(name)
        if not skill:
            available = ", ".join(sorted(self.skills))
            return f"Error: Unknown skill '{name}'. Available: {available}"
        return f"<skill name=\"{name}\">\n{skill['body']}\n</skill>"


def estimate_tokens(messages: list[dict]) -> int:
    return len(json.dumps(messages, default=str)) // 4


def microcompact(messages: list[dict]):
    tool_results = []
    for message in messages:
        if message["role"] == "user" and isinstance(message.get("content"), list):
            for part in message["content"]:
                if isinstance(part, dict) and part.get("type") == "tool_result":
                    tool_results.append(part)
    if len(tool_results) <= 3:
        return
    for part in tool_results[:-3]:
        if isinstance(part.get("content"), str) and len(part["content"]) > 100:
            part["content"] = "[cleared]"


def auto_compact(messages: list[dict], transcript_dir: Path, client: Any, model: str) -> list[dict]:
    transcript_dir.mkdir(exist_ok=True)
    path = transcript_dir / f"transcript_{int(time.time())}.jsonl"
    with path.open("w", encoding="utf-8") as handle:
        for message in messages:
            handle.write(json.dumps(message, default=str, ensure_ascii=False) + "\n")

    conversation = json.dumps(messages, default=str, ensure_ascii=False)[:80000]
    response = client.messages.create(
        model=model,
        messages=[{"role": "user", "content": f"Summarize for continuity:\n{conversation}"}],
        max_tokens=2000,
    )
    summary = response.content[0].text
    return [
        {"role": "user", "content": f"[Compressed. Transcript: {path}]\n{summary}"},
        {"role": "assistant", "content": "Understood. Continuing with summary context."},
    ]


def build_writing_system(workdir: Path, skill_descriptions: str) -> str:
    return f"""You are a writing agent at {workdir}.
Use tools before drafting when canon or style could matter.
Consult search_memory and get_canon before writing scenes with named characters, world rules, or callbacks.
Load specialized guidance with load_skill when voice, style, or canon workflow matters.
Prefer concise retrieval over guessing. If canon is unclear, say so.
Save finished fragments only when the user asks or clearly agrees.
Skills available:
{skill_descriptions}"""


def _default_memory_paths(workdir: Path) -> tuple[Path, Path, Path]:
    memory_root = workdir / "writer_memory"
    return memory_root / "vault", memory_root / "index" / "memory_index.json", memory_root / "vault" / "snippets"


def memory_index_is_stale(vault_dir: Path, index_path: Path) -> bool:
    if not index_path.exists():
        return True
    index_mtime = index_path.stat().st_mtime
    current_paths = {path.relative_to(vault_dir).as_posix() for path in vault_dir.rglob("*.md")}
    latest_vault_mtime = max((path.stat().st_mtime for path in vault_dir.rglob("*.md")), default=0)
    if latest_vault_mtime > index_mtime:
        return True
    try:
        indexed = json.loads(index_path.read_text(encoding="utf-8"))
    except Exception:
        return True
    indexed_paths = {doc["path"] for doc in indexed.get("documents", [])}
    return indexed_paths != current_paths


def build_tool_handlers(workdir: Path) -> dict[str, callable]:
    vault_dir, index_path, snippets_dir = _default_memory_paths(workdir)
    todo = TodoManager()
    skills = SkillLoader(workdir / "skills")

    def ensure_index() -> None:
        if memory_index_is_stale(vault_dir, index_path):
            build_memory_index(vault_dir, index_path)

    def index_memory() -> str:
        index = build_memory_index(vault_dir, index_path)
        return f"Indexed {len(index['chunks'])} chunks from {len(index['documents'])} files into {index_path.relative_to(workdir)}"

    def search_memory_handler(query: str, scopes: list[str] | None = None, top_k: int = 5) -> str:
        ensure_index()
        results = search_memory(query=query, index_path=index_path, scopes=scopes, top_k=top_k)
        return json.dumps(results, ensure_ascii=False, indent=2)

    def get_canon_handler(topic: str, scopes: list[str] | None = None, top_k: int = 3) -> str:
        ensure_index()
        return get_canon(topic=topic, index_path=index_path, scopes=scopes, top_k=top_k)

    def save_story_fragment_handler(title: str, content: str, refs: list[str] | None = None, tags: list[str] | None = None) -> str:
        path = save_story_fragment(snippets_dir=snippets_dir, title=title, content=content, refs=refs, tags=tags)
        return f"Saved fragment to {Path(path).relative_to(workdir)}"

    return {
        "__todo_manager__": todo,
        "read_file": lambda **kw: run_read(workdir, kw["path"], kw.get("limit")),
        "write_file": lambda **kw: run_write(workdir, kw["path"], kw["content"]),
        "edit_file": lambda **kw: run_edit(workdir, kw["path"], kw["old_text"], kw["new_text"]),
        "TodoWrite": lambda **kw: todo.update(kw["items"]),
        "load_skill": lambda **kw: skills.load(kw["name"]),
        "compress": lambda **kw: "Compressing...",
        "index_memory": lambda **kw: index_memory(),
        "search_memory": lambda **kw: search_memory_handler(kw["query"], kw.get("scopes"), kw.get("top_k", 5)),
        "get_canon": lambda **kw: get_canon_handler(kw["topic"], kw.get("scopes"), kw.get("top_k", 3)),
        "save_story_fragment": lambda **kw: save_story_fragment_handler(kw["title"], kw["content"], kw.get("refs"), kw.get("tags")),
    }


def build_tool_specs() -> list[dict]:
    return [
        {
            "name": "read_file",
            "description": "Read file contents.",
            "input_schema": {
                "type": "object",
                "properties": {"path": {"type": "string"}, "limit": {"type": "integer"}},
                "required": ["path"],
            },
        },
        {
            "name": "write_file",
            "description": "Write content to file.",
            "input_schema": {
                "type": "object",
                "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                "required": ["path", "content"],
            },
        },
        {
            "name": "edit_file",
            "description": "Replace exact text in a file.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "old_text": {"type": "string"},
                    "new_text": {"type": "string"},
                },
                "required": ["path", "old_text", "new_text"],
            },
        },
        {
            "name": "TodoWrite",
            "description": "Track a short checklist.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "items": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "content": {"type": "string"},
                                "status": {"type": "string", "enum": ["pending", "in_progress", "completed"]},
                                "activeForm": {"type": "string"},
                            },
                            "required": ["content", "status", "activeForm"],
                        },
                    }
                },
                "required": ["items"],
            },
        },
        {
            "name": "load_skill",
            "description": "Load specialized writing knowledge by name.",
            "input_schema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
        },
        {
            "name": "compress",
            "description": "Compress long conversation history.",
            "input_schema": {"type": "object", "properties": {}},
        },
        {
            "name": "index_memory",
            "description": "Build or refresh the writer memory index.",
            "input_schema": {"type": "object", "properties": {}},
        },
        {
            "name": "search_memory",
            "description": "Retrieve relevant writer memory snippets.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "scopes": {"type": "array", "items": {"type": "string"}},
                    "top_k": {"type": "integer"},
                },
                "required": ["query"],
            },
        },
        {
            "name": "get_canon",
            "description": "Summarize canon for a character, place, or plot element.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "topic": {"type": "string"},
                    "scopes": {"type": "array", "items": {"type": "string"}},
                    "top_k": {"type": "integer"},
                },
                "required": ["topic"],
            },
        },
        {
            "name": "save_story_fragment",
            "description": "Save a generated fragment into the snippets library.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "content": {"type": "string"},
                    "refs": {"type": "array", "items": {"type": "string"}},
                    "tags": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["title", "content"],
            },
        },
    ]


def agent_loop(messages: list[dict], workdir: Path, client: Any, model: str, system: str, handlers: dict, tools: list[dict]):
    rounds_without_todo = 0
    transcript_dir = workdir / ".transcripts"
    todo = handlers.get("__todo_manager__")

    while True:
        microcompact(messages)
        if estimate_tokens(messages) > TOKEN_THRESHOLD:
            messages[:] = auto_compact(messages, transcript_dir=transcript_dir, client=client, model=model)

        response = client.messages.create(
            model=model,
            system=system,
            messages=messages,
            tools=tools,
            max_tokens=8000,
        )
        messages.append({"role": "assistant", "content": response.content})
        if response.stop_reason != "tool_use":
            return

        results = []
        used_todo = False
        manual_compress = False
        for block in response.content:
            if block.type != "tool_use":
                continue
            if block.name == "compress":
                manual_compress = True
            handler = handlers.get(block.name)
            try:
                output = handler(**block.input) if handler else f"Unknown tool: {block.name}"
            except Exception as exc:
                output = f"Error: {exc}"
            print(f"> {block.name}: {str(output)[:200]}")
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": str(output)})
            if block.name == "TodoWrite":
                used_todo = True

        rounds_without_todo = 0 if used_todo else rounds_without_todo + 1
        if todo and todo.has_open_items() and rounds_without_todo >= 3:
            results.insert(0, {"type": "text", "text": "<reminder>Update your todos.</reminder>"})
        messages.append({"role": "user", "content": results})
        if manual_compress:
            messages[:] = auto_compact(messages, transcript_dir=transcript_dir, client=client, model=model)


def main():
    from anthropic import Anthropic
    from dotenv import load_dotenv

    load_dotenv(override=True)
    if os.getenv("ANTHROPIC_BASE_URL"):
        os.environ.pop("ANTHROPIC_AUTH_TOKEN", None)

    workdir = Path.cwd()
    client = Anthropic(base_url=os.getenv("ANTHROPIC_BASE_URL"))
    model = os.environ["MODEL_ID"]

    vault_dir, index_path, snippets_dir = _default_memory_paths(workdir)
    vault_dir.mkdir(parents=True, exist_ok=True)
    index_path.parent.mkdir(parents=True, exist_ok=True)
    snippets_dir.mkdir(parents=True, exist_ok=True)

    skills = SkillLoader(workdir / "skills")
    system = build_writing_system(workdir, skills.descriptions())
    tools = build_tool_specs()
    handlers = build_tool_handlers(workdir)

    history: list[dict] = []
    while True:
        try:
            query = input("\033[35mwriting-agent >> \033[0m")
        except (EOFError, KeyboardInterrupt):
            break
        if query.strip().lower() in ("q", "exit", ""):
            break
        history.append({"role": "user", "content": query})
        agent_loop(history, workdir=workdir, client=client, model=model, system=system, handlers=handlers, tools=tools)
        last = history[-1]["content"]
        if isinstance(last, str):
            print(last)


if __name__ == "__main__":
    main()
