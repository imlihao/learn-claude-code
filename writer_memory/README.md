# Writer Memory

`writer_memory/vault/` is the human-edited source of truth for the writing agent.
Open that folder as an Obsidian vault if you want graph view, backlinks, and Canvas.

## Suggested workflow

1. Open `writer_memory/vault/` in Obsidian.
2. Keep one note per character, place, plot thread, style guide, or reusable scene.
3. Add lightweight frontmatter so the agent can index the note.
4. Run `index_memory` before drafting after large canon changes.

## Directory layout

- `characters/`: character cards, voice, relationships, secrets, and arcs
- `world/`: places, rules, factions, history
- `plots/`: ongoing threads, reveals, promises, consequences
- `style/`: tone guides, sentence rhythm, forbidden habits, exemplar phrases
- `snippets/`: reusable scenes, motifs, dialogue seeds
- `outlines/`: chapter goals, beat sheets, scene intents

## Frontmatter convention

Every note can stay simple:

```md
---
title: Lin Ayan
aliases: [Ayan, Ferryman]
tags: [character, voice, harbor]
---
```

The current indexer reads:

- `title`
- `aliases`
- `tags`

## Obsidian usage

- Use backlinks between related notes, for example linking a character note to a city note.
- Use Canvas for relationship boards, chapter maps, or mystery timelines.
- Keep the canonical facts in Markdown notes even if you also arrange them visually in Canvas.

## Index output

Generated indexes are written to `writer_memory/index/`.
That directory is for machine-generated retrieval artifacts, not for manual editing.
