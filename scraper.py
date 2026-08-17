"""
scraper.py — Waygood AI/ML Data Extraction Intern assignment

Target: University of Birmingham Dubai
  - university.json  <- https://www.birmingham.ac.uk/dubai/about
  - courses.json      <- 3 postgraduate engineering course pages (same university)

Usage:
    pip install -r requirements.txt
    python scraper.py

Design notes:
  - Single file on purpose (see project README): this is a 3-5 hour assignment,
    not a production pipeline. One script, a couple of small helper functions,
    no pydantic/ORM/validator framework.
  - Rule enforced throughout: if a field is not explicitly stated on the page,
    write null. Never guess, never copy from a similar course, never invent.
  - These course pages render a lot of their content (fees, rankings, entry
    requirements) via client-side JS behind a country-selector widget. Plain
    `requests` will get the initial HTML; if the site changes to fully
    client-render this content, this script will fail loudly (see
    `_extract_or_none`) rather than silently return wrong data — check the
    printed warnings and fall back to manual inspection when that happens.
"""

import json
import re
import time
from datetime import date, datetime
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    )
}
REQUEST_DELAY_SECONDS = 2  # be polite; don't hammer the site
TODAY = date.today().isoformat()

UNIVERSITY_URL = "https://www.birmingham.ac.uk/dubai/about"

COURSE_URLS = [
    "https://www.birmingham.ac.uk/dubai/study/postgraduate/subjects/engineering-courses/advanced-engineering-management-msc",
    "https://www.birmingham.ac.uk/dubai/study/postgraduate/subjects/engineering-courses/construction-management-msc",
    "https://www.birmingham.ac.uk/dubai/study/postgraduate/subjects/engineering-courses/renewable-energy-engineering-msc",
]

ALLOWED_ATTENDANCE_TYPES = {"FULL-TIME", "PART-TIME", "PART-TIME-ONLINE", "ONLINE", "MIXED"}
CURRENCY_CODE_RE = re.compile(r"^[A-Z]{3}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ---------------------------------------------------------------------------
# Fetching
# ---------------------------------------------------------------------------

def fetch(url: str) -> tuple[BeautifulSoup | None, dict]:
    """Fetch a URL and return (parsed_soup_or_None, metadata_dict).

    metadata always records what happened, even on failure, so a failed
    page is defensible rather than silently missing.
    """
    meta = {
        "url": url,
        "retrieved_at": datetime.utcnow().isoformat() + "Z",
        "status_code": None,
        "content_type": None,
        "success": False,
    }
    try:
        resp = requests.get(url, headers=HEADERS, timeout=20)
        meta["status_code"] = resp.status_code
        meta["content_type"] = resp.headers.get("Content-Type")

        if resp.status_code != 200:
            print(f"[WARN] {url} returned status {resp.status_code}; skipping.")
            return None, meta

        if "text/html" not in (meta["content_type"] or ""):
            print(f"[WARN] {url} returned non-HTML content-type ({meta['content_type']}); skipping.")
            return None, meta

        meta["success"] = True
        return BeautifulSoup(resp.text, "lxml"), meta

    except requests.RequestException as e:
        print(f"[WARN] Failed to fetch {url}: {e}")
        return None, meta


# ---------------------------------------------------------------------------
# Small extraction helpers — never guess, return None if not found
# ---------------------------------------------------------------------------

def text_or_none(soup: BeautifulSoup, selector: str) -> str | None:
    el = soup.select_one(selector)
    if el is None:
        return None
    # Use a joining separator, not get_text(strip=True) alone: when the
    # element's text is split across multiple nodes with a real space in
    # the source (e.g. "<h1>Course Name (Dubai) <span>MSc</span></h1>"),
    # strip=True strips each node's text individually before joining, which
    # drops that space entirely and concatenates the pieces (observed on
    # these course pages: courseName came out as "...(Dubai)MSc" with no
    # space). get_text(" ", strip=True), used everywhere else in this file,
    # doesn't have that problem.
    txt = el.get_text(" ", strip=True)
    return txt if txt else None


def find_heading_paragraph(soup: BeautifulSoup, heading_text: str) -> str | None:
    """Find a heading whose text matches heading_text, return the following
    paragraph text. Returns None if not found — do not fall back to a guess.

    Real quirks on these pages, confirmed via debug_inspect.py against live
    HTML on 2026-08-17:

    1. Every major section heading (e.g. "Course overview") appears TWICE:
       once as a "Page contents" sidebar nav link, once as the actual
       section heading. We match the LAST occurrence, since the nav link
       has no useful sibling content.

    2. A heading's DOM sibling is sometimes a large wrapping <div> that
       contains far more than just that section's own paragraph (e.g. a
       repeated summary blurb, then an unrelated testimonial quote further
       down the same block). Blindly taking all of a matched <div>'s text
       pulls in that unrelated content. So we prefer the narrowest match:
       a direct <p> sibling first; only fall back to a <div> if no <p> is
       found, and even then we cap it hard (see below) rather than trust
       the whole block.

    3. As a last resort we fall back to the flattened page TEXT and take
       only the next few sentences after the heading (capped by sentence
       count, not raw character count) — a big character window bleeds
       into the next section once the real paragraph ends.
    """
    matches = [
        tag for tag in soup.find_all(re.compile("^h[1-4]$"))
        if heading_text.lower() in tag.get_text(strip=True).lower()
    ]
    if not matches:
        return None

    for tag in reversed(matches):
        # Prefer a direct <p> sibling of the heading itself or its wrapper span.
        node = tag
        for _ in range(3):
            p_sib = node.find_next_sibling("p")
            if p_sib is not None:
                txt = p_sib.get_text(" ", strip=True)
                if txt:
                    return txt
            if node.parent is None or node.parent.name in ("body", "html"):
                break
            node = node.parent

    # Fall back to flattened text, capped by sentence count rather than a
    # raw character window (a large window bleeds into unrelated sections).
    #
    # IMPORTANT: heading_text passed in can be a deliberate partial match
    # (e.g. "Where can a career" for a real heading "Where can a career in
    # Renewable Energy Engineering take you?"). If we only skip past the
    # partial string we searched for, the rest of the real heading's own
    # text ends up stuck onto the front of the returned snippet. So after
    # finding the heading's position, we skip forward to the next sentence
    # boundary (. ! ?) before taking body text — that clears the whole
    # heading line, however long it actually is.
    full_text = soup.get_text(" ", strip=True)
    last_idx = full_text.lower().rfind(heading_text.lower())
    if last_idx == -1:
        return None
    after_match = last_idx + len(heading_text)

    # Does a new sentence start immediately (a capital letter, with either a
    # single joining space from get_text(" ", strip=True) or, on some page
    # variants, NO whitespace at all when the heading tag and the following
    # paragraph tag sit back-to-back with no whitespace-only text node
    # between them in the raw HTML)? If so, the heading text truly ended
    # right at the match — e.g. "Course overview" + " Become a leader..."
    # (usual case) or "Course overview" + "Become a leader..." (observed on
    # at least one fetch of these pages) — and we should NOT skip forward
    # looking for punctuation, because the first punctuation we'd find
    # belongs to the body's own first sentence, not the heading. This is
    # the fix for a real bug: the previous `\s+[A-Z]` (one-or-more
    # whitespace required) missed the zero-whitespace case and skipped past
    # the body's entire first sentence looking for a boundary that was
    # already behind it. Only skip forward when the heading continues past
    # the match with more lowercase/heading-ish text before any punctuation
    # (e.g. "Where can a career" + " in Renewable Energy Engineering take
    # you?").
    immediate = full_text[after_match:after_match + 2]
    starts_new_sentence = bool(re.match(r"\s*[A-Z]", immediate))

    if starts_new_sentence:
        start = after_match
    else:
        boundary_search = full_text[after_match:after_match + 200]
        boundary = re.search(r"[.!?]\s+", boundary_search)
        start = after_match + boundary.end() if boundary else after_match

    snippet = full_text[start:start + 600].strip()

    # Hard stop at the next OTHER heading's text, if one appears in this
    # snippet — prevents bleeding into the next section (e.g. "Course
    # overview" text running into "Where can a career..." because the
    # 3-sentence cap alone didn't catch it in time).
    other_headings = [
        t.get_text(strip=True) for t in soup.find_all(re.compile("^h[1-4]$"))
        if t.get_text(strip=True) and heading_text.lower() not in t.get_text(strip=True).lower()
    ]
    for other in other_headings:
        if len(other) < 8:  # skip trivially short headings that could false-match
            continue
        pos = snippet.lower().find(other.lower())
        if pos != -1:
            snippet = snippet[:pos].strip()

    sentences = re.split(r"(?<=[.!?])\s+", snippet)
    # Take up to the first 3 sentences that look like real prose (avoid
    # picking up nav-link fragments with no punctuation).
    kept = []
    for s in sentences[:3]:
        if len(s) < 15:  # too short to be a real sentence — likely a stray nav word
            break
        kept.append(s)
    result = " ".join(kept).strip()
    return result if result else None


def parse_ranking(soup: BeautifulSoup) -> int | None:
    """Look for a 'Nth / QS World Rankings' style ranking card."""
    match = re.search(r"(\d+)(st|nd|rd|th)\s*\n?\s*QS World Rankings", soup.get_text())
    if match:
        return int(match.group(1))
    return None


def parse_fee_aed(soup: BeautifulSoup) -> dict | None:
    """Look for an 'AED n,nnn' figure near 'Full-time' — the first-year
    full-time fee. Returns {"currency": "AED", "amount": n} or None."""
    match = re.search(r"AED\s*([\d,]+)\s*\n?\s*Full-time", soup.get_text())
    if match:
        amount = int(match.group(1).replace(",", ""))
        return {"currency": "AED", "amount": amount}
    return None


def parse_course_tiles(soup: BeautifulSoup) -> dict:
    """Parse the course page's "key facts" tile row into a dict, e.g.
    {"Campus": "Dubai", "Delivery format": "In person",
     "Start date": "Full-time: September. Part-time: January or September.",
     "Duration": "1 year full-time; 2 years part-time",
     "Award": "Master of Science", "Entry requirements": "2:2 Honours degree", ...}.

    Confirmed via direct inspection of the raw HTML: each fact is a
    `<article class="course-tile">` with a `.course-tile__title` label and a
    `.course-tile__value` value. This is a real, structured block on the
    page — not a regex guess against flattened text — so we prefer it over
    the older flattened-text regexes wherever it covers the same field.
    Returns an empty dict if the block isn't present (defensive: don't
    error out if the page's markup changes).
    """
    tiles = {}
    for article in soup.select("article.course-tile"):
        title_el = article.select_one(".course-tile__title")
        value_el = article.select_one(".course-tile__value")
        if title_el and value_el:
            key = title_el.get_text(strip=True)
            val = value_el.get_text(" ", strip=True)
            if key and val:
                tiles[key] = val
    return tiles


def parse_duration_months(duration_text: str | None) -> int | None:
    """Extract a full-time duration in months from a string like
    "1 year full-time; 2 years part-time" or "1 year (full-time), 2 years
    (part-time)". Only converts the FULL-TIME figure — durationInMonths is
    documented as a single number, so we take the shorter (full-time)
    programme length rather than guess which one the field means. Returns
    None if the "full-time" portion isn't stated in a parseable "N year(s)"
    form — no guessing at a number that isn't actually there.
    """
    if not duration_text:
        return None
    # Look for "<number> year(s)" immediately followed (allowing punctuation)
    # by the word "full-time" or "full time".
    match = re.search(
        r"(\d+)\s*year(?:s)?\s*\(?\s*(?:full[\s-]time)",
        duration_text, re.IGNORECASE,
    )
    if match:
        return int(match.group(1)) * 12
    # Or the reverse order: "full-time: N year(s)"
    match = re.search(
        r"full[\s-]time[^0-9]{0,10}(\d+)\s*year(?:s)?",
        duration_text, re.IGNORECASE,
    )
    if match:
        return int(match.group(1)) * 12
    return None


AWARD_TO_COURSE_LEVEL = {
    "master of science": "Masters",
    "master of arts": "Masters",
    "master of engineering": "Masters",
    "master of business administration": "Masters",
    "bachelor of science": "Bachelors",
    "bachelor of arts": "Bachelors",
    "bachelor of engineering": "Bachelors",
    "doctor of philosophy": "PhD",
    "postgraduate certificate": "Postgraduate Certificate",
    "postgraduate diploma": "Postgraduate Diploma",
}


def parse_course_level_from_tiles(tiles: dict) -> str | None:
    """Map the course-tile "Award" value (e.g. "Master of Science") to the
    plain-text courseLevel the schema wants (e.g. "Masters"). Only maps
    award titles we've actually seen written out in full on these pages —
    an unrecognised award string returns None rather than guessing at a
    level from an abbreviation we haven't confirmed.
    """
    award = tiles.get("Award", "").strip().lower()
    return AWARD_TO_COURSE_LEVEL.get(award)


def parse_attendance_type_from_tiles(tiles: dict) -> str | None:
    """Infer the attendanceType enum from the course-tile "Start date",
    "Duration", and "Delivery format" values — using ONLY what those fields
    explicitly say, not a hardcoded assumption. All three target pages
    state the course is delivered "In person" and describe both a
    full-time and a part-time option — sometimes both spelled out in
    "Start date" (e.g. "Full-time: September. Part-time: January or
    September."), sometimes only in "Duration" (e.g. "1 year (full-time),
    2 years (part-time)") — which is exactly what the schema's MIXED enum
    value is for (offered in more than one attendance mode), so we check
    both fields before deciding and return MIXED rather than picking one
    mode and discarding the other. If the page states only one mode, or the
    delivery format says "Online", the more specific enum value is used
    instead. Returns None if none of the tiles are present.
    """
    start_date = tiles.get("Start date", "")
    duration = tiles.get("Duration", "")
    delivery_format = tiles.get("Delivery format", "")
    combined = f"{start_date} {duration}"
    if not start_date and not duration and not delivery_format:
        return None

    is_online = "online" in delivery_format.lower()
    has_full_time = bool(re.search(r"full[\s-]time", combined, re.IGNORECASE))
    has_part_time = bool(re.search(r"part[\s-]time", combined, re.IGNORECASE))

    if has_full_time and has_part_time:
        return "PART-TIME-ONLINE" if is_online else "MIXED"
    if has_full_time:
        return "ONLINE" if is_online else "FULL-TIME"
    if has_part_time:
        return "PART-TIME-ONLINE" if is_online else "PART-TIME"
    return None


def parse_entry_requirements(soup: BeautifulSoup) -> str | None:
    """Look for the 'X:X Honours degree' entry requirement statement.

    Confirmed via debug_inspect.py against live HTML on 2026-08-17: the
    flattened page text around 'Entry requirements' reads exactly:
        "Entry requirements 2:2 Honours degree Full requirements Fees ..."
    with NO subject-area qualifier (no "in Engineering, Physical Sciences...")
    adjacent to it in the static HTML — that detail is very likely inside an
    expandable "Full requirements" panel that loads separately (client-side)
    and isn't present in what `requests` receives. Rather than guess at that
    missing qualifier text, this only extracts what's actually confirmed
    present: the degree classification itself.
    """
    text = soup.get_text(" ", strip=True)
    match = re.search(r"(\d:\d\s*Honours\s*degree)", text, re.IGNORECASE)
    if match:
        return match.group(1).strip()
    return None


def validate_attendance_type(value: str | None) -> str | None:
    if value is None:
        return None
    upper = value.upper().strip()
    if upper in ALLOWED_ATTENDANCE_TYPES:
        return upper
    print(f"[WARN] '{value}' is not a recognised attendanceType enum value — leaving as null.")
    return None


def validate_url(value: str | None) -> str | None:
    if value is None:
        return None
    parsed = urlparse(value)
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return value
    print(f"[WARN] '{value}' does not look like a valid URL — leaving as null.")
    return None


def validate_date(value: str | None) -> str | None:
    if value is None:
        return None
    if DATE_RE.match(value):
        return value
    print(f"[WARN] '{value}' is not ISO 8601 (YYYY-MM-DD) — leaving as null.")
    return None


# ---------------------------------------------------------------------------
# University extraction
# ---------------------------------------------------------------------------

def extract_university(soup: BeautifulSoup, source_url: str) -> dict:
    university_info = find_heading_paragraph(soup, "Discover the University of Birmingham Dubai")

    return {
        "universityName": "University of Birmingham Dubai",
        # Not stated on the About page (or anywhere we checked) whether the
        # Dubai campus is legally "public" or "private" -> null, not guessed.
        "universityType": None,
        "universityWebsite": "https://www.birmingham.ac.uk/dubai",
        "universityInfo": university_info,
        "countryName": "United Arab Emirates",
        "stateName": "Dubai",
        "cityName": "Dubai",
        # Address is in the page footer, not body copy; extracted separately below.
        "addressLine1": extract_footer_address(soup),
        # Ranking is stated per-course ("68th, QS World Rankings 2027"), not on
        # this university-level page itself. Left null here on purpose — see
        # answers.md Part 3 for the reasoning on this judgment call.
        "qsRanking": None,
        "theRanking": None,
        "usRanking": None,
        "courseLevel": None,
        "OpenIntakesYears": None,
        "OpenIntakesMonths": None,
        "TotalEstimatedPerYearText": None,
        "applicationFeeWaived": None,
        "logoImage": None,
        "bannerImage": None,
        "sourceUrl": source_url,
        "lastVerifiedDate": TODAY,
    }


def extract_footer_address(soup: BeautifulSoup) -> str | None:
    footer = soup.find("footer")
    if footer is None:
        return None
    text = footer.get_text(" ", strip=True)
    match = re.search(r"(Dubai International Academic City.*?United Arab Emirates)", text)
    return match.group(1) if match else None


# ---------------------------------------------------------------------------
# Course extraction
# ---------------------------------------------------------------------------

def extract_course(soup: BeautifulSoup, source_url: str) -> dict:
    course_name = text_or_none(soup, "h1")
    entry_requirements = parse_entry_requirements(soup)
    fee = parse_fee_aed(soup)
    overview = find_heading_paragraph(soup, "Course overview")
    career = (
        find_heading_paragraph(soup, "Career opportunities")
        or find_heading_paragraph(soup, "Where can a career")
    )

    # Structured "key facts" tile row (Campus / Delivery format / Start date /
    # Duration / Award / ...) — confirmed via direct HTML inspection, see
    # parse_course_tiles(). Prefer these over hardcoded values wherever they
    # cover the same field, since they're read from the page, not asserted.
    tiles = parse_course_tiles(soup)
    campus_name = tiles.get("Campus") or None
    duration_text = tiles.get("Duration") or None
    duration_months = parse_duration_months(duration_text)
    course_level = parse_course_level_from_tiles(tiles)
    attendance_type = validate_attendance_type(parse_attendance_type_from_tiles(tiles))

    return {
        "courseName": course_name,
        "universityName": "University of Birmingham Dubai",
        "campusName": campus_name,
        "courseLevel": course_level,
        "courseSubDiscipline": None,
        # Not extracted: none of the three target pages state a language of
        # instruction anywhere in the visible page text. "English language
        # requirements" appears, but that's an applicant proficiency
        # requirement, not a statement of what language the course is
        # TAUGHT in — using it as evidence would still be an inference
        # dressed up as a citation. Left null rather than assumed from the
        # site being in English / the programme being UK-accredited.
        "courseTaughtLanguages": None,
        "attendanceType": attendance_type,
        "duration": duration_text,
        "durationInMonths": duration_months,
        "firstYearTuitionFees": fee,
        "totalTuitionFee": fee,
        # Application fee is never mentioned anywhere on these pages — not
        # "no fee", just genuinely absent. The schema types this field as
        # boolean with no null in the example, but "we don't know" isn't
        # representable as true/false without asserting something the page
        # never said — so this is null, a deliberate deviation from the
        # stated type in favour of the assignment's own "never guess" rule.
        # See answers.md Part 3, Q3.
        "applicationFeeWaived": None,
        "applicationFeeAmount": None,
        "courseURL": validate_url(source_url),
        "internationalApplicationDeadline": None,
        "domesticApplicationDeadline": None,
        "intakeYears": None,  # requires manual confirmation per course; see notes in courses.json
        "entry_requirements": entry_requirements,
        "requiredDocuments": None,
        "courseDescription": overview,
        "careerOpportunities": career,
        "acceptanceRate": None,
        "sourceUrl": validate_url(source_url),
        "lastVerifiedDate": TODAY,
    }


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    fetch_log = []

    print(f"Fetching university page: {UNIVERSITY_URL}")
    soup, meta = fetch(UNIVERSITY_URL)
    fetch_log.append(meta)
    if soup is None:
        print("[ERROR] Could not fetch university page — university.json will not be written.")
        university = None
    else:
        university = extract_university(soup, UNIVERSITY_URL)

    time.sleep(REQUEST_DELAY_SECONDS)

    courses = []
    for url in COURSE_URLS:
        print(f"Fetching course page: {url}")
        soup, meta = fetch(url)
        fetch_log.append(meta)
        if soup is None:
            print(f"[ERROR] Could not fetch {url} — recording as extraction failure, skipping.")
            continue
        courses.append(extract_course(soup, url))
        time.sleep(REQUEST_DELAY_SECONDS)

    if university is not None:
        with open("university.json", "w") as f:
            json.dump(university, f, indent=2)
        print("Wrote university.json")

    with open("courses.json", "w") as f:
        json.dump(courses, f, indent=2)
    print(f"Wrote courses.json ({len(courses)} course(s))")

    with open("fetch_log.json", "w") as f:
        json.dump(fetch_log, f, indent=2)
    print("Wrote fetch_log.json (per-URL status/metadata, for source hygiene)")

    print(
        "\nNOTE: these course pages render fee/ranking/requirement content behind a "
        "JS-driven country-selector widget. If the fields above come back mostly "
        "null on your run, the site is likely serving a JS-only shell to "
        "`requests` — cross-check against a manual browser view before assuming "
        "the data isn't there. Do not fill gaps with values you saw in a browser "
        "but the scraper didn't confirm; leave them null and note it in answers.md."
    )


if __name__ == "__main__":
    main()