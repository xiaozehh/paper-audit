# paper-audit

**Evidence-first screening of scientific papers for data inconsistencies, provenance misrepresentation and implausible regularities — starting from one suspicious paper and expanding, with human confirmation, to related work.**

> Status: **pre-alpha / design stage.** The architecture is fixed (see [`docs/design.md`](docs/design.md)); most modules are stubs. The number parser and the plugin framework are implemented and tested.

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

## Quick look

```bash
paperaudit parse-number "4.2817E + 03"
paperaudit detectors list
paperaudit case init my-case --seed 10.xxxx/example

# audit one PDF: tables, curves → ledger → T0 detectors → evidence crops → report/REPORT.md
paperaudit run paper.pdf --out audit-paper
# with the LLM layer (claims, table semantics); agent-hosted = Claude Code / Codex answers
paperaudit run paper.pdf --out audit-paper --llm agent-hosted
paperaudit tasks list audit-paper        # then: tasks show / tasks submit, and rerun
# a case: put PDFs in cases/my-case/inbox/, then
paperaudit case run cases/my-case
```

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
