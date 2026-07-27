"""Guard against documentation drift.

The README's tool table and the site's feature list both went stale once —
get_enemy, list_enemies, wave_composition and stat_gradient shipped without
either being updated. These tests fail the build instead of letting a new tool
go undocumented.

Tool registration doesn't read the dataset, so an empty dict is enough here and
these run even when data/brotato.json hasn't been built.
"""
import asyncio
import os
import re

from brotato_coach.server import build_server

ROOT = os.path.dirname(os.path.dirname(__file__))


def _tool_names() -> set[str]:
    async def _tools():
        return await build_server({}).list_tools()
    return {t.name for t in asyncio.run(_tools())}


def _read(*parts: str) -> str:
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


def test_readme_documents_every_tool():
    section = _read("README.md").split("## Available tools")[1] \
                                .split("## Building the dataset")[0]
    documented = set(re.findall(r"^\| `(\w+)`", section, re.M))
    assert _tool_names() - documented == set()


def test_readme_tool_count_matches_reality():
    # The prose states a count; keep it honest.
    section = _read("README.md").split("## Available tools")[1]
    stated = int(re.search(r"(\d+) tools\.", section).group(1))
    assert stated == len(_tool_names())


def test_site_lists_every_tool():
    documented = set(re.findall(r"<code>(\w+)</code>", _read("site", "index.html")))
    assert _tool_names() - documented == set()
