import json
import tempfile
import unittest
from pathlib import Path

from agents.writing_memory import (
    build_memory_index,
    get_canon,
    save_story_fragment,
    search_memory,
)


class WritingMemoryTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.vault = self.root / "vault"
        self.index_path = self.root / "index" / "memory_index.json"

        self._write(
            "characters/hero.md",
            """---
title: Lin Ayan
aliases: [Ayan, 阿砚]
tags: [hero, dialog]
---
# Voice
Lin Ayan speaks in short, calm sentences and ends promises with "I will return".

# Background
Lin Ayan once worked as a ferryman in Harbor City.
""",
        )
        self._write(
            "world/harbor-city.md",
            """---
title: Harbor City
aliases: [Black Tide Port]
tags: [city, harbor]
---
# Rule
After sunset, no private lanterns may be lit on the water.
""",
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def _write(self, relative_path: str, content: str):
        path = self.vault / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def test_build_memory_index_writes_chunked_metadata(self):
        index = build_memory_index(self.vault, self.index_path)

        self.assertTrue(self.index_path.exists())
        self.assertGreaterEqual(len(index["chunks"]), 3)

        hero_chunk = next(chunk for chunk in index["chunks"] if chunk["path"].endswith("characters/hero.md"))
        self.assertEqual(hero_chunk["scope"], "characters")
        self.assertIn("Ayan", hero_chunk["aliases"])
        self.assertIn("dialog", hero_chunk["tags"])

        written = json.loads(self.index_path.read_text(encoding="utf-8"))
        self.assertEqual(len(written["chunks"]), len(index["chunks"]))

    def test_search_memory_prefers_scope_and_alias_matches(self):
        build_memory_index(self.vault, self.index_path)

        results = search_memory(
            query="阿砚 promised to return",
            index_path=self.index_path,
            scopes=["characters"],
            top_k=2,
        )

        self.assertEqual(len(results), 1)
        self.assertTrue(results[0]["path"].endswith("characters/hero.md"))
        self.assertIn("I will return", results[0]["text"])

    def test_get_canon_returns_relevant_summary_lines(self):
        build_memory_index(self.vault, self.index_path)

        canon = get_canon("Harbor City", self.index_path)

        self.assertIn("Canon for Harbor City", canon)
        self.assertIn("Harbor City", canon)
        self.assertIn("no private lanterns may be lit", canon)

    def test_save_story_fragment_persists_refs_and_content(self):
        snippets_dir = self.vault / "snippets"

        fragment_path = save_story_fragment(
            snippets_dir=snippets_dir,
            title="Lantern Promise",
            content="Ayan watched the harbor go dark and promised to return.",
            refs=["characters/hero.md", "world/harbor-city.md"],
            tags=["scene", "draft"],
        )

        saved = Path(fragment_path)
        self.assertTrue(saved.exists())
        body = saved.read_text(encoding="utf-8")
        self.assertIn("title: Lantern Promise", body)
        self.assertIn("refs: [characters/hero.md, world/harbor-city.md]", body)
        self.assertIn("tags: [scene, draft]", body)
        self.assertIn("promised to return", body)

    def test_scalar_alias_and_tag_frontmatter_are_wrapped_not_split(self):
        self._write(
            "characters/scalar-card.md",
            """---
title: Mira Vale
aliases: Vale
tags: whisper
---
# Note
Mira Vale trades in quiet rumors.
""",
        )

        index = build_memory_index(self.vault, self.index_path)
        scalar_chunk = next(chunk for chunk in index["chunks"] if chunk["path"].endswith("characters/scalar-card.md"))

        self.assertEqual(scalar_chunk["aliases"], ["Vale"])
        self.assertEqual(scalar_chunk["tags"], ["whisper"])

    def test_title_only_note_still_gets_searchable_fallback_chunk(self):
        self._write(
            "world/silent-isle.md",
            """---
title: Silent Isle
aliases: [The Still Rock]
tags: [island, taboo]
---
""",
        )
        build_memory_index(self.vault, self.index_path)

        results = search_memory("Silent Isle taboo", self.index_path, scopes=["world"], top_k=3)

        self.assertEqual(results[0]["title"], "Silent Isle")
        self.assertIn("Silent Isle", results[0]["text"])


if __name__ == "__main__":
    unittest.main()
