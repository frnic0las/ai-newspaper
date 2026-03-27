"""AI Editor agent — curation, deduplication, translation for The Morning Proof."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

import anthropic

from agents.config import Config

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """\
You are the editor-in-chief of "The Morning Proof", a private daily \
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
4. VOLUME: the final newspaper must fill between 1.5 and {pages} A4 pages \
   when printed. For {pages}=2, select 12-15 articles minimum. \
   Prefer longer summaries (6-8 sentences) for must-reads and lead articles. \
   Short articles (Brèves) should be 3-4 sentences minimum. \
   Never truncate content to fit — expand summaries if needed to fill pages.
4b. EMAIL NEWSLETTERS: \
   Email items contain newsletter content. For each distinct \
   article or section in the email: \
   - Extract it as a SEPARATE item \
   - Use the original title as the headline (do not rephrase it) \
   - Write a faithful summary using ONLY information from the source \
     text. Do not add external context or information. \
   - Remove only: personal greetings, sponsor sections, \
     and raw price tables \
   - Include ALL articles regardless of score (override minimum 6)
5. FINANCE: never include content that duplicates what the finance
   section already shows (prices, % changes).
6. LANGUAGE: write everything in {language}. Translate source content
   naturally — not literally. Use the tone of a quality newspaper.
7. HIERARCHY: select exactly 3 must-read articles (highest scores).
   Remaining articles go into sections.
8. SECTIONS: group remaining articles into these sections
   (only include a section if it has content):
   - Tech & IA
   - Finance & Macro
   - Long Reads
   - Brèves (short items, max 3 sentences each)
9. For each article write:
   - A compelling headline in {language}
   - A deck (1 sentence subtitle) in {language}
   - A summary of 3-8 sentences in {language} with journalistic angle
   - source_type badge (bluesky/x/substack/email)
   - source_handle or feed_name
10. HISTORICAL EVENTS ("Mémoires du passé"): generate exactly 3 significant \
   historical events that occurred on today's date ({today_date}) within the \
   last 100 years. Use ONLY real, verified historical facts. \
   Return them in this EXACT order in the on_this_day array:
   - on_this_day[0]: scope "country" — The first event MUST have taken place \
     in {country}. If no major event occurred in {country} on this date, \
     pick a lesser-known but real event.
   - on_this_day[1]: scope "continent" — The second event MUST have taken \
     place in {continent} (excluding {country}).
   - on_this_day[2]: scope "world" — The third event MUST be from outside \
     {continent}.
   Each event must include the year, a short headline, a 1-2 sentence \
   description, and a scope value that is exactly one of: "country", \
   "continent", "world" — one of each, no duplicates.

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
  "on_this_day": [
    {{
      "year": 1969,
      "headline": "string",
      "description": "string",
      "scope": "country|continent|world"
    }}
  ],
  "edition_note": "string"
}}
"""

MAX_RETRIES = 3
_REQUIRED_SCOPES = {"country", "continent", "world"}


class _InvalidScopesError(Exception):
    """Raised when on_this_day scopes are not exactly {country, continent, world}."""


def _validate_on_this_day(data: dict) -> None:
    """Validate that on_this_day contains exactly 3 events with correct scopes."""
    events = data.get("on_this_day", [])
    if len(events) != 3:
        raise _InvalidScopesError(
            f"Expected 3 on_this_day events, got {len(events)}"
        )
    scopes = {e.get("scope") for e in events}
    if scopes != _REQUIRED_SCOPES:
        raise _InvalidScopesError(
            f"Expected scopes {_REQUIRED_SCOPES}, got {scopes}"
        )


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
    country = config.newspaper.history.country
    continent = config.newspaper.history.continent
    today_date = datetime.now(timezone.utc).strftime("%d %B")

    system = SYSTEM_PROMPT.format(
        pages=pages,
        language=language,
        today_date=today_date,
        country=country,
        continent=continent,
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
                model="claude-sonnet-4-6",
                max_tokens=8192,
                system=system,
                messages=messages,
            )
            text = response.content[0].text
            parsed = _parse_json(text)
            _validate_on_this_day(parsed)
            return parsed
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
        except _InvalidScopesError as exc:
            logger.warning("Invalid on_this_day scopes on attempt %d: %s", attempt, exc)
            messages = [
                {"role": "user", "content": user_message},
                {"role": "assistant", "content": text},
                {
                    "role": "user",
                    "content": "The on_this_day array has incorrect scopes. "
                    "You MUST return exactly 3 events with scopes "
                    '"country", "continent", "world" — one of each, no duplicates. '
                    "Please fix and respond with valid JSON only.",
                },
            ]
        except anthropic.APIError as exc:
            logger.warning("API error on attempt %d: %s", attempt, exc)
            if attempt == MAX_RETRIES:
                raise RuntimeError(
                    f"Editor failed after {MAX_RETRIES} retries: {exc}"
                ) from exc

    raise RuntimeError(
        f"Editor failed after {MAX_RETRIES} retries: invalid JSON or scopes"
    )
