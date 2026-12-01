# How Kiro was used — specs, hooks, property tests, MCP

This documents real, verifiable uses of Kiro features in this repository — not aspirations. Every claim
below points at a file or commit you can inspect.

## 1. Spec-driven development (`.kiro/specs/`)

Three feature specs were written and executed task-by-task, each with `requirements.md`, `design.md`,
`tasks.md` and `tasks.meta.json`:

- `f1-setup-lab-restoration` — restoring the F1 app onto the frozen SDK + new root `db/` package
- `wattwise-household-model-improvements` — meter import, tariffs, electricity screens
- `f1-speed-dreams-simulation` — replacing imported-CSV telemetry with the Speed Dreams simulator

The specs are prescriptive, not decorative: `f1-setup-lab-restoration/tasks.md` tasks 2.5–2.10 required
**six Hypothesis property tests around migration 9** (data preservation, idempotence, rollback,
backup-before-migration, failed-backup-abort, write guard) before the migration work could be marked
done. The speed-dreams spec required every property test to be tagged
`# Feature: f1-speed-dreams-simulation, Property N: <text>` and to validate a named requirement — e.g.
`test_prop_speed_dreams_unit_conversion.py` is "Property 1 … Validates: Requirements 5.3". That traceability
is why the release audit could state "0 findings" with confidence.

## 2. Property tests that caught real behaviour (`tests/test_prop_*.py`)

`f1-setup-lab/tests/` contains ~15 Hypothesis property files (100+ examples each) covering the Speed
Dreams adapter contract: unit-conversion round trips, Setup_File write/read fidelity, out-of-range
rejection *before any process starts*, timeout always killing the process, seed determinism, concurrent
runs sharing no mutable state, and measurements passing through unmodified with event flags intact.

Concrete example — `test_prop_speed_dreams_rejection.py` (Property 5, Requirements 5.5/5.8): any
configuration with an out-of-range value, unknown parameter, unmapped factor or non-finite value must
raise one `AdapterError` naming *every* offender, create no Run_Directory, and leave every Setup_File
byte-identical. That is exactly the kind of invariant a unit test misses and a property test nails.

## 3. A real bug caught by app↔SDK integration — commit `996ae6c`

`trialforge-core 0.2.1: failed design no longer leaves an orphan experiment (found by F1 app
integration)`. While wiring F1 SETUP LAB against the installed SDK, integration testing showed that a
failed `design()` call still persisted an experiment row. The fix shipped as an SDK patch release —
the SDK stayed frozen for features but not for correctness. This is the spec loop working: the app spec
exposed a core defect that the SDK's own suite had not.

## 4. Architecture boundaries enforced by tests, re-checked by a hook

`skeleton/tests/test_architecture.py` AST-parses every SDK source file and fails if it imports or even
*mentions* an application module (`wattwise`, `f1_simulator`, `coffee`, `examples`). It also fails if an
example adapter deep-imports `trialforge` internals instead of the public `trialforge.__all__`, or pulls
in a third-party dependency. One test goes further: it registers a brand-new coffee-roasting adapter and
runs an experiment end-to-end **without touching core** — proof the SDK is genuinely domain-independent.

`.kiro/hooks/architecture-boundaries.json` re-runs exactly this test on every save of an SDK source
file, so a boundary violation cannot sit unnoticed between manual test runs.

## 5. PostFileSave hooks kept the SDK honest continuously

Five hooks in `.kiro/hooks/`, all scoped by file-matchers to SDK paths:

| Hook | Fires on | Runs |
|---|---|---|
| `lint-on-save` | any SDK `.py` save | `skeleton/scripts/lint.sh` (ruff) |
| `affected-tests` | SDK src/examples save | `scripts/test_affected.py` — only tests mapped to the edited layer |
| `architecture-boundaries` | SDK src/examples save | `pytest tests/test_architecture.py` |
| `package-imports` | any `__init__.py` save | `check_imports.py` + regenerates the API reference |
| `integration-tests` | execution/persistence/adapter saves | SDK integration + contract suites |

## 6. Completion audit caught stale claims before release

Requirement 19 of the speed-dreams spec made "nothing of the Removed_Features is left behind" an
executable check (`scripts/completion_audit.py`, run in the release suite). Before sign-off it surfaced
real stale items, recorded in `proof-of-run/PROOF_OF_RUN.md` under "Known stale items corrected":
`design.md` still claimed Speed Dreams had never been installed (Discovery ran 2026-11-28), and
`test_backend_restoration.py` still asserted app version 2.1.0 after the bump to 3.0.0. Both were fixed
rather than grandfathered.

## 7. MCP: `fetch` server (configured, one manual use pending)

`.kiro/settings/mcp.json` registers the `fetch` MCP server (`uvx mcp-server-fetch`, enabled). It lets the
agent pull a URL and get clean page text/markdown — useful for checking HF Space status pages, docs, or
release notes mid-task without copy-paste. **Action for the owner:** in Kiro, ask it once to fetch a URL
(e.g. "fetch https://adarsh2306-wattwise-lab.hf.space/api/health") and note what it returned — that single
run is the hackathon evidence for MCP usage.
