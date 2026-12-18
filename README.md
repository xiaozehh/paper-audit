# paper-audit

**Evidence-first screening of scientific papers for data inconsistencies, provenance misrepresentation and implausible regularities — starting from one suspicious paper and expanding, with human confirmation, to related work.**

> Status: **pre-alpha.** Single-paper audit (`paperaudit run`), case mode with one-hop provenance, paper sets and human-gated investigation run end to end; detectors are being validated against real, manually investigated cases (see [Lessons](#lessons-from-manual-investigations)). Architecture: [`docs/design.md`](docs/design.md).

中文简介：输入一篇你觉得可疑的论文，工具对它做深度审计、沿引用做溯源，并在人工确认下扩展到相关作者和课题组的论文做跨文档比对，最后区分"科学不严谨"与"疑似有意的数据失实"，输出可复核的证据报告。设计文档目前为中文。

---

## What it does

1. **Seed audit** — recomputes derived numbers, checks metric domains and physical bounds, statistical constraints, grid/sequence regularities, duplicated rows/curves/images, and text-vs-table consistency.
2. **Provenance (one hop)** — compares baseline numbers with the tables of the papers they cite; checks data shared with the authors' earlier work.
3. **Investigate (human-gated)** — resolves authors, proposes related papers, and builds a cross-document fingerprint index (numbers, curves, table rows, images) to find the same data appearing under a different experimental identity.
4. **Synthesis** — merges findings by root cause and tags intent-relevant dimensions:
   - **D** direction (does the problem favour the authors' claim?)
   - **P** provenance misrepresentation (deceptive vs legitimate reuse)
   - **G** generation signatures (regularities real measurements rarely show)
   - **R** recurrence across papers/people
   - **E** benign explanations exhausted

## What it does **not** do

- It does **not** decide whether anyone committed misconduct. The "intent" section of every report is left for a human.
- It does **not** bypass paywalls. Missing files are listed in `needs.md` for the user to supply.
- It does **not** send anything to authors, journals or PubPeer — only drafts.
- LLMs never supply DOIs, numbers or citations from memory; everything is traced to fetched documents.

Please read [`ETHICS.md`](ETHICS.md) before using this tool. Security issues: see [`SECURITY.md`](SECURITY.md). Community rules: [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md).

## Lessons from manual investigations

The detectors and priorities follow from five manual investigations (physics, materials,
optics, video coding, optimisation/ML papers). The papers are not named here. 中文：以下是五次人工核查总结出的常见问题与教训，决定了本工具先做什么、不做什么。

### What produced decisive evidence

1. **Cross-document identity conflicts** (the strongest class). The same curve, table rows or
   parameter set appears in another paper under a different sample, material, distance or
   condition: a laboratory curve presented as a field result; two materials sharing every
   property value; constitutive parameters taken from another alloy with one label changed.
2. **Back-calculation inside one paper.** An average row that is not the mean of its rows; a
   value outside its metric's domain (a bitrate saving beyond −100 %); a mean below the best
   run of a minimisation; an SD above √n·(mean − min); an mIoU that is not the mean of the
   per-class IoUs. Record both directions: errors against the authors matter as much.
3. **Duplication under different labels.** Identical statistics for different dimensions or
   conditions; two methods identical over a block of consecutive rows; baseline rows swapped
   relative to the cited source; a baseline relabelled as another method.
4. **Generation signatures.** "Independent" repeats whose successive differences follow a fixed
   saw-tooth; "measured" positions exactly on a polar grid; fitted angles all on a 0.001° grid.
5. **Text conflicts.** One quantity with different values in abstract and conclusion; a
   material or sample label that differs between SI methods and a figure caption.
6. **Evaluation design.** Test labels used to pick thresholds or checkpoints; validation and
   test sets pointing to the same file; normalisation using test-time statistics.

### Effort that rarely paid off

- Bulk image-reuse searches across unrelated papers.
- Web searches for baseline numbers — open the cited source and compare the table directly.
- Deep audits of a group leader's older papers or other research directions without a trigger.
- Full audits of purely theoretical or simulation papers.
- Anything built on table text garbled by a web tool or a lossy converter.

### Where false positives came from

- **Extraction.** Merged or split rows, flattened exponents (10³ → 103), garbled tables. Every
  candidate is checked against the page image before it is reported.
- **Semantics.** One name for two metrics (class accuracy vs IoU); shared sampling grids
  (temperature or time columns repeated per sub-table); a configuration legitimately restated
  in two tables; nominal design positions mistaken for measurements.
- **Over-eager benign rules.** "Same row label" is not enough to call a repetition benign —
  the stated conditions (dimension, material, distance) must match too.

### Process rules that follow

- No DOI, number or citation from memory. Author identity is confirmed by a human.
- Expand only on a trigger: the seed has A-level evidence (X1), or a cross-document hit lands on
  a main result (X4). Clean papers are reported as clean.
- Merge findings by root cause before counting direction; the "intent" section stays blank.
- Ask early for SI files, theses, conference versions and posters — decisive data often sits
  there, not in the main PDF.
- A detector is trusted only after it reproduces known cases in the private regression set.
  Benchmarks built from the developer's own injected errors, or expectations copied from the
  tool's own output, are circular and are not evidence of recall.

See the **[user guide](docs/user_guide.md)** for installation, both run modes (including Claude Code / Codex), review and ethics.

## Run modes

| Mode | LLM | Notes |
|---|---|---|
| `api` | your own API key (Anthropic / OpenAI / OpenAI-compatible / Ollama) | batch and unattended runs |
| `agent-hosted` | an external coding agent (e.g. Claude Code, Codex) acts as the LLM layer | no key needed; the agent calls the deterministic CLI and writes annotations back |

In both modes all arithmetic, matching and severity decisions are made by deterministic code; the LLM only reads, annotates and proposes. No keys are stored in this repository. Configure them through environment variables (see `docs/design.md` §3).

## Install (development)

```bash
git clone https://github.com/xiaozehh/paper-audit.git
cd paper-audit
pip install -e ".[dev]"            # core + tests
pip install -e ".[pdf,image]"      # PDF (pdfplumber, pypdfium2) and image extraction
pip install -e ".[llm]"            # optional LLM providers
pytest
```

## Workflow

```bash
pip install -e ".[pdf,ocr]" opencv-python-headless   # + tesseract binary for raster plots

# 1. a case: seed paper, its SI and any cited sources
paperaudit case init c1 --seed 10.xxxx/example   # creates cases/c1
#    put PDFs in cases/c1/sources/ (or inbox/); name SI files *SI*/*supp*/*mmc* or list them
#    in case.yaml as si: [...]; set doi: and PAPERAUDIT_MAILTO for Crossref status/OA fetches
paperaudit case run cases/c1                 # main + SI audit, main-vs-SI comparison,
                                             # one-hop provenance of cited baselines, needs.md

# 2. LLM layer (claims, table semantics, rule inputs, refuter). Two modes:
paperaudit case run cases/c1                 # mode in case.yaml: api | agent-hosted
paperaudit tasks list cases/c1               # agent-hosted: tasks show / tasks submit, rerun

# 3. review: browser (127.0.0.1 only) or CLI; decisions apply on the next run
paperaudit ui cases/c1
paperaudit review decide cases/c1/work/<run> F-xxxx confirmed --note "..."

# 4. expansion, only with a trigger (X1 A-level finding / X4 cross-doc hit on a main result)
paperaudit investigate authors cases/c1      # confirm people in the UI or authors.yaml
paperaudit investigate candidates cases/c1   # ranked by relation to the seed; X5 controls
paperaudit investigate fetch cases/c1        # selected works → corpus/, the rest → needs.md
paperaudit set run cases/c1                  # fingerprint all, deep-audit only matched papers

# 5. outputs
paperaudit letter cases/c1/work/<run>        # raw-data request DRAFT (never sent)
paperaudit ledger-csv cases/c1/work/<run>
paperaudit export cases/c1/work/* --out c1-evidence.zip   # sha256 manifest + notice

# single PDF without a case
paperaudit run paper.pdf --out audit-paper
```

What runs on each paper: table extraction with display-precision values; vector and raster
(OCR-calibrated) curve extraction; arithmetic checks (derived rows/columns, class means,
best/mean/SD bounds, metric domains); duplicate rows, column blocks, curves (whole and partial)
and images (whole, rotated, cropped panels); generation signatures (saw-tooth repeats, grids);
text numbers vs the cited table/figure; identity conflicts; physics / domain rules; hidden
instructions. Every detector reports what it could not test (`not_run`) instead of passing.

## Roadmap

Full task list with dependencies and acceptance criteria: [`docs/TASKS.md`](docs/TASKS.md) (generated from [`docs/tasks.yaml`](docs/tasks.yaml)).

| Milestone | Scope |
|---|---|
| M-a | acquisition, extraction with quality gates, ledger |
| M-b | claim card, T0 detectors, review, report |
| M-c | one-hop provenance, cross-document fingerprint index |
| M-d | human-gated investigation of related papers, local web UI |
| M-e | T1/T2 detectors (raster digitisation, local image matching, code audit) |
| M-f | evaluation on an independent test set |

## Contributing

See [`CONTRIBUTING.md`](CONTRIBUTING.md). New detectors must ship with at least one known-positive and one known-negative fixture.

## License

[MIT](LICENSE)
