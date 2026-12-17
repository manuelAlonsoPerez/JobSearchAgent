"""Cover letters for the apply graph, and standalone open-application letters.

``write_cover_letter`` stays a pending artifact for Easy Apply. The standalone
runner reads the companies JSON, chooses one work profile per company, and
writes an A4 PDF with the local Ollama writer:

    PYTHONPATH=src python -m jobsearchagent.cover_letters --company laminar
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from ..models import Artifact, JobState
from ..utils.profile import load_profile, load_work_profiles
from .open_applications import DEFAULT_JSON


ChatFn = Callable[..., str]
ChoiceFn = Callable[[str, Mapping[str, str]], tuple[str, float]]
OutputFn = Callable[[str], None]
RenderFn = Callable[..., Path]

OPEN_APPLICATION_PROFILES = (
    "frontend-developer",
    "fullstack-developer",
    "servicenow-developer",
    "ai-developer",
)

_CV_LIMIT = 4_000
_UNSAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_NEGATION = re.compile(
    r"\b(not|no|never|without|haven't|hasn't|don't|doesn't|"
    r"unfinished|incomplete)\b",
    re.IGNORECASE,
)
_YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
_YEAR_RANGE = re.compile(
    r"\b((?:19|20)\d{2})\s*[-–]\s*((?:19|20)\d{2})\b"
)
_CEFR = re.compile(r"\b(?:A1|A2|B1|B2|C1|C2)\b")
_TOEFL_SCORE = re.compile(r"\bTOEFL\b[^.\n]{0,30}\d", re.IGNORECASE)
_MASTER = re.compile(r"\b(master'?s|msc|m\.sc)\b", re.IGNORECASE)
_PHD = re.compile(r"\bph\.?d\.?\b", re.IGNORECASE)
_FENCE = re.compile(r"^```(?:text|markdown|md)?\s*|\s*```$", re.IGNORECASE)
_APPLIED_AI = re.compile(
    r"\bagents?\b|\bagentic\b|\brag\b|\bllms?\b|\blanguage models?\b|"
    r"\bvoice models?\b|\bgenerative\b|\bcopilot\b",
    re.IGNORECASE,
)
_FULLSTACK = re.compile(r"\bfull[\s-]?stack\b", re.IGNORECASE)
_FRONTEND = re.compile(r"\bfront[\s-]?end\b|\breact\b", re.IGNORECASE)
_SERVICENOW = re.compile(r"\bservicenow\b", re.IGNORECASE)
_SERVICENOW_DISMISSED = re.compile(
    r"servicenow delivery|not a job at|not on this list|not that ad|already judged",
    re.IGNORECASE,
)
_FRONTEND_BLOCK = re.compile(
    r"\b(backend|java|cloud|data|systems?|platform|python|node)\b|\.net\b",
    re.IGNORECASE,
)
_NEVER_CLAIMED = (
    "model training",
    "fine-tuning",
    "fine tuning",
    "embeddings",
    "reranking",
)
_ACRONYM = re.compile(r"\(([A-Z]{2,})\)")


def write_cover_letter(state: JobState) -> Artifact:
    """Return the existing cover-letter artifact, or an empty pending one."""

    existing = (state.get("artifacts") or {}).get("cover_letter")
    if isinstance(existing, Artifact) and (existing.path or existing.content):
        return existing
    if isinstance(existing, dict) and (existing.get("path") or existing.get("content")):
        return Artifact.model_validate(existing)
    return Artifact(type="cover_letter", status="pending")


@dataclass(frozen=True)
class ProfileMatch:
    company_id: str
    profile_id: str
    profile_reason: str
    source: str


def load_companies_document(path: Path) -> dict[str, Any]:
    """Load the C1 companies JSON. Does not re-parse the markdown."""

    source = Path(path).expanduser()
    if not source.is_file():
        raise FileNotFoundError(f"Companies JSON not found: {source}")
    document = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(document, dict) or not isinstance(document.get("companies"), list):
        raise ValueError(f"{source} has no companies list")
    return document


def select_companies(
    document: Mapping[str, Any],
    company_id: str | None,
) -> list[dict[str, Any]]:
    """Return every company, or the one id requested."""

    companies = document.get("companies")
    if not isinstance(companies, list) or not companies:
        raise ValueError("Companies JSON has no companies")
    if company_id is None:
        return [dict(company) for company in companies]
    known = [str(company.get("id")) for company in companies]
    for company in companies:
        if company.get("id") == company_id:
            return [dict(company)]
    raise ValueError(
        f"Unknown company {company_id!r}. Known ids: {', '.join(known)}"
    )


def letter_filename(company_name: str) -> str:
    """``Open application - {Company}.pdf`` with path characters removed."""

    cleaned = _UNSAFE.sub(" ", company_name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    return f"Open application - {cleaned or 'Company'}.pdf"


def letter_path(output_dir: Path, company_name: str) -> Path:
    return Path(output_dir).expanduser().resolve() / letter_filename(company_name)


def choose_profile(
    company: Mapping[str, Any],
    section_notes: Sequence[str] | None = None,
    *,
    profile_id: str | None = None,
    choice_fn: ChoiceFn | None = None,
    jev: Any | None = None,
    config: Mapping[str, Any] | None = None,
) -> ProfileMatch:
    """Pick one existing profile. A single clear signal skips JEV."""

    loaded = dict(config) if config is not None else load_work_profiles()
    profiles = loaded.get("work_profiles")
    if not isinstance(profiles, Mapping):
        raise ValueError("work_profiles.yaml has no work_profiles")
    own_text = _company_text(company)
    if profile_id:
        selected = profile_id
        source = "override"
        _require_profile(profiles, selected)
    else:
        signals = _core_signals(own_text)
        if len(signals) == 1:
            selected = next(iter(signals))
            source = "company_note"
            _require_profile(profiles, selected)
        else:
            brief = _choice_brief(company, section_notes or [])
            selected = _ask_choice(
                brief,
                profiles,
                choice_fn=choice_fn,
                jev=jev,
            )
            source = "jev"
    profile = profiles[selected]
    if not isinstance(profile, Mapping):
        raise ValueError(f"Profile {selected!r} is not a mapping")
    return ProfileMatch(
        company_id=str(company.get("id") or ""),
        profile_id=str(selected),
        profile_reason=build_profile_reason(profile, own_text),
        source=source,
    )


def build_profile_reason(profile: Mapping[str, Any], company_text: str) -> str:
    """One sentence from this profile only, plus skills the company note names."""

    summary = " ".join(str(profile.get("summary") or "").split())
    first = summary.split(". ")[0].strip()
    if first and not first.endswith("."):
        first += "."
    overlaps: list[str] = []
    for skill in profile.get("skills") or []:
        if not isinstance(skill, Mapping) or not _skill_mentioned(skill, company_text):
            continue
        name = str(skill.get("name") or "").strip()
        if not name:
            continue
        years = skill.get("years")
        level = skill.get("level")
        detail = name
        if isinstance(years, int):
            unit = "year" if years == 1 else "years"
            detail += f" ({years} {unit}"
            if level:
                detail += f", {level}"
            detail += ")"
        overlaps.append(detail)
        if len(overlaps) == 4:
            break
    if overlaps:
        return f"{first} Overlap with this company: {', '.join(overlaps)}."
    return first or str(profile.get("title") or "")


def letter_fact_errors(
    letter: str,
    *,
    company: Mapping[str, Any],
    profile_id: str,
    profile: Mapping[str, Any],
    shared: Mapping[str, Any],
    profiles: Mapping[str, Mapping[str, Any]],
) -> list[str]:
    """Return grounding errors. An empty list means the letter may be saved."""

    errors: list[str] = []
    text = letter.strip()
    company_name = str(company.get("name") or "")
    if not text:
        return ["Letter was empty"]
    if company_name and not _phrase_in(text, company_name):
        errors.append(f"Letter does not mention {company_name}")

    banned = [str(item).strip() for item in (profile.get("not_claimed") or [])]
    banned = [item for item in banned if item]
    for phrase in _NEVER_CLAIMED:
        if phrase.casefold() not in {item.casefold() for item in banned}:
            banned.append(phrase)
    for phrase in banned:
        if _claims(text, phrase):
            errors.append(f"Claims {phrase!r}, which this profile does not possess")

    if _claims_degree(text, _MASTER):
        errors.append("States a completed master's degree")
    if _claims_degree(text, _PHD):
        errors.append("Claims a PhD")
    if _CEFR.search(text) or _TOEFL_SCORE.search(text):
        errors.append("States a CEFR grade or a TOEFL score")

    allowed_years = _years_in(
        "\n".join(
            [
                _mapping_text(profile),
                _mapping_text(shared),
                _company_text(company),
            ]
        )
    )
    for year in _YEAR.findall(text):
        if year not in allowed_years:
            errors.append(
                f"Mentions year {year}, which is not on the profile or the company note"
            )

    corpus = _profile_corpus(profile)
    company_allow = company_name
    for phrase in _foreign_phrases(profile_id, profiles, corpus):
        if company_allow and (
            _phrase_in(company_allow, phrase) or _phrase_in(phrase, company_allow)
        ):
            continue
        if _claims(text, phrase):
            errors.append(f"Uses {phrase!r}, which is not on the {profile_id} profile")
    return _unique(errors)


def write_open_application(
    company: Mapping[str, Any],
    match: ProfileMatch,
    *,
    section_notes: Sequence[str] = (),
    preamble: Sequence[str] = (),
    chat_fn: ChatFn | None = None,
    cv_text: str | None = None,
    max_attempts: int | None = None,
    output_fn: OutputFn | None = None,
    config: Mapping[str, Any] | None = None,
) -> str:
    """Ask the local writer for one letter and retry until the fact-check passes."""

    loaded = dict(config) if config is not None else load_work_profiles()
    profiles = loaded.get("work_profiles") or {}
    context = load_profile(match.profile_id, loaded)
    profile = context["profile"]
    shared = context["shared"]
    if not isinstance(profile, Mapping) or not isinstance(shared, Mapping):
        raise ValueError(f"Profile {match.profile_id!r} is incomplete")
    source_cv = cv_text if cv_text is not None else _cv_text(match.profile_id)
    attempts = _attempt_cap(max_attempts)
    generate = chat_fn or _ollama_chat
    foreign = _foreign_phrases(
        match.profile_id,
        profiles,
        _profile_corpus(profile),
    )
    last_errors = ["No letter produced"]
    previous = ""

    for attempt in range(1, attempts + 1):
        if output_fn is not None:
            output_fn(
                f"Writing {company.get('name')} "
                f"(attempt {attempt}/{attempts})"
            )
            if chat_fn is None and attempt == 1:
                output_fn(
                    "Calling Ollama. A cold load of the writer model on CPU "
                    "can take several minutes."
                )
        messages = _letter_messages(
            company,
            match,
            profile,
            shared,
            profiles=profiles,
            section_notes=section_notes,
            preamble=preamble,
            cv_text=source_cv,
            previous=previous,
            errors=last_errors if previous else [],
        )
        try:
            raw = generate(messages, model="writer")
        except Exception as exc:
            if exc.__class__.__name__ == "TimeoutException":
                raise RuntimeError(
                    "Ollama writer timed out. Set WRITER_TIMEOUT_SECONDS in .env and retry."
                ) from exc
            raise
        letter = _clean_letter(raw)
        last_errors = letter_fact_errors(
            letter,
            company=company,
            profile_id=match.profile_id,
            profile=profile,
            shared=shared,
            profiles=profiles,
        )
        if last_errors:
            repaired = _drop_foreign_sentences(letter, foreign)
            company_name = str(company.get("name") or "")
            if repaired != letter and _letter_is_usable(repaired, company_name):
                repaired_errors = letter_fact_errors(
                    repaired,
                    company=company,
                    profile_id=match.profile_id,
                    profile=profile,
                    shared=shared,
                    profiles=profiles,
                )
                if not repaired_errors:
                    if output_fn is not None:
                        output_fn(
                            "Removed sentences that named a tool from another profile."
                        )
                    return repaired
        if not last_errors:
            return letter
        previous = letter[:1_500]
        if output_fn is not None:
            output_fn("Letter failed fact-check:")
            for error in last_errors[:8]:
                output_fn(f"  - {error}")
            output_fn("Retrying.")

    raise RuntimeError(
        "Could not produce a fact-checked letter after "
        f"{attempts} attempts: " + "; ".join(last_errors)
    )


def run_open_applications(
    *,
    companies_path: Path | None = None,
    document: Mapping[str, Any] | None = None,
    output_dir: Path | None = None,
    company_id: str | None = None,
    profile_id: str | None = None,
    chat_fn: ChatFn | None = None,
    choice_fn: ChoiceFn | None = None,
    render_fn: RenderFn | None = None,
    cv_text_fn: Callable[[str], str] | None = None,
    output_fn: OutputFn | None = None,
    max_attempts: int | None = None,
    config: Mapping[str, Any] | None = None,
) -> int:
    """Write one PDF per selected company. Return how many companies failed."""

    emit = output_fn or _print
    loaded = dict(config) if config is not None else load_work_profiles()
    if profile_id:
        load_profile(profile_id, loaded)
    source = document if document is not None else load_companies_document(
        companies_path or DEFAULT_JSON
    )
    selected = select_companies(source, company_id)
    destination_dir = Path(output_dir).expanduser() if output_dir else DEFAULT_JSON.parent
    destination_dir.mkdir(parents=True, exist_ok=True)
    matches_file = destination_dir / "open-applications-profile-matches.json"
    stored = {} if company_id is None else _read_matches(matches_file)
    cv_cache: dict[str, str] = {}
    failures = 0

    for index, company in enumerate(selected, 1):
        name = str(company.get("name") or company.get("id"))
        emit(f"[{index}/{len(selected)}] {name}")
        notes = _section_notes(source, company)
        try:
            match = choose_profile(
                company,
                notes,
                profile_id=profile_id,
                choice_fn=choice_fn,
                config=loaded,
            )
            emit(f"{company.get('id')} → {match.profile_id}")
            _write_match(matches_file, stored, match)
            text = write_open_application(
                company,
                match,
                section_notes=notes,
                preamble=_preamble(source),
                chat_fn=chat_fn,
                cv_text=_cached_cv(match.profile_id, cv_cache, cv_text_fn),
                max_attempts=max_attempts,
                output_fn=emit,
                config=loaded,
            )
            path = letter_path(destination_dir, name)
            replaced = path.is_file()
            _render_letter(text, path, f"Open application — {name}", render_fn)
            suffix = " replaced" if replaced else ""
            emit(f"{path}{suffix}")
        except Exception as exc:
            failures += 1
            emit(f"{company.get('id')}: {exc}")
    return failures


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Write open-application cover letters with the local Ollama writer. "
            "Does not apply and does not submit."
        )
    )
    parser.add_argument(
        "--companies",
        type=Path,
        default=DEFAULT_JSON,
        help="Companies JSON from C1. Default: src/docs/open-applications-companies.json",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Directory for the PDFs. Default: src/docs",
    )
    parser.add_argument(
        "--company",
        help="One company id from the JSON. Default: every company, in file order.",
    )
    parser.add_argument(
        "--profile",
        help=(
            "Force one work-profile id for this run. "
            "Default: choose per company. Available: "
            + ", ".join(OPEN_APPLICATION_PROFILES)
        ),
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        failures = run_open_applications(
            companies_path=args.companies,
            output_dir=args.output,
            company_id=args.company,
            profile_id=args.profile,
        )
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 1 if failures else 0


def _company_text(company: Mapping[str, Any]) -> str:
    parts = [
        str(company.get("name") or ""),
        str(company.get("summary") or ""),
        *[str(note) for note in company.get("notes") or []],
    ]
    return " ".join(part for part in parts if part)


def _choice_brief(company: Mapping[str, Any], section_notes: Sequence[str]) -> str:
    notes = "\n".join(str(note) for note in section_notes)
    return "\n".join(
        part
        for part in (
            f"Company: {company.get('name')}",
            f"Section: {company.get('section')}",
            _company_text(company),
            notes,
        )
        if part
    )


def _core_signals(text: str) -> set[str]:
    """Signals that name one profile's core work. Mixed notes return several."""

    signals: set[str] = set()
    if _SERVICENOW.search(text) and not _SERVICENOW_DISMISSED.search(text):
        signals.add("servicenow-developer")
    if _APPLIED_AI.search(text):
        signals.add("ai-developer")
    if _FULLSTACK.search(text):
        signals.add("fullstack-developer")
    elif (
        _FRONTEND.search(text)
        and "ai-developer" not in signals
        and "servicenow-developer" not in signals
        and not _FRONTEND_BLOCK.search(text)
    ):
        signals.add("frontend-developer")
    return signals


def _require_profile(profiles: Mapping[str, Any], profile_id: str) -> None:
    if profile_id not in profiles:
        known = ", ".join(sorted(str(key) for key in profiles))
        raise KeyError(f"Unknown profile {profile_id!r}; available: {known}")


def _ask_choice(
    brief: str,
    profiles: Mapping[str, Any],
    *,
    choice_fn: ChoiceFn | None,
    jev: Any | None,
) -> str:
    options = {
        profile_id: _option_text(profiles[profile_id])
        for profile_id in OPEN_APPLICATION_PROFILES
        if profile_id in profiles and isinstance(profiles[profile_id], Mapping)
    }
    if len(options) < 2:
        raise ValueError("At least two work profiles are required")
    if choice_fn is not None:
        selected, _confidence = choice_fn(brief, options)
    else:
        from ..jev import Jev

        client = jev or Jev()
        owns_client = jev is None
        try:
            selected, _confidence = client.choice(
                {
                    "company": brief,
                    "profiles": {
                        profile_id: _profile_evaluation(profiles[profile_id])
                        for profile_id in options
                    },
                },
                (
                    "Choose the one profile whose demonstrated work best matches "
                    "what this company needs. Use only facts on that profile. "
                    "A skill that is not on the profile is not possessed. "
                    "Prefer a partial honest match over a closer invented one."
                ),
                options,
            )
        finally:
            if owns_client:
                client.close()
    if selected not in options:
        raise ValueError(
            f"Unknown profile {selected!r}; available: {', '.join(options)}"
        )
    return str(selected)


def _option_text(profile: Mapping[str, Any]) -> str:
    summary = " ".join(str(profile.get("summary") or "").split())
    return summary[:400] or str(profile.get("title") or "")


def _profile_evaluation(profile: Mapping[str, Any]) -> dict[str, Any]:
    skills = []
    for skill in profile.get("skills") or []:
        if isinstance(skill, Mapping) and skill.get("name"):
            skills.append(
                {
                    "name": skill.get("name"),
                    "years": skill.get("years"),
                    "level": skill.get("level"),
                }
            )
    jobs = []
    for job in profile.get("experience") or []:
        if isinstance(job, Mapping):
            jobs.append(
                {
                    "period": job.get("period"),
                    "title": job.get("title"),
                    "organization": job.get("organization"),
                }
            )
    return {
        "title": profile.get("title"),
        "summary": " ".join(str(profile.get("summary") or "").split()),
        "years_relevant": profile.get("years_relevant"),
        "skills": skills,
        "experience": jobs,
        "certifications": list(profile.get("certifications") or []),
        "not_claimed": list(profile.get("not_claimed") or []),
        "weak_fit": list(profile.get("weak_fit") or []),
    }


def _skill_mentioned(skill: Mapping[str, Any], text: str) -> bool:
    labels = [str(skill.get("name") or "")]
    labels.extend(str(alias) for alias in skill.get("aliases") or [])
    return any(label.strip() and _phrase_in(text, label) for label in labels)


def _phrase_in(haystack: str, phrase: str) -> bool:
    if not phrase.strip():
        return False
    return (
        re.search(
            rf"(?<!\w){re.escape(phrase.casefold())}(?!\w)",
            haystack.casefold(),
        )
        is not None
    )


def _claims(text: str, phrase: str) -> bool:
    folded = phrase.casefold()
    pattern = re.compile(rf"(?<!\w){re.escape(folded)}(?!\w)")
    for sentence in _SENTENCE_SPLIT.split(text):
        if pattern.search(sentence.casefold()) and not _NEGATION.search(sentence):
            return True
    return False


def _claims_degree(text: str, pattern: re.Pattern[str]) -> bool:
    for sentence in _SENTENCE_SPLIT.split(text):
        if pattern.search(sentence) and not _NEGATION.search(sentence):
            return True
    return False


def _years_in(text: str) -> set[str]:
    found: set[str] = set()
    for start, end in _YEAR_RANGE.findall(text):
        first, second = int(start), int(end)
        if 0 <= second - first <= 15:
            found.update(str(year) for year in range(first, second + 1))
    found.update(_YEAR.findall(text))
    return found


def _mapping_text(value: Mapping[str, Any]) -> str:
    return yaml.safe_dump(dict(value), allow_unicode=True, sort_keys=False)


def _profile_corpus(profile: Mapping[str, Any]) -> str:
    return _mapping_text(profile).casefold()


def _foreign_phrases(
    profile_id: str,
    profiles: Mapping[str, Mapping[str, Any]],
    corpus: str,
) -> list[str]:
    phrases: list[str] = []
    seen: set[str] = set()
    for other_id, other in profiles.items():
        if other_id == profile_id or not isinstance(other, Mapping):
            continue
        for phrase in _profile_phrases(other):
            key = phrase.casefold()
            if key in seen or _phrase_in(corpus, phrase):
                continue
            seen.add(key)
            phrases.append(phrase)
    phrases.sort(key=len, reverse=True)
    return phrases


def _profile_phrases(profile: Mapping[str, Any]) -> list[str]:
    phrases: list[str] = []
    for skill in profile.get("skills") or []:
        if not isinstance(skill, Mapping):
            continue
        name = str(skill.get("name") or "").strip()
        if name:
            phrases.append(name)
        for alias in skill.get("aliases") or []:
            alias_text = str(alias).strip()
            if alias_text:
                phrases.append(alias_text)
    for cert in profile.get("certifications") or []:
        text = str(cert).strip()
        if text:
            phrases.append(text)
            phrases.extend(_ACRONYM.findall(text))
    for job in profile.get("experience") or []:
        if not isinstance(job, Mapping):
            continue
        for key in ("organization", "client"):
            org = str(job.get(key) or "").strip()
            if org:
                phrases.append(org)
    return [phrase for phrase in phrases if len(phrase) >= 2]


def _drop_foreign_sentences(text: str, phrases: Sequence[str]) -> str:
    """Remove sentences that claim a tool from another profile."""

    if not phrases:
        return text.strip()
    paragraphs: list[str] = []
    for paragraph in text.split("\n"):
        if not paragraph.strip():
            paragraphs.append("")
            continue
        kept = [
            sentence.strip()
            for sentence in _SENTENCE_SPLIT.split(paragraph)
            if sentence.strip()
            and not any(_claims(sentence, phrase) for phrase in phrases)
        ]
        paragraphs.append(" ".join(kept))
    cleaned = re.sub(r"\n{3,}", "\n\n", "\n".join(paragraphs))
    return cleaned.strip()


def _letter_is_usable(letter: str, company_name: str) -> bool:
    if len(letter) < 160:
        return False
    if company_name and company_name.casefold() not in letter.casefold():
        return False
    return len(_SENTENCE_SPLIT.split(letter)) >= 2


def _phrase_only_errors(errors: Sequence[str]) -> bool:
    return bool(errors) and all(
        error.startswith("Uses ") and "which is not on the" in error
        for error in errors
    )


def _redact_phrases(text: str, phrases: Sequence[str]) -> str:
    """Drop tool names that belong to another profile before the writer sees them."""

    redacted = text
    ordered = sorted((phrase for phrase in phrases if phrase.strip()), key=len, reverse=True)
    for phrase in ordered:
        redacted = re.sub(
            rf"(?<!\w){re.escape(phrase)}(?!\w)",
            "",
            redacted,
            flags=re.IGNORECASE,
        )
    redacted = re.sub(r"[ \t]{2,}", " ", redacted)
    redacted = re.sub(r" +([,.;:])", r"\1", redacted)
    return redacted


def _letter_messages(
    company: Mapping[str, Any],
    match: ProfileMatch,
    profile: Mapping[str, Any],
    shared: Mapping[str, Any],
    *,
    section_notes: Sequence[str],
    preamble: Sequence[str],
    cv_text: str,
    previous: str,
    errors: list[str],
    profiles: Mapping[str, Mapping[str, Any]] | None = None,
) -> list[dict[str, str]]:
    cv_excerpt = cv_text.strip()
    foreign: list[str] = []
    if profiles:
        foreign = _foreign_phrases(
            match.profile_id,
            profiles,
            _profile_corpus(profile),
        )
        cv_excerpt = _redact_phrases(cv_excerpt, foreign)
    if len(cv_excerpt) > _CV_LIMIT:
        cv_excerpt = cv_excerpt[:_CV_LIMIT] + "\n[truncated]"
    flags = _flag_instructions(company)
    grounding = yaml.safe_dump(
        {
            "profile": _profile_evaluation(profile)
            | {
                "summary": " ".join(str(profile.get("summary") or "").split()),
                "experience": profile.get("experience") or [],
            },
            "shared": {
                "candidate": shared.get("candidate"),
                "languages": shared.get("languages"),
                "education": shared.get("education"),
            },
        },
        allow_unicode=True,
        sort_keys=False,
    )
    language = _cover_letter_language(company)
    if previous and _phrase_only_errors(errors):
        banned = "\n".join(f"- {error}" for error in errors)
        return [
            {
                "role": "system",
                "content": (
                    "You edit a cover letter. Delete every sentence that uses a "
                    "rejected phrase. Keep the other sentences. Do not add tools, "
                    "employers, years, or certifications. "
                    f"Keep the letter in {language}."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Rewrite this letter to {company.get('name')} in {language}.\n"
                    "Delete every sentence that uses a rejected phrase.\n"
                    f"Rejected:\n{banned}\n\n"
                    f"Letter:\n{previous}"
                ),
            },
        ]
    retry = ""
    if previous and errors:
        retry = (
            "The previous letter was rejected. Delete every rejected phrase. "
            "Do not use it again.\n- "
            + "\n- ".join(errors)
            + "\n\n"
        )
    banned = ""
    shown = [phrase for phrase in foreign if not phrase.startswith("{")]
    if shown:
        banned = (
            "Never write these words. They belong to another profile: "
            + ", ".join(shown)
            + ".\n\n"
        )
    user = f"""{retry}{banned}Write an open-application cover letter to {company.get("name")}.
One page, plain prose, in {language}. Mention the company by name.
Lead with the real overlap. When a note names a gap, state that gap in one sentence
and point only at adjacent work on this profile.

Company url: {company.get("url")}
Section: {company.get("section")}
Summary: {company.get("summary")}
Notes:
{yaml.safe_dump(list(company.get("notes") or []), allow_unicode=True).strip()}
Section notes:
{yaml.safe_dump(list(section_notes), allow_unicode=True).strip()}
List-wide constraints:
{yaml.safe_dump(list(preamble), allow_unicode=True).strip()}
Flags:
{flags}
Why this profile: {match.profile_reason}

Chosen profile and shared facts (these are the only facts you may state):
{grounding}
Source CV excerpt (background only; omit anything not on the profile above):
{cv_excerpt or "[no CV text]"}
"""
    return [
        {
            "role": "system",
            "content": (
                "You write open-application cover letters for Manuel Alonso in Oslo. "
                f"Write every sentence in {language}. "
                "Use only the chosen profile and the shared candidate block. "
                "Do not take skills, employers, certifications, or years from any "
                "other profile. Do not claim not_claimed skills, model training, "
                "fine-tuning, embeddings, or reranking. The Madrid MSc is unfinished. "
                "Do not write a TOEFL score or a CEFR grade. "
                "Plain prose only, with no markdown and no bullet list."
            ),
        },
        {"role": "user", "content": user},
    ]


def _cover_letter_language(company: Mapping[str, Any]) -> str:
    """Language the letter must be written in. Unknown values stay English."""

    language = " ".join(str(company.get("letter_language") or "").split())
    if language.casefold() in {"norwegian", "norsk"}:
        return "Norwegian"
    return "English"


def _flag_instructions(company: Mapping[str, Any]) -> str:
    lines = [
        "Write a new letter even if one was drafted before.",
        "If the notes say a domain or stack is new, say so in one sentence.",
    ]
    if company.get("say_you_build"):
        lines.append("Say that you build software, not that you are a research scientist.")
    if company.get("former_employer"):
        lines.append("This is a return to a former employer. Use the years on the profile.")
    return "\n".join(f"- {line}" for line in lines)


def _clean_letter(raw: str) -> str:
    text = _FENCE.sub("", raw.strip()).strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {'"', "'"}:
        text = text[1:-1].strip()
    return text


def _attempt_cap(max_attempts: int | None) -> int:
    if max_attempts is not None:
        return max(1, max_attempts)
    from ..config import get_settings

    return get_settings().max_artifact_attempts


def _ollama_chat(messages: list[dict[str, str]], model: str = "writer") -> str:
    from ..llm import chat

    return chat(messages, model=model)


def _cv_text(profile_id: str) -> str:
    from .source import resolve_source_cv

    return resolve_source_cv(profile_id).raw_text


def _cached_cv(
    profile_id: str,
    cache: dict[str, str],
    cv_text_fn: Callable[[str], str] | None,
) -> str:
    if profile_id not in cache:
        cache[profile_id] = (cv_text_fn or _cv_text)(profile_id)
    return cache[profile_id]


def _section_notes(document: Mapping[str, Any], company: Mapping[str, Any]) -> list[str]:
    title = company.get("section")
    for section in document.get("sections") or []:
        if isinstance(section, Mapping) and section.get("title") == title:
            return [str(note) for note in section.get("notes") or []]
    return []


def _preamble(document: Mapping[str, Any]) -> list[str]:
    return [str(item) for item in document.get("preamble") or []]


def _read_matches(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    loaded = json.loads(path.read_text(encoding="utf-8"))
    return loaded if isinstance(loaded, dict) else {}


def _write_match(path: Path, stored: dict[str, Any], match: ProfileMatch) -> None:
    stored[match.company_id] = {
        "profile_id": match.profile_id,
        "profile_reason": match.profile_reason,
    }
    path.write_text(
        json.dumps(stored, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _render_letter(
    text: str,
    path: Path,
    title: str,
    render_fn: RenderFn | None,
) -> Path:
    if render_fn is None:
        from ..utils.pdf import render_pdf

        return render_pdf(text, path, title=title)
    return render_fn(text, path, title=title)


def _unique(items: list[str]) -> list[str]:
    seen: set[str] = set()
    output: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            output.append(item)
    return output


def _print(message: str) -> None:
    print(message, flush=True)
