"""'Mémoires du passé' — historical events of the day, fact-checked against Wikipedia.

The newspaper must never print false information. The flow is:

1. Fetch the French Wikipedia page of the day (e.g. "27 décembre") and parse
   its dated entries.
2. Drop entries already printed in the last 365 days (output/history.json).
3. The model picks and writes candidates per geographic scope. It may use its
   own knowledge to choose and phrase them, but each candidate must point to
   one of the Wikipedia entries.
4. A separate fact-checking call verifies every candidate against the
   Wikipedia entry and the introduction of the linked article (facts, date,
   geographic scope, war-related or not). Deterministic checks on year and
   entry id complete it.
5. One verified candidate per scope is kept, with diversity rules (at most one
   war/military event per edition, none if one was printed in the previous
   editions). A scope with no verified candidate is left out: fewer events
   rather than unverified ones.
"""

from __future__ import annotations

import difflib
import json
import logging
import re
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import anthropic
import requests
from bs4 import BeautifulSoup, NavigableString, Tag

from agents.config import Config
from agents.editor import EDITOR_MODEL, _parse_json

logger = logging.getLogger(__name__)

PARIS = ZoneInfo("Europe/Paris")
HISTORY_PATH = Path(__file__).resolve().parent.parent / "output" / "history.json"
WIKI_API = "https://fr.wikipedia.org/w/api.php"
USER_AGENT = "LaCremeDeLInfo/1.0 (https://github.com/frnic0las/ai-newspaper)"
HTTP_TIMEOUT = 15

SCOPES = ("country", "continent", "world")
CANDIDATES_PER_SCOPE = 3
REPEAT_WINDOW_DAYS = 365
RECENT_HEADLINES_DAYS = 14
WAR_COOLDOWN_EDITIONS = 3
HISTORY_KEEP_DAYS = 400
MAX_ENTRIES_FOR_MODEL = 250
EXTRACT_MAX_CHARS = 2500

MONTHS_FR = [
    "janvier", "février", "mars", "avril", "mai", "juin",
    "juillet", "août", "septembre", "octobre", "novembre", "décembre",
]

# Level-2 sections of a French Wikipedia day page that are not events.
_STOP_SECTIONS = (
    "naissances", "décès", "deces", "célébrations", "celebrations", "saints",
    "traditions", "dictons", "astrologie", "toponymie", "bibliographie",
    "articles connexes", "notes et références", "références", "liens externes",
    "voir aussi",
)
_YEAR_RE = re.compile(r"^(\d{1,4})(\s*av\.?\s*J\.?-C\.?)?\s*:\s*(.*)$", re.DOTALL)
_ORDINAL_SUP = re.compile(r"[^\W\d_]{1,4}")  # er, re, e, nd…
_EXPONENT_SUP = re.compile(r"[-−]?\d+")
_NOT_EVENT_LINK = re.compile(
    r"^(\d{1,4}( av\. J\.-C\.)?|\d{1,4} en .*|(\d{1,2}|1er) \w+|[IVXLC]+e siècle.*|.*siècle)$"
)


# ── dates ───────────────────────────────────────────────────────────────────


def paris_today() -> date:
    """Return today's date in Europe/Paris."""
    return datetime.now(PARIS).date()


def day_page_title(day: date) -> str:
    """Return the French Wikipedia title of a day page, e.g. '1er janvier'."""
    number = "1er" if day.day == 1 else str(day.day)
    return f"{number} {MONTHS_FR[day.month - 1]}"


# ── Wikipedia ───────────────────────────────────────────────────────────────


def _wiki_get(params: dict[str, Any]) -> dict:
    """Call the French Wikipedia API and return the JSON response."""
    response = requests.get(
        WIKI_API,
        params={"format": "json", "formatversion": 2, **params},
        headers={"User-Agent": USER_AGENT},
        timeout=HTTP_TIMEOUT,
    )
    response.raise_for_status()
    return response.json()


def _clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _inline_sup(sup: Tag) -> None:
    """Replace a <sup> by its text, glued to the previous word.

    Ordinals stay readable ("1<sup>er</sup>" → "1er", "XIX<sup>e</sup>" →
    "XIXe") and numeric exponents keep their meaning ("10<sup>6</sup>" →
    "10^6"). Any other <sup> keeps its text as a separate word.
    """
    text = _clean_text(sup.get_text(""))
    if _EXPONENT_SUP.fullmatch(text):
        text = "^" + text
    elif not _ORDINAL_SUP.fullmatch(text):
        sup.unwrap()
        return
    previous = sup.find_previous(string=True)
    if type(previous) is NavigableString:
        previous.replace_with(str(previous) + text)
        sup.decompose()
    else:
        sup.replace_with(text)


def _own_text(li: Tag) -> tuple[str, str | None]:
    """Return the text of a list item without its nested lists, and its main link."""
    clone = BeautifulSoup(str(li), "html.parser").find("li")
    if clone is None:
        return "", None
    for nested in clone.find_all(["ul", "ol"]):
        nested.decompose()
    for removed in clone.find_all("style") + clone.find_all("sup", class_="reference"):
        removed.decompose()
    for sup in clone.find_all("sup"):
        _inline_sup(sup)
    link = None
    for a in clone.find_all("a"):
        title = a.get("title") or ""
        href = a.get("href") or ""
        if not href.startswith("/wiki/") or ":" in href[6:]:
            continue
        if title and not _NOT_EVENT_LINK.match(title):
            link = title
            break
    return _clean_text(clone.get_text(" ")), link


def parse_day_page(html: str) -> list[dict]:
    """Parse the rendered HTML of a French Wikipedia day page into dated entries.

    Only the "Événements" part of the page is read (it includes the thematic
    sections that follow it, such as "Sciences et techniques"); births,
    deaths, celebrations and the rest are ignored.

    Args:
        html: Rendered page HTML (action=parse).

    Returns:
        A list of {"id", "year", "text", "section", "link"} dicts.
    """
    soup = BeautifulSoup(html, "html.parser")
    entries: list[dict] = []
    section: str | None = None
    collecting = False
    years: dict[int, int] = {}  # id(li) -> year, to let nested items inherit it

    for node in soup.find_all(["h2", "li"]):
        if node.name == "h2":
            title = _clean_text(node.get_text(" ")).lower()
            if title.startswith("événements") or title.startswith("evenements"):
                collecting = True
            elif collecting and title.startswith(_STOP_SECTIONS):
                break
            section = _clean_text(node.get_text(" "))
            continue
        if not collecting:
            continue
        if node.find_parent(["table", "nav"]) or node.find_parent(
            class_=re.compile(r"\b(toc|navbox|references|mw-references|bandeau)")
        ):
            continue

        text, link = _own_text(node)
        match = _YEAR_RE.match(text)
        year: int | None = None
        if match and not match.group(2):  # BC dates are skipped
            year = int(match.group(1))
            text = _clean_text(match.group(3))
        else:
            parent = node.find_parent("li")
            if parent is not None:
                year = years.get(id(parent))
        if year is None:
            continue
        years[id(node)] = year
        text = text.rstrip(" ;")
        if len(text) < 15:  # a bare "1793 :" parent line, its children carry the events
            continue
        entries.append(
            {"id": len(entries), "year": year, "text": text, "section": section, "link": link}
        )
    return entries


def fetch_day_entries(day: date) -> list[dict]:
    """Fetch and parse the French Wikipedia page of the given day."""
    data = _wiki_get(
        {
            "action": "parse",
            "page": day_page_title(day),
            "prop": "text",
            "redirects": 1,
            "disableeditsection": 1,
            "disablelimitreport": 1,
            "disabletoc": 1,
        }
    )
    html = data.get("parse", {}).get("text", "")
    return parse_day_page(html)


def fetch_extract(title: str) -> str:
    """Return the plain-text introduction of a French Wikipedia article ('' if none)."""
    try:
        data = _wiki_get(
            {
                "action": "query",
                "prop": "extracts",
                "exintro": 1,
                "explaintext": 1,
                "redirects": 1,
                "titles": title,
            }
        )
        pages = data.get("query", {}).get("pages", [])
        extract = pages[0].get("extract", "") if pages else ""
    except (requests.RequestException, ValueError, KeyError, IndexError):
        logger.warning("History: could not fetch extract for %s", title)
        return ""
    return extract[:EXTRACT_MAX_CHARS]


# ── history file ────────────────────────────────────────────────────────────


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9 ]", "", text)


def load_history(path: Path = HISTORY_PATH) -> list[dict]:
    """Load printed editions ({"date", "events"}) — empty if missing or invalid."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        editions = data.get("editions", [])
        return editions if isinstance(editions, list) else []
    except FileNotFoundError:
        return []
    except (OSError, ValueError, AttributeError):
        logger.warning("History: %s is unreadable — starting from scratch", path)
        return []


def save_history(day: date, events: list[dict], path: Path = HISTORY_PATH) -> None:
    """Record today's events (replacing a previous run of the same day)."""
    editions = [e for e in load_history(path) if e.get("date") != day.isoformat()]
    editions.append(
        {
            "date": day.isoformat(),
            "events": [
                {
                    "year": e["year"],
                    "headline": e["headline"],
                    "entry": e.get("entry", ""),
                    "war": bool(e.get("war", False)),
                }
                for e in events
            ],
        }
    )
    cutoff = (day - timedelta(days=HISTORY_KEEP_DAYS)).isoformat()
    editions = sorted((e for e in editions if e.get("date", "") >= cutoff), key=lambda e: e["date"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"editions": editions}, ensure_ascii=False, indent=1), encoding="utf-8"
    )


def _past_events(history: list[dict], day: date, days: int) -> list[dict]:
    cutoff = (day - timedelta(days=days)).isoformat()
    return [
        event
        for edition in history
        if cutoff <= edition.get("date", "") < day.isoformat()
        for event in edition.get("events", [])
    ]


def war_allowed(history: list[dict], day: date) -> bool:
    """A war/military event is allowed only if none was printed in the last editions."""
    previous = sorted(
        (e for e in history if e.get("date", "") < day.isoformat()),
        key=lambda e: e["date"],
    )[-WAR_COOLDOWN_EDITIONS:]
    return not any(ev.get("war") for e in previous for ev in e.get("events", []))


def is_repeat(year: int, text: str, past: list[dict]) -> bool:
    """True if an event (year + entry text or headline) was already printed."""
    norm = _normalize(text)
    for event in past:
        if event.get("year") != year:
            continue
        for known in (event.get("entry", ""), event.get("headline", "")):
            known_norm = _normalize(known)
            if known_norm and (
                known_norm == norm
                or difflib.SequenceMatcher(None, known_norm, norm).ratio() > 0.6
            ):
                return True
    return False


# ── model calls ─────────────────────────────────────────────────────────────

PROPOSE_PROMPT = """\
You are the history editor of "La Crème de l'Info", a private French daily \
newspaper. Today is {day_label}. You receive a numbered list of events that \
happened on this day, taken from French Wikipedia.

Choose candidates for the "Mémoires du passé" section and write them in \
{language}. You may use your own knowledge to choose interesting events and \
to write clearly, but:
- every candidate MUST be one of the listed entries (give its entry_id) and \
use that entry's year;
- state only true facts. A fact-checker will verify every candidate against \
Wikipedia and discard anything unsupported, so do not add details you are \
not sure about.

Give up to {per_scope} candidates per scope, best first:
- "country": took place in {country}
- "continent": took place in {continent}, outside {country}
- "world": took place outside {continent}

Diversity rules:
- Vary themes: science, technology, culture, arts, sport, society, economy, \
exploration, politics...
- {war_rule}
- Any period of history is welcome: vary eras and avoid several candidates \
from the same decade.
- Do not pick events too close to these recently printed ones: {recent}

For each candidate give: entry_id, year, scope, theme (one of: war, politics, \
science, culture, sport, society, economy, exploration, disaster, religion), \
headline (max 12 words) and description (1-2 sentences, max 40 words, without \
repeating the date: the year is printed separately).

Respond with valid JSON only, no markdown fences: \
{{"candidates": [{{"entry_id": 0, "year": 1900, "scope": "country", \
"theme": "science", "headline": "string", "description": "string"}}]}}
"""

VERIFY_PROMPT = """\
You are a strict fact-checker for a newspaper that must never print false \
information. Each candidate below describes an event that happened on \
{day_label}. For each one you get the French Wikipedia entry it is based on \
and, when available, the introduction of the related Wikipedia article.

For each candidate answer:
- "supported": true only if every factual claim of the headline and of the \
description (names, numbers, places, consequences) is supported by the \
Wikipedia text provided, and the event happened in the given year. Wording \
may differ. Any unsupported or contradicted detail makes it false.
- "in_scope": true only if the event took place where its scope requires: \
"country" = in {country}; "continent" = in {continent} but outside \
{country}; "world" = outside {continent}.
- "war_related": true if the event is a war, battle, military operation, \
occupation, armed attack or a direct episode of a war.
- "reason": one short sentence.

Respond with valid JSON only, no markdown fences: \
{{"verdicts": [{{"id": 0, "supported": true, "in_scope": true, \
"war_related": false, "reason": "string"}}]}}
"""


def _ask(client: anthropic.Anthropic, system: str, payload: Any) -> dict:
    response = client.messages.create(
        model=EDITOR_MODEL,
        max_tokens=4096,
        system=system,
        messages=[{"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
    )
    return _parse_json(response.content[0].text)


def _valid_candidates(raw: dict, entries: list[dict]) -> list[dict]:
    """Keep candidates that point to an existing entry with the same year."""
    by_id = {e["id"]: e for e in entries}
    valid = []
    for cand in raw.get("candidates", []):
        try:
            entry = by_id[int(cand["entry_id"])]
            year = int(cand["year"])
        except (KeyError, TypeError, ValueError):
            continue
        if year != entry["year"] or cand.get("scope") not in SCOPES:
            continue
        if not cand.get("headline") or not cand.get("description"):
            continue
        valid.append({**cand, "year": year, "entry": entry})
    return valid


def select_events(
    candidates: list[dict],
    verdicts: dict[int, dict],
    allow_war: bool,
) -> list[dict]:
    """Pick one verified candidate per scope, at most one war-related event.

    A Wikipedia entry is used once: the same event is never printed twice
    under two scopes.
    """
    selected: list[dict] = []
    used_entries: set[int] = set()
    war_used = not allow_war
    for scope in SCOPES:
        for i, cand in enumerate(candidates):
            if cand["scope"] != scope or cand["entry"]["id"] in used_entries:
                continue
            verdict = verdicts.get(i, {})
            if verdict.get("supported") is not True or verdict.get("in_scope") is not True:
                continue
            is_war = bool(verdict.get("war_related")) or cand.get("theme") == "war"
            if is_war and war_used:
                continue
            war_used = war_used or is_war
            used_entries.add(cand["entry"]["id"])
            selected.append(
                {
                    "year": cand["year"],
                    "headline": cand["headline"],
                    "description": cand["description"],
                    "scope": scope,
                    "entry": cand["entry"]["text"],
                    "war": is_war,
                }
            )
            break
    return selected


def get_on_this_day(
    config: Config,
    day: date | None = None,
    history_path: Path = HISTORY_PATH,
) -> list[dict]:
    """Build the verified 'Mémoires du passé' events for the day.

    Never raises: on any failure the section is left empty (hidden), so the
    rest of the edition is still printed.

    Args:
        config: Application configuration.
        day: Day of the edition (defaults to today in Europe/Paris).
        history_path: Where printed events are recorded.

    Returns:
        Up to 3 events ({"year", "headline", "description", "scope"}),
        each verified against Wikipedia.
    """
    try:
        return _build_on_this_day(config, day or paris_today(), history_path)
    except Exception:
        logger.warning("History: unexpected error — section skipped", exc_info=True)
        return []


def _build_on_this_day(config: Config, day: date, history_path: Path) -> list[dict]:
    """Implementation of get_on_this_day (may raise on unexpected errors)."""
    country = config.newspaper.history.country
    continent = config.newspaper.history.continent
    day_label = f"{day_page_title(day)} (Europe/Paris)"

    try:
        entries = fetch_day_entries(day)
    except (requests.RequestException, ValueError):
        logger.warning("History: Wikipedia day page unavailable — section skipped", exc_info=True)
        return []
    if not entries:
        logger.warning("History: no dated entry parsed for %s — section skipped", day_page_title(day))
        return []

    history = load_history(history_path)
    past = _past_events(history, day, REPEAT_WINDOW_DAYS)
    fresh = [e for e in entries if not is_repeat(e["year"], e["text"], past)]
    allow_war = war_allowed(history, day)
    recent = [
        f'{e["year"]}: {e["headline"]}' for e in _past_events(history, day, RECENT_HEADLINES_DAYS)
    ]
    logger.info(
        "History: %d entries on Wikipedia, %d not printed recently, war allowed: %s",
        len(entries), len(fresh), allow_war,
    )

    war_rule = (
        "War, battles and military events: at most one in total, and prefer other themes."
        if allow_war
        else "Do NOT pick any war, battle or military event today."
    )
    client = anthropic.Anthropic()
    try:
        raw = _ask(
            client,
            PROPOSE_PROMPT.format(
                day_label=day_label,
                language=config.newspaper.language,
                per_scope=CANDIDATES_PER_SCOPE,
                country=country,
                continent=continent,
                war_rule=war_rule,
                recent="; ".join(recent) or "none",
            ),
            [{"entry_id": e["id"], "year": e["year"], "text": e["text"]} for e in fresh[:MAX_ENTRIES_FOR_MODEL]],
        )
        candidates = _valid_candidates(raw, fresh)
        if not candidates:
            logger.warning("History: no usable candidate — section skipped")
            return []

        evidence = []
        extracts: dict[str, str] = {}
        for i, cand in enumerate(candidates):
            link = cand["entry"].get("link")
            if link and link not in extracts:
                extracts[link] = fetch_extract(link)
            evidence.append(
                {
                    "id": i,
                    "year": cand["year"],
                    "scope": cand["scope"],
                    "headline": cand["headline"],
                    "description": cand["description"],
                    "wikipedia_entry": f'{cand["year"]} : {cand["entry"]["text"]}',
                    "wikipedia_article": extracts.get(link or "", ""),
                }
            )
        checked = _ask(
            client,
            VERIFY_PROMPT.format(day_label=day_label, country=country, continent=continent),
            evidence,
        )
    except (anthropic.APIError, json.JSONDecodeError, KeyError, TypeError):
        logger.warning("History: model call failed — section skipped", exc_info=True)
        return []

    verdicts: dict[int, dict] = {}
    for v in checked.get("verdicts", []):
        try:
            verdicts[int(v["id"])] = v
        except (KeyError, TypeError, ValueError):
            continue
    for i, cand in enumerate(candidates):
        v = verdicts.get(i, {})
        if v.get("supported") is not True or v.get("in_scope") is not True:
            logger.info("History: rejected %s %s — %s", cand["year"], cand["headline"], v.get("reason", "no verdict"))

    events = select_events(candidates, verdicts, allow_war)
    logger.info("History: %d verified event(s) kept", len(events))
    if events:
        try:
            save_history(day, events, history_path)
        except OSError:
            logger.warning("History: could not write %s", history_path, exc_info=True)
    return [
        {k: e[k] for k in ("year", "headline", "description", "scope")} for e in events
    ]
