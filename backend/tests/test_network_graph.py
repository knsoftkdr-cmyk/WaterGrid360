import re
from pathlib import Path

from app.services.network_graph import combine, graph

ROOT = Path(__file__).parents[2]
LINKS = re.findall(r"\('([^']+)', '([^']+)'\)", (ROOT / "db/migrations/0068_network_links.sql").read_text(encoding="utf-8"))


def test_all_fourteen_diagram_connections_are_kept():
    assert len(set(LINKS)) == 14
    r = graph(LINKS, "turkapalli")
    assert r["gets_water_from"] == ["Pedda Ekkaluru PH", "Balappakona GLBR"]
    assert r["sends_water_to"][:2] == ["Kottakonda PH", "Kottakonda GLBR"]


def test_only_verified_complete_pipelines_join_without_duplicates():
    def pipe(code, a, b, status="verified"):
        return {"code": code, "from_name": a, "to_name": b, "status": status}

    links, unsure = combine([("A", "B")], [pipe("1", "a", "b"), pipe("2", "B", "C"), pipe("3", "C", "D", "pending"),
                                            pipe("4", "B", "A"), pipe("5", "C", None)])
    assert [(x["from"], x["to"]) for x in links] == [("A", "B"), ("B", "C")]
    assert links[0]["sources"] == ["diagram", "pipeline"] and [u["code"] for u in unsure] == ["3", "4", "5"]
