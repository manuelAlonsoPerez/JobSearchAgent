"""Parse the open-application company list into JSON (C1).

The markdown in ``src/docs/Open-applications-companies.md`` stays the source.
This module does not choose a work profile and does not fetch company sites.
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any

from ..config import PROJECT_DIR, SRC_DIR


DEFAULT_MARKDOWN = SRC_DIR / "docs" / "Open-applications-companies.md"
DEFAULT_JSON = SRC_DIR / "docs" / "open-applications-companies.json"

_COMPANY = re.compile(r"^\*\*(?P<name>[^*]+)\*\*\s*(?P<body>.+)$")
_URL = re.compile(r"^https?://\S+$")
_SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?])\s+(?=[A-ZÆØÅ])")
_ALREADY_PREPARED = re.compile(
    r"already (?:drafted|written|sent)|already has a letter",
    re.IGNORECASE,
)
_SAY_YOU_BUILD = re.compile(
    r"should say (?:that )?you build",
    re.IGNORECASE,
)
_FORMER_EMPLOYER = re.compile(
    r"you worked there|would be a return",
    re.IGNORECASE,
)
_NOT_A_JOB_THERE = re.compile(r"not a job at", re.IGNORECASE)


def slugify(name: str) -> str:
    """Stable id: ``NoA Ignite`` → ``noa-ignite``, ``Kahoot!`` → ``kahoot``."""

    folded = unicodedata.normalize("NFKD", name)
    ascii_name = "".join(
        character
        for character in folded
        if not unicodedata.combining(character)
    )
    return re.sub(r"[^a-z0-9]+", "-", ascii_name.casefold()).strip("-")


def parse_open_applications(
    markdown: str,
    *,
    source: str = "src/docs/Open-applications-companies.md",
) -> dict[str, Any]:
    """Turn the company markdown into sections, notes, and company records."""

    title, preamble, sections, companies = _walk_blocks(_blocks(markdown))
    _apply_flags(companies, sections)
    _require_unique_ids(companies)
    return {
        "source": source,
        "title": title,
        "preamble": preamble,
        "sections": sections,
        "companies": companies,
    }


def write_open_applications_json(
    markdown_path: Path | None = None,
    json_path: Path | None = None,
) -> Path:
    """Regenerate the JSON file from the markdown source."""

    markdown_file = markdown_path or DEFAULT_MARKDOWN
    destination = json_path or DEFAULT_JSON
    document = parse_open_applications(
        markdown_file.read_text(encoding="utf-8"),
        source=_source_label(markdown_file),
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(document, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return destination


def _source_label(path: Path) -> str:
    resolved = path.resolve()
    try:
        return resolved.relative_to(PROJECT_DIR).as_posix()
    except ValueError:
        return resolved.as_posix()


def _blocks(markdown: str) -> list[tuple[str, str]]:
    """Split markdown into headings, prose paragraphs, and bare URLs."""

    blocks: list[tuple[str, str]] = []
    paragraph: list[str] = []

    def flush() -> None:
        text_lines = [line.strip() for line in paragraph if line.strip()]
        paragraph.clear()
        if not text_lines:
            return
        if len(text_lines) == 1 and _URL.match(text_lines[0]):
            blocks.append(("url", text_lines[0]))
            return
        if _URL.match(text_lines[-1]) and len(text_lines) > 1:
            blocks.append(("p", " ".join(text_lines[:-1])))
            blocks.append(("url", text_lines[-1]))
            return
        blocks.append(("p", " ".join(text_lines)))

    for line in markdown.replace("\r\n", "\n").split("\n"):
        if line.startswith("## "):
            flush()
            blocks.append(("h2", line[3:].strip()))
        elif line.startswith("# "):
            flush()
            blocks.append(("h1", line[2:].strip()))
        elif not line.strip():
            flush()
        else:
            paragraph.append(line)
    flush()
    return blocks


def _walk_blocks(
    blocks: list[tuple[str, str]],
) -> tuple[str, list[str], list[dict[str, Any]], list[dict[str, Any]]]:
    title = ""
    preamble: list[str] = []
    sections: list[dict[str, Any]] = []
    companies: list[dict[str, Any]] = []
    pending: str | None = None

    def current_notes() -> list[str]:
        if sections:
            return sections[-1]["notes"]
        return preamble

    def take_pending_as_note() -> None:
        nonlocal pending
        if pending is not None:
            current_notes().append(pending)
            pending = None

    for kind, text in blocks:
        if kind == "h1":
            take_pending_as_note()
            title = text
            continue
        if kind == "h2":
            take_pending_as_note()
            sections.append({"id": slugify(text), "title": text, "notes": []})
            continue
        if kind == "url":
            company = _company_from_paragraph(pending or "", text)
            pending = None
            if company is None:
                current_notes().append(text)
                continue
            company["section"] = sections[-1]["title"] if sections else ""
            companies.append(company)
            continue
        take_pending_as_note()
        if _COMPANY.match(text):
            pending = text
        else:
            current_notes().append(text)
    take_pending_as_note()
    return title, preamble, sections, companies


def _company_from_paragraph(paragraph: str, url: str) -> dict[str, Any] | None:
    match = _COMPANY.match(paragraph.strip())
    if match is None or not _URL.match(url):
        return None
    name = match.group("name").strip()
    sentences = _sentences(match.group("body"))
    summary = sentences[0] if sentences else ""
    return {
        "id": slugify(name),
        "name": name,
        "url": url,
        "section": "",
        "summary": summary,
        "notes": sentences[1:],
        "already_prepared": False,
        "say_you_build": False,
        "former_employer": False,
    }


def _sentences(text: str) -> list[str]:
    cleaned = " ".join(text.split())
    if not cleaned:
        return []
    return [
        sentence.strip()
        for sentence in _SENTENCE_BOUNDARY.split(cleaned)
        if sentence.strip()
    ]


def _apply_flags(
    companies: list[dict[str, Any]],
    sections: list[dict[str, Any]],
) -> None:
    notes_by_title = {section["title"]: section["notes"] for section in sections}
    for company in companies:
        section_notes = notes_by_title.get(company["section"], [])
        company_text = " ".join([company["summary"], *company["notes"]])
        context = " ".join([company_text, *section_notes])
        company["already_prepared"] = bool(_ALREADY_PREPARED.search(company_text))
        company["say_you_build"] = bool(_SAY_YOU_BUILD.search(context))
        company["former_employer"] = _is_former_employer(company_text)


def _is_former_employer(text: str) -> bool:
    if _NOT_A_JOB_THERE.search(text):
        return False
    return bool(_FORMER_EMPLOYER.search(text))


def _require_unique_ids(companies: list[dict[str, Any]]) -> None:
    seen: dict[str, str] = {}
    for company in companies:
        previous = seen.get(company["id"])
        if previous is not None:
            raise ValueError(
                f"Duplicate company id {company['id']!r} for "
                f"{previous!r} and {company['name']!r}"
            )
        seen[company["id"]] = company["name"]


def main() -> None:
    destination = write_open_applications_json()
    document = json.loads(destination.read_text(encoding="utf-8"))
    print(f"{destination} ({len(document['companies'])} companies)")


if __name__ == "__main__":
    main()
