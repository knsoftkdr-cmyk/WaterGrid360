import re
from pathlib import Path

from app.services.network_graph import LINKS, network


def test_upstream_and_downstream():
    r = network("turkapalli")
    assert r["gets_water_from"] == ["Pedda Ekkaluru PH", "Balappakona GLBR"]
    assert r["sends_water_to"][:2] == ["Kottakonda PH", "Kottakonda GLBR"]


def test_unclear_place_is_not_guessed():
    assert "error" in network("Yadiki") and "error" in network("nowhere")


def test_same_links_as_the_network_page():
    page = (Path(__file__).resolve().parents[2] / "frontend/src/pages/Network.tsx").read_text(encoding="utf-8")
    names = dict(re.findall(r"\{ id: '(\w+)', name: '([^']+)'", page))
    drawn = re.findall(r"\['(\w+)', '(\w+)'\]", page.split("const LINKS = [")[1].split("\n]")[0])
    assert {(names[a], names[b]) for a, b in drawn} == set(LINKS)
