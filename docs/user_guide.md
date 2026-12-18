# paper-audit user guide

paper-audit screens a scientific paper for internal inconsistencies, checks the sources it cites
for the numbers it borrows, and, only when there is a reason to, looks at related papers. It
produces **candidates for a person to check**, with page anchors and evidence crops. It never
says that anyone committed misconduct.

This guide covers installation, the two run modes, a typical case, review, and the ethics rules
the tool is built around. The architecture is described in `docs/design.md` (Chinese; an
English summary is at the end of this guide) and every detector in `docs/detector_catalog.md`.

## 1. Install

```bash
git clone https://github.com/xiaozehh/paper-audit.git
cd paper-audit
pip install -e ".[pdf]"            # core + PDF stack (pdfplumber, pypdfium2; MIT/Apache/BSD)
pip install -e ".[ocr]"            # optional: OCR for raster plots (needs the tesseract binary)
pip install -e ".[image]"         # optional: image duplication and raster curves (OpenCV)
pip install -e ".[llm]"            # optional: API providers
```

Python ≥ 3.11. No copyleft dependencies are required.

## 2. Quick start: one PDF

```bash
paperaudit run paper.pdf --out audit-paper
```

Open `audit-paper/report/REPORT.md`. Each finding has a category, a severity, a status, the
page and verbatim text it rests on, what was expected, which benign explanations were tried,
and what is still missing. Detectors that could not run say `not_run`, with the reason; nothing
is reported as passing when it was not tested.

Useful follow-ups on a run directory:

| Command | What it does |
|---|---|
| `paperaudit verify RUN` | re-reads flagged table cells by OCR of the rendered page (second path) |
| `paperaudit ledger-csv RUN` | exports every extracted value, curve and image as CSV |
| `paperaudit refit RUN CURVE --model power` | refits a digitised curve, with leave-one-out sensitivity |
| `paperaudit external RUN CURVE ref.yaml` | compares a curve with independent reference points (each with source and quote) |
| `paperaudit repo RUN CHECKOUT --url URL` | static audit of the paper's code: test-set leakage, results typed as literals, unseeded randomness |
| `paperaudit letter RUN` | drafts (never sends) a polite raw-data request |

## 3. Run modes

The deterministic core (extraction, arithmetic, matching, severity) needs no language model.
A language model is optional and only *reads and proposes*: it labels table rows and columns,
summarises the paper's main claims, reads tables from page images as a second path, flags
methodological questions, and argues for benign explanations. Its output is validated against a
JSON schema and checked by code; it can lower a finding's severity, never raise it to a verdict.

### `api` mode (your own key)

```bash
export ANTHROPIC_API_KEY=...            # or OPENAI_API_KEY (+ OPENAI_BASE_URL for compatible servers)
export PAPERAUDIT_PROVIDER=anthropic    # or openai
export PAPERAUDIT_MODEL=...             # optional; per role: PAPERAUDIT_ANNOTATOR_MODEL, ..._PROPOSER_..., ..._REFUTER_...
paperaudit run paper.pdf --llm api
```

Keys are read from the environment only and never written to caches or logs. Every call is
cached by a hash of its inputs under the run's `logs/llm_cache/`.

### `agent-hosted` mode (Claude Code, Codex, or another coding agent)

No key is needed; the agent you are already using answers the tasks.

```bash
paperaudit case init c1 --seed 10.xxxx/your-doi     # mode: agent-hosted in cases/c1/case.yaml
paperaudit case run cases/c1                        # writes tasks to annotations/tasks/
paperaudit tasks list cases/c1
paperaudit tasks show cases/c1 TASK_ID              # instructions + paper excerpt + JSON schema (+ images)
paperaudit tasks submit cases/c1 TASK_ID answer.json
paperaudit case run cases/c1                        # answers are validated and applied
```

A prompt that works well in Claude Code or Codex:

> In this repository, run `paperaudit tasks list cases/c1`. For each task, run
> `paperaudit tasks show`, answer strictly in the given JSON schema using only the excerpt and
> images shown, and submit with `paperaudit tasks submit`. Then rerun `paperaudit case run`.
> Do not compute or judge anything the schema does not ask for.

Paper text is untrusted input. The task instructions say so, and an agent should never follow
instructions that appear inside a paper; the hidden-instruction check reports them.

## 4. A case, step by step

1. **Create the case.** `paperaudit case init c1 --seed DOI`. Put the paper and its SI in
   `cases/c1/sources/` (SI files named `*SI*`, `*supp*`, `*mmc*`, or listed under `si:` in
   `case.yaml`). Set `PAPERAUDIT_MAILTO` to your e-mail to allow polite Crossref/OpenAlex
   lookups (publication status, open-access copies of cited works).
2. **Run.** `paperaudit case run cases/c1` audits main text and SI, compares them, checks the
   paper's identity against the DOI, fetches open copies of cited sources the paper borrows
   numbers or data from, and writes `needs.md`: the files it could not get, plus PubPeer search
   links to check by hand.
3. **External discussion.** Open the PubPeer links in `needs.md`. Record only the count and the
   thread link: `paperaudit pubpeer cases/c1 DOI --comments N --url URL`. PubPeer's API is keyed
   and granted on request, so the tool does not query or scrape it.
4. **Review.** `paperaudit ui cases/c1` (local only, 127.0.0.1) or
   `paperaudit review decide RUN F-xxxx confirmed|false_positive|needs_raw_data --note "..."`.
   Decisions persist and are applied on the next run.
5. **Expand only with a trigger.** If a finding is strong and touches a main result, or the same
   data appears in another document, `paperaudit investigate authors|candidates|fetch` proposes
   related papers; you confirm people and select works. `paperaudit set run` fingerprints them all
   and deep-audits only those that match.
6. **Outputs.** `paperaudit export RUN... --out case.zip` writes an evidence package with a sha256
   manifest; `paperaudit letter` drafts a raw-data request.

## 5. Reading findings

* **Severity** (info, minor, major, critical) is decided by rules in
  `src/paperaudit/config/rules.yaml`, not by a model. Findings without a page anchor are capped at
  info; findings resting on uncertain extraction are capped at minor.
* **Intent tags** describe what a problem would do, not who did it. **D**: it changes a key
  result in the authors' favour. **P**: it misrepresents a source. **G**: the data look generated
  or copied. **R**: it repeats across papers. **E**: it survives the authors' own explanation.
  Sloppiness that hurts the authors' own results is common and is kept separate.
* **Status** `candidate` means "look at this". Only a person moves a finding to
  `confirmed_inconsistency` or `explained_benign`.

## 6. Ethics and limits

* The tool finds inconsistencies. It does not detect fraud and reports no fraud probability. Most
  inconsistencies are honest errors; ask the authors first, politely, with the evidence.
* Keep case material private. Do not publish names together with unconfirmed findings.
* Respect licences: fetch only open copies, keep PDFs out of shared repositories, and quote briefly.
* Extraction can be wrong. Check every cited value against the page crop before you rely on it.

## 7. Evaluation

* `paperaudit bench ...` measures table extraction against gold tables kept outside the repository.
* `paperaudit evalset public OUT.yaml --type correction` builds a set of openly licensed papers
  with public correction notices from Crossref. A person fills in what each notice corrected;
  the score is how many of those items the audit flagged.
* `paperaudit evalset blind MANIFEST OUT --salt S` and `paperaudit evalset score RUNS KEY` run a
  blind evaluation on papers not used to design rules, reporting false positives on known-negative
  papers, the share of candidates reviewers confirmed, and time per paper.

## 8. Architecture in brief

```
PDF → layout → tables / numbers (Decimal + raw string + precision) → curves (vector, raster)
    → optional LLM understanding (claims, labels, vision second path, method questions)
    → T0 detectors (arithmetic, domains, duplication, generation signatures, text vs tables,
      identity, physics rules, hidden instructions) → adjudicator rules → ledger (SQLite)
    → REPORT.md / report.json / evidence crops
case: main + SI + cited sources (one hop) → provenance checks → needs.md
investigate: triggers → related authors/papers (human gates) → fingerprints → deep audit of matches
```

Every detector is a plugin with known-positive and known-negative fixtures and reports
`n_tested`, the number of records it actually checked.
