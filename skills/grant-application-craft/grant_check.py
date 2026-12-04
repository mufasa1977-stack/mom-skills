#!/usr/bin/env python3
"""
grant_check.py -- the grant-application-craft laws as a runnable check.

Enforces grant-application-craft (SKILL.md LAWS 1, 2 + "Common disqualifiers" + "The tracker").

Usage:
  python grant_check.py DRAFT.md [--word-limit N] [--prev-funder "NAME"]... [--request 40000]
  python grant_check.py --tracker TRACKER.md
  python grant_check.py --selftest

What it checks on a DRAFT (facts only, never taste):
  placeholder-stat   LAW 1: "verify later", "TBD", "XX%", "[citation needed]", "approximately N% (verify"
  unsourced-number   LAW 2: a percentage or a 3+ digit count in a sentence with no "(Source, YEAR)" in it
  prev-funder        disqualifier: the draft still names a funder from an earlier application
  word-limit         disqualifier: over the limit (portals truncate silently)
  budget-sum         disqualifier: the "$" line items under a Budget heading do not add up to --request
  capacity-promise   LAW 6 (ADVISORY only, never fails): "we will serve N ..." is a reporting obligation

What it checks on a TRACKER:
  status is one of the six allowed values; deadline is YYYY-MM-DD; next action is not blank
  (unless the row is SKIP or closed); a Submitted row carries its submitted date.

EXIT: 0 = clean, 1 = at least one violation (each one printed with its line), 2 = usage / unreadable file.
Standard library only. Reads files, writes nothing.
"""
import argparse
import re
import sys

STATUSES = ["Found", "Qualified - APPLY", "Qualified - SKIP", "Drafting", "Submitted", "Awarded / Declined",
            "Awarded", "Declined"]

PLACEHOLDER = re.compile(
    r"verify\s+later|\bTBD\b|\bTK\b|\bX{2,}\s*%|\[\s*citation needed\s*\]|\[\s*source\s*\??\s*\]|"
    r"\(\s*source\s*\?\s*\)|\bplaceholder\b|\(\s*verify\b|\bneed(s)? (a )?source\b", re.I)
SOURCE = re.compile(r"\([^()]*\b(19|20)\d{2}\b[^()]*\)")
PERCENT = re.compile(r"\b\d+(\.\d+)?\s*(%|percent\b)", re.I)
COUNT = re.compile(r"(?<![$\w.,/-])(\d{1,3}(,\d{3})+|\d{3,})(?![\w/-]|\.\d|,\d)")
YEAR = re.compile(r"^(19|20)\d{2}$")
MONEY = re.compile(r"\$\s*(\d{1,3}(?:,\d{3})+|\d+)(\.\d{1,2})?")
PROMISE = re.compile(r"\bwe will (serve|house|transport|provide|complete|enroll)\b[^.]*\b\d", re.I)
HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.*)$")
WORDS = re.compile(r"\b[\w'-]+\b")


def norm_status(s):
    return re.sub(r"\s*[–—-]\s*", " - ", s.strip()).strip()


def split_sentences(line):
    return [s for s in re.split(r"(?<=[.!?])\s+(?=[A-Z\"'(\[])", line) if s.strip()]


def check_draft(text, word_limit=None, prev_funders=(), request=None):
    """Return (violations, advisories); each item is (rule, line_no, message)."""
    bad, adv = [], []
    in_budget, in_code, budget_total, budget_lines = False, False, 0.0, 0
    lines = text.splitlines()
    for n, raw in enumerate(lines, 1):
        line = raw.rstrip()
        if line.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        h = HEADING.match(line)
        if h:
            in_budget = bool(re.search(r"\bbudget\b", h.group(1), re.I))
            continue
        if PLACEHOLDER.search(line):
            bad.append(("placeholder-stat", n, "placeholder / unverified figure: " + line.strip()[:110]))
        for f in prev_funders:
            if f and f.lower() in line.lower():
                bad.append(("prev-funder", n, "still names an earlier funder '%s'" % f))
        if in_budget:
            is_total = bool(re.search(r"\b(total|request(ed)?|sum)\b", line, re.I))
            for m in MONEY.finditer(line):
                if not is_total:
                    budget_total += float(m.group(1).replace(",", "") + (m.group(2) or ""))
                    budget_lines += 1
            continue  # budget lines carry reasoning, not citations
        if line.lstrip().startswith("|"):
            continue  # tables are judged by the tracker check, not the prose check
        for sent in split_sentences(line):
            if SOURCE.search(sent):
                continue
            hit = PERCENT.search(sent)
            if not hit:
                for m in COUNT.finditer(sent):
                    if not YEAR.match(m.group(1)):
                        hit = m
                        break
            if hit:
                bad.append(("unsourced-number", n,
                            "'%s' has no (Source, YEAR) in its sentence: %s" % (hit.group(0).strip(), sent.strip()[:90])))
            if PROMISE.search(sent):
                adv.append(("capacity-promise", n, "a numeric promise becomes a reporting obligation: " + sent.strip()[:90]))
        # a sourced sentence can still carry a promise
        if SOURCE.search(line) and PROMISE.search(line) and not any(a[1] == n for a in adv):
            adv.append(("capacity-promise", n, "a numeric promise becomes a reporting obligation: " + line.strip()[:90]))
    if word_limit is not None:
        wc = len(WORDS.findall(text))
        if wc > word_limit:
            bad.append(("word-limit", 0, "%d words, limit %d (over by %d)" % (wc, word_limit, wc - word_limit)))
    if request is not None:
        if budget_lines == 0:
            bad.append(("budget-sum", 0, "--request given but no '$' line items found under a Budget heading"))
        elif abs(budget_total - request) > 0.005:
            bad.append(("budget-sum", 0, "line items add to $%s, request is $%s (off by $%s)" % (
                format(budget_total, ",.2f"), format(request, ",.2f"), format(budget_total - request, ",.2f"))))
    return bad, adv


def check_tracker(text):
    bad, header, rows = [], None, 0
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line.startswith("|"):
            if header and rows:
                break  # the table ended; the Decisions log below is free text
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if header is None:
            low = [c.lower() for c in cells]
            if "status" in low and "deadline" in low:
                header = low
            continue
        if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
            continue
        rows += 1
        cells += [""] * (len(header) - len(cells))
        row = dict(zip(header, cells))
        name = row.get("funder", "?") or "?"
        status = norm_status(row.get("status", ""))
        if status not in STATUSES:
            bad.append(("status", n, "%s: status '%s' is not one of the six allowed values" % (name, row.get("status", ""))))
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", row.get("deadline", "")):
            bad.append(("deadline", n, "%s: deadline '%s' is not YYYY-MM-DD" % (name, row.get("deadline", ""))))
        closed = status in ("Qualified - SKIP", "Awarded / Declined", "Awarded", "Declined")
        if not closed and not row.get("next action", "").strip():
            bad.append(("next-action", n, "%s: blank next action - give it a verb or move it to SKIP" % name))
        if status == "Submitted" and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", row.get("submitted", "")):
            bad.append(("submitted-date", n, "%s: status Submitted with no submitted date" % name))
    if header is None:
        bad.append(("tracker", 0, "no table with Status and Deadline columns found"))
    elif rows == 0:
        bad.append(("tracker", 0, "tracker table has no rows"))
    return bad


GOOD_DRAFT = """# Need statement

Adults in the county recovering from opioid use disorder lack stable housing.
Overdose deaths reached 1,240 residents (PA Dept. of Health, 2025). The waitlist
for certified beds is 14 weeks (County Opioid Settlement Report, 2025).
Our vans completed 3,812 rides last year (internal dispatch log, 2025).
Founded in 2019, we serve two counties.

## Budget narrative

- Driver wages: $22,000
- Fuel: $8,000
- Insurance: $10,000

Total request: $40,000
"""

BAD_STAT = "# Need\n\nRoughly 40% of residents lack transport.\n"
BAD_PLACEHOLDER = "# Need\n\nApproximately 40% (verify later) of clients miss visits.\n"
BAD_COUNT = "# Need\n\nThere are 1,240 residents on the waitlist.\n"
BAD_FUNDER = "# Fit\n\nWe are grateful to the Example Foundation for this chance.\n"
BAD_BUDGET = "# Budget\n\n- Wages: $22,000\n- Fuel: $8,000\n\nTotal request: $40,000\n"
PROMISE_DRAFT = "# Outcomes\n\nWe will serve 200 clients (internal capacity plan, 2026).\n"

GOOD_TRACKER = """| Funder | Amount | Deadline | Status | Next action | Submitted |
|---|---|---|---|---|---|
| State program | $40,000 | 2026-09-15 | Drafting | Request letter from case manager | |
| County fund | $25,000 | 2026-10-01 | Qualified – APPLY | Confirm certification date | |
| Example Foundation | $7,500 | 2026-08-22 | Submitted | Follow up 30 days out | 2026-08-20 |
| Old one | $2,000 | 2026-07-01 | Qualified – SKIP | | |

## Decisions log
| 2026-07-01 | Old one | SKIP | too small |
"""
BAD_TRACKER = """| Funder | Amount | Deadline | Status | Next action | Submitted |
|---|---|---|---|---|---|
| A | $1 | Sept 15 | Drafting | Call them | |
| B | $1 | 2026-10-01 | In progress | Call them | |
| C | $1 | 2026-10-01 | Drafting | | |
| D | $1 | 2026-10-01 | Submitted | Follow up | |
"""


def selftest():
    ok = True

    def row(label, got, want):
        nonlocal ok
        good = got == want
        ok = ok and good
        print("  [%s] %s (got %r, want %r)" % ("PASS" if good else "FAIL", label, got, want))

    def rules(text, **kw):
        return sorted({b[0] for b in check_draft(text, **kw)[0]})

    row("clean draft passes, budget adds up", rules(GOOD_DRAFT, request=40000, prev_funders=["Example Foundation"]), [])
    row("unsourced percentage fires", rules(BAD_STAT), ["unsourced-number"])
    row("placeholder stat fires", "placeholder-stat" in rules(BAD_PLACEHOLDER), True)
    row("unsourced count fires", rules(BAD_COUNT), ["unsourced-number"])
    row("a bare year is not a statistic", rules("# H\n\nFounded in 2019, we serve two counties.\n"), [])
    row("leftover funder name fires", rules(BAD_FUNDER, prev_funders=["Example Foundation"]), ["prev-funder"])
    row("same text, no funder named: quiet", rules(BAD_FUNDER), [])
    row("budget off by 10,000 fires", rules(BAD_BUDGET, request=40000), ["budget-sum"])
    row("word limit fires", rules(GOOD_DRAFT, word_limit=10), ["word-limit"])
    row("word limit with headroom: quiet", rules(GOOD_DRAFT, word_limit=5000), [])
    b, a = check_draft(PROMISE_DRAFT)
    row("capacity promise is advisory, never a failure", (len(b), [x[0] for x in a]), (0, ["capacity-promise"]))
    row("good tracker passes (en dash status, closed row blank action)", check_tracker(GOOD_TRACKER), [])
    row("bad tracker: all four rules fire", sorted(x[0] for x in check_tracker(BAD_TRACKER)),
        ["deadline", "next-action", "status", "submitted-date"])
    row("no table = failure, not silence", [x[0] for x in check_tracker("just notes\n")], ["tracker"])
    print("SELFTEST " + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description="Check a grant draft or tracker against the grant-application-craft laws.")
    ap.add_argument("draft", nargs="?")
    ap.add_argument("--tracker")
    ap.add_argument("--word-limit", type=int)
    ap.add_argument("--prev-funder", action="append", default=[])
    ap.add_argument("--request", type=float)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    if not a.draft and not a.tracker:
        ap.print_usage()
        return 2
    bad, adv = [], []
    try:
        if a.draft:
            with open(a.draft, encoding="utf-8", errors="replace") as f:
                b, adv = check_draft(f.read(), a.word_limit, a.prev_funder, a.request)
            bad += b
        if a.tracker:
            with open(a.tracker, encoding="utf-8", errors="replace") as f:
                bad += check_tracker(f.read())
    except OSError as e:
        print("cannot read: %s" % e)
        return 2
    for rule, n, msg in adv:
        print("  ADVISORY [%s] line %s: %s" % (rule, n or "-", msg))
    for rule, n, msg in bad:
        print("  FAIL [%s] line %s: %s" % (rule, n or "-", msg))
    print("grant_check: %s (%d violation(s), %d advisory)" % ("FAIL" if bad else "PASS", len(bad), len(adv)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
