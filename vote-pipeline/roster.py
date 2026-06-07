#!/usr/bin/env python3
"""Member roster + party affiliations for the Chamber vote pipeline.

Two jobs (see CLAUDE.md):
1. Harvest member -> party tags from debate speaker lines, e.g. "Lode Vereeck (VB):".
   These are date-stamped by the sitting, so they feed a time-versioned roster.
2. Hold affiliations as effective-dated records (slowly-changing-dimension /
   SCD Type 2) and answer "what party did X belong to on date D?" via an
   as-of lookup, correctly handling members who switch party mid-term.

Speaker tags are given-name-first ("Lode Vereeck") while roll-calls are
surname-first ("Vereeck Lode"), so matching between the two is fuzzy, not exact.
"""

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

# Capture "Firstname Lastname (PARTY):" speaker tags. Party may contain
# letters, &, -, spaces (e.g. cd&v, Ecolo-Groen, Open Vld, PVDA-PTB, Les Engagés).
SPEAKER_TAG = re.compile(
    # First word must be capitalised; subsequent words may start lower (van, der, de, \u2026)
    r"([A-Z\u00c0-\u017f][\w'\u2019\u00c0-\u017f-]+(?:\s+[\w'\u2019\u00c0-\u017f-]+){0,4})"
    r"\s*\(([A-Za-z&][\w&\u00c0-\u017f .\-]*)\)\s*:"
)


def harvest_party_tags(text):
    """Return a list of (speaker_name, party) found in debate speaker lines."""
    seen = []
    for m in SPEAKER_TAG.finditer(text):
        name = re.sub(r"\s+", " ", m.group(1)).strip()
        party = m.group(2).strip()
        seen.append((name, party))
    return seen


@dataclass
class Affiliation:
    person: str
    party: str
    valid_from: date
    valid_to: Optional[date] = None  # None == open-ended (current)

    def covers(self, d: date) -> bool:
        # half-open interval [valid_from, valid_to): a switch date resolves to
        # exactly one party, no double-counting.
        return self.valid_from <= d and (self.valid_to is None or d < self.valid_to)


@dataclass
class AffiliationTable:
    rows: list = field(default_factory=list)

    def observe(self, person: str, party: str, d: date):
        """Record that `person` belonged to `party` on date `d`, opening or
        closing intervals as needed. Call in chronological order per person."""
        current = [r for r in self.rows if r.person == person and r.valid_to is None]
        if not current:
            self.rows.append(Affiliation(person, party, d))
            return
        row = current[-1]
        if row.party == party:
            if d < row.valid_from:
                row.valid_from = d  # earlier evidence of the same affiliation
            return
        # party changed: close the old interval at d, open a new one
        row.valid_to = d
        self.rows.append(Affiliation(person, party, d))

    def as_of(self, person: str, d: date) -> Optional[str]:
        """Party for `person` on date `d`, or None if unknown for that date."""
        for r in self.rows:
            if r.person == person and r.covers(d):
                return r.party
        return None

    def gaps_and_overlaps(self):
        """Return data-quality warnings: overlapping or gapped intervals."""
        warnings = []
        by_person = {}
        for r in self.rows:
            by_person.setdefault(r.person, []).append(r)
        for person, rows in by_person.items():
            rows = sorted(rows, key=lambda r: r.valid_from)
            for a, b in zip(rows, rows[1:]):
                if a.valid_to is None or a.valid_to > b.valid_from:
                    warnings.append(f"{person}: overlapping intervals")
                elif a.valid_to < b.valid_from:
                    warnings.append(f"{person}: gap between intervals")
        return warnings


if __name__ == "__main__":
    # tiny demo of a party switch
    t = AffiliationTable()
    t.observe("Smeets An", "PartyA", date(2024, 9, 1))
    t.observe("Smeets An", "PartyA", date(2025, 1, 15))
    t.observe("Smeets An", "PartyB", date(2025, 3, 10))  # switched
    print("2024-12-01:", t.as_of("Smeets An", date(2024, 12, 1)))  # PartyA
    print("2025-03-10:", t.as_of("Smeets An", date(2025, 3, 10)))  # PartyB (switch day)
    print("2025-06-01:", t.as_of("Smeets An", date(2025, 6, 1)))   # PartyB
    print("warnings:", t.gaps_and_overlaps())
