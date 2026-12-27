"""Tests for agents.history — 'Mémoires du passé' verified against Wikipedia."""

from __future__ import annotations

import json
from datetime import date
from unittest.mock import MagicMock, patch

import pytest
import requests

from agents.config import Config, HistoryConfig, NewspaperConfig, ScheduleConfig
from bs4 import BeautifulSoup

from agents.history import (
    _own_text,
    _valid_candidates,
    day_page_title,
    get_on_this_day,
    is_repeat,
    load_history,
    parse_day_page,
    save_history,
    select_events,
    war_allowed,
)

DAY = date(2026, 12, 27)

DAY_PAGE_HTML = """
<div class="mw-parser-output">
<p>Le <b>27 décembre</b> est le 361<sup>e</sup> jour de l'année.</p>
<ul><li><a href="/wiki/1999" title="1999">1999</a> : ligne d'introduction hors section.</li></ul>
<div class="mw-heading mw-heading2"><h2 id="Événements">Événements</h2></div>
<div class="mw-heading mw-heading3"><h3>VIe siècle</h3></div>
<ul><li><a href="/wiki/537" title="537">537</a> : consécration de la
<a href="/wiki/Basilique_Sainte-Sophie" title="Basilique Sainte-Sophie">basilique Sainte-Sophie</a>
à Constantinople.<sup class="reference"><a href="#cite_note-1">[1]</a></sup></li></ul>
<div class="mw-heading mw-heading3"><h3>XVIIIe siècle</h3></div>
<ul><li><a href="/wiki/1793" title="1793">1793</a> :
<ul>
<li>épisode de la <a href="/wiki/Guerre_de_Vend%C3%A9e" title="Guerre de Vendée">guerre de Vendée</a> à Savenay ;</li>
<li>second événement de la même année, sans lien.</li>
</ul></li></ul>
<div class="mw-heading mw-heading3"><h3>XXe siècle</h3></div>
<ul><li><a href="/wiki/1945" title="1945">1945</a> : création du
<a href="/wiki/Fonds_mon%C3%A9taire_international" title="Fonds monétaire international">Fonds monétaire international</a>.</li></ul>
<div class="mw-heading mw-heading2"><h2 id="Sciences_et_techniques">Sciences et techniques</h2></div>
<ul><li><a href="/wiki/1831" title="1831">1831</a> : Charles Darwin embarque à bord du
<a href="/wiki/HMS_Beagle" title="HMS Beagle">HMS Beagle</a>.</li></ul>
<div class="mw-heading mw-heading2"><h2 id="Naissances">Naissances</h2></div>
<ul><li><a href="/wiki/1571" title="1571">1571</a> : Johannes Kepler, astronome allemand.</li></ul>
</div>
"""

ENTRIES = parse_day_page(DAY_PAGE_HTML)


def _config() -> Config:
    return Config(
        newspaper=NewspaperConfig(
            pages=2,
            language="fr",
            schedule=ScheduleConfig(),
            history=HistoryConfig(country="France", continent="Europe"),
        ),
    )


def _mock_response(payload: dict) -> MagicMock:
    block = MagicMock()
    block.text = json.dumps(payload)
    resp = MagicMock()
    resp.content = [block]
    return resp


def _entry(year: int) -> dict:
    return next(e for e in ENTRIES if e["year"] == year)


# ── parsing ─────────────────────────────────────────────────────────────────


def test_day_page_title():
    assert day_page_title(date(2026, 12, 27)) == "27 décembre"
    assert day_page_title(date(2026, 1, 1)) == "1er janvier"
    assert day_page_title(date(2026, 8, 15)) == "15 août"


def test_parse_reads_events_and_thematic_sections_only():
    years = [e["year"] for e in ENTRIES]
    assert years == [537, 1793, 1793, 1945, 1831]  # no intro line, no births


def test_parse_nested_items_inherit_year_and_strip_references():
    first = ENTRIES[0]
    assert first["text"] == "consécration de la basilique Sainte-Sophie à Constantinople."
    assert "[1]" not in first["text"]
    vendee = ENTRIES[1]
    assert vendee["year"] == 1793
    assert vendee["text"].startswith("épisode de la guerre de Vendée")


def test_parse_keeps_main_link_not_year_link():
    assert ENTRIES[0]["link"] == "Basilique Sainte-Sophie"
    assert _entry(1945)["link"] == "Fonds monétaire international"
    assert _entry(1831)["section"] == "Sciences et techniques"


def _li_text(html: str) -> str:
    return _own_text(BeautifulSoup(html, "html.parser").find("li"))[0]


def test_numeric_exponent_is_kept():
    text = _li_text(
        "<li>1986 : le réseau atteint 10<sup>6</sup> abonnés et 10<sup>−3</sup> s de latence."
        '<sup class="reference"><a href="#cite_note-2">[2]</a></sup></li>'
    )
    assert text == "1986 : le réseau atteint 10^6 abonnés et 10^−3 s de latence."


def test_ordinals_are_glued_to_their_number():
    text = _li_text(
        '<li>1801 : le 1<sup>er</sup> janvier, début du <abbr class="abbr">'
        '<span class="romain">XIX</span><sup style="font-size:72%">e</sup></abbr> siècle.</li>'
    )
    assert text == "1801 : le 1er janvier, début du XIXe siècle."


def test_other_sup_text_is_kept_as_a_word():
    text = _li_text(
        '<li>1990 : un fait<sup class="need_ref_tag"><a href="/wiki/Aide:R">réf. nécessaire</a></sup> ici.</li>'
    )
    assert text == "1990 : un fait réf. nécessaire ici."


# ── history file ────────────────────────────────────────────────────────────


def test_save_and_load_history(tmp_path):
    path = tmp_path / "history.json"
    save_history(DAY, [{"year": 1945, "headline": "FMI", "entry": "x", "war": False}], path)
    save_history(DAY, [{"year": 1831, "headline": "Darwin", "entry": "y", "war": False}], path)
    history = load_history(path)
    assert len(history) == 1  # same day replaced
    assert history[0]["events"][0]["headline"] == "Darwin"


def test_history_pruned_after_400_days(tmp_path):
    path = tmp_path / "history.json"
    save_history(date(2024, 1, 1), [{"year": 1900, "headline": "Old", "war": False}], path)
    save_history(DAY, [{"year": 1945, "headline": "New", "war": False}], path)
    assert [e["date"] for e in load_history(path)] == [DAY.isoformat()]


def test_load_history_tolerates_corrupt_file(tmp_path):
    path = tmp_path / "history.json"
    path.write_text("{not json")
    assert load_history(path) == []


def test_is_repeat_matches_entry_text_and_similar_headline():
    past = [{"year": 1945, "headline": "Création du FMI", "entry": "création du Fonds monétaire international."}]
    assert is_repeat(1945, "création du Fonds monétaire international.", past)
    assert is_repeat(1945, "Création du FMI !", past)
    assert not is_repeat(1946, "création du Fonds monétaire international.", past)


def test_war_cooldown():
    history = [
        {"date": "2026-12-23", "events": [{"war": True}]},
        {"date": "2026-12-24", "events": [{"war": False}]},
        {"date": "2026-12-25", "events": [{"war": False}]},
        {"date": "2026-12-26", "events": [{"war": False}]},
    ]
    assert war_allowed(history, DAY)  # last war is 4 editions ago
    history[-1]["events"][0]["war"] = True
    assert not war_allowed(history, DAY)


# ── candidates and selection ────────────────────────────────────────────────


def test_valid_candidates_rejects_wrong_year_and_unknown_entry():
    raw = {
        "candidates": [
            {"entry_id": _entry(1945)["id"], "year": 1945, "scope": "world", "headline": "H", "description": "D"},
            {"entry_id": _entry(1945)["id"], "year": 1944, "scope": "world", "headline": "H", "description": "D"},
            {"entry_id": 999, "year": 1945, "scope": "world", "headline": "H", "description": "D"},
            {"entry_id": _entry(1831)["id"], "year": 1831, "scope": "galaxy", "headline": "H", "description": "D"},
        ]
    }
    valid = _valid_candidates(raw, ENTRIES)
    assert len(valid) == 1
    assert valid[0]["entry"]["year"] == 1945


def _cand(year: int, scope: str, theme: str = "science") -> dict:
    return {"year": year, "scope": scope, "theme": theme, "headline": f"H{year}", "description": "D", "entry": _entry(year)}


def test_select_one_verified_event_per_scope():
    candidates = [_cand(1793, "country", "war"), _cand(537, "continent", "religion"), _cand(1945, "world", "economy"), _cand(1831, "world")]
    verdicts = {
        0: {"supported": True, "in_scope": True, "war_related": True},
        1: {"supported": True, "in_scope": True, "war_related": False},
        2: {"supported": False, "in_scope": True, "war_related": False},
        3: {"supported": True, "in_scope": True, "war_related": False},
    }
    events = select_events(candidates, verdicts, allow_war=True)
    assert [(e["scope"], e["year"]) for e in events] == [("country", 1793), ("continent", 537), ("world", 1831)]
    assert events[0]["war"] is True


def test_select_skips_out_of_scope_and_missing_verdicts():
    candidates = [_cand(1945, "country"), _cand(1831, "country")]
    verdicts = {0: {"supported": True, "in_scope": False}}
    assert select_events(candidates, verdicts, allow_war=True) == []


def test_select_at_most_one_war_event():
    candidates = [_cand(1793, "country", "war"), _cand(1945, "continent", "war"), _cand(537, "continent")]
    ok = {"supported": True, "in_scope": True, "war_related": True}
    verdicts = {0: ok, 1: ok, 2: {"supported": True, "in_scope": True, "war_related": False}}
    events = select_events(candidates, verdicts, allow_war=True)
    assert [e["year"] for e in events] == [1793, 537]


def test_select_no_war_during_cooldown():
    candidates = [_cand(1793, "country", "war")]
    verdicts = {0: {"supported": True, "in_scope": True, "war_related": True}}
    assert select_events(candidates, verdicts, allow_war=False) == []


def test_select_uses_fact_checker_war_flag_even_if_theme_differs():
    candidates = [_cand(1793, "country", "politics"), _cand(1945, "country")]
    verdicts = {
        0: {"supported": True, "in_scope": True, "war_related": True},
        1: {"supported": True, "in_scope": True, "war_related": False},
    }
    events = select_events(candidates, verdicts, allow_war=False)
    assert [e["year"] for e in events] == [1945]


# ── full flow ───────────────────────────────────────────────────────────────

PROPOSAL = {
    "candidates": [
        {"entry_id": _entry(1945)["id"], "year": 1945, "scope": "world", "theme": "economy",
         "headline": "Naissance du FMI", "description": "Le Fonds monétaire international est créé."},
        {"entry_id": _entry(537)["id"], "year": 537, "scope": "continent", "theme": "religion",
         "headline": "Sainte-Sophie consacrée", "description": "La basilique est consacrée à Constantinople."},
        {"entry_id": _entry(1831)["id"], "year": 1831, "scope": "country", "theme": "science",
         "headline": "Darwin part en mer", "description": "Darwin embarque sur le Beagle depuis la France."},
    ]
}
VERDICTS = {
    "verdicts": [
        {"id": 0, "supported": True, "in_scope": True, "war_related": False, "reason": "ok"},
        {"id": 1, "supported": True, "in_scope": False, "war_related": False, "reason": "Asia"},
        {"id": 2, "supported": False, "in_scope": False, "war_related": False, "reason": "not France"},
    ]
}


@patch("agents.history.fetch_extract", return_value="Le FMI est créé le 27 décembre 1945.")
@patch("agents.history.fetch_day_entries", return_value=ENTRIES)
@patch("agents.history.anthropic.Anthropic")
def test_only_verified_events_are_printed_and_recorded(mock_cls, _entries, _extract, tmp_path):
    client = MagicMock()
    mock_cls.return_value = client
    client.messages.create.side_effect = [_mock_response(PROPOSAL), _mock_response(VERDICTS)]
    path = tmp_path / "history.json"

    events = get_on_this_day(_config(), DAY, path)

    assert events == [
        {"year": 1945, "headline": "Naissance du FMI",
         "description": "Le Fonds monétaire international est créé.", "scope": "world"}
    ]
    assert client.messages.create.call_count == 2
    verify_payload = client.messages.create.call_args.kwargs["messages"][0]["content"]
    assert "Le FMI est créé le 27 décembre 1945." in verify_payload  # article evidence sent
    assert load_history(path)[0]["events"][0]["year"] == 1945


@patch("agents.history.fetch_extract", return_value="")
@patch("agents.history.fetch_day_entries", return_value=ENTRIES)
@patch("agents.history.anthropic.Anthropic")
def test_already_printed_entries_are_not_proposed(mock_cls, _entries, _extract, tmp_path):
    path = tmp_path / "history.json"
    save_history(date(2026, 6, 1), [{"year": 1945, "headline": "FMI", "entry": _entry(1945)["text"], "war": False}], path)
    client = MagicMock()
    mock_cls.return_value = client
    client.messages.create.side_effect = [_mock_response({"candidates": []})]

    assert get_on_this_day(_config(), DAY, path) == []
    proposed = json.loads(client.messages.create.call_args.kwargs["messages"][0]["content"])
    assert 1945 not in [e["year"] for e in proposed]


@patch("agents.history.fetch_day_entries", side_effect=requests.ConnectionError("offline"))
def test_wikipedia_down_hides_section(_entries, tmp_path):
    assert get_on_this_day(_config(), DAY, tmp_path / "history.json") == []


@patch("agents.history.fetch_extract", return_value="")
@patch("agents.history.fetch_day_entries", return_value=ENTRIES)
@patch("agents.history.anthropic.Anthropic")
def test_invalid_model_output_hides_section(mock_cls, _entries, _extract, tmp_path):
    client = MagicMock()
    mock_cls.return_value = client
    block = MagicMock()
    block.text = "not json"
    client.messages.create.return_value = MagicMock(content=[block])
    assert get_on_this_day(_config(), DAY, tmp_path / "history.json") == []


@patch("agents.history.fetch_extract", return_value="")
@patch("agents.history.fetch_day_entries", return_value=ENTRIES)
@patch("agents.history.anthropic.Anthropic")
def test_war_rule_in_prompt_during_cooldown(mock_cls, _entries, _extract, tmp_path):
    path = tmp_path / "history.json"
    save_history(date(2026, 12, 26), [{"year": 1944, "headline": "Bataille", "war": True}], path)
    client = MagicMock()
    mock_cls.return_value = client
    client.messages.create.side_effect = [_mock_response({"candidates": []})]

    get_on_this_day(_config(), DAY, path)

    system = client.messages.create.call_args.kwargs["system"]
    assert "Do NOT pick any war" in system
    assert "1944: Bataille" in system  # recent headline listed


@patch("agents.history.fetch_day_entries", side_effect=AttributeError("unexpected"))
def test_unexpected_error_never_breaks_the_edition(_entries, tmp_path):
    assert get_on_this_day(_config(), DAY, tmp_path / "history.json") == []


def test_select_never_uses_the_same_entry_for_two_scopes():
    # The model proposes the 1945 entry for both "continent" and "world".
    candidates = [_cand(1945, "continent"), _cand(1945, "world"), _cand(1831, "world")]
    ok = {"supported": True, "in_scope": True, "war_related": False}
    events = select_events(candidates, {0: ok, 1: ok, 2: ok}, allow_war=True)
    assert [(e["scope"], e["year"]) for e in events] == [("continent", 1945), ("world", 1831)]
