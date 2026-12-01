# Devpost submission draft — TRIALFORGE

Fill this into the Devpost form. Anything in [brackets] needs your input.

## Basics

- **Project name:** TRIALFORGE — a spec-driven experimentation workspace (SDK + two apps)
- **Tagline (≤60 chars):** "One experimentation SDK, two apps, built spec-first with Kiro"
- **Category:** **Skeleton Crew** — "Build a skeleton code template lean enough to be clear but
  flexible enough to support various use cases. Show us its versatility with two distinct
  applications from your foundation." (Exact category text from the Kiroween 2025 devpost listing.
  Confirm it appears on the 2026 form before submitting.)
- **GitHub URL:** https://github.com/Adarsh-Dhar/skeleton-kiro
- **Live demos:**
  - WATTWISE LAB — https://adarsh2306-wattwise-lab.hf.space
  - F1 SETUP LAB — https://adarsh2306-f1-setup-lab.hf.space
- **First commit:** 2026-11-15 (verified via `git log --reverse`; on/after Oct 30 ✓)
- **Video:** [link once recorded — keep under 3:00, show both live apps, do NOT claim a real Speed
  Dreams run]

## Description (paste-ready)

TRIALFORGE is a domain-independent experimentation SDK plus two full applications built on it — all
developed spec-first with Kiro. Give the SDK factors, objectives and constraints and it generates the
experimental design (factorial, OFAT, response-surface, random), runs it through a pluggable adapter,
cleans the measurements, analyses effects with ANOVA and confidence intervals, proposes better settings
with Bayesian optimisation, and writes reports.

On top of it sit two independent apps sharing one database:

- **F1 SETUP LAB** — setup-engineering experiments against a synthetic vehicle model or the Speed Dreams
  open-source racing simulator (explicitly labelled simulation, not Formula 1).
- **WATTWISE LAB** — household-electricity modelling with tariffs, smart-meter CSV import and
  bill/baseline reconciliation on synthetic data.

A third-domain demo (coffee roasting) runs through the installed SDK wheel with zero core changes,
proving the SDK is genuinely domain-independent — a claim enforced by AST-level architecture tests that
fail if the core ever mentions an app, plus property tests that run brand-new adapters end-to-end.

Both apps are live on Hugging Face Spaces (free tier). WattWise seeds 1,488 synthetic meter readings on
every boot and marks the import UNVERIFIED SOURCE.

## How Kiro was used (for the "built with" / write-up section)

- **Spec-driven development:** Three EARS-style specs in `.kiro/specs/` (requirements → design →
  tasks), executed task-by-task. Each task was ticked off in Kiro as it was implemented; the
  spec-driven loop kept scope tight and made it easy to resume after interruptions.
- **Agent hooks:** Five PostFileSave hooks auto-run affected tests, lint, architecture-boundary and
  import checks on every SDK file save. This automated what would otherwise be a manual
  "did I break anything?" check after every edit, catching regressions immediately.
- **Steering docs:** Six steering files (domain-independence, architecture boundaries, testing
  requirements, public-API stability, coding conventions, statistical correctness) keep the SDK
  frozen and the two apps from leaking domain knowledge into the core. Without steering, Kiro
  would occasionally suggest "helpful" shortcuts that broke the architecture invariants.
- **MCP:** I configured the `fetch` MCP server in `.kiro/settings/mcp.json` (`uvx mcp-server-fetch`)
  and used it during this submission session to read the Kiroween 2026 rules page on
  `kiroween.devpost.com` and the official 2025 category descriptions from `kiro.dev/blog/kiroween-2025/`.
  It retrieved the full submission checklist (video, public repo with `.kiro/`, functional URL,
  Kiro-usage write-up) and the key 2026 eligibility rule (projects must start on or after Oct 30,
  2026), which I cross-checked against the first commit date (2026-11-15 ✓) and confirmed both live
  HF Spaces were reachable before writing this document.
- **Vibe coding:** The SDK README's walkthrough (bread-oven adapter → ExperimentSpec → web app) was
  drafted by conversation with Kiro and then confirmed executable by `tests/test_readme_sdk_guide.py`,
  which extracts every code block and runs it against the installed wheel.
- The spec loop caught real bugs: an orphan experiment row on failed `design()` (SDK 0.2.1,
  commit 996ae6c), stale version assertions and a stale design claim, all fixed before release.
- Domain steering keeps the SDK frozen; the completion audit makes "nothing left behind" executable.

## What to show in the video (<3:00)

1. 0:00–0:20 — problem: every experiment app reinvents design/analysis/run-tracking; TRIALFORGE makes it a library.
2. 0:20–1:00 — live WattWise: open the Space, show the seeded meter import + UNVERIFIED badge, run one screen.
3. 1:00–1:40 — live F1: open the Space, design → run → analyse an experiment (synthetic mode).
4. 1:40–2:20 — the SDK angle: `skeleton/examples/third_domain_adapter` coffee demo (**proven** —
   run 2026-12-02, see proof-of-run/PROOF_OF_RUN.md: 36 runs, 32 feasible, Bayesian recs printed,
   report built, exit 0), or `test_architecture.py`.
5. 2:20–3:00 — Kiro: `.kiro/specs/` tasks checked off, hooks firing, property tests, live URLs on screen.

Do **not** claim a real Speed Dreams run — it has not been executed (see PROOF_OF_RUN.md).

## Known gaps to disclose honestly

- Speed Dreams integration verified by FakeRunner property tests only; real-simulator run pending (task 17.5).
- WattWise uses synthetic meter data; real-data reconciliation is a manual gate.
- Free-tier Spaces sleep after ~48 h idle and reset state on restart.

## Bonus posts (optional)

**Social (#KiroweenHackathon26):**
> Built TRIALFORGE with Kiro: one domain-independent experimentation SDK + two live apps (electricity +
> setup engineering) on Hugging Face Spaces. Spec-driven `.kiro/specs/`, PostFileSave hooks, and
> Hypothesis property tests tagged to requirements caught a real orphan-experiment bug mid-build.
> Live: wattwise-lab & f1-setup-lab .hf.space — #KiroweenHackathon26

**Blog angle:** "What spec-driven development actually caught on my hackathon project" — the orphan
experiment bug, the architecture tests that AST-scan for domain leakage, and why property tests belong
in the spec, not the backlog.
