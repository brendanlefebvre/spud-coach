# Character tool-surface parity — design

**Date:** 2026-07-26
**Status:** approved (brainstorming) — implementing
**Context:** Characters are a second-class entity on the MCP tool surface. Weapons,
items and enemies each have get + list + filter vocabulary; characters have only
`get_character(name)`. A downstream LLM client asked "which character is best for
an engineering build?" has no way to *survey* 50 characters, so it guesses names
one at a time. Observed: 8 sequential tool calls in one run; 7 round-trips and 42
seconds before the first word of output. Client latency is dominated by the
**number** of round-trips (~3.5–8s each), not by response size.

## Guiding constraint

**Fewer round-trips, not more tools.** The tool schema is already ~7.7K tokens
across 21 tools, and pushing a client toward more, narrower tools measurably hurt
in benchmarking (69.2s → 90.8s across the same question set, because it fanned out
into more lookups). One tool that *replaces* N is good; a scattering of narrow
tools is worse than the status quo.

Corollary: response size is cheap relative to a round-trip. Where a whole
collection fits comfortably in one response, return it rather than making the
client come back.

## The measurement that drives the design

| collection | records | full-corpus tokens |
|---|---|---|
| **characters** | 50 | **~5.4K** |
| weapons | 202 | ~51K |
| items | 208 | ~27K |
| enemies | 39 | ~3.9K |

The entire character corpus is smaller than the tool schema describing how to
query it. Characters are the one collection where "return everything" is a
legitimate single-round-trip answer. This is why `list_characters` returns full
records by default while `list_weapons`/`list_items` do not — the divergence from
the sibling convention is deliberate and data-driven, not an oversight.

## What the data does and does not support

Verified against the extracted 1.1.15.4 dataset before designing.

**Characters have no `scaling_stat` field.** The record is `wanted_tags`,
`banned_item_groups`, `flat_bonuses`, `gain_modifiers` (±% stat-gain),
`special_effects` (bare string keys), `class_bonuses`. Three *different* signals
answer "scales with engineering", and they disagree:

| Character | gain_modifier | flat_bonus | wanted_tag |
|---|---|---|---|
| Engineer | +25% | +10 | yes |
| Technomage | — | — | yes |
| Apprentice | — | +1 | — |
| Cyborg | **−75%** | — | — |
| Mage | **−50%** | **−100** | — |

**Characters have no description text.** `description` is `""` for all 50 — not a
build bug. There is no `CHARACTER_*_DESCRIPTION` key in `translations.csv` at all;
the game composes the character tooltip from its effects list at runtime. So there
is no prose "playstyle" field to filter on, and none is invented. The closest
data-supported playstyle handle is `special_effects` (58 distinct keys, e.g.
`no_melee_weapons`, `pacifist`, `die_in_one_hit`, `can_attack_while_moving`).

**`starting_weapons` is a candidate pool, not a fixed weapon.** It is the
run-start weapon-selection menu's offer list, filtered by unlock progress
(`ui/menus/run/weapon_selection.gd:92` → `RewardType.STARTING_WEAPON`;
ordering from `singletons/item_service.gd:1043 get_ordered_starting_weapons`,
melee first then ranged). Only Arms Dealer has a pool of exactly 1 (Pistol); the
median is 14, Multitasker has 31, and Beast Master and Bull have 0. All 654
references across the 50 characters resolve cleanly to dataset weapon ids.

## Decisions locked (from brainstorming)

- **`scaling_stat` resolves as a labeled union** of positive `gain_modifiers`,
  positive `flat_bonuses`, and `stat_`-prefixed `wanted_tags`. Every matched row
  carries a `scaling_match` object showing *which* signals fired and their values,
  so the derivation is visible rather than asserted. Negative modifiers do not
  match but are reported when present.
- **`list_characters` returns full records by default**, with `detail="summary"`
  as an opt-out for the rare "just name them" case.
- **`starting_weapon_pool` is added to the dataset** (schema v7 → v8) as weapon
  names, with a `can_start_with` filter. Named `_pool` so the
  permitted-choice semantics are legible.
- **Batch lookup widens `name` to `str | list[str]`** on `get_character`,
  `get_weapon` and `get_item`. No plural sibling tools.
- **No `compare_characters`.** Two full records in one trip already contain
  everything a comparison needs, and a ranking would be the opinion tool that is
  explicitly out of scope.

## Non-goals

- **No ranking or opinion tool.** No "best character for X", no tier list, no
  balance verdicts. The dataset's value is citing extracted numbers; judgment
  stays in the client.
- **No derived fields invented to satisfy a filter.** Where the data did not
  support the requested filter (fixed starting weapon; prose playstyle), the
  design reports that rather than fabricating it.
- **Nothing client-specific.** These are general tool-surface improvements,
  useful to any consumer.
- No pagination. The largest possible `list_characters` response is ~7.6K tokens;
  paginating it would reintroduce round-trips to solve a problem that does not
  exist.

---

## Architecture

The repo's one-way data flow is preserved: the build step is the only code that
reads `extracted/`; the server reads only `data/brotato.json`; filtering logic is
pure and unit-tested, and the tool is a thin wrapper.

### 1. Data layer — `starting_weapon_pool` (schema v8)

`builders/characters.build_character_record` gains a `starting_weapon_pool:
list[str]` field: weapon display names in the game's own melee-then-ranged order.
The builder receives a `weapon_id -> name` map from `build_dataset.py`, which
already builds weapon records before characters. Resolution is
`res://weapons/<type>/<slug>/<tier>/..._data.tres` → `weapon_<slug>`.

`dataset.DATASET_VERSION` → 8. `validate_dataset` asserts the key is a list.
Empty pools (Beast Master, Bull) are valid data, not failures.

### 2. Query layer — `query.list_characters`

```python
list_characters(ds, *, scaling_stat=None, wanted_tag=None,
                banned_item_group=None, special_effect=None,
                class_bonus_set=None, can_start_with=None,
                detail="full") -> list[dict]
```

Filters AND together. Five of the six are 1:1 exact matches against dataset
fields with no derivation. `scaling_stat` is the labeled union described above.
`detail="summary"` yields `{id, name}` rows; `"full"` yields the whole record,
plus `scaling_match` when `scaling_stat` was supplied.

### 3. Tool layer — 21 → 22 tools

- **`list_characters`** — the only new tool; thin wrapper over the query function.
- **`get_character` / `get_weapon` / `get_item`** — `name` widened to
  `str | list[str]`. The string path stays byte-identical to today (backward
  compatible for pinned clients); the list path returns `{"results": [...]}`
  with per-name `not_found` + `did_you_mean` preserved.
- **`get_filter_options`** — five character vocabularies added
  (`character_scaling_stats`, `character_wanted_tags`,
  `character_banned_item_groups`, `character_special_effects`,
  `character_class_bonus_sets`), ~558 tokens.
- **`_INSTRUCTIONS`** — one clause directing survey questions to
  `list_characters`.

## Cost accounting

| | before | after |
|---|---|---|
| tools | 21 | 22 |
| tool schema | ~7.7K | ~8.1K |
| character corpus | ~5.4K | ~7.6K (with pools) |
| "which character for engineering?" | 7 trips / 42s | **1 trip** |

## Error handling

- Unknown filter values return an empty list, not an error — consistent with
  `list_weapons`/`list_items`, and `get_filter_options` is the stated remedy.
- Batch lookups never fail wholesale: a missing name yields a per-entry
  `{"error": "not_found", "did_you_mean": [...]}` inside `results`, so one bad
  name in a list of five does not cost the other four.
- Every tool stays wrapped in `_safe`, so nothing surfaces a traceback.

## Testing

TDD throughout — failing test first.

- `tests/test_build_characters.py` — pool resolution, ordering, empty pools.
- `tests/test_query.py` — each of the six filters, AND-combination,
  `scaling_match` contents including the negative-not-matched case, both `detail`
  modes.
- `tests/test_server.py` — tool registration, filter vocabularies, batch paths
  including partial not_found.
- `tests/test_shipped_dataset.py` — real-dataset assertion:
  `scaling_stat="stat_engineering"` returns Engineer, Technomage and Apprentice
  and does **not** return Cyborg or Mage.

Verification is against the real rebuilt `data/brotato.json`, not fixtures alone.

## Commit sequence

1. `starting_weapon_pool` + schema v8
2. `query.list_characters`
3. `list_characters` tool + filter vocabularies + instructions
4. batch `name` on the three get tools
5. docs + version bump to 0.14.0
