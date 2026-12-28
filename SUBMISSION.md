# QwenPaw Plugin Contest Submission Dossier

**Event:** QwenPaw Plugin & Agent Card Challenge  
**Track:** Plugin Track  
**Topic:** Tool integration and workflow automation  
**Entry:** DocSentinel — Versioned Doc Snapshots, Readable Diffs & Action Scanning for QwenPaw  
**Submitted version:** v1.0.0 (submitted 2026-12-28; deadline 2027-01-12 23:59 UTC+8)

## Entry links

| Item | Link |
|---|---|
| Plugin Marketplace | https://platform.agentscope.io/plugins/docsentinel |
| Community post | https://platform.agentscope.io/community/articles/716d2b3f0602e9d9165ba47de6e0dbd9 |
| Source repository | https://github.com/firmloop/qwenpaw-docsentinel |
| Contest page | https://platform.agentscope.io/qwenpaw-contest |

## Submitted reproducible case materials

1. `DocSentinel_3_reproducible_cases.pdf` — task, input, steps, expected outcome and observed result for all three cases.
2. `reproduce_cases.py` — runs cases 1–3 against a real `PluginTestHost` with assertions.
3. `reproduced_output.txt` — complete raw output from the local run.
4. `examples/README.md` — the same three cases in repository Markdown form.

## How DocSentinel maps to the Plugin Track criteria

| Criterion | Weight | Evidence |
|---|---:|---|
| Practical Value | 35% | Solves a real document workflow gap: version history, readable diffs (including unsaved drafts), and action scanning with explicit owners/deadlines and section context. Four tools form one local, workspace-scoped workflow with no external service required. |
| Technical Implementation and Reliability | 30% | Dependency-free Python core; per-workspace `asyncio.Lock` around storage writes; corrupt `library.json` is rejected instead of overwritten; fenced code blocks excluded from action scans; deterministic unified diffs; 15 automated tests pass; `qwenpaw.plugins.check --runtime` returns `ok: true`, `compatibility: compatible`; all three reproduction assertions pass. |
| User Experience | 15% | Installable from the AgentScope Plugin Marketplace or with `qwenpaw plugin install .`; zero API keys or configuration fields; tool names and parameters are described in the README; every tool returns readable Markdown plus structured metadata; the three cases include exact expected and observed results. |
| Innovation | 10% | Combines snapshot storage, snapshot-to-draft diffing, and conservative action-item extraction in one workspace-local plugin, without copying text to an external diff tool or relying on natural-language guesses for owners and deadlines. |
| Submission Completeness | 10% | Published plugin page, published community article, three reproducible cases with inputs/steps/expected/actual results, declared supported QwenPaw version (2.3.1+), SDK 1.x, zero third-party dependencies, data-scope statement and Apache-2.0 license. |

## Reproduce locally

Environment used: QwenPaw `2.3.1.post1`, QwenPaw Plugin SDK `1.3.0`, Python 3.

```bash
git clone https://github.com/firmloop/qwenpaw-docsentinel
cd qwenpaw-docsentinel
python3 -m pytest -q
python3 -m qwenpaw.plugins.check . --runtime
python3 examples/reproduce_cases.py
```

Expected verification:

- `pytest`: **15 passed**
- Plugin checker: `"ok": true`, `"compatibility": "compatible"`
- Reproduction script: exit code **0**, three case assertions pass

## Scope and boundaries

- Data stays in the current QwenPaw workspace's plugin storage; no network access and no arbitrary filesystem access.
- Snapshots are intentionally append-only; saving identical consecutive content creates a new version rather than silently deduplicating.
- Owner and deadline extraction only recognizes explicit markers (`@name`, `负责人:`, `owner:`, `截止:`, `due:`, explicit dates); it does not infer owners or dates from prose.
- Action output is capped at 200 findings per call and diff output is capped at 12,000 characters by default; both report truncation explicitly.
