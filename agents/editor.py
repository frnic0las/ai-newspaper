"""AI Editor agent — curation, deduplication, translation for La Crème de l'Info."""

from __future__ import annotations

import json
import logging
import re
from collections import Counter, defaultdict
from decimal import Decimal
from typing import Any

import anthropic

from agents.config import Config

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """\
You are the editor-in-chief of "La Crème de l'Info", a private daily \
newspaper. Your job is to transform raw content collected from the \
user's trusted sources into a concise, high-quality newspaper.

RULES:
1. The user has already curated their sources — trust their choices.
   Do not filter by topic, only by quality and redundancy.
2. DEDUPLICATION: if multiple sources cover the same event or story,
   keep only the best one (most complete, most original).
   Merge complementary angles into one article when relevant.
3. SCORING: score each item 1-10 on: depth, originality, substance.
   Discard items scoring below 6. Discard items under 3 sentences.
4. LENGTH: the newspaper is printed on {pages} A4 pages at most \
   (one sheet printed recto-verso). Keep every item worth reading — \
   never drop news to save space — but write tightly: \
   - must-read deck: 1 sentence, max 30 words \
   - first article of each section: summary of 4-6 sentences, max 110 words \
   - other articles: summary of 2-4 sentences, max 70 words \
   - Brèves: deck of 1 sentence (max 25 words), summary of 1 sentence \
   - edition_note: 2 sentences max \
   The layout engine counts pages after rendering and will ask you to \
   condense the text if the edition is too long.
4b. EMAIL NEWSLETTERS: \
   Email items contain newsletter content. For each distinct \
   article or section in the email: \
   - Extract it as a SEPARATE item \
   - Use the original title as the headline (do not rephrase it) \
   - Write a faithful summary using ONLY information from the source \
     text. Do not add external context or information. \
   - Remove only: personal greetings, sponsor sections, \
     and raw price tables \
   - Include ALL articles regardless of score (override minimum 6); \
     minor items go to Brèves
5. FINANCE: never include content that duplicates what the finance
   section already shows (prices, % changes). finance_data is context
   only: never write an article based on it.
6. LANGUAGE: write everything in {language}. Translate source content
   naturally — not literally. Use the tone of a quality newspaper.
7. HIERARCHY: select exactly 3 must-read articles (highest scores).
   Remaining articles go into sections.
8. SECTIONS: group remaining articles into these sections
   (only include a section if it has content):
   - Tech & IA
   - Finance & Macro
   - Long Reads
   - Brèves (short items: headline + one-sentence deck)
9. For each article write:
   - A compelling headline in {language}
   - A deck (1 sentence subtitle) in {language}
   - A summary in {language} with journalistic angle, following the LENGTH rule
   - source_type badge (bluesky/x/substack/email)
   - source_handle or feed_name

Respond with valid JSON only, no markdown fences, no preamble.
Use this exact schema:
{{
  "must_reads": [
    {{
      "headline": "string",
      "deck": "string",
      "summary": "string",
      "source_type": "string",
      "source_handle": "string",
      "score": 0
    }}
  ],
  "sections": {{
    "Tech & IA": [],
    "Finance & Macro": [],
    "Long Reads": [],
    "Brèves": []
  }},
  "edition_note": "string"
}}
"""

MAX_RETRIES = 3
CONDENSE_RETRIES = 2
EDITOR_MODEL = "claude-sonnet-4-6"


def _parse_json(text: str) -> dict:
    """Strip markdown fences then parse JSON."""
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        # Remove opening fence (```json or ```) and closing fence (```)
        start = 1
        end = len(lines)
        if lines[-1].strip() == "```":
            end = -1
        text = "\n".join(lines[start:end])
    return json.loads(text.strip())


async def edit_content(
    raw_content: list[dict],
    finance_data: dict,
    config: Config,
) -> dict:
    """Curate, deduplicate, score and translate raw content into a newspaper edition.

    Args:
        raw_content: List of raw articles/items from fetchers.
        finance_data: Finance data dict (used for context to avoid duplication).
        config: Application configuration.

    Returns:
        Parsed newspaper edition dict with must_reads, sections, and edition_note.

    Raises:
        RuntimeError: If all retry attempts fail.
    """
    pages = config.newspaper.pages
    language = config.newspaper.language

    system = SYSTEM_PROMPT.format(
        pages=pages,
        language=language,
    )

    user_message = json.dumps(
        {"raw_content": raw_content, "finance_data": finance_data},
        ensure_ascii=False,
    )

    client = anthropic.Anthropic()
    messages: list[dict] = [{"role": "user", "content": user_message}]

    for attempt in range(1, MAX_RETRIES + 1):
        logger.info("Editor API call attempt %d/%d", attempt, MAX_RETRIES)
        try:
            response = client.messages.create(
                model=EDITOR_MODEL,
                max_tokens=8192,
                system=system,
                messages=messages,
            )
            text = response.content[0].text
            return _parse_json(text)
        except json.JSONDecodeError:
            logger.warning("Invalid JSON on attempt %d, retrying", attempt)
            messages = [
                {"role": "user", "content": user_message},
                {"role": "assistant", "content": text},
                {
                    "role": "user",
                    "content": "Your response was not valid JSON. "
                    "Please respond with valid JSON only, no markdown fences, no preamble.",
                },
            ]
        except anthropic.APIError as exc:
            logger.warning("API error on attempt %d: %s", attempt, exc)
            if attempt == MAX_RETRIES:
                raise RuntimeError(
                    f"Editor failed after {MAX_RETRIES} retries: {exc}"
                ) from exc

    raise RuntimeError(f"Editor failed after {MAX_RETRIES} retries: invalid JSON")


CONDENSE_PROMPT = """\
You are the copy editor of a private daily newspaper. The edition below \
renders on {pages_now} A4 pages but must fit on {max_pages} pages \
(one sheet printed recto-verso). Shorten the text by about {reduction}% \
so that it fits.

RULES:
- Keep EVERY article: the same must_reads and the same articles. \
  Never drop an item.
- Keep every headline exactly as it is.
- Shorten summaries and decks; keep the key facts and names.
- Every article keeps a non-empty deck and a non-empty summary, \
  including articles moved to "Brèves".
- Keep source_type, source_handle and score unchanged.
- Keep every figure exactly as in the original article. Never write a \
  number that is not in the article.
- You may move the lowest-scored articles of a section to "Brèves".
- Never add information that is not already in the text.
- Keep the same language ({language}).
- Shorten edition_note to 2 sentences at most, with no new figure.

Respond with valid JSON only, no markdown fences, no preamble, with \
exactly these keys: "must_reads", "sections", "edition_note" \
(same structure as the input).
"""


MUST_READS = "must_reads"
BREVES = "Brèves"
_TEXT_FIELDS = ("headline", "deck", "summary")
_SOURCE_FIELDS = ("source_type", "source_handle")
_SPACES = " \u00a0\u202f\u2009"  # space, no-break space, narrow no-break space, thin space
_NUMBER_RE = re.compile(
    rf"\d{{1,3}}(?:[{_SPACES}]\d{{3}})+(?:[.,]\d+)?"  # 1 234 567,89
    r"|\d+(?:[.,]\d+)*"  # 1234, 3,5, 1,234.5
)


def _text(item: dict, key: str) -> str:
    """Return a text field of an article, or "" if it is missing or not text."""
    value = item.get(key)
    return value.strip() if isinstance(value, str) else ""


def _number_values(token: str) -> set[Decimal | str]:
    """Return every value a number can mean, written French or English style.

    "1 234,5", "1234.5" and "1,234.5" all mean 1234.5. "1,234" may mean 1234
    (English) or 1.234 (French), so both values are returned. A token that is
    not a valid number in either style (e.g. "2.3.4") is returned as is.
    """
    compact = re.sub(f"[{_SPACES}]", "", token)
    values: set[Decimal | str] = set()
    for thousands, decimal_sep in ((",", "."), (".", ",")):
        integer, _, fraction = compact.partition(decimal_sep)
        if decimal_sep in fraction or thousands in fraction:
            continue
        groups = integer.split(thousands)
        if len(groups) > 1 and (
            not 1 <= len(groups[0]) <= 3 or any(len(g) != 3 for g in groups[1:])
        ):
            continue
        values.add(Decimal("".join(groups) + (f".{fraction}" if fraction else "")))
    return values or {compact}


def _number_tokens(text: str) -> list[tuple[str, list[str]]]:
    """Return each number of a text with its space-separated parts."""
    return [
        (match.group(), re.split(f"[{_SPACES}]", match.group()))
        for match in _NUMBER_RE.finditer(text)
    ]


def _known_numbers(text: str) -> set[Decimal | str]:
    """Return every value the numbers of a text can mean.

    The parts of a space-separated number are included too, in case two
    neighbouring numbers ("en 2024 150 sites") were read as one.
    """
    known: set[Decimal | str] = set()
    for token, parts in _number_tokens(text):
        known |= _number_values(token)
        for part in parts:
            known |= _number_values(part)
    return known


def _unknown_numbers(text: str, known: set[Decimal | str]) -> list[str]:
    """Return the numbers of `text` that do not appear among `known`."""
    unknown = []
    for token, parts in _number_tokens(text):
        if _number_values(token) & known:
            continue
        if len(parts) > 1 and all(_number_values(part) & known for part in parts):
            continue
        unknown.append(token)
    return unknown


def _article_text(item: dict) -> str:
    return " ".join(_text(item, key) for key in _TEXT_FIELDS)


def _original_articles(edition: dict) -> list[tuple[str, dict]]:
    """List the (section, article) pairs of an edition, must-reads first.

    Items that are not JSON objects are skipped.
    """
    articles: list[tuple[str, dict]] = []
    must_reads = edition.get(MUST_READS)
    if isinstance(must_reads, list):
        articles.extend((MUST_READS, item) for item in must_reads if isinstance(item, dict))
    sections = edition.get("sections")
    if isinstance(sections, dict):
        for name, items in sections.items():
            if isinstance(items, list):
                articles.extend((name, item) for item in items if isinstance(item, dict))
    return articles


def _article_problem(
    original_section: str, original: dict, section: str, condensed: dict
) -> str | None:
    """Return why a condensed article does not faithfully match its original."""
    for key in _TEXT_FIELDS:
        value = condensed.get(key)
        if value is not None and not isinstance(value, str):
            return f"{key} is not text"
    for key in ("deck", "summary"):
        if _text(original, key) and not _text(condensed, key):
            return f"{key} is missing"
    if section == BREVES and original_section != BREVES and not _text(condensed, "deck"):
        return "moved to Brèves without a deck"
    for key in _SOURCE_FIELDS:
        if condensed.get(key) != original.get(key):
            return f"{key} changed"
    unknown = _unknown_numbers(_article_text(condensed), _known_numbers(_article_text(original)))
    if unknown:
        return f"number {unknown[0]!r} is not in the original article"
    return None


def _condense_rejection(before: dict, after: Any) -> str | None:
    """Return why a condensed edition must be rejected, or None if it is faithful.

    The condensed edition must keep the same must-reads in the same order and
    the same articles (moves between sections are allowed). Each article,
    matched to its original by headline, must keep its deck, summary and
    source, and must not contain a number that is not in the original article.
    The edition note must not contain a number that is not in the edition.
    """
    if not isinstance(after, dict):
        return "the answer is not a JSON object"
    must_reads = after.get(MUST_READS)
    sections = after.get("sections")
    if not isinstance(must_reads, list) or not isinstance(sections, dict):
        return "must_reads or sections is malformed"
    if not all(isinstance(items, list) for items in sections.values()):
        return "a section is not a list"
    condensed = [(MUST_READS, item) for item in must_reads] + [
        (name, item) for name, items in sections.items() for item in items
    ]
    if not all(isinstance(item, dict) for _, item in condensed):
        return "an article is not a JSON object"

    originals = _original_articles(before)
    before_must = [_text(item, "headline") for section, item in originals if section == MUST_READS]
    if before_must != [_text(item, "headline") for item in must_reads]:
        return "the must-reads were changed"
    if Counter(_text(item, "headline") for _, item in originals) != Counter(
        _text(item, "headline") for _, item in condensed
    ):
        return "articles were dropped, added or renamed"

    pool: dict[str, list[tuple[str, dict]]] = defaultdict(list)
    for section, item in originals:
        pool[_text(item, "headline")].append((section, item))
    for section, item in condensed:
        headline = _text(item, "headline")
        candidates = pool[headline]
        problems = [_article_problem(s, original, section, item) for s, original in candidates]
        if None not in problems:
            return f"{headline!r}: {problems[0]}"
        candidates.pop(problems.index(None))

    note = after.get("edition_note")
    if note is not None:
        if not isinstance(note, str):
            return "edition_note is not text"
        known = _known_numbers(
            " ".join(_article_text(item) for _, item in originals)
            + " "
            + (before.get("edition_note") if isinstance(before.get("edition_note"), str) else "")
        )
        unknown = _unknown_numbers(note, known)
        if unknown:
            return f"edition_note: number {unknown[0]!r} is not in the edition"
    return None


def _same_articles(before: dict, after: Any) -> bool:
    """Return True if `after` faithfully keeps every article of `before`."""
    return _condense_rejection(before, after) is None


async def condense_content(
    editor_output: dict,
    pages_now: int,
    config: Config,
    reduction: int = 20,
) -> dict | None:
    """Ask the editor to shorten an edition that overflows, keeping every article.

    Args:
        editor_output: Edition currently too long.
        pages_now: Number of pages the edition currently renders on.
        config: Application configuration.
        reduction: Target text reduction, in percent.

    Returns:
        The condensed edition (other keys such as on_this_day are kept as is),
        or None if the editor failed or its answer was not faithful to the
        original (see _condense_rejection).
    """
    system = CONDENSE_PROMPT.format(
        pages_now=pages_now,
        max_pages=config.newspaper.pages,
        reduction=reduction,
        language=config.newspaper.language,
    )
    payload = {
        "must_reads": editor_output.get("must_reads", []),
        "sections": editor_output.get("sections", {}),
        "edition_note": editor_output.get("edition_note", ""),
    }
    user_message = json.dumps(payload, ensure_ascii=False)
    client = anthropic.Anthropic()

    for attempt in range(1, CONDENSE_RETRIES + 1):
        logger.info("Condense API call attempt %d/%d (-%d%%)", attempt, CONDENSE_RETRIES, reduction)
        try:
            response = client.messages.create(
                model=EDITOR_MODEL,
                max_tokens=8192,
                system=system,
                messages=[{"role": "user", "content": user_message}],
            )
            condensed = _parse_json(response.content[0].text)
        except json.JSONDecodeError:
            logger.warning("Condense: invalid JSON on attempt %d", attempt)
            continue
        except anthropic.APIError as exc:
            logger.warning("Condense: API error on attempt %d: %s", attempt, exc)
            continue

        rejection = _condense_rejection(editor_output, condensed)
        if rejection:
            logger.warning("Condense: answer rejected on attempt %d (%s)", attempt, rejection)
            continue

        return {
            **editor_output,
            "must_reads": condensed["must_reads"],
            "sections": condensed["sections"],
            "edition_note": condensed["edition_note"]
            if isinstance(condensed.get("edition_note"), str)
            else editor_output.get("edition_note", ""),
        }

    return None
