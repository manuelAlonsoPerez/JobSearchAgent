"""Standalone open-application letters: profile choice, fact-check, PDF path."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from jobsearchagent.models import JobState
from jobsearchagent.preparation.cover_letter import (
    ProfileMatch,
    _letter_messages,
    choose_profile,
    letter_fact_errors,
    letter_filename,
    load_companies_document,
    run_open_applications,
    select_companies,
    write_cover_letter,
    write_open_application,
)
from jobsearchagent.preparation.open_applications import DEFAULT_JSON
from jobsearchagent.utils.profile import load_work_profiles


_GOOD_LETTER = (
    "Dear Laminar,\n\n"
    "I am applying because you build AI agents and want something already in "
    "production. I have spent one year shipping a RAG platform with CrewAI agents "
    "and Python at Nexdev Consulting in Oslo.\n\n"
    "Manuel Alonso\n"
)


class CoverLetterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.config = load_work_profiles()
        cls.document = load_companies_document(DEFAULT_JSON)
        cls.profiles = cls.config["work_profiles"]
        cls.shared = cls.config["shared"]

    def test_graph_writer_stays_pending(self) -> None:
        self.assertIsNone(write_cover_letter(JobState()).content)

    def test_laminar_matches_ai_from_the_company_note(self) -> None:
        match = choose_profile(
            _company(self.document, "laminar"),
            config=self.config,
        )
        self.assertEqual(match.profile_id, "ai-developer")
        self.assertEqual(match.source, "company_note")
        self.assertNotIn("ServiceNow", match.profile_reason)
        self.assertNotIn("CSA", match.profile_reason)

    def test_mixed_note_asks_for_a_choice(self) -> None:
        seen: list[str] = []

        def choose(brief: str, options: dict[str, str]) -> tuple[str, float]:
            seen.append(brief)
            self.assertIn("fullstack-developer", options)
            self.assertIn("ai-developer", options)
            return "fullstack-developer", 0.6

        match = choose_profile(
            _company(self.document, "compile"),
            choice_fn=choose,
            config=self.config,
        )
        self.assertEqual(seen, [seen[0]])
        self.assertEqual(match.profile_id, "fullstack-developer")
        self.assertEqual(match.source, "jev")
        self.assertNotIn("CrewAI", match.profile_reason)

    def test_telenor_servicenow_delivery_is_not_the_role(self) -> None:
        match = choose_profile(
            _company(self.document, "telenor"),
            config=self.config,
        )
        self.assertEqual(match.profile_id, "ai-developer")
        self.assertEqual(match.source, "company_note")

    def test_judged_servicenow_ad_does_not_force_that_profile(self) -> None:
        def choose(brief: str, options: dict[str, str]) -> tuple[str, float]:
            return "fullstack-developer", 0.4

        match = choose_profile(
            _company(self.document, "ffi"),
            choice_fn=choose,
            config=self.config,
        )
        self.assertEqual(match.source, "jev")
        self.assertEqual(match.profile_id, "fullstack-developer")

    def test_override_uses_the_given_profile(self) -> None:
        match = choose_profile(
            _company(self.document, "laminar"),
            profile_id="frontend-developer",
            config=self.config,
        )
        self.assertEqual(match.profile_id, "frontend-developer")
        self.assertEqual(match.source, "override")
        self.assertNotIn("CrewAI", match.profile_reason)

    def test_unknown_company_names_the_known_ids(self) -> None:
        with self.assertRaises(ValueError) as caught:
            select_companies(self.document, "not-a-company")
        self.assertIn("laminar", str(caught.exception))

    def test_fact_check_rejects_not_claimed_and_other_profiles(self) -> None:
        company = _company(self.document, "laminar")
        planted = letter_fact_errors(
            "Dear Laminar, I fine-tune embeddings and lead model training.",
            company=company,
            profile_id="ai-developer",
            profile=self.profiles["ai-developer"],
            shared=self.shared,
            profiles=self.profiles,
        )
        fullstack = letter_fact_errors(
            "Dear Laminar, I do model training.",
            company=company,
            profile_id="fullstack-developer",
            profile=self.profiles["fullstack-developer"],
            shared=self.shared,
            profiles=self.profiles,
        )
        csa = letter_fact_errors(
            "Dear Laminar, I hold the CSA.",
            company=company,
            profile_id="ai-developer",
            profile=self.profiles["ai-developer"],
            shared=self.shared,
            profiles=self.profiles,
        )
        denied = letter_fact_errors(
            "Dear Laminar, I have not done model training.",
            company=company,
            profile_id="ai-developer",
            profile=self.profiles["ai-developer"],
            shared=self.shared,
            profiles=self.profiles,
        )
        self.assertTrue(any("model training" in error for error in planted))
        self.assertTrue(any("model training" in error for error in fullstack))
        self.assertTrue(any("CSA" in error for error in csa))
        self.assertFalse(any("model training" in error for error in denied))

    def test_filename_and_pdf_replacement(self) -> None:
        self.assertEqual(letter_filename("Kahoot!"), "Open application - Kahoot!.pdf")
        self.assertEqual(letter_filename("A/B"), "Open application - A B.pdf")
        company = dict(_company(self.document, "laminar"))
        company["already_prepared"] = True
        document = {
            "preamble": [],
            "sections": [{"title": "Closest", "notes": []}],
            "companies": [company],
        }
        written: list[str] = []

        def chat(messages: list[dict[str, str]], model: str = "writer") -> str:
            return _GOOD_LETTER

        def render(text: str, output_path: Path, title: str = "") -> Path:
            path = Path(output_path)
            path.write_text(text, encoding="utf-8")
            written.append(title)
            return path

        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            logs: list[str] = []
            first = run_open_applications(
                document=document,
                output_dir=output,
                chat_fn=chat,
                render_fn=render,
                cv_text_fn=lambda profile_id: "Manuel Alonso, Oslo.",
                output_fn=logs.append,
                max_attempts=1,
                config=self.config,
            )
            second_logs: list[str] = []
            second = run_open_applications(
                document=document,
                output_dir=output,
                company_id="laminar",
                chat_fn=chat,
                render_fn=render,
                cv_text_fn=lambda profile_id: "Manuel Alonso, Oslo.",
                output_fn=second_logs.append,
                max_attempts=1,
                config=self.config,
            )
            pdf = output / "Open application - Laminar.pdf"
            matches = json.loads(
                (output / "open-applications-profile-matches.json").read_text()
            )
            self.assertEqual(first, 0)
            self.assertEqual(second, 0)
            self.assertEqual(written[0], "Open application — Laminar")
            self.assertIn("Laminar", pdf.read_text(encoding="utf-8"))
            self.assertEqual(matches["laminar"]["profile_id"], "ai-developer")
            self.assertTrue(any(line.endswith(" replaced") for line in second_logs))
            self.assertTrue(pdf.is_file())

    def test_prompt_writes_in_the_company_site_language(self) -> None:
        miles = _company(self.document, "miles")
        english = dict(miles)
        english["id"] = "twoday"
        english["name"] = "Twoday"
        english["letter_language"] = "English"
        for company, language in ((miles, "Norwegian"), (english, "English")):
            self.assertEqual(company["letter_language"], language)
            messages = _letter_messages(
                company,
                ProfileMatch(company["id"], "fullstack-developer", "overlap", "test"),
                self.profiles["fullstack-developer"],
                self.shared,
                section_notes=[],
                preamble=[],
                cv_text="React and TypeScript.",
                previous="",
                errors=[],
            )
            self.assertIn(f"plain prose, in {language}", messages[1]["content"])
            self.assertIn(f"Write every sentence in {language}", messages[0]["content"])
            self.assertNotIn("plain prose, English", messages[1]["content"])

    def test_ai_prompt_drops_express_from_the_source_cv(self) -> None:
        match = choose_profile(
            _company(self.document, "laminar"),
            config=self.config,
        )
        messages = _letter_messages(
            _company(self.document, "laminar"),
            match,
            self.profiles["ai-developer"],
            self.shared,
            section_notes=[],
            preamble=[],
            cv_text="Development of an Express.js and PostgreSQL API.",
            previous="",
            errors=[],
            profiles=self.profiles,
        )
        content = messages[1]["content"]
        excerpt = content.split("Source CV excerpt", 1)[1]
        self.assertNotRegex(excerpt, r"(?<!\w)Express(?!\w)")
        self.assertIn("Never write these words", content)
        self.assertIn("Express", content.split("Source CV excerpt", 1)[0])

    def test_phrase_retry_asks_for_a_deletion_only(self) -> None:
        match = choose_profile(
            _company(self.document, "laminar"),
            config=self.config,
        )
        messages = _letter_messages(
            _company(self.document, "laminar"),
            match,
            self.profiles["ai-developer"],
            self.shared,
            section_notes=[],
            preamble=[],
            cv_text="Python and CrewAI.",
            previous="Dear Laminar, I built this with Express.",
            errors=["Uses 'Express', which is not on the ai-developer profile"],
            profiles=self.profiles,
        )
        content = messages[1]["content"]
        self.assertIn("Delete every sentence", content)
        self.assertIn("Uses 'Express'", content)
        self.assertNotIn("Source CV excerpt", content)

    def test_a_foreign_tool_sentence_is_removed(self) -> None:
        company = _company(self.document, "laminar")
        match = choose_profile(company, config=self.config)
        letter = write_open_application(
            company,
            match,
            chat_fn=lambda messages, model="writer": (
                "Dear Laminar, I am applying because you build AI agents and "
                "want something already in production. I have spent one year "
                "shipping a RAG platform with CrewAI agents and Python at "
                "Nexdev Consulting in Oslo. I also built the API with Express. "
                "Manuel Alonso."
            ),
            cv_text="",
            max_attempts=1,
            config=self.config,
        )
        self.assertNotRegex(letter, r"(?<!\w)Express(?!\w)")
        self.assertIn("CrewAI", letter)
        self.assertIn("Laminar", letter)

    def test_failed_fact_check_does_not_write_a_pdf(self) -> None:
        company = _company(self.document, "laminar")
        document = {
            "preamble": [],
            "sections": [{"title": "Closest", "notes": []}],
            "companies": [company],
        }

        def chat(messages: list[dict[str, str]], model: str = "writer") -> str:
            return "Dear Laminar, I lead embeddings and model training."

        with tempfile.TemporaryDirectory() as tmp:
            failures = run_open_applications(
                document=document,
                output_dir=Path(tmp),
                chat_fn=chat,
                render_fn=lambda text, output_path, title="": Path(output_path),
                cv_text_fn=lambda profile_id: "",
                output_fn=lambda message: None,
                max_attempts=1,
                config=self.config,
            )
            self.assertEqual(failures, 1)
            self.assertFalse((Path(tmp) / "Open application - Laminar.pdf").exists())


def _company(document: dict, company_id: str) -> dict:
    for company in document["companies"]:
        if company["id"] == company_id:
            return company
    raise AssertionError(company_id)


if __name__ == "__main__":
    unittest.main()
