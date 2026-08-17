"""
debug_inspect.py — run this locally to see what the real page structure
looks like around 'Entry requirements' and 'Course overview', so we can
fix scraper.py's heading-matching logic against the actual HTML instead
of guessing.

Usage:
    python debug_inspect.py
"""

import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    )
}

url = "https://www.birmingham.ac.uk/dubai/study/postgraduate/subjects/engineering-courses/construction-management-msc"

resp = requests.get(url, headers=HEADERS, timeout=20)
print(f"status: {resp.status_code}, length: {len(resp.text)}\n")

soup = BeautifulSoup(resp.text, "lxml")

# 1. List every heading tag (h1-h4) on the page, in order, with a short
#    preview of what immediately follows it in the HTML tree.
print("=" * 70)
print("ALL HEADINGS FOUND ON PAGE")
print("=" * 70)
import re
headings = soup.find_all(re.compile("^h[1-4]$"))
print(f"Total headings found: {len(headings)}\n")

for i, h in enumerate(headings):
    text = h.get_text(strip=True)
    if not text:
        continue
    next_sib = h.find_next_sibling()
    next_sib_desc = f"<{next_sib.name}>" if next_sib else "None"
    parent_tag = h.parent.name if h.parent else "None"
    print(f"[{i}] <{h.name}> \"{text[:60]}\"")
    print(f"     parent=<{parent_tag}>  next_sibling={next_sib_desc}")

# 2. Specifically dump raw HTML around "Course overview" and
#    "Entry requirements" so we can see the exact nesting.
print("\n" + "=" * 70)
print("RAW HTML AROUND 'Course overview'")
print("=" * 70)
for h in headings:
    if "course overview" in h.get_text(strip=True).lower():
        # print this heading's parent's HTML (first 1500 chars)
        print(str(h.parent)[:1500])
        break
else:
    print("No heading containing 'Course overview' found.")

print("\n" + "=" * 70)
print("RAW HTML AROUND 'Entry requirements'")
print("=" * 70)
for h in headings:
    if "entry requirements" in h.get_text(strip=True).lower():
        print(str(h.parent)[:1500])
        break
else:
    print("No heading containing 'Entry requirements' found.")

# 4. Dump the raw flattened text (first 400 chars after the heading) around
#    'Entry requirements' and 'Course overview', so we can see exactly what
#    text appears between the heading and the next period.
print("\n" + "=" * 70)
print("FLATTENED TEXT AFTER 'Entry requirements' (first 500 chars)")
print("=" * 70)
full_text = soup.get_text(" ", strip=True)
idx = full_text.lower().find("entry requirements")
if idx != -1:
    print(repr(full_text[idx:idx + 500]))
else:
    print("Not found in flattened text.")

print("\n" + "=" * 70)
print("FLATTENED TEXT AFTER 'Course overview' (first 500 chars)")
print("=" * 70)
idx2 = full_text.lower().find("course overview")
if idx2 != -1:
    print(repr(full_text[idx2:idx2 + 500]))
else:
    print("Not found in flattened text.")

print("\n" + "=" * 70)
print("FLATTENED TEXT AFTER 'Career opportunities' (first 500 chars)")
print("=" * 70)
idx3 = full_text.lower().find("career opportunities")
if idx3 != -1:
    print(repr(full_text[idx3:idx3 + 500]))
else:
    print("Not found in flattened text.")

# 5. Also dump the actual raw HTML immediately surrounding the entry
#    requirements callout (the '2:2 Honours degree' bit), searched directly
#    rather than assumed.
print("\n" + "=" * 70)
print("RAW HTML CONTAINING 'Honours degree'")
print("=" * 70)
honours_tag = soup.find(string=re.compile("Honours degree", re.IGNORECASE))
if honours_tag:
    container = honours_tag.parent
    # print a few levels up for context
    for _ in range(3):
        if container.parent:
            container = container.parent
    print(str(container)[:2000])
else:
    print("No text containing 'Honours degree' found.")