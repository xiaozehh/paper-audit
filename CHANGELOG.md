# Changelog

## [Unreleased]

## [0.1.0] - 2026-12-18

First public release (alpha). Everything below "Unreleased" in earlier notes is included.

### Added
- Vision second path for tables (api: Anthropic/OpenAI images; agent-hosted: task images):
  cells where it disagrees with the text layer become extraction-uncertain.
- Shifted-copy detection for dense curves (detrended residual correlation on fixed windows with
  unshifted and shuffled controls); `paperaudit refit` (with leave-one-out sensitivity) and
  `paperaudit external` (comparison with sourced reference points).
- `paperaudit repo`: static audit of a paper's code (test-split leakage, results typed as
  literals in plotting code, unseeded randomness; an inaccessible repository is a finding).
- PubPeer search links in `needs.md`, `paperaudit pubpeer` for counts recorded by hand (no
  scraping; PubPeer's API is keyed).
- Evaluation: `paperaudit evalset public` (openly licensed works with Crossref correction or
  retraction notices), `evalset blind` / `evalset score` (known-negative false positives,
  confirm rate, time; no fraud-detection rate).
- Ledger holds images and identity facts; version relations and number diffs between versions;
  OCR second path (`paperaudit verify`); per-detector cost/yield (`paperaudit costs`);
  domain rules for materials, quantum optics and video/display; method-review proposals.
- English user guide (`docs/user_guide.md`).

### Changed
- Pushing a `v*` tag builds the package and attaches it to the GitHub Release; PyPI/TestPyPI
  publishing is a manual workflow dispatch once a trusted publisher is configured.

## Earlier unreleased work

### Changed
- PDF stack is pdfplumber / pdfminer.six (MIT) and pypdfium2 (Apache-2.0/BSD-3) instead of
  PyMuPDF, which is AGPL-licensed and would impose copyleft terms on an MIT project.

### Added
- `paperaudit bench inject [--hard]`: synthetic papers with one known injected error each
  (summary row, out-of-domain value, duplicated row, impossible statistics) plus clean papers;
  reports detection per type and false positives. A word row directly above numeric rows is now
  kept in the table region (narrow tables were cut off at their header).
- Refuter role (another model family in api mode) that can only contest findings; stable
  finding ids; `paperaudit review list/decide` with decisions re-applied on every run; root
  causes and a direction count per root cause in the report.
- `paperaudit investigate authors / candidates / fetch`: seed authors → human confirmation →
  ranked candidate works with same-person tiers and reasons → human selection (budget) → open
  copies into `corpus/`, expansion edges logged with triggers.
- `consistency.text_vs_tables` v1: a text number equal to a recomputed summary marks the
  printed summary as a probable misprint (benign evidence); claim numbers found in no table are
  flagged for review.
- Paper sets (`paperaudit set add/run`): each paper audited, then compared pairwise (table rows,
  rare numbers, calibrated curves) with P questions answered from citations and labels, and a
  recurrence table (detectors with hits in ≥2 papers are marked R) in `CORPUS.md`.
- One-hop provenance in `paperaudit case run`: numbered reference lists, citation markers in
  table rows/columns, cited papers from `inbox/` (matched by DOI or title) or an open copy
  (Unpaywall), baseline numbers looked up in the cited tables: copied / misassigned_rows /
  partial / not_found; `needs.md` lists what is missing.
- LLM layer: providers (Anthropic, OpenAI and compatible servers, fake), prompt-hash cache,
  one task protocol for `api` and `agent-hosted` modes (`paperaudit tasks list/show/submit`),
  verbatim-quote check. Claim card and table semantics are proposals: they only fill labels
  the rules left empty and the findings that depend on them require human review.
- Adjudicator: rules.yaml rules mapped to named functions, applied to every finding.
- `paperaudit case run` and `paperaudit run --llm …`.
- `extract.curves` (EXT-07): vector plot boxes, major ticks, tick labels (powers of ten with
  superscripts), linear/log calibration with residuals; line series (segment joining, clipped
  lines, lines exported as filled outlines), markers (shape groups, triangle centre convention
  chosen against the line vertices), bar charts (value at the bar end; categorical x leaves
  only y calibrated), error bars, legend and grid removal; tick labels drawn as
  glyph outlines are read by OCR (optional `ocr` extra, ≥3 labels required). Curves go to
  `curves.json` and the ledger; the report lists figures, panels and axis calibration.
- Detector `dup.curves_intra`: calibrated curves that carry the same points in different panels
  or figures.
- End-to-end single-paper slice: `paperaudit run PDF` writes `ledger.sqlite`, `tables.json`,
  `findings.json`, `logs/audit_run.jsonl`, evidence crops with the anchored cells outlined, and
  `report/REPORT.md` (coverage table, open findings with direction tags, explained findings,
  extraction notes; intent assessment left empty).
- Table cells become ledger values with metric (column, row, or caption if units agree), method
  and own-method flag (`extract.table_values`).
- Detectors `recompute.derived` (Average/Mean/Total rows and columns, interval arithmetic,
  median / geometric-mean / all-rows / truncation alternatives), `stats.constraints`
  (min ≤ mean ≤ max, SD bound), `dup.table_rows` (identical numeric rows/columns);
  `range.metric_domain` now runs on table cells and treats a column that is mostly out of domain
  as a wrong label.
- Tables: second header line under a rule ("BD-rate (%)  BD-PSNR (dB)"), spanning labels assigned
  by repetition of the row below/above, partial (cmidrule) rules ignored for header detection,
  columns defined only by value rows; captions: rows with tabular spacing are not prose.
- Issue templates (bug, false positive/negative, detector proposal), PR template,
  SECURITY.md, CODE_OF_CONDUCT.md, AGENTS.md / CLAUDE.md for coding agents.
- Private regression harness (`PAPERAUDIT_PRIVATE_FIXTURES`, `docs/private_fixtures.md`).
- mypy in CI and pre-commit; release workflow with PyPI trusted publishing.
- `extract.captions`: caption detection (punctuation, bold or upper-case labels; sentences such as
  "Fig. 4 shows" are mentions), caption text with continuation lines, figure/table region
  estimation with recorded basis, panel letters, equation numbers, supplementary and Roman labels,
  in-text mention index. `PdfDocument.graphics()` exposes lines, rects, curves and images.
- `extract.tables`: table reconstruction inside located regions — columns from the projection of
  data rows, phrase-based spanning headers (`Dataset 1 / PSNR`), raw/parsed/precision/bbox per
  cell, empty and text cells, `extraction_uncertain` for multi-value cells and straddling words,
  split sign glyphs joined with a note, footnotes, continued tables across pages.
- `extract.images`: image objects via pypdfium2 with decoded-pixel sha256, 64-bit DCT perceptual
  hashes in eight orientations, roles (logo = same pixels at the same position on most pages;
  decorative; content), weak photo/chart hint with raw features, figure association, and
  candidate duplicate pairs (exact, rescaled, mirrored/rotated).
- `eval.extract_bench` and `paperaudit bench extract`: scores table extraction against a gold set
  kept outside the repository (`PAPERAUDIT_GOLD`); headline metric `confident_wrong` (a different
  number reported with status ok), plus correct/uncertain/missing numbers, text cells, detection
  and shape agreement.
- Extraction fixes driven by the private gold set (each with a synthetic regression test):
  sub/superscripts attached to their line; rules (lines, thin rects, flat curves) mark the header
  end and table body; full-width tables whose cells leave the gutter empty; caption continuation
  found by geometry; script-aware cells (asymmetric uncertainties ignored with a note); split
  signs and letter-spaced decimal points joined; vertically merged text cells shared; group labels
  filled down (never value cells); duplicate captions resolved by caption-likeness; words outside
  the visible page ignored with a note; word gaps relative to font size.
- Safety gates: a header with more cells than detected columns, or many fragment rows, marks all
  values of the table `extraction_uncertain`.
- `acquire.http`: stdlib HTTP client with on-disk cache doubling as record/replay store
  (online/offline/refresh), secrets stripped from cache keys and files, retries with Retry-After.
- `acquire.metadata`: Crossref and OpenAlex clients, DOI/ORCID normalisation, defensive parsing,
  conservative merge that attaches OpenAlex author ids only when the person agrees.
- Tests run offline by default; `live` tests run in a separate weekly/manual workflow.
- `extract.pdf`: PDF loading (pdfplumber), word boxes in top-left point coordinates with 1-based
  pages, deterministic page rendering (pypdfium2, `p0001@144dpi.png`), text-layer quality checks.
- `extract.layout`: two-column detection with gap-aware gutter search, column-by-column reading
  order split at full-width lines, running header/footer/watermark removal, duplicate text layer
  detection and character-level de-duplication, repeated image streams (logos).
- Design document (`docs/design.md`).
- Repository scaffold: package layout, configuration files, CLI skeleton, CI.
- Data models for findings, detector runs, anchors and expansion edges.
- Detector plugin interface and registry.
- `extract.numparse`: robust number parser for PDF-extracted text (Unicode minus, spaced exponents, ×10ⁿ forms, attached units, thousands separators, ±, ranges) with display-precision intervals.
- `range.metric_domain` T0 detector.
- Case directory initialisation and SQLite ledger schema.
- Task backlog (`docs/tasks.yaml`, 103 tasks across 7 milestones), generated `docs/TASKS.md`,
  validation test, and `scripts/bootstrap_github.py` to create labels, milestones and issues.
