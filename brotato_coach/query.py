from __future__ import annotations

import difflib


def _names(records: list[dict]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for r in records:
        for v in (r.get("name", ""), r.get("display_name", ""), r.get("id", "")):
            if v and v not in seen:
                seen.add(v)
                out.append(v)
    return out


def suggest(records: list[dict], name: str) -> list[str]:
    """Close-match name suggestions (case-insensitive, display_name-aware).

    Public: the answer layer uses this for did_you_mean on its own error paths.
    """
    names = _names(records)
    names_lower = [n.lower() for n in names]
    name_to_original = {n.lower(): n for n in names}
    matches = difflib.get_close_matches(name.lower(), names_lower, n=3, cutoff=0.5)
    return [name_to_original[m] for m in matches]


def _match(records: list[dict], name: str) -> list[dict]:
    low = name.lower()
    if not low:
        return []
    return [r for r in records
            if low in (r.get("name", "").lower(),
                       r.get("display_name", "").lower(),
                       r.get("id", "").lower())]


def _batched(lookup, name):
    """Apply a single-name lookup across a list, or pass a lone name through.

    A batch never fails wholesale: each entry carries its own record or its own
    not_found + did_you_mean, so one bad name in a list of five doesn't cost the
    other four a round-trip.
    """
    if isinstance(name, (list, tuple)):
        return {"results": [lookup(n) for n in name]}
    return lookup(name)


def _get_weapon_one(ds: dict, name: str, tier: int | None) -> dict:
    matches = _match(ds["weapons"], name)
    if tier is not None:
        matches = [m for m in matches if m.get("tier") == tier]
    if not matches:
        return {"error": "not_found", "did_you_mean": suggest(ds["weapons"], name)}
    if len(matches) == 1:
        return matches[0]
    return {"matches": matches}


def get_weapon(ds: dict, name: str | list[str], tier: int | None = None) -> dict:
    return _batched(lambda n: _get_weapon_one(ds, n, tier), name)


def _get_one(records: list[dict], name: str) -> dict:
    matches = _match(records, name)
    if not matches:
        return {"error": "not_found", "did_you_mean": suggest(records, name)}
    return matches[0]


def get_item(ds: dict, name: str | list[str]) -> dict:
    return _batched(lambda n: _get_one(ds["items"], n), name)


def get_character(ds: dict, name: str | list[str]) -> dict:
    return _batched(lambda n: _get_one(ds["characters"], n), name)


def get_set(ds: dict, class_name: str) -> dict:
    return _get_one(ds["sets"], class_name)


def _summary(r: dict) -> dict:
    return {"id": r.get("id"), "name": r.get("name"), "tier": r.get("tier")}


def list_weapons(ds: dict, *, scaling_stat=None, tier=None) -> list[dict]:
    out = []
    for w in ds["weapons"]:
        if tier is not None and w.get("tier") != tier:
            continue
        if scaling_stat is not None:
            stats = [s[0] for s in w.get("scaling_stats", []) if isinstance(s, list) and s]
            if scaling_stat not in stats:
                continue
        out.append(_summary(w))
    return out


def _scaling_match(char: dict, stat: str) -> dict | None:
    """Why this character counts as scaling with `stat` — or None if it doesn't.

    Characters have no `scaling_stat` field. Three different dataset signals
    answer "scales with engineering" and they disagree, so this reports WHICH
    fired rather than asserting a verdict: Engineer matches on all three,
    Technomage on wanted_tags alone, Apprentice on a +1 flat bonus alone.
    Negative modifiers (Cyborg's -75% engineering gain) never constitute a
    match; the full record still carries them for a client that cares.
    """
    match: dict = {}
    for mod in char.get("gain_modifiers", []):
        if mod.get("stat") == stat and (mod.get("pct") or 0) > 0:
            match["gain_pct"] = mod["pct"]
    for bonus in char.get("flat_bonuses", []):
        if bonus.get("stat") == stat and (bonus.get("value") or 0) > 0:
            match["flat"] = bonus["value"]
    if stat in char.get("wanted_tags", []):
        match["wanted"] = True
    return match or None


def _weapon_labels(ds: dict, name: str) -> set[str]:
    """Every display name a weapon query could mean, for `can_start_with`.

    starting_weapon_pool stores display names, but a client may pass the
    slug-titlecased `name` ("Smg") or an id ("weapon_smg") instead.
    """
    matches = _match(ds.get("weapons", []), name)
    labels = {m.get("display_name") or m.get("name") for m in matches}
    return {label for label in labels if label} or {name}


def list_characters(ds: dict, *, scaling_stat=None, wanted_tag=None,
                    banned_item_group=None, special_effect=None,
                    class_bonus_set=None, can_start_with=None,
                    detail="full") -> list[dict]:
    """Filter characters, returning whole records by default.

    Unlike list_weapons/list_items this returns full records, not summaries:
    the entire 50-character corpus is ~7.7K tokens, so a survey answers in one
    round-trip instead of fanning out into a get_character per candidate.
    """
    start_labels = _weapon_labels(ds, can_start_with) if can_start_with is not None else None
    out = []
    for c in ds.get("characters", []):
        if wanted_tag is not None and wanted_tag not in c.get("wanted_tags", []):
            continue
        if banned_item_group is not None and \
                banned_item_group not in c.get("banned_item_groups", []):
            continue
        if special_effect is not None and special_effect not in c.get("special_effects", []):
            continue
        if class_bonus_set is not None and class_bonus_set not in \
                {b.get("set_name") for b in c.get("class_bonuses", [])}:
            continue
        if start_labels is not None and \
                not start_labels & set(c.get("starting_weapon_pool", [])):
            continue
        match = _scaling_match(c, scaling_stat) if scaling_stat is not None else None
        if scaling_stat is not None and match is None:
            continue
        if detail == "summary":
            out.append({"id": c.get("id"), "name": c.get("name")})
        else:
            # Copy: scaling_match is per-query, and the loaded dataset is shared
            # across every request the server handles.
            out.append({**c, "scaling_match": match} if match else dict(c))
    return out


def list_items(ds: dict, *, tag=None, scaling_stat=None, archetype=None, tier=None) -> list[dict]:
    out = []
    for it in ds["items"]:
        if tier is not None and it.get("tier") != tier:
            continue
        if tag is not None and tag not in it.get("tags", []):
            continue
        if scaling_stat is not None and scaling_stat not in it.get("scaling_stats", []):
            continue
        if archetype is not None and archetype not in it.get("archetype", []):
            continue
        out.append(_summary(it))
    return out
