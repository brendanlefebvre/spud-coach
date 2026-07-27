from brotato_coach import query

DS = {
    "weapons": [
        {"id": "weapon_shredder", "name": "Shredder", "tier": 4, "scaling_stats": [["stat_ranged_damage", 0.5]]},
        {"id": "weapon_shredder", "name": "Shredder", "tier": 3, "scaling_stats": [["stat_ranged_damage", 0.5]]},
        {"id": "weapon_wand", "name": "Wand", "tier": 1, "scaling_stats": [["stat_elemental_damage", 1.0]]},
    ],
    "items": [
        {"id": "item_handcuffs", "name": "Handcuffs", "tier": 2, "tags": ["stat_ranged_damage"],
         "archetype": ["cap_at_current_value"], "scaling_stats": ["stat_ranged_damage"]},
        {"id": "item_lens", "name": "Lens", "tier": 0, "tags": ["stat_ranged_damage"],
         "archetype": [], "scaling_stats": ["stat_ranged_damage"]},
    ],
    "characters": [{"id": "character_ranger", "name": "Ranger"}],
    "sets": [{"id": "set_gun", "name": "Gun", "bonuses": []}],
}


def test_get_weapon_specific_tier():
    rec = query.get_weapon(DS, "Shredder", tier=4)
    assert rec["tier"] == 4


def test_get_weapon_all_tiers():
    rec = query.get_weapon(DS, "Shredder")
    assert {m["tier"] for m in rec["matches"]} == {3, 4}


def test_get_weapon_fuzzy_not_found():
    rec = query.get_weapon(DS, "shreddar", tier=4)
    assert rec["error"] == "not_found"
    assert "Shredder" in rec["did_you_mean"] or "weapon_shredder" in rec["did_you_mean"]


def test_list_weapons_by_scaling_stat():
    result = query.list_weapons(DS, scaling_stat="stat_ranged_damage")
    assert all(w["name"] == "Shredder" for w in result)


def test_list_items_by_archetype():
    result = query.list_items(DS, archetype="cap_at_current_value")
    assert [i["name"] for i in result] == ["Handcuffs"]


def test_get_weapon_matches_display_name():
    ds = {"weapons": [{"id": "weapon_smg", "name": "Smg",
                       "display_name": "SMG Mk. II", "tier": 1}]}
    assert query.get_weapon(ds, "smg mk. ii")["id"] == "weapon_smg"


def test_suggestions_include_display_names():
    ds = {"weapons": [{"id": "weapon_smg", "name": "Smg",
                       "display_name": "SMG Mk. II", "tier": 1}]}
    rec = query.get_weapon(ds, "smg mk 2")
    assert rec["error"] == "not_found"
    assert "SMG Mk. II" in rec["did_you_mean"]


def test_empty_query_is_not_found():
    rec = query.get_weapon(DS, "")
    assert rec["error"] == "not_found"


def _char(name, **over):
    base = {"id": f"character_{name.lower()}", "name": name, "display_name": name,
            "wanted_tags": [], "banned_item_groups": [], "flat_bonuses": [],
            "gain_modifiers": [], "special_effects": [], "class_bonuses": [],
            "starting_weapon_pool": []}
    base.update(over)
    return base


# Mirrors the real dataset's engineering picture: three characters scale with
# engineering via three DIFFERENT signals, and two are actively bad at it.
CHARS = {
    "weapons": [{"id": "weapon_smg", "name": "Smg", "display_name": "SMG", "tier": 1},
                {"id": "weapon_wrench", "name": "Wrench", "display_name": "Wrench", "tier": 1}],
    "items": [],
    "sets": [],
    "characters": [
        _char("Engineer", wanted_tags=["stat_engineering"],
              gain_modifiers=[{"stat": "stat_engineering", "pct": 25}],
              flat_bonuses=[{"stat": "stat_engineering", "value": 10}],
              starting_weapon_pool=["Wrench"]),
        _char("Technomage", wanted_tags=["stat_engineering"]),
        _char("Apprentice", flat_bonuses=[{"stat": "stat_engineering", "value": 1}],
              starting_weapon_pool=["Wrench", "SMG"]),
        _char("Cyborg", gain_modifiers=[{"stat": "stat_engineering", "pct": -75}]),
        _char("Mage", gain_modifiers=[{"stat": "stat_engineering", "pct": -50}],
              flat_bonuses=[{"stat": "stat_engineering", "value": -100}]),
        _char("Pacifist", banned_item_groups=["engineering"],
              special_effects=["pacifist", "no_melee_weapons"]),
        _char("Crazy", class_bonuses=[{"set_id": "set_precise", "set_name": "Precise",
                                       "stat": "max_range", "value": 100}]),
    ],
}


def _names(rows):
    return {r["name"] for r in rows}


def test_list_characters_unfiltered_returns_all():
    assert len(query.list_characters(CHARS)) == 7


def test_scaling_stat_unions_the_three_signals():
    rows = query.list_characters(CHARS, scaling_stat="stat_engineering")
    assert _names(rows) == {"Engineer", "Technomage", "Apprentice"}


def test_scaling_stat_excludes_negative_modifiers():
    rows = query.list_characters(CHARS, scaling_stat="stat_engineering")
    assert "Cyborg" not in _names(rows)
    assert "Mage" not in _names(rows)


def test_scaling_match_labels_which_signals_fired():
    rows = query.list_characters(CHARS, scaling_stat="stat_engineering")
    by_name = {r["name"]: r["scaling_match"] for r in rows}
    assert by_name["Engineer"] == {"gain_pct": 25, "flat": 10, "wanted": True}
    assert by_name["Technomage"] == {"wanted": True}
    assert by_name["Apprentice"] == {"flat": 1}


def test_scaling_match_absent_without_the_filter():
    assert all("scaling_match" not in r for r in query.list_characters(CHARS))


def test_filter_by_wanted_tag():
    assert _names(query.list_characters(CHARS, wanted_tag="stat_engineering")) == {
        "Engineer", "Technomage"}


def test_filter_by_banned_item_group():
    assert _names(query.list_characters(CHARS, banned_item_group="engineering")) == {"Pacifist"}


def test_filter_by_special_effect():
    assert _names(query.list_characters(CHARS, special_effect="pacifist")) == {"Pacifist"}


def test_filter_by_class_bonus_set():
    assert _names(query.list_characters(CHARS, class_bonus_set="Precise")) == {"Crazy"}


def test_filter_by_can_start_with():
    assert _names(query.list_characters(CHARS, can_start_with="Wrench")) == {
        "Engineer", "Apprentice"}


def test_can_start_with_resolves_slug_name_to_display_name():
    # The pool stores display names; a client may pass either form or an id.
    assert _names(query.list_characters(CHARS, can_start_with="Smg")) == {"Apprentice"}
    assert _names(query.list_characters(CHARS, can_start_with="weapon_smg")) == {"Apprentice"}


def test_filters_and_together():
    rows = query.list_characters(CHARS, scaling_stat="stat_engineering",
                                 can_start_with="Wrench")
    assert _names(rows) == {"Engineer", "Apprentice"}


def test_unknown_filter_value_returns_empty():
    assert query.list_characters(CHARS, wanted_tag="stat_nonexistent") == []


def test_detail_summary_returns_id_and_name_only():
    rows = query.list_characters(CHARS, detail="summary")
    assert all(set(r) == {"id", "name"} for r in rows)


def test_detail_full_returns_whole_record():
    row = next(r for r in query.list_characters(CHARS) if r["name"] == "Engineer")
    assert row["gain_modifiers"] == [{"stat": "stat_engineering", "pct": 25}]
    assert row["starting_weapon_pool"] == ["Wrench"]


def test_list_characters_does_not_mutate_the_dataset():
    query.list_characters(CHARS, scaling_stat="stat_engineering")
    assert all("scaling_match" not in c for c in CHARS["characters"])


def test_get_weapon_batch_returns_results_in_order():
    rec = query.get_weapon(DS, ["Shredder", "Wand"])
    assert len(rec["results"]) == 2
    assert rec["results"][1]["name"] == "Wand"


def test_get_weapon_batch_applies_tier_to_every_name():
    # Shredder exists only at tiers 3-4, so tier=1 misses it while Wand hits.
    rec = query.get_weapon(DS, ["Wand", "Shredder"], tier=1)
    assert rec["results"][0]["name"] == "Wand"
    assert rec["results"][1]["error"] == "not_found"


def test_get_weapon_batch_preserves_per_name_not_found():
    rec = query.get_weapon(DS, ["Wand", "Nonesuch"], tier=1)
    assert rec["results"][0]["name"] == "Wand"
    assert rec["results"][1]["error"] == "not_found"
    assert "did_you_mean" in rec["results"][1]


def test_get_weapon_batch_entry_spanning_tiers_keeps_matches_shape():
    rec = query.get_weapon(DS, ["Shredder"])
    assert {m["tier"] for m in rec["results"][0]["matches"]} == {3, 4}


def test_get_weapon_single_name_shape_unchanged():
    assert query.get_weapon(DS, "Wand", tier=1)["name"] == "Wand"


def test_get_item_batch():
    rec = query.get_item(DS, ["Handcuffs", "Lens"])
    assert [r["name"] for r in rec["results"]] == ["Handcuffs", "Lens"]


def test_get_character_batch():
    rec = query.get_character(CHARS, ["Engineer", "Mage"])
    assert [r["name"] for r in rec["results"]] == ["Engineer", "Mage"]


def test_get_character_single_shape_unchanged():
    assert query.get_character(CHARS, "Engineer")["name"] == "Engineer"


def test_batch_with_empty_list_returns_empty_results():
    assert query.get_item(DS, [])["results"] == []
