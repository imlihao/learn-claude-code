import tempfile
import time
import unittest
from pathlib import Path

from agents.writing_agent import build_tool_handlers, build_tool_specs, build_writing_system, run_bash


class WritingAgentSurfaceTests(unittest.TestCase):
    def test_build_writing_system_mentions_memory_and_skills(self):
        system_prompt = build_writing_system(
            workdir=Path("/tmp/story-workdir"),
            skill_descriptions="  - writing-style: Narrative voice rules\n  - story-bible: Canon usage guide",
        )

        self.assertIn("writing agent", system_prompt.lower())
        self.assertIn("search_memory", system_prompt)
        self.assertIn("get_canon", system_prompt)
        self.assertIn("writing-style", system_prompt)
        self.assertIn("/tmp/story-workdir", system_prompt)

    def test_build_tool_specs_exposes_writing_memory_tools(self):
        specs = build_tool_specs()
        names = {spec["name"] for spec in specs}

        self.assertIn("index_memory", names)
        self.assertIn("search_memory", names)
        self.assertIn("get_canon", names)
        self.assertIn("save_story_fragment", names)
        self.assertIn("load_skill", names)
        self.assertNotIn("spawn_teammate", names)
        self.assertNotIn("bash", names)

    def test_tool_handlers_index_and_query_memory(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            workdir = Path(temp_dir)
            vault = workdir / "writer_memory" / "vault"
            index_dir = workdir / "writer_memory" / "index"
            vault.mkdir(parents=True, exist_ok=True)
            index_dir.mkdir(parents=True, exist_ok=True)

            (vault / "style").mkdir(parents=True, exist_ok=True)
            (vault / "style" / "noir.md").write_text(
                """---
title: Quiet Noir
tags: [style, noir]
---
# Rhythm
Use crisp sentences, sparse metaphors, and a rain-soaked mood.
""",
                encoding="utf-8",
            )

            handlers = build_tool_handlers(workdir)
            index_output = handlers["index_memory"]()
            search_output = handlers["search_memory"](query="rain-soaked mood", scopes=["style"], top_k=1)
            canon_output = handlers["get_canon"](topic="Quiet Noir")

            self.assertIn("Indexed", index_output)
            self.assertIn("Quiet Noir", search_output)
            self.assertIn("Canon for Quiet Noir", canon_output)

    def test_tool_handlers_auto_build_index_for_first_query(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            workdir = Path(temp_dir)
            vault = workdir / "writer_memory" / "vault"
            (vault / "characters").mkdir(parents=True, exist_ok=True)
            (vault / "characters" / "hero.md").write_text(
                """---
title: Lin Ayan
aliases: [Ayan]
tags: [character]
---
# Voice
Lin Ayan speaks in short promises and never laughs during curfew.
""",
                encoding="utf-8",
            )

            handlers = build_tool_handlers(workdir)
            search_output = handlers["search_memory"](query="short promises", scopes=["characters"], top_k=1)

            self.assertIn("Lin Ayan", search_output)
            self.assertTrue((workdir / "writer_memory" / "index" / "memory_index.json").exists())

    def test_tool_handlers_refresh_stale_index_when_vault_changes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            workdir = Path(temp_dir)
            vault = workdir / "writer_memory" / "vault"
            style_file = vault / "style" / "noir.md"
            style_file.parent.mkdir(parents=True, exist_ok=True)
            style_file.write_text(
                """---
title: Quiet Noir
tags: [style]
---
# Rhythm
Use crisp sentences.
""",
                encoding="utf-8",
            )

            handlers = build_tool_handlers(workdir)
            handlers["index_memory"]()

            time.sleep(1.1)
            style_file.write_text(
                """---
title: Quiet Noir
tags: [style]
---
# Rhythm
Use crisp sentences and low thunder in the background.
""",
                encoding="utf-8",
            )

            refreshed = handlers["search_memory"](query="low thunder", scopes=["style"], top_k=1)
            self.assertIn("low thunder", refreshed)

    def test_run_bash_blocks_recursive_removal(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            blocked = run_bash(Path(temp_dir), "rm -rf .")

        self.assertIn("blocked", blocked.lower())

    def test_tool_handlers_refresh_index_when_note_is_deleted(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            workdir = Path(temp_dir)
            vault = workdir / "writer_memory" / "vault"
            character_file = vault / "characters" / "hero.md"
            character_file.parent.mkdir(parents=True, exist_ok=True)
            character_file.write_text(
                """---
title: Ghost Captain
tags: [character]
---
# Fact
The Ghost Captain only appears in fog.
""",
                encoding="utf-8",
            )

            handlers = build_tool_handlers(workdir)
            handlers["index_memory"]()
            self.assertIn("Ghost Captain", handlers["search_memory"](query="Ghost Captain", scopes=["characters"], top_k=1))

            time.sleep(1.1)
            character_file.unlink()

            after_delete = handlers["search_memory"](query="Ghost Captain", scopes=["characters"], top_k=1)
            self.assertEqual(after_delete, "[]")


if __name__ == "__main__":
    unittest.main()
