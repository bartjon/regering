#!/usr/bin/env python3
"""Parse nominal votes (naamstemmingen / votes nominatifs) from dekamer.be
plenary reports into structured records, with built-in count validation.

Design notes (see CLAUDE.md for the why):
- Source is Windows-1252; decode to UTF-8 first or accented names corrupt.
- Roll-call names are surname-first with multi-word particles, so we resolve
  whole comma-separated entries against a roster instead of tokenising.
- Each vote's total is printed, so we assert parsed count == stated count.

Usage:
    pip install beautifulsoup4          # rapidfuzz optional, improves matching
    python parse_votes.py report.html [roster.txt]

`report.html` may be raw HTML (Windows-1252) or already-extracted text.
`roster.txt` is one canonical "Surname Firstname" per line (optional; without
it, names are returned as parsed and only count-validation runs).
"""

import json
import re
import sys
import difflib

# --- category markers: (label, regex capturing the stated count) -------------
CATEGORIES = [
    ("yes",     re.compile(r"\bJa\s+(\d+)\s+Oui\b")),
    ("no",      re.compile(r"\bNee\s+(\d+)\s+Non\b")),
    ("abstain", re.compile(r"\bOnthoudingen\s+(\d+)\s+Abstentions\b")),
]
VOTE_HEADER = re.compile(r"(?:Naamstemming\s*[-\u2013]\s*)?Vote nominatif\s*:\s*(\d+)")
DETAIL_ANCHOR = re.compile(r"DETAIL DES VOTES NOMINATIFS|DETAIL VAN DE NAAMSTEMMINGEN", re.I)


def decode_html(raw):
    """Decode raw bytes as Windows-1252, falling back to UTF-8."""
    if isinstance(raw, str):
        return raw
    for enc in ("cp1252", "latin-1", "utf-8"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def html_to_text(html):
    """Strip HTML to text. Uses BeautifulSoup if present, else a crude fallback."""
    try:
        from bs4 import BeautifulSoup
        return BeautifulSoup(html, "html.parser").get_text(separator=" ")
    except ImportError:
        return re.sub(r"<[^>]+>", " ", html)


def _flatten(text):
    """Collapse all whitespace runs to single spaces (rejoins wrapped names)."""
    return re.sub(r"\s+", " ", text).strip()


def _best_match(token, roster):
    """Return (name, score in 0..1) of the closest roster entry."""
    try:
        from rapidfuzz import process, fuzz
        name, score, _ = process.extractOne(token, roster, scorer=fuzz.ratio)
        return name, score / 100.0
    except ImportError:
        m = difflib.get_close_matches(token, roster, n=1, cutoff=0.0)
        if not m:
            return None, 0.0
        return m[0], difflib.SequenceMatcher(None, token, m[0]).ratio()


def resolve_name(token, roster, threshold):
    """Map a parsed token to a canonical roster name. Returns (name, how)."""
    token = token.strip(" .,")
    if not roster:
        return token, "raw"
    if token in roster:
        return token, "exact"
    name, score = _best_match(token, roster)
    if name and score >= threshold:
        return name, "fuzzy"
    return token, "unknown"


def _split_names(blob, roster, threshold):
    names, flags = [], []
    for raw in blob.split(","):
        tok = raw.strip(" .,\u00a0")
        if not tok or not re.search(r"[A-Za-z\u00c0-\u017f]", tok):
            continue
        name, how = resolve_name(tok, roster, threshold)
        names.append(name)
        flags.append(how)
    return names, flags


def _parse_block(block, roster, threshold):
    # locate each category marker present in the block, in document order
    found = []
    for label, rx in CATEGORIES:
        m = rx.search(block)
        if m:
            found.append((m.start(), m.end(), label, int(m.group(1))))
    found.sort()
    out = {"counts": {}, "names": {}, "match_flags": {}, "issues": []}
    for i, (s, e, label, count) in enumerate(found):
        nxt = found[i + 1][0] if i + 1 < len(found) else len(block)
        names, flags = _split_names(block[e:nxt], roster, threshold)
        out["counts"][label] = count
        out["names"][label] = names
        out["match_flags"][label] = flags
        if len(names) != count:
            out["issues"].append(
                f"{label}: parsed {len(names)} names but header says {count}")
        unknown = sum(1 for f in flags if f == "unknown")
        if unknown:
            out["issues"].append(f"{label}: {unknown} name(s) not matched to roster")
    out["valid"] = not out["issues"]
    return out


def parse_vote_detail(text, roster=None, threshold=0.86):
    """Parse the vote-detail section of a report into a list of vote records."""
    roster = set(roster) if roster else None
    text = _flatten(text)
    anchor = DETAIL_ANCHOR.search(text)
    if anchor:
        text = text[anchor.end():]
    headers = list(VOTE_HEADER.finditer(text))
    results = []
    for i, m in enumerate(headers):
        start = m.end()
        end = headers[i + 1].start() if i + 1 < len(headers) else len(text)
        rec = {"vote": int(m.group(1))}
        rec.update(_parse_block(text[start:end], roster, threshold))
        results.append(rec)
    return results


def load_roster(path):
    with open(path, encoding="utf-8") as f:
        return [line.strip() for line in f if line.strip()]


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 1
    with open(argv[1], "rb") as f:
        raw = f.read()
    text = html_to_text(decode_html(raw)) if argv[1].lower().endswith((".html", ".htm")) \
        else decode_html(raw)
    roster = load_roster(argv[2]) if len(argv) > 2 else None
    votes = parse_vote_detail(text, roster)
    invalid = [v["vote"] for v in votes if not v["valid"]]
    print(json.dumps(votes, ensure_ascii=False, indent=2))
    print(f"\nparsed {len(votes)} votes; "
          f"{len(invalid)} need review: {invalid}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
