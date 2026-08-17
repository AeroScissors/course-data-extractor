# Part 3 — Data judgment

**1. A field I couldn't find, and what I checked before marking it null**

`intakeYears` is `null` on all three courses. The course pages state intake **months** (e.g. "Full-time: September. Part-time: January or September.") but only one of the three pages states a specific **year** anywhere on the page (the Renewable Energy Engineering fees panel says "September 2026"); the other two never pair a month with a year in the visible content. Building the schema's `[{year, month[]}]` structure for those two would mean guessing which year "September" refers to — so the field stays `null` rather than filled in from what I could infer or see once in a browser. Same standard for `applicationFeeAmount` and both deadline fields: the "Application process" section links to a generic "How to apply" page but never states a fee or deadline, and the university page has no blanket policy either — so all three stayed `null`.

**2. A place the site gave two different numbers for the same thing**

I didn't find one. I checked the two places most likely to disagree: the tuition fee, which appears twice on each course page (a summary tile and a detailed fees panel) and matches exactly both times (AED 155,483 full-time / AED 77,742 part-time), and the QS ranking, which appears once per page but is identical across all three courses (68th, QS World Rankings 2027) since they're all the same university. I also tested the "Where are you applying from?" country selector next to the fee figures — switching it from the UK default to India didn't change the number, though the widget is clearly built to show different fees for different applicant regions on other programmes, so a scraper that only reads the default card without checking whether it changes per region could still miss a real conflict on a different course. I'd rather report "no conflict found, here's what I checked" than manufacture one to fit the question.

**3. Distinguishing "no application fee" from "application fee not mentioned"**

I only extracted "no fee" if the page explicitly says so (e.g. "there is no application fee," or a fee card showing "AED 0"/"Free"). None of the three course pages state anything about an application fee, positive or negative, so `applicationFeeWaived` is `null`, not `false` — setting it `false` would assert something the page never said, even though the schema types this field as `boolean` with no null in the example.
