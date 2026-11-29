import re

import pytest

from mastercam_mcp import knowledge_base, server


def test_topics_and_index():
    topics = knowledge_base.topics()
    for t in ["workflow", "toolpaths", "chaining", "linking", "holes", "planes", "posting", "gotchas", "csharp", "troubleshooting"]:
        assert t in topics
    index = knowledge_base.read()
    for t in topics:
        assert f"`{t}`" in index, f"index does not list {t}"


def test_guides_name_only_real_tools():
    src = open(server.__file__, encoding="utf-8").read()
    tools = set(re.findall(r"async def ([a-z_]+)\(", src))
    index = knowledge_base.read()
    table = index.split("## Guides")[0]
    cells = [re.sub(r"\([^)]*\)", "", row.split("|")[2]) for row in table.splitlines() if row.startswith("| ") and "---" not in row]
    for name in re.findall(r"`([a-z_]+)`", "".join(cells[1:])):
        assert name in tools, name


def test_read_rejects_unknown_and_paths():
    for bad in ["nope", "../server", "index/../x"]:
        with pytest.raises(KeyError):
            knowledge_base.read(bad)


def test_search():
    hits = knowledge_base.search("work offset")
    assert any(h["topic"] == "planes" for h in hits)
    assert knowledge_base.search("zzqqxx") == []
