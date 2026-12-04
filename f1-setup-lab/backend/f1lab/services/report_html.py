"""Self-contained printable HTML report (no external assets)."""

from __future__ import annotations

from html import escape as e

from f1lab.provenance import label_for, notice_for


def _table(headers: list[str], rows: list[list]) -> str:
    th = "".join(f"<th>{e(str(h))}</th>" for h in headers)
    tr = "".join("<tr>" + "".join(f"<td>{e(str(c))}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table>"


def render(name: str, hypothesis: str, rec: dict, design: dict, runs: list[dict], fx: dict, report: dict, mode: str = "speed_dreams",
           quad: dict | None = None) -> str:
    # The secondary measurement depends on the simulation source: the simulator reports only what its
    # result files contain (lap time and top speed) - never a stability score. The synthetic branch
    # remains only so historical experiments keep their original report format.
    second, second_head, second_fmt = ("top_speed", "top speed (km/h)", ".1f") if mode == "speed_dreams" else ("stability", "stability", ".1f")
    source = "F1 SETUP LAB simulation" if mode == "speed_dreams" else "synthetic vehicle model"
    notices = [notice_for(mode)]
    notice_html = "".join(f'<p class="warn"><strong>{e(n)}</strong></p>' for n in notices)
    setup = rec.get("setup") or {}
    best_rows = [[k, v] for k, v in setup.items()]
    eff_rows = [[x["term"], f"{x['low_to_high']:+.3f}" if x["low_to_high"] is not None else "", f"{x['p_value']:.3g}" if x["p_value"] is not None else "n/a",
                 "yes" if x["significant"] else "no"] for x in fx.get("effects", [])]  # fmt: skip
    anova = fx.get("anova")
    anova_rows = [[r["term"], f"{r['sum_squares']:.4f}", f"{r['df']:g}", f"{r['f_statistic']:.3f}" if r["f_statistic"] is not None else "",
                   f"{r['p_value']:.3g}" if r["p_value"] is not None else ""] for r in (anova["rows"] if anova else [])]  # fmt: skip
    run_rows = [[r["order"] + 1, r["status"], *(f"{r['configuration'].get(k, ''):.2f}" if isinstance(r["configuration"].get(k), float) else r["configuration"].get(k, "")
                                                for k in sorted(runs[0]["configuration"])),
                 f"{r['outcomes'].get('lap_time', float('nan')):.3f}" if r["outcomes"] else "", format(r['outcomes'].get(second, float('nan')), second_fmt) if r["outcomes"] else "",
                 {True: "yes", False: "NO", None: ""}[r["feasible"]]] for r in runs] if runs else []  # fmt: skip
    head = ["#", "status", *(sorted(runs[0]["configuration"]) if runs else []), "lap (s)", second_head, "feasible"]
    quad_html = ""
    if quad:
        mi = quad.get("model_info") or {}
        dg = quad.get("diagnostics") or {}
        lof = mi.get("lack_of_fit") or {}
        sp = quad.get("stationary_point")
        quad_rows = [[x["term"], f"{x['coefficient']:+.4f}", f"{x['p_value']:.3g}" if x.get("p_value") is not None else "n/a"]
                     for x in fx.get("quadratic", [])]
        inter_rows = [[i["term"], f"{i['coefficient']:+.4f}", f"{i['p_value']:.3g}" if i.get("p_value") is not None else "n/a"]
                      for i in fx.get("interactions", [])]
        conf_rows = [[c["run_id"], f"{c['predicted']:.4f}", f"{c['measured']:.4f}", f"{c['error']:+.4f}"]
                     for c in quad.get("confirmations", [])]
        quad_html = f"""
<h2>Quadratic response surface</h2>
<p>Model: quadratic (analysis_model={e(str(mi.get('analysis_model', '')))}) &middot; rank {mi.get('actual_rank', 'n/a')} of {mi.get('expected_parameters', 'n/a')} parameters
&middot; residual df {mi.get('residual_df', 'n/a')} &middot; condition number {dg.get('condition_number') if dg.get('condition_number') is not None else 'n/a'}.</p>
<h3>Squared terms</h3>{_table(["term", "coef", "p"], quad_rows) if quad_rows else "<p>None.</p>"}
<h3>Interactions</h3>{_table(["term", "coef", "p"], inter_rows) if inter_rows else "<p>None estimable.</p>"}
<h3>Lack of fit</h3>{_table(["quantity", "value"], [
    ["estimable", "yes" if lof.get("estimable") else f"no ({lof.get('reason') or 'n/a'})"],
    ["pure-error df", lof.get("df_pure_error")], ["lack-of-fit df", lof.get("df_lack_of_fit")],
    ["F", f"{lof['f_statistic']:.3f}" if lof.get("f_statistic") is not None else "n/a"],
    ["p", f"{lof['p_value']:.3g}" if lof.get("p_value") is not None else "n/a"]]) if lof else "<p>Not available.</p>"}
<h3>Stationary point</h3>{_table(["factor", "coded", "real"], [[k2, f"{v:+.3f}", f"{sp['real'][k2]:.4g}"] for k2, v in sp["coded"].items()] ) + f"<p>Classification: <strong>{e(sp['classification'])}</strong>{'' if sp.get('inside_bounds') else ' (outside factor bounds)'}.</p>" if sp else "<p>No interior stationary point.</p>"}
<h3>Predicted vs measured (confirmation runs)</h3>{_table(["run", "predicted", "measured", "error"], conf_rows) if conf_rows else "<p>No confirmation runs yet.</p>"}"""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{e(name)} - F1 SETUP LAB report</title>
<style>body{{font:14px/1.5 system-ui,sans-serif;max-width:980px;margin:2rem auto;padding:0 1rem;color:#111}}h1{{margin-bottom:.2rem}}
.warn{{background:#fff4d6;border:1px solid #e0b000;padding:.6rem 1rem;border-radius:6px}}table{{border-collapse:collapse;width:100%;margin:.5rem 0 1.2rem}}
th,td{{border:1px solid #ccc;padding:.25rem .5rem;text-align:left;font-variant-numeric:tabular-nums}}th{{background:#f0f0f0}}
.best{{background:#e8f6ea;border:1px solid #2e8b3d;padding:.6rem 1rem;border-radius:6px}}</style></head><body>
<h1>{e(name)}</h1><p><em>F1 SETUP LAB - experiment report (TRIALFORGE report v{e(str(report.get("report_version", "")))})</em></p>
<p>Simulation source: <strong>{e(source)}</strong> ({e(label_for(mode))}). Measurements are simulation output, not Formula 1 or real-car data.</p>
{notice_html}
<h2>Hypothesis</h2><p>{e(hypothesis or "(none stated)")}</p>
<h2>Recommendation</h2><div class="best"><strong>{e(rec.get("headline", ""))}</strong>{_table(["parameter", "value"], best_rows) if best_rows else ""}
<ul>{"".join(f"<li>{e(x)}</li>" for x in rec.get("reasons", []))}</ul></div>
<h2>Design</h2><p>{e(str(design.get("type", "")))}; {design.get("runs_planned", "")} planned runs; seed {e(str(design.get("seed", "")))}.
{("Resolution " + str(design.get("resolution"))) if design.get("resolution") else ""}</p>
<h2>Factor effects on lap time (low to high of tested range)</h2>{_table(["factor", "seconds", "p", "significant"], eff_rows)}
<h2>ANOVA (Type II)</h2>{_table(["term", "SS", "df", "F", "p"], anova_rows) if anova_rows else "<p>Not available (insufficient residual degrees of freedom).</p>"}
{quad_html}
<h2>All runs</h2>{_table(head, run_rows)}
<p><small>Generated {e(str(report.get("generated_at", "")))} - spec hash {e(str(report.get("reproducibility", {}).get("specification_hash", ""))[:16])}</small></p>
</body></html>"""
