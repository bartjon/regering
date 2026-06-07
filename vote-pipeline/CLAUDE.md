# Belgian Chamber vote-extraction pipeline

Turns dekamer.be plenary reports into structured roll-call vote data
(who voted Ja / Nee / Onthouding on each nominal vote), with each member's
party resolved as of the sitting date.

## Pipeline (in order)

1. **Ingest HTML, not PDF.** The Chamber publishes each plenary report as
   Word-generated HTML that contains the full roll-call inline. Parsing HTML
   avoids the column/table-linearisation problems that PDFs reintroduce.
   `ingest_dekamer_to_spaces.py` downloads raw bytes into DigitalOcean Spaces.
2. **Decode encoding first.** Source is Windows-1252 / Latin-1. Decode to UTF-8
   before anything else — this is what un-garbles accented names
   (Prévot, Matheï, Désir). Skipping it is the main cause of "corrupt" votes.
3. **HTML → text, then normalise whitespace** so entries that wrap mid-name
   across lines become whole again.
4. **Segment** on stable headers: slice from "DETAIL DES VOTES NOMINATIFS",
   split on "Vote nominatif: N", then split each block into its
   Ja / Nee / Onthouding spans.
5. **Resolve names against a roster** (roster-anchoring) rather than trusting
   raw tokens. Fuzzy-match catches residual encoding glitches.
6. **Validate counts.** Each vote prints its totals twice (inline summary
   table + detail header). Assert `len(parsed_names) == stated_count` and flag
   mismatches instead of failing silently.
7. **Attach party with an as-of join** against effective-dated affiliations
   (`roster.py`), using the sitting date.

## Non-obvious decisions (do not "simplify" these away)

- Names in roll-calls are **surname-first with multi-word particles**
  ("Van der Straeten Tinne", "De Croo Alexander"). You CANNOT tokenise on
  spaces to split surname from given name — match the whole known string.
- Commas reliably separate members and never appear *inside* a roll-call name,
  so comma-splitting is the right primitive AFTER whitespace normalisation.
- Party is **not** in the roll-call. Harvest it from debate speaker tags
  ("Lode Vereeck (VB):") which are date-stamped, and store affiliations as
  effective-dated records (SCD Type 2) so members who switch party are versioned.
- Speaker tags are **given-name-first**; roll-calls are **surname-first**.
  Matching between them is fuzzy, not exact.

## Files

- `ingest_dekamer_to_spaces.py` — crawler → DigitalOcean Spaces (raw HTML).
- `parse_votes.py` — decode + segment + roster-anchored resolve + count check.
- `roster.py` — party harvesting + effective-dated affiliation table (as-of lookup).

## Data source notes

- Report URL pattern observed: `/doc/PCRI/html/{legislature}/ip{sitting:03d}x.html`
  (inferred from one URL — verify against the Chamber's listing pages).
- Public records; respect robots.txt and keep request rates polite.

## Open items / TODO

- Confirm the URL pattern and add committee-report + annex URL families.
- Source authoritative party-switch dates (speaker-tag harvest is a starting
  point, not ground truth).
- Decide structured output format (parquet vs DB) and write the loader.
