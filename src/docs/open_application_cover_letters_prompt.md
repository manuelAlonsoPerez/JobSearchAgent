# Open-application cover letters — start prompt

> **Role:** Implement this in parts. Build only the part I name (C1, then C2, …). Match the style of `src/docs/tailored_cv_guide.md`: standalone first, graph later.

## Goal

Turn `src/docs/Open-applications-companies.md` into a JSON file of companies. For each company, choose the one existing work profile that best matches what that company needs, using only real experience. Write an open-application cover letter from that profile and save it as an A4 PDF. If that PDF already exists, replace it.

This is a **company letter**, not a letter for a scraped job posting. There is no `raw_description` and no LinkedIn URL. The company note in the JSON is the brief.

```
Open-applications-companies.md
        │
        ├─ C1  parse → open-applications-companies.json
        │
        └─ standalone cover-letter run
              --companies <json>  --output <dir, default src/docs>
                    │
                    ├─ for each company, choose exactly one work profile
                    ├─ load that profile + its source CV
                    ├─ write the letter (WRITER_MODEL)
                    ├─ fact-check against that profile only
                    └─ utils/pdf.render_pdf → replace that company's PDF
```

## Locked decisions

1. **One profile per company.** Choose among `frontend-developer`, `fullstack-developer`, `servicenow-developer`, and `ai-developer` in `src/config/work_profiles.yaml`. The company note is the offer. Apply the same `match_rules` triage already uses: pick the single profile whose real `matching_titles`, skills, years, and `weak_fit` best cover what the company is asking for. Record `profile_id` and a one-sentence `profile_reason` that cites evidence already on that profile.
2. **The letter uses only the chosen profile, plus the shared candidate block** (name, Oslo, languages, education). A skill that exists only on another profile stays off this letter. Emphasis may move toward the overlap with the company. Years, titles, employers, and levels stay as written in the yaml and the source CV.
3. **Be objective when the fit is partial.** The company list is already curated, so the run still writes the letter. The reason states the real overlap and the real gap. Examples that must survive into the letter when that profile is chosen:
   - ServiceNow is three years at Sopra Steria, through 2024, and only on `servicenow-developer`.
   - Applied AI is about one year of a RAG platform with an orchestrator and CrewAI agents, plus the earlier Python voice app. It includes no embeddings work, reranking, fine-tuning, or model training. Those facts live on `ai-developer`.
   - Java and .NET API work ended in 2021. They are not a current main skill on `fullstack-developer`.
   - The Universidad Autónoma de Madrid MSc is unfinished (162 of 300 ECTS). The University of Oslo bachelor is completed.
   - The TOEFL iBT score is not remembered. Do not write B2, C1, or a number.
   - When the company note says the domain is new to you (financial crime, industrial data, Apex, model training), the letter says you have not done that domain and points at the adjacent work the chosen profile actually has.
4. **Always rewrite the PDF.** `already_prepared: true` means a letter, email, or application was already drafted. The runner still writes a new letter and replaces `Open application - {Company}.pdf`. Print `replaced` when a previous file was overwritten.

## What already exists (reuse)

| Piece | Use it for |
| --- | --- |
| `preparation/cover_letter.py` | Keep `write_cover_letter(state: JobState) -> Artifact` unchanged. Empty state must still return a pending artifact with no content. The graph and `tests/test_preparation.py` depend on that. |
| `triage/triage.py` and `match_rules` | The profile-choice policy. Open applications have no job URL, so feed the company brief (summary, notes, section notes) in place of `raw_description`. |
| `utils/pdf.py` `render_pdf` | A4 PDF from letter text. |
| `utils/profile.py` `load_profile` | The chosen profile's facts, `source_cvs`, `not_claimed`. |
| `preparation/validator.py` | The `not_claimed` check, applied to the chosen profile. |
| `tailor_cv.py` | Pattern for a standalone `python -m` module, argparse, and print-the-path. |
| Writer | `llm.chat(..., model="writer")`. Model name from `.env` (`WRITER_MODEL`). Local Ollama only. |
| Profile choice | JEV `choice` over the four profile ids when the note does not clearly belong to one profile. A deterministic pick is enough when the note names that profile's core work (ServiceNow platform work, a React interface, agents/RAG in a product, general fullstack delivery). |

## C1 — Markdown → JSON

**Source of truth:** `src/docs/Open-applications-companies.md`. You edit the markdown. The JSON is generated from it. C1 does not choose a profile.

**Write:** `src/docs/open-applications-companies.json`.

A company entry in the markdown is a bold name, a prose note, and a URL on its own line:

```
**Laminar** builds AI agents, …

https://laminar.no
```

Section headings (`##`) become `section`. The short intro under a heading, and any paragraph that is not a bold-name-plus-URL company, becomes `section_notes` on that section. Keep those paragraphs. They are instructions (Simula already sent, ServiceNow is off this list, research institutes hire researchers, no completed master's).

Do not invent companies. Do not drop a company because the note is cautious. Do not fetch the websites in C1.

```json
{
  "source": "src/docs/Open-applications-companies.md",
  "sections": [
    {
      "id": "closest",
      "title": "Closest",
      "notes": []
    }
  ],
  "companies": [
    {
      "id": "laminar",
      "name": "Laminar",
      "url": "https://laminar.no",
      "section": "Closest",
      "summary": "builds AI agents, automation, and integrations…",
      "notes": [
        "They have an open application and ask for something already in production, in TypeScript, Python, or .NET.",
        "They want the email written by you."
      ],
      "already_prepared": false,
      "say_you_build": false,
      "former_employer": false
    }
  ]
}
```

`id` is a stable slug from the name (`Norsk Regnesentral` → `norsk-regnesentral`, `Kahoot!` → `kahoot`, `NoA Ignite` → `noa-ignite`). Unique within the file.

Preserve the note text. Where the sentence is explicit, also set:

| Flag | Set when the note says |
| --- | --- |
| `already_prepared` | A letter, email, application, or screening answers for this company are already written, or the application is already sent |
| `say_you_build` | The letter must say you build software (research institutes, SAP) |
| `former_employer` | You already worked there (Sopra Steria, 2022–2024) |

Leave the flag false when the note does not say it. Put the caution itself in `notes` either way (domain you have not worked in, office is not Oslo, role is data science or sales, stack you have not used).

**Done when:** every bold company with a URL is in the JSON once; ServiceNow is absent from `companies` and present in the international `section_notes`; Simula is in the research-institute notes, not as a company to write; Laminar, Piano, and Norsk Regnesentral match the markdown. Piano and Computas have `already_prepared: true`. No company record contains `profile_id` yet.

## Profile match

For each company, build a brief from `summary`, `notes`, and that section's notes. Choose exactly one profile id.

Write the choices to `src/docs/open-applications-profile-matches.json` (under `--output` if that directory is not `src/docs`):

```json
{
  "laminar": {
    "profile_id": "ai-developer",
    "profile_reason": "They want agents already in production. The ai-developer profile has one year shipping a RAG platform with CrewAI agents, plus production Python."
  }
}
```

The reason may only cite skills, years, and employers that are on the chosen profile. Re-running overwrites this file and then overwrites the PDFs, so a change in `work_profiles.yaml` shows up in the next letters.

An optional `--profile` flag forces that id for every selected company. Use it only to test. The normal run omits it and chooses per company.

## Standalone runner

```bash
PYTHONPATH=src python -m jobsearchagent.cover_letters \
  --companies src/docs/open-applications-companies.json
```

| Flag | Default |
| --- | --- |
| `--output` | `src/docs` |
| `--company` | all companies, in file order |
| `--profile` | omitted. Set only to force one profile for the companies in this run |

`--companies` is a path to the JSON from C1. The runner loads that file. It does not re-parse the markdown.

Walk companies **one by one**. For each company: choose the profile, write one letter, replace that company's PDF, print the absolute path, the `profile_id`, and `replaced` when the PDF was already there. A failure on one company prints the error and continues with the next. Do not call Easy Apply, do not open a browser to apply, do not write the jobs SQLite table, do not submit.

**PDF name**, inside `--output`:

```
Open application - {Company}.pdf
```

Sanitize path characters in the company name. Replacing that filename is required, including when `already_prepared` is true. Leave every other file in the folder alone, including `Manuel Alonso - Developer ServiceNow.pdf`, `Manuel Alonso - Developer Full stack.pdf`, and the markdown.

## Letter

Inputs to the writer, per company:

- Company `name`, `url`, `letter_language`, `section`, `summary`, `notes`, and the flags
- The section notes for that company's section
- The chosen profile only: facts, skills, dates, employers, `not_claimed`, and `profile_reason`
- The shared candidate block
- Text extracted from that profile's source CV in `src/docs`

The letter is one page, plain prose, in that company's `letter_language` (`Norwegian` or `English`, taken from the company site), addressed as an open application to that company. Lead with the real overlap between the chosen profile and what the company does. State a gap the company note already names, in one sentence, when the fit is partial. `say_you_build` means the letter says you build software. `former_employer` means a return to that employer, with the years from the profile.

Render with `render_pdf`. Title: `Open application — {Company}`.

**Done when:** a Laminar run chooses one profile from the four, writes `src/docs/Open application - Laminar.pdf`, and the PDF text mentions Laminar and only facts from that profile. Running it again prints `replaced` and overwrites that file. A company with `already_prepared: true` (Piano, Computas) gets a new PDF too. A planted `not_claimed` skill fails validation and is not saved as a successful letter. A letter for an `ai-developer` match does not add ServiceNow CSA unless that profile's facts include it, and a `fullstack-developer` match does not claim model training.

## Parts

### ☑ C1 — Parse markdown to JSON · `CODE`

As specified above. A small test with a fixture of two companies plus one non-company paragraph.

### ☑ C2 — Choose one profile per company · `CODE`+`JEV`

Load `--companies`. Unknown `--company` fails with the known ids. For each selected company, choose one of the four profile ids under `match_rules`, write `open-applications-profile-matches.json`, and print `company id → profile id`. `--profile` overrides the choice when passed. Missing JSON fails clearly.

### ☑ C3 — Write one letter · `GEN`

One company and its chosen profile. The prompt includes the company record, section notes, that profile's facts, its CV text, `not_claimed`, and `profile_reason`. Returns the letter text only.

### ☑ C4 — Fact-check · `CODE`

Reject any skill on the chosen profile's `not_claimed` list, and any employer, degree, year, or skill that is not on that profile or the shared block. A fact that exists only on a different profile fails. On failure, retry C3 up to `MAX_ARTIFACT_ATTEMPTS`, then skip that company with a non-zero mark for that company only.

### ☑ C5 — PDF batch · `CODE`

The CLI above. Default `--output` is `src/docs`. Loop companies. Always replace the existing PDF. Print each path, `profile_id`, and `replaced` when the file was overwritten.

## Out of this phase

Wiring `write_cover_letter(state)` to this writer. Fetching company websites. Norwegian letters. Inventing a fifth profile. Mixing skills from two profiles into one letter. Sending email. Easy Apply.

C1–C5 are implemented. `write_cover_letter(state)` is still the pending graph artifact. Open-application PDFs come from `python -m jobsearchagent.cover_letters`.
