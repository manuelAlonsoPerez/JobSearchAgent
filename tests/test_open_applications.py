"""C1: open-application markdown becomes company JSON."""

from __future__ import annotations

import json
import re
import unittest

from jobsearchagent.preparation.open_applications import (
    DEFAULT_JSON,
    DEFAULT_MARKDOWN,
    letter_language_for,
    parse_open_applications,
    slugify,
)


_FIXTURE = """# Sample

Intro that applies to every company.

## Closest

Simula is already sent. This paragraph is not a company.

**Laminar** builds AI agents. They want the email written by you.

https://laminar.no

**Piano** has an Oslo team. A cover letter for that platform role is already written.

https://www.piano.io
"""

_COMPANY_URL = re.compile(r"^\*\*[^*]+\*\*.*(?:\n[^\n]+)*\n\nhttps?://\S+$", re.MULTILINE)


class OpenApplicationParseTests(unittest.TestCase):
    def test_slugify_examples(self) -> None:
        self.assertEqual(slugify("Norsk Regnesentral"), "norsk-regnesentral")
        self.assertEqual(slugify("Kahoot!"), "kahoot")
        self.assertEqual(slugify("NoA Ignite"), "noa-ignite")
        self.assertEqual(slugify("Skråstrek"), "skrastrek")

    def test_fixture_keeps_two_companies_and_one_note(self) -> None:
        document = parse_open_applications(_FIXTURE, source="fixture.md")
        self.assertEqual([company["id"] for company in document["companies"]], ["laminar", "piano"])
        self.assertEqual(document["preamble"], ["Intro that applies to every company."])
        self.assertEqual(
            document["sections"][0]["notes"],
            ["Simula is already sent. This paragraph is not a company."],
        )
        laminar, piano = document["companies"]
        self.assertEqual(laminar["url"], "https://laminar.no")
        self.assertEqual(laminar["letter_language"], "Norwegian")
        self.assertEqual(piano["letter_language"], "English")
        self.assertFalse(laminar["already_prepared"])
        self.assertTrue(piano["already_prepared"])
        self.assertNotIn("profile_id", laminar)
        self.assertNotIn("profile_id", piano)

    def test_real_list_matches_the_markdown(self) -> None:
        markdown = DEFAULT_MARKDOWN.read_text(encoding="utf-8")
        document = parse_open_applications(
            markdown,
            source="src/docs/Open-applications-companies.md",
        )
        on_disk = json.loads(DEFAULT_JSON.read_text(encoding="utf-8"))
        self.assertEqual(
            {key: document[key] for key in ("source", "title", "preamble", "sections")},
            {key: on_disk[key] for key in ("source", "title", "preamble", "sections")},
        )
        parsed_by_id = {company["id"]: company for company in document["companies"]}
        for company in on_disk["companies"]:
            self.assertEqual(company, parsed_by_id[company["id"]])
            self.assertIn(company["letter_language"], {"Norwegian", "English"})
            self.assertEqual(
                company["letter_language"],
                letter_language_for(company["url"]),
            )

        companies = document["companies"]
        by_id = {company["id"]: company for company in companies}
        self.assertEqual(len(companies), len(_COMPANY_URL.findall(markdown)))
        self.assertEqual(len(companies), len(by_id))

        names = {company["name"] for company in companies}
        self.assertNotIn("ServiceNow", names)
        self.assertNotIn("Simula", names)

        international = _section(document, "International companies with people in Norway")
        self.assertIn("ServiceNow", " ".join(international["notes"]))
        research = _section(document, "Research institutes")
        self.assertIn("Simula is already sent", " ".join(research["notes"]))

        laminar = by_id["laminar"]
        self.assertEqual(laminar["url"], "https://laminar.no")
        self.assertTrue(laminar["summary"].startswith("builds AI agents"))
        self.assertIn("They want the email written by you.", laminar["notes"])
        self.assertEqual(by_id["piano"]["url"], "https://www.piano.io")
        self.assertEqual(by_id["norsk-regnesentral"]["url"], "https://nr.no")
        self.assertEqual(by_id["norsk-regnesentral"]["name"], "Norsk Regnesentral")

        self.assertEqual(
            _flagged(companies, "already_prepared"),
            {
                "skrastrek",
                "computas",
                "columbus",
                "amedia",
                "gjensidige",
                "fremtind",
                "piano",
            },
        )
        self.assertEqual(_flagged(companies, "former_employer"), {"sopra-steria"})
        self.assertEqual(
            _flagged(companies, "say_you_build"),
            {"sap", "norsk-regnesentral", "sintef", "ife", "norce", "ffi"},
        )
        self.assertFalse(by_id["telenor"]["former_employer"])
        for company in companies:
            self.assertNotIn("profile_id", company)


def _section(document: dict, title: str) -> dict:
    for section in document["sections"]:
        if section["title"] == title:
            return section
    raise AssertionError(f"missing section {title}")


def _flagged(companies: list[dict], flag: str) -> set[str]:
    return {company["id"] for company in companies if company[flag]}


if __name__ == "__main__":
    unittest.main()
