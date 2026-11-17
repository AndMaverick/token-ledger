"""Render an analysis as one self-contained HTML file. No scripts, no external requests."""
from __future__ import annotations

import html
from typing import Any, Dict, List, Optional

E = html.escape


def money(x: Optional[float], cur: str = "") -> str:
    if x is None:
        return "n/a"
    s = f"{x:,.0f}" if abs(x) >= 1000 else f"{x:,.2f}"
    return f"{cur}{s}"


def pct(x: Optional[float], digits: int = 0) -> str:
    return "n/a" if x is None else f"{x * 100:.{digits}f}%"


def tok(x: float) -> str:
    for unit, div in (("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if abs(x) >= div:
            return f"{x / div:,.1f}{unit}"
    return f"{x:,.0f}"


CSS = """
:root{--bg:#0b0b0c;--panel:#121214;--ink:#ede8dd;--mut:#8c877c;--dim:#6f6a60;--gold:#c9a96e;--line:rgba(201,169,110,.22)}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font-family:'Helvetica Neue',Arial,sans-serif;line-height:1.55}
.wrap{max-width:1080px;margin:0 auto;padding:56px 32px 80px}
.kick{font-size:11px;letter-spacing:.28em;color:var(--gold);text-transform:uppercase}
h1{font-family:Georgia,'Times New Roman',serif;font-weight:300;font-size:76px;line-height:.95;letter-spacing:-.02em;margin:18px 0 10px}
h2{font-family:Georgia,'Times New Roman',serif;font-weight:300;font-size:36px;margin:0 0 6px}
.sub{color:var(--mut);max-width:640px}
.banner{border:1px solid var(--gold);color:var(--gold);padding:10px 14px;font-size:12px;letter-spacing:.12em;margin:26px 0 0}
section{margin-top:64px;border-top:1px solid var(--line);padding-top:26px}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:28px;margin-top:30px}
.stat .n{font-family:Georgia,serif;font-weight:300;font-size:46px;color:var(--gold);line-height:1}
.stat .l{font-size:11px;letter-spacing:.18em;color:var(--mut);margin-top:8px;text-transform:uppercase}
table{width:100%;border-collapse:collapse;font-size:13.5px;margin-top:16px}
th{font-size:10.5px;letter-spacing:.16em;color:var(--mut);text-align:left;text-transform:uppercase;padding:8px 10px 8px 0;border-bottom:1px solid var(--line)}
td{padding:11px 10px 11px 0;border-bottom:1px solid rgba(201,169,110,.1);vertical-align:middle}
td.r,th.r{text-align:right}
.bar{height:8px;background:rgba(201,169,110,.16);min-width:80px}
.bar i{display:block;height:100%;background:var(--gold)}
.months{display:flex;align-items:flex-end;gap:18px;height:200px;margin-top:22px;border-bottom:1px solid var(--line)}
.months div{flex:1;background:var(--gold);position:relative;min-width:20px}
.months span{position:absolute;top:-20px;left:0;font-size:11px;color:var(--mut);white-space:nowrap}
.mlabels{display:flex;gap:18px;font-size:11px;color:var(--mut);margin-top:8px}.mlabels div{flex:1}
.f{display:grid;grid-template-columns:48px 1fr 90px;gap:18px;padding:16px 0;border-bottom:1px solid rgba(201,169,110,.12)}
.f .id{font-family:Georgia,serif;font-size:28px;color:var(--gold)}
.f .t{font-size:16px;font-weight:600}.f .d{color:#b5afa2;font-size:13.5px}.f .e{font-family:Menlo,Consolas,monospace;font-size:11px;color:var(--dim);margin-top:6px}
.sev{font-size:10px;letter-spacing:.18em;text-align:center;padding:5px 0;height:fit-content;text-transform:uppercase}
.sev.high{background:var(--gold);color:#0b0b0c}.sev.medium,.sev.info{border:1px solid var(--gold);color:var(--gold)}
.sc{display:grid;grid-template-columns:200px 1fr 120px;gap:16px;align-items:center;padding:13px 0;border-bottom:1px solid rgba(201,169,110,.12)}
.pips{display:flex;gap:5px}.pips i{width:34px;height:10px;border:1px solid var(--gold)}.pips i.on{background:var(--gold)}
.sc .b{color:#b5afa2;font-size:13px}.sc .b small{display:block;color:var(--dim);font-size:11.5px}
.sc .tier{font-size:11px;letter-spacing:.14em;color:var(--gold);text-transform:uppercase;text-align:right}
td.over{color:#e0b46c}td.under{color:var(--ink)}
.note{font-size:12px;color:var(--dim);margin-top:12px}
footer{margin-top:70px;font-size:11px;color:var(--dim);border-top:1px solid var(--line);padding-top:16px}
@media(max-width:700px){h1{font-size:46px}.f{grid-template-columns:36px 1fr}.sev{grid-column:2}}
@media print{body{background:#fff;color:#111}.wrap{padding:20px}}
"""


def render(a: Dict[str, Any], title: str = "AI Spend Reckoning", subtitle: str = "", sample: bool = False, currency: str = "USD") -> str:
    t = a["totals"]
    p = a["period"]
    c = currency
    mx = max((m["cost"] for m in a["monthly"]), default=1) or 1
    months = "".join(
        f'<div style="height:{max(2, m["cost"] / mx * 100):.0f}%"><span>{money(m["cost"])}</span></div>' for m in a["monthly"]
    )
    mlabels = "".join(f'<div>{E(m["month"])}</div>' for m in a["monthly"])

    has_cache = t["cached_input_tokens"] > 0

    def table(rows: List[Dict[str, Any]], with_outcome: bool = False) -> str:
        head = (
            "<tr><th>Name</th><th class=r>Spend</th><th>Share</th><th class=r>Out : in</th>"
            + ("<th class=r>Cache hit</th>" if has_cache else "")
            + "<th class=r>Per 1M tokens</th>" + ("<th class=r>Cost per outcome</th>" if with_outcome else "") + "</tr>"
        )
        body = ""
        for r in rows:
            oi = f"{r['output_to_input']:.2f}" if r["output_to_input"] is not None else "n/a"
            body += (
                f"<tr><td>{E(r['name'])}</td><td class=r>{money(r['cost'])}</td>"
                f"<td><div class=bar><i style=\"width:{r['share'] * 100:.0f}%\"></i></div><small>{pct(r['share'])}</small></td>"
                f"<td class=r>{oi}</td>"
                + (f"<td class=r>{pct(r['cache_hit_rate'])}</td>" if has_cache else "")
                + f"<td class=r>{money(r['cost_per_million_tokens'])}</td>"
                + (f"<td class=r>{money(r['cost_per_outcome']) if r.get('cost_per_outcome') else 'not tracked'}</td>" if with_outcome else "")
                + "</tr>"
            )
        return f"<table>{head}{body}</table>"

    findings = ""
    for f in a["findings"]:
        q = f'<div class=d style="margin-top:6px;color:var(--gold)">Question for the owner: {E(f["question"])}</div>' if f.get("question") else ""
        ev = f'<div class=e>{E(" · ".join(f["evidence"]))}</div>' if f["evidence"] else ""
        findings += (
            f'<div class=f><div class=id>{f["id"]}</div><div><div class=t>{E(f["title"])}</div>'
            f'<div class=d>{E(f["detail"])}</div>{q}{ev}</div><div class="sev {f["severity"]}">{f["severity"]}</div></div>'
        )
    if not findings:
        findings = "<p class=sub>No thresholds were crossed on the data supplied.</p>"

    sc_rows = ""
    for d in a["scorecard"]["dimensions"]:
        pips = "".join(f'<i class="{"on" if d["score"] is not None and k < d["score"] else ""}"></i>' for k in range(4))
        sc_rows += (f'<div class=sc><div>{E(d["name"])}</div><div class=b>{E(d["basis"])}<small>{E(d["question"])}</small></div>'
                    f'<div><div class=pips>{pips}</div><div class=tier>{E(d["tier"])}</div></div></div>')
    scorecard_html = (
        "<section><div class=kick>Scorecard</div><h2>Spend control at a glance</h2>"
        f"<p class=sub>{a['scorecard']['total']} of {a['scorecard']['max']} points. {E(a['scorecard']['note'])}</p>{sc_rows}</section>"
    )
    sens_html = ""
    sn = a.get("sensitivity")
    if sn:
        head = "".join(f"<th class=r>Prices {pct(c['price_change'])}</th>" for c in sn["grid"][0]["cells"])
        body = ""
        for r in sn["grid"]:
            cells = "".join(
                f'<td class="r {"over" if c["over_budget"] else "under"}">{money(c["fy_total"])}{" over" if c["over_budget"] else ""}</td>'
                for c in r["cells"]
            )
            body += f"<tr><td>Volume growth {pct(r['growth'])} a month</td>{cells}</tr>"
        sens_html = (
            "<section><div class=kick>Sensitivity</div><h2>Financial year spend under stated assumptions</h2>"
            f"<table><tr><th>Assumption</th>{head}</tr>{body}</table>"
            f"<p class=note>Budget {money(sn['budget'])}. {sn['months_left']} month(s) remain. {E(sn['basis'])}</p></section>"
        )
    b = a["budget"]
    budget_html = ""
    if b:
        budget_html = (
            "<section><div class=kick>Budget</div><h2>Where the budget stands</h2>"
            f"<div class=stats><div class=stat><div class=n>{pct(b['share_used'])}</div><div class=l>Used of {money(b['budget'], '')} {E(c)}</div></div>"
            f"<div class=stat><div class=n>{E(b['flat_exhaustion'] or 'not reached')}</div><div class=l>Latest month held flat</div></div>"
            f"<div class=stat><div class=n>{E(b['growth_exhaustion'] or 'not reached')}</div><div class=l>If trailing growth continues</div></div></div>"
            f"<p class=note>Financial year {E(b['fy_start'])} to {E(b['fy_end'])}. {E(b['basis'])}</p></section>"
        )
    s = a["scenario"]
    scenario_html = ""
    if s:
        scenario_html = (
            "<section><div class=kick>Scenario</div><h2>" + E(s["name"]) + "</h2>"
            f"<div class=stats><div class=stat><div class=n>{money(s['current_cost_of_slice'])}</div><div class=l>Current cost of the slice</div></div>"
            f"<div class=stat><div class=n>{money(s['alt_cost_of_slice'])}</div><div class=l>Same tokens at assumed prices</div></div>"
            f"<div class=stat><div class=n>{money(s['difference'])}</div><div class=l>Difference, {pct(s['difference_pct_of_total'], 1)} of total</div></div></div>"
            f"<p class=note>{E(s['basis'])} {E(s.get('note') or '')}</p></section>"
        )

    run = a["trailing"]
    cache_stat = (
        f"<div class=stat><div class=n>{pct(t['cache_hit_rate'])}</div><div class=l>Input served from cache</div></div>"
        if has_cache
        else ""
    )
    rc = a.get("reconciliation")
    recon_html = ""
    if rc:
        verdict = "Within tolerance" if rc["within_tolerance"] else "Outside tolerance"
        recon_html = (
            "<section><div class=kick>Reconciliation</div><h2>Computed spend against the invoice</h2>"
            f"<div class=stats><div class=stat><div class=n>{money(rc['computed'])}</div><div class=l>Computed from usage and prices</div></div>"
            f"<div class=stat><div class=n>{money(rc['invoice'])}</div><div class=l>Invoice total supplied</div></div>"
            f"<div class=stat><div class=n>{pct(rc['difference_pct'], 1)}</div><div class=l>Difference, {E(verdict)}</div></div></div>"
            f"<p class=note>Tolerance {pct(rc['tolerance'])}. Usage reports omit tax, support plans, committed spend and credits, so a gap is a question for the invoice, not proof of an error here.</p></section>"
        )
    reasons = a["data_quality"]["unpriced_by_reason"]
    reasons_html = (
        " Unpriced rows by reason: " + E("; ".join(f"{n} row(s), {why}" for why, n in sorted(reasons.items()))) + "."
        if reasons
        else ""
    )
    growth = pct(run["monthly_growth"], 1) if run["monthly_growth"] is not None else "n/a"
    banner = (
        '<div class=banner>ILLUSTRATIVE EXAMPLE. Synthetic data for fictional workloads and models. No real company, price or result.</div>'
        if sample
        else ""
    )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{E(title)}</title><style>{CSS}</style></head><body><div class="wrap">
<div class=kick>Token Ledger</div><h1>{E(title)}</h1><div class=sub>{E(subtitle) or 'Cost, attribution and unit economics for AI spend, computed only from the usage records supplied.'}</div>{banner}
<div class=stats>
<div class=stat><div class=n>{money(t['cost'])}</div><div class=l>Priced spend, {E(c)}, {E(p['first'])} to {E(p['last'])}</div></div>
<div class=stat><div class=n>{tok(t['input_tokens'] + t['cached_input_tokens'] + t['cache_write_tokens'] + t['output_tokens'])}</div><div class=l>Tokens, output to input {t['output_to_input']:.2f}</div></div>
<div class=stat><div class=n>{money(t['cost_per_million_tokens'])}</div><div class=l>Blended cost per 1M tokens</div></div>
<div class=stat><div class=n>{pct(a['untagged_share'])}</div><div class=l>Spend with no workload tag</div></div>
{cache_stat}</div>
<section><div class=kick>Findings</div><h2>What the evidence shows</h2>{findings}</section>
{recon_html}{scorecard_html}
<section><div class=kick>Trend</div><h2>Monthly spend</h2><div class=months>{months}</div><div class=mlabels>{mlabels}</div>
<p class=note>Run-rate is the latest complete month, {E(run['run_rate_month'])}, at {money(run['run_rate'])} {E(c)}. Trailing three month average {money(run['trailing_average'])}. Trailing compound monthly growth {growth}. All arithmetic on supplied data, not forecasts.</p></section>
<section><div class=kick>Workloads</div><h2>Unit economics by workload</h2>{table(a['workloads'], True)}</section>
<section><div class=kick>Showback</div><h2>Spend by team</h2>{table(a['teams'])}<p class=note>Teams come from the team, cost centre or department column. Spend with none is shown as (unassigned).</p></section>
<section><div class=kick>Models</div><h2>Concentration by model</h2>{table(a['models'])}<p class=note>Herfindahl index {a['concentration']['hhi']} (10,000 means one model carries everything). Top model {E(str(a['concentration']['top_model']))} at {pct(a['concentration']['top_model_share'])}.</p></section>
{budget_html}{sens_html}{scenario_html}
<section><div class=kick>Method</div><h2>How to read this</h2>
<p class=sub>Spend uses the cost column when present, otherwise tokens multiplied by the price file you supplied. Rows with neither are excluded and counted ({t['unpriced_rows']}).{reasons_html} Cached, cache write and non-standard tier tokens are priced only when you supply those prices, and are never silently priced at the standard rate. Cost per outcome divides a workload's spend by the outcome count you supplied for the same period. Thresholds for findings: {E(', '.join(f'{k} {v}' for k, v in a['thresholds'].items()))}. Projections extrapolate the latest complete month and are not forecasts. Money is computed in exact decimal per row and summed without rounding drift. Nothing here is advice on which model to use.</p></section>
<footer>Generated locally by Token Ledger. No data left this machine. Report is one file with no scripts and no external requests.</footer>
</div></body></html>"""
