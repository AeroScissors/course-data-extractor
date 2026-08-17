# course-data-extractor

Extracts one university record and 2–3 course records from the University of Birmingham Dubai website into `university.json` and `courses.json`, matching the Waygood data-extraction schema.

## Install & run

```bash
pip install -r requirements.txt
python scraper.py
```

This writes `university.json`, `courses.json`, and `fetch_log.json` (per-URL status/timestamp metadata) into the current directory.

## What it does

- Fetches the university About page and 3 postgraduate engineering course pages (Advanced Engineering Management MSc, Construction Management MSc, Renewable Energy Engineering MSc), all from `birmingham.ac.uk/dubai`.
- Parses each page with BeautifulSoup and pulls only fields that are explicitly stated in the page text — ranking, entry requirements, fees, course overview, career opportunities.
- Runs each value through a small validator (attendance-type enum, URL shape, ISO date shape) before writing it out; anything that fails validation is set to `null` with a printed warning rather than written as-is.

## How missing values are handled

If a field isn't explicitly stated on the page, it's written as `null` — never an empty string, never guessed, never copied from another course. See `answers.md` for the specific fields this came up for on this run (application fee, deadlines, university type) and the reasoning behind each.

## Request pacing

2-second delay between requests (`REQUEST_DELAY_SECONDS` in `scraper.py`). No login bypass, no CAPTCHA handling — if a page is gated, the fetch fails and is logged in `fetch_log.json` rather than retried aggressively.

## Known limitations

- These course pages render fee/ranking/requirement content through a JS-driven "where are you applying from?" country-selector widget. The regex-based extractors in `scraper.py` are written against the server-rendered HTML structure observed at verification time (2026-08-17); if the site changes to fully client-side rendering, `requests` will only see the initial shell and most fields will come back `null`. The script prints a warning to that effect rather than failing silently.
- `intakeYears` is `null` in `courses.json` for all three courses, and stays that way — this is not a stub with hand-verified values sitting elsewhere. The course-tile "Start date" field states intake **months** (e.g. "Full-time: September. Part-time: January or September.") but not a specific **year** for two of the three courses; only the Renewable Energy Engineering page's fees tile happens to mention a year ("September 2026"). Building a `[{year, month[]}]` record from that would mean guessing which year(s) "September" refers to for the other two courses — exactly the kind of inference the assignment rules out. `intakeYears` is left `null` and documented here rather than filled in by hand from a browser view.
- `courseTaughtLanguages` is `null` for all three courses. None of the target pages state a language of instruction. "English language requirements" appears in the entry-requirements section, but that's an applicant English-proficiency requirement, not a statement that the course is taught in English — using it as evidence would still be an inference wearing a citation's clothes, so the field is left `null` rather than filled in from the site being UK-accredited and English-language.
- `attendanceType` is derived from the course-tile "Start date"/"Duration"/"Delivery format" values, not hardcoded. All three target courses state both a full-time and a part-time option, which maps to the schema's `MIXED` enum value (not `FULL-TIME` alone) — see `parse_attendance_type_from_tiles()` in `scraper.py`.
- `duration`/`durationInMonths` and `courseLevel` are extracted from the same course-tile block (`Duration` and `Award` respectively — see `parse_course_tiles()`), not hardcoded constants.
- **`totalTuitionFee` is always set equal to `firstYearTuitionFees`.** For these three specific courses that's factually correct — each is stated on its page as "AED n per year (full-time)" for a 1-year full-time programme, so the full-programme total and the first-year fee are the same number. But `scraper.py` doesn't check the programme length before copying the value; on a page for a 2+ year programme with only a per-year fee stated (and no separate "total programme fee" figure), this would silently under-report the true total. Flagging this as a real limitation of the current extraction rather than something confirmed correct in general — it happens to be correct for all three target pages.
- **`applicationFeeWaived` deliberately deviates from its stated type at the course level.** The schema types this field as `boolean` (with the university-level field using a separate `"FULL"|"PARTIAL"|"NONE"|null` enum). None of the three course pages state anything about an application fee at all, so there's no true/false value to extract — writing `false` would assert "there is no fee," which the page never says. We write `null` instead, which isn't valid under a strict `boolean` type but is consistent with the assignment's own overriding rule ("never guess — null it and say so"). This is a deliberate, documented choice, not an oversight.
- **Missing-space HTML quirk: fixed where confirmed, still an open risk elsewhere.** `courseName` was affected by this directly: the page's `<h1>` splits the title across two nodes with a real space in the source (`"...Management (Dubai) <span>MSc</span>"`), but `get_text(strip=True)` (no separator) strips each node's text individually before joining, dropping that space and producing `"...(Dubai)MSc"`. Fixed in `text_or_none()` by using `get_text(" ", strip=True)` like the rest of the file already does. Separately, on at least one earlier run, `careerOpportunities` came back with a similar-looking run-on ("You canexpect"); that specific case did not reproduce on re-fetch even after this fix (the field already extracts cleanly with proper spacing), so it's left as a documented risk rather than something confirmed and fixed — if a run-on word shows up in future output, it's this same class of bug and worth checking the same way `courseName` was checked here.
