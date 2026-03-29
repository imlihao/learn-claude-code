import tempfile
import unittest
from pathlib import Path

from agents.writing_memory import build_memory_index, get_canon, save_story_fragment, search_memory


class BundledWritingExampleTests(unittest.TestCase):
    def setUp(self):
        self.repo_root = Path(__file__).resolve().parents[1]
        self.vault = self.repo_root / "writer_memory" / "vault"
        self.temp_dir = tempfile.TemporaryDirectory()
        self.index_path = Path(self.temp_dir.name) / "memory_index.json"
        build_memory_index(self.vault, self.index_path)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_character_memory_preserves_voice_facts(self):
        results = search_memory("Ayan return vow", self.index_path, scopes=["characters"], top_k=1)

        self.assertEqual(results[0]["title"], "Lin Ayan")
        self.assertIn("I will return", results[0]["text"])

    def test_world_memory_surfaces_hard_rules(self):
        canon = get_canon("Harbor City", self.index_path, scopes=["world"])

        self.assertIn("no private lanterns may be lit", canon)

    def test_style_memory_retrieves_house_style(self):
        results = search_memory("crisp sentences sparse mood", self.index_path, scopes=["style"], top_k=1)

        self.assertEqual(results[0]["title"], "Quiet Noir")
        self.assertIn("crisp sentences", results[0]["text"])

    def test_new_fragment_can_be_saved_with_source_refs(self):
        snippets_dir = Path(self.temp_dir.name) / "snippets"
        fragment = save_story_fragment(
            snippets_dir=snippets_dir,
            title="Curfew Promise",
            content="Ayan watched the black river and said he would return.",
            refs=["characters/lin-ayan.md", "world/harbor-city.md"],
            tags=["scene"],
        )

        self.assertTrue(Path(fragment).exists())
        self.assertIn("world/harbor-city.md", Path(fragment).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
