"""Module 3: AI Decision-Support Chatbot.

Answers business questions using the uploaded data. The rules engine always runs and is the
source of truth for every number: it classifies the question, finds the campaign/metric/amount
it refers to, and answers from the same engines as Modules 1 and 2 (summary, opportunities,
failures, budget scenario). An optional LLM (see ``llm.py``) may rewrite the wording, but tables,
evidence and suggestions always come from here.
"""
from __future__ import annotations

import difflib
import re
from typing import Any

from app.services.failure_detection import _halves, detect_failures, detect_failures_from_stats
from app.services.marketing_analytics import (
    add_kpis, frame, simulate_budget_from_campaigns, summarize, summarize_from_stats,
)
from app.services.opportunity_detection import detect_opportunities, detect_opportunities_from_stats

ENGINE_VERSION = "1.0.0"

# ---------------------------------------------------------------- vocabulary

METRICS: dict[str, dict[str, Any]] = {
    "roas": {"label": "ROAS", "key": "roas", "higher_better": True,
             "words": ["roas", "return on ad spend", "return on spend", "return"],
             "define": "Return on ad spend: revenue divided by ad spend. 3x means every 1 spent brought back 3 in revenue."},
    "cpa": {"label": "CPA", "key": "cpa", "higher_better": False,
            "words": ["cpa", "cost per acquisition", "cost per conversion", "cost per customer", "cost per lead", "cost per sale"],
            "define": "Cost per acquisition: ad spend divided by conversions. Lower is better."},
    "ctr": {"label": "CTR", "key": "ctr_pct", "higher_better": True, "pct": True,
            "words": ["ctr", "click-through", "click through", "clickthrough"],
            "define": "Click-through rate: clicks divided by impressions. It shows how appealing the ad is to the people who see it."},
    "cpc": {"label": "CPC", "key": "cpc", "higher_better": False,
            "words": ["cpc", "cost per click"],
            "define": "Cost per click: ad spend divided by clicks."},
    "conversion_rate": {"label": "conversion rate", "key": "conversion_rate_pct", "higher_better": True, "pct": True,
                        "words": ["conversion rate", "conv rate", "cvr", "convert rate"],
                        "define": "Conversion rate: conversions divided by clicks. It shows how well the landing page and offer turn visitors into customers."},
    "conversions": {"label": "conversions", "key": "conversions", "higher_better": True, "count": True,
                    "words": ["conversions", "conversion", "orders", "leads", "sales count"],
                    "define": "Conversions: the actions you count as success, such as purchases or sign-ups."},
    "revenue": {"label": "revenue", "key": "revenue", "higher_better": True, "money": True,
                "words": ["revenue", "sales", "income", "earned", "earnings"],
                "define": "Revenue attributed to the campaigns in the uploaded data."},
    "spend": {"label": "spend", "key": "spend", "higher_better": False, "money": True,
              "words": ["spend", "spent", "spending", "ad cost", "cost"],
              "define": "Ad spend: what you paid the ad platforms in the period."},
    "clicks": {"label": "clicks", "key": "clicks", "higher_better": True, "count": True, "words": ["clicks"],
               "define": "Clicks on the ad."},
    "impressions": {"label": "impressions", "key": "impressions", "higher_better": True, "count": True,
                    "words": ["impressions", "views", "reach"], "define": "Times the ad was shown."},
}
CONCEPTS = {
    "opportunity score": "A 0-100 score from Opportunity detection: how strong the evidence is that a campaign can grow profitably.",
    "severity": "How serious a problem is in Failure detection: critical, high, medium or low, from a 0-100 score.",
    "benchmark": "Your own account average for the uploaded period. Campaigns are judged against it, not against industry figures.",
}

WORDS = {
    "explain": r"\b(what (is|does|are|do)|define|definition|meaning|explain|stand for|stands for)\b",
    "own": r"\b(my|our|account|overall|total|we|i)\b",
    "scenario": r"\b(what if|what happens if|if (i|we) (spend|put|invest|increase|raise|double|cut|reduce|lower|halve|add)|(spend|budget of|invest)\s+[₹$€£]?\s?\d)",
    "compare": r"\b(compare|comparison|versus|vs\.?|against|difference between|better than)\b",
    "cut": r"\b(cut|pause|stop|turn off|switch off|kill|reduce|trim|drop|save money|shut)\b",
    "scale": r"\b(spend more|invest more|more budget|where should (i|we) (spend|invest|put)|scale|grow|increase (the )?budget|double down|opportunit|best use|extra budget|growth)\b",
    "worst": r"\b(worst|wast(e|ing|ed)|losing|loss|underperform\w*|failing|fail\w*|problem\w*|bad|weak\w*|poor\w*|broken|issue\w*|wrong|trouble|struggl\w*)\b",
    "best": r"\b(best|top|highest|strongest|most|winning|winner|great|leading|performing well|good)\b",
    "trend": r"\b(trend\w*|over time|growing|declin\w*|falling|rising|improv\w*|getting (better|worse)|momentum|week|recent\w*|lately|change[sd]?)\b",
    "overview": r"\b(overview|summary|summari[sz]e|how (are|is|am) (we|it|my|our|i|things)|performance|doing|report|status|health|big picture)\b",
    "detail": r"\b(why|tell me|about|how is|how's|what about|details?|explain|should (i|we)|doing)\b",
    "pronoun": r"\b(it|this campaign|that campaign|that one|this one|the campaign|its)\b",
    "asc": r"\b(lowest|least|cheapest|smallest|minimum|fewest)\b",
    "desc": r"\b(highest|most|biggest|largest|maximum|top|best)\b",
    "greeting": r"^\s*(hi|hello|hey|thanks|thank you|ok|okay)\b",
}


def _has(pattern: str, text: str) -> bool:
    return re.search(WORDS.get(pattern, pattern), text) is not None


# ---------------------------------------------------------------- formatting

def money(v: float, sym: str = "₹") -> str:
    v = float(v or 0)
    sign = "-" if v < 0 else ""
    a = abs(v)
    if a < 100_000:
        return f"{sign}{sym}{a:,.0f}"
    if sym == "₹":
        return f"{sign}{sym}{a / 1e7:.2f}Cr".replace(".00Cr", "Cr") if a >= 1e7 else f"{sign}{sym}{a / 1e5:.2f}L".replace(".00L", "L")
    return f"{sign}{sym}{a / 1e6:.2f}M" if a >= 1e6 else f"{sign}{sym}{a / 1e3:.0f}K"


def fmt_metric(metric: str, value: float, sym: str) -> str:
    m = METRICS[metric]
    if metric == "roas":
        return f"{value:.2f}x"
    if m.get("pct"):
        return f"{value:.2f}%"
    if m.get("count"):
        return f"{int(value):,}"
    return money(value, sym)


def _pct_change(a: float, b: float) -> float | None:
    return (a - b) / b * 100 if b else None


# ---------------------------------------------------------------- entity extraction

def parse_amount(text: str) -> dict[str, float] | None:
    """'3 lakh', '₹2.5L', '50k', '1.2 crore', '400000', '20%' -> {'amount': ...} or {'pct': ...}."""
    t = text.lower().replace(",", "")
    m = re.search(r"(?:by\s+)?(-?\d+(?:\.\d+)?)\s*(%|percent)", t)
    if m:
        pct = float(m.group(1))
        if re.search(r"\b(cut|reduce|lower|decrease|less)\b", t) and pct > 0:
            pct = -pct
        return {"pct": pct}
    if re.search(r"\bdouble\b", t):
        return {"pct": 100.0}
    if re.search(r"\bhalve\b|\bhalf\b", t):
        return {"pct": -50.0}
    m = re.search(r"[₹$€£]?\s?(\d+(?:\.\d+)?)\s*(lakhs?|lacs?|l|crores?|cr|k|thousand|m|million|mn)?\b", t)
    if not m:
        return None
    n, unit = float(m.group(1)), (m.group(2) or "")
    mult = {"l": 1e5, "lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "lacs": 1e5, "cr": 1e7, "crore": 1e7, "crores": 1e7,
            "k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "mn": 1e6}.get(unit, 1)
    amount = n * mult
    return {"amount": amount} if amount >= 100 else None


def _tokens(s: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", s.lower())


def find_campaigns(text: str, names: list[str]) -> list[str]:
    """Campaigns mentioned in the question: full name, a distinctive word, or a close misspelling of one."""
    t = text.lower()
    found: list[tuple[int, str]] = []
    for n in names:
        pos = t.find(n.lower())
        if pos >= 0:
            found.append((pos, n))
    words = _tokens(t)
    # A word is distinctive if it appears in exactly one campaign name and is long enough to mean something.
    owner: dict[str, list[str]] = {}
    for n in names:
        for w in set(_tokens(n)):
            if len(w) >= 4:
                owner.setdefault(w, []).append(n)
    distinctive = {w: ns[0] for w, ns in owner.items() if len(ns) == 1}
    for i, w in enumerate(words):
        match = distinctive.get(w)
        if not match and len(w) >= 5:
            close = difflib.get_close_matches(w, list(distinctive), n=1, cutoff=0.82)
            match = distinctive[close[0]] if close else None
        if match and all(match != f[1] for f in found):
            found.append((t.find(w) if w in t else 10_000 + i, match))
    return [n for _, n in sorted(found)]


def find_metric(text: str) -> str | None:
    t = text.lower()
    best: tuple[int, str] | None = None
    for key, m in METRICS.items():
        for w in m["words"]:
            if key == "spend" and re.search(r"cost per", t):
                continue
            mm = re.search(rf"\b{re.escape(w)}\b", t)
            # Prefer the longest phrase ("conversion rate" over "conversion").
            if mm and (best is None or len(w) > best[0]):
                best = (len(w), key)
    return best[1] if best else None


# ---------------------------------------------------------------- analysis context

class Analysis:
    """Everything the answers draw on, computed once per question."""

    def __init__(self, records: list[dict[str, Any]] | None, sym: str, *, _precomputed: dict[str, Any] | None = None):
        self.records = records or []
        self.sym = sym
        if _precomputed is not None:
            self.summary = _precomputed["summary"]
            self.opps = _precomputed["opps"]
            self.fails = _precomputed["fails"]
            self.halves = _precomputed["halves"]
        else:
            self.summary = summarize(self.records)
            self.opps = detect_opportunities(self.records)
            self.fails = detect_failures(self.records)
            self.halves = _halves(add_kpis(frame(self.records)))
        self.campaigns = {c["campaign"]: c for c in self.summary["campaigns"]}
        self.opp_by = {o["campaign"]: o for o in self.opps["opportunities"]}
        self.fail_by = {f["campaign"]: f for f in self.fails["failures"]}
        self.bench = self.opps["benchmarks"]
        dates = [d["date"] for d in self.summary["daily_trends"]]
        self.period = (dates[0], dates[-1], len(dates)) if dates else (None, None, 0)

    @classmethod
    def from_stats(
        cls,
        overall_summary: dict[str, Any],
        campaign_rows: list[dict[str, Any]],
        daily_rows: list[dict[str, Any]],
        sym: str = "₹",
    ) -> "Analysis":
        summary = summarize_from_stats(overall_summary, campaign_rows, daily_rows)
        opps = detect_opportunities_from_stats(overall_summary, campaign_rows, daily_rows)
        fails = detect_failures_from_stats(overall_summary, campaign_rows, daily_rows)
        halves = {
            str(c["campaign"]): {
                "active_days": int(c["active_days"]),
                "conversion_change_pct": c.get("conversion_change_pct"),
                "ctr_change_pct": c.get("ctr_change_pct"),
                "early_conversions_per_day": c.get("early_conversions_per_day"),
            }
            for c in campaign_rows
        }
        return cls(None, sym, _precomputed={"summary": summary, "opps": opps, "fails": fails, "halves": halves})

    def m(self, v: float) -> str:
        return money(v, self.sym)


def _result(intent: str, answer: str, *, evidence=None, table=None, suggestions=None, campaign=None, links=None,
            matched: bool = True) -> dict[str, Any]:
    return {"intent": intent, "matched": matched, "answer": answer.strip(), "evidence": evidence or [],
            "table": table, "suggestions": (suggestions or [])[:3], "context": {"campaign": campaign},
            "links": links or [], "engine": "rules", "engine_version": ENGINE_VERSION}


def _campaign_table(a: Analysis, names: list[str], metrics=("spend", "revenue", "roas", "cpa", "conversions")) -> dict:
    return {"columns": ["Campaign", *[METRICS[k]["label"].capitalize() if k not in ("roas", "cpa", "ctr", "cpc") else METRICS[k]["label"] for k in metrics]],
            "rows": [[n, *[fmt_metric(k, a.campaigns[n][METRICS[k]["key"]], a.sym) for k in metrics]] for n in names]}


# ---------------------------------------------------------------- answers

def a_overview(a: Analysis) -> dict:
    o, s = a.summary["overall"], a.summary
    start, end, days = a.period
    trend = s["conversion_trend_pct"]
    lines = [
        f"Over {days} days ({start} to {end}) you spent **{a.m(o['spend'])}** across {len(a.campaigns)} campaigns "
        f"and earned **{a.m(o['revenue'])}** in revenue, a ROAS of **{o['roas']:.2f}x**.",
        f"You got {o['conversions']:,} conversions at an average cost of {a.m(o['cpa'])} each. "
        f"Conversions {'rose' if trend > 0 else 'fell' if trend < 0 else 'held steady'}"
        f"{f' {abs(trend):.0f}%' if trend else ''} in the second half of the period.",
    ]
    top_o = a.opps["opportunities"][0] if a.opps["opportunities"] else None
    top_f = a.fails["failures"][0] if a.fails["failures"] else None
    if top_o:
        lines.append(f"- Biggest opportunity: **{top_o['campaign']}**. {top_o['recommendation']['title']} "
                     f"(about +{a.m(top_o['recommendation']['expected_impact']['revenue'])} revenue).")
    if top_f:
        lines.append(f"- Biggest problem: **{top_f['campaign']}**. {top_f['diagnosis']['label']}; {top_f['strategy']['title'].lower()}.")
    if a.fails["account_alerts"]:
        lines.append(f"- Account alert: {a.fails['account_alerts'][0]['title']}.")
    sugg = ["Where should I spend more?", "Which campaign is wasting money?"]
    if top_o:
        sugg.append(f"Tell me about {top_o['campaign']}")
    return _result("overview", "\n".join(lines), suggestions=sugg, evidence=[
        {"label": "Spend", "value": a.m(o["spend"])}, {"label": "Revenue", "value": a.m(o["revenue"])},
        {"label": "ROAS", "value": f"{o['roas']:.2f}x"}, {"label": "CPA", "value": a.m(o["cpa"])},
        {"label": "Conversions", "value": f"{o['conversions']:,}"}],
        links=[{"to": "/opportunities", "label": "Opportunities"}, {"to": "/failures", "label": "Failures"}])


def a_rank(a: Analysis, metric: str, want_good: bool, direction: str | None) -> dict:
    m = METRICS[metric]
    names = list(a.campaigns)
    # Efficiency ratios on tiny samples mislead, so they need at least 3 conversions to be ranked.
    if metric in ("roas", "cpa", "conversion_rate"):
        eligible = [n for n in names if a.campaigns[n]["conversions"] >= 3]
        skipped = [n for n in names if n not in eligible]
    else:
        eligible, skipped = names, []
    if not eligible:
        return _result("rank", f"No campaign has enough conversions (3 or more) to rank by {m['label']}.")
    if direction:
        descending = direction == "desc"
    else:
        descending = m["higher_better"] if want_good else not m["higher_better"]
    ranked = sorted(eligible, key=lambda n: a.campaigns[n][m["key"]], reverse=descending)
    top = ranked[0]
    value = a.campaigns[top][m["key"]]
    which = "highest" if descending else "lowest"
    bench_key = {"roas": "roas", "cpa": "cpa", "ctr": "ctr_pct", "conversion_rate": "conversion_rate_pct"}.get(metric)
    line = f"**{top}** has the {which} {m['label']}: **{fmt_metric(metric, value, a.sym)}**"
    if bench_key:
        line += f" (account average {fmt_metric(metric, a.bench[bench_key], a.sym)})"
    line += "."
    lines = [line]
    if len(ranked) > 1:
        lines.append(f"Next: {ranked[1]} at {fmt_metric(metric, a.campaigns[ranked[1]][m['key']], a.sym)}.")
    if top in a.fail_by and want_good:
        lines.append(f"Note: it is also flagged in Failure detection ({a.fail_by[top]['diagnosis']['label'].lower()}).")
    if skipped:
        lines.append(f"Not ranked (fewer than 3 conversions): {', '.join(skipped)}.")
    cols = tuple(dict.fromkeys([metric, "spend", "conversions"]))
    return _result("rank", "\n".join(lines), table=_campaign_table(a, ranked, cols), campaign=top,
                   suggestions=[f"Tell me about {top}", "Where should I spend more?", "Which campaign is wasting money?"])


def a_worst(a: Analysis) -> dict:
    fails = a.fails["failures"]
    if not fails:
        low = min(a.campaigns.values(), key=lambda c: c["roas"])
        return _result("worst", f"No campaign is failing: all convert and earn back their spend. "
                                f"The lowest return is **{low['campaign']}** at {low['roas']:.2f}x ROAS.",
                       campaign=low["campaign"], suggestions=["Where should I spend more?", f"Tell me about {low['campaign']}"])
    f = fails[0]
    lines = [f"**{f['campaign']}** is your weakest campaign ({f['severity']} severity). {f['diagnosis']['label']}."]
    lines += [f"- {s['detail']}" for s in f["signals"][:3]]
    lines.append(f"What to do: **{f['strategy']['title']}**. {f['strategy']['steps'][0]}")
    others = [x for x in fails[1:]]
    if others:
        lines.append("Also needing attention: " + ", ".join(f"{x['campaign']} ({x['severity']})" for x in others) + ".")
    total = a.fails["summary"]["money_at_risk"]
    if total:
        lines.append(f"Together, flagged campaigns spent {a.m(total)} without a return.")
    return _result("worst", "\n".join(lines), campaign=f["campaign"],
                   evidence=[{"label": "No-return spend", "value": a.m(f["money"]["at_risk"])},
                             {"label": "ROAS", "value": f"{f['metrics']['roas']:.2f}x"},
                             {"label": "Severity score", "value": f"{f['score']}/100"}],
                   table={"columns": ["Campaign", "Severity", "Breaks at", "No-return spend", "Action"],
                          "rows": [[x["campaign"], x["severity"], x["diagnosis"]["short"], a.m(x["money"]["at_risk"]), x["strategy"]["title"]] for x in fails]},
                   suggestions=["What should I cut?", f"Why is {f['campaign']} failing?", "Where should I move the budget?"],
                   links=[{"to": "/failures", "label": "Open Failure detection"}])


def a_scale(a: Analysis) -> dict:
    opps = a.opps["opportunities"]
    if not opps:
        return _result("scale", "No campaign has enough evidence to justify more budget right now. "
                                "None is both profitable and ahead of your account average.",
                       suggestions=["Which campaign is wasting money?", "Give me an overview"])
    s = a.opps["summary"]
    lines = [f"Put extra budget into these campaigns, in this order. Moving {a.m(s['recommended_budget_increase'])} "
             f"could bring in about **+{a.m(s['projected_revenue_uplift'])}**."]
    for o in opps[:3]:
        r = o["recommendation"]
        lines.append(f"- **{o['campaign']}** (score {o['score']}): {r['title'].lower()}, "
                     f"+{a.m(r['budget_change'])} for about +{a.m(r['expected_impact']['revenue'])}.")
    plan = a.fails["reallocation"]
    if plan["allocated"]:
        lines.append(f"You can fund {a.m(plan['allocated'])} of this by cutting failing campaigns instead of adding new money.")
    lines.append("Raise budgets gradually and review after 7 days or 30 conversions.")
    return _result("scale", "\n".join(lines), campaign=opps[0]["campaign"],
                   table={"columns": ["Campaign", "Score", "Add budget", "Extra revenue", "Confidence"],
                          "rows": [[o["campaign"], str(o["score"]), a.m(o["recommendation"]["budget_change"]),
                                    a.m(o["recommendation"]["expected_impact"]["revenue"]), o["confidence"]] for o in opps]},
                   suggestions=[f"Why is {opps[0]['campaign']} a good bet?", "What if I spend 20% more?", "What should I cut?"],
                   links=[{"to": "/opportunities", "label": "Open Opportunity detection"}])


def a_cut(a: Analysis) -> dict:
    cuts = [f for f in a.fails["failures"] if f["strategy"]["budget_change"] < 0]
    if not cuts:
        fixes = a.fails["failures"]
        extra = f" {fixes[0]['campaign']} has an efficiency problem, but it is profitable, so fix it rather than cut it." if fixes else ""
        return _result("cut", "Nothing needs a budget cut: every campaign earns back its spend." + extra,
                       suggestions=["Where should I spend more?", "Give me an overview"])
    lines = ["Cut or pause these campaigns:"]
    for f in cuts:
        st = f["strategy"]
        lines.append(f"- **{f['campaign']}**: {st['title'].lower()} ({a.m(-st['budget_change'])}). {f['diagnosis']['label']}.")
    plan = a.fails["reallocation"]
    lines.append(f"That frees {a.m(plan['freed_budget'])}.")
    if plan["moves"]:
        lines.append("Move it to " + ", ".join(f"{m['to_campaign']} (+{a.m(m['amount'])})" for m in plan["moves"])
                     + f" for about +{a.m(plan['expected_revenue'])} revenue.")
        if plan["unallocated"] > 0:
            lines.append(f"Hold the remaining {a.m(plan['unallocated'])} until the fixes are tested.")
    return _result("cut", "\n".join(lines), campaign=cuts[0]["campaign"],
                   table={"columns": ["Campaign", "Budget change", "No-return spend", "Why"],
                          "rows": [[f["campaign"], f"-{a.m(-f['strategy']['budget_change'])}", a.m(f["money"]["at_risk"]), f["diagnosis"]["label"]] for f in cuts]},
                   suggestions=[f"Why is {cuts[0]['campaign']} failing?", "Where should I spend more?", "Give me an overview"],
                   links=[{"to": "/failures", "label": "Open Failure detection"}])


def a_campaign(a: Analysis, name: str, focus: str | None, question: str) -> dict:
    c = a.campaigns[name]
    o, f = a.opp_by.get(name), a.fail_by.get(name)
    rel = lambda v, b: f" ({'+' if v >= b else ''}{_pct_change(v, b):.0f}% vs account)" if b else ""
    lines = []
    if focus == "cut":
        if f and f["strategy"]["budget_change"] < 0:
            lines.append(f"**Yes.** {f['strategy']['title']}. {f['diagnosis']['label']}.")
        elif f:
            lines.append(f"**No, don't cut it.** It is profitable ({c['roas']:.2f}x ROAS), so {f['strategy']['title'].lower()} instead.")
        else:
            lines.append(f"**No.** {name} has no problems flagged" + (" and is one of your growth opportunities." if o else "."))
    elif focus == "scale":
        if o and not f:
            lines.append(f"**Yes.** {o['recommendation']['title']}: +{a.m(o['recommendation']['budget_change'])} for about +{a.m(o['recommendation']['expected_impact']['revenue'])}.")
        elif o and f:
            lines.append(f"**Not yet.** It shows growth signals, but fix this first: {f['diagnosis']['label'].lower()}.")
        else:
            lines.append(f"**No.** {name} does not show enough evidence to justify more budget" + (f"; it is flagged as {f['severity']} in Failure detection." if f else "."))
    conv_text = (f"{c['conversions']:,} conversions at {a.m(c['cpa'])} each{rel(c['cpa'], a.bench['cpa'])}."
                 if c["conversions"] else "and no conversions.")
    lines.append(f"**{name}** spent {a.m(c['spend'])} and earned {a.m(c['revenue'])}: "
                 f"ROAS {c['roas']:.2f}x{rel(c['roas'], a.bench['roas'])}, {conv_text}")
    h = a.halves.get(name, {})
    if h.get("conversion_change_pct") is not None and abs(h["conversion_change_pct"]) >= 10:
        lines.append(f"Conversions per day are {'up' if h['conversion_change_pct'] > 0 else 'down'} {abs(h['conversion_change_pct']):.0f}% in the recent half of the period.")
    if f:
        lines.append(f"Problem ({f['severity']}): {f['diagnosis']['label'].lower()}.")
        lines += [f"- {s['detail']}" for s in f["signals"][:3]]
        if focus is None:
            lines.append(f"What to do: **{f['strategy']['title']}**. {f['strategy']['steps'][0]}")
    if o:
        lines.append(f"Opportunity (score {o['score']}):")
        lines += [f"- {s['detail']}" for s in o["signals"][:3]]
        if focus is None and not f:
            lines.append(f"What to do: **{o['recommendation']['title']}**. {o['recommendation']['steps'][0]}")
    if not o and not f:
        lines.append("Nothing unusual: it is neither a growth opportunity nor a problem right now.")
    links = ([{"to": "/opportunities", "label": "See opportunity"}] if o else []) + ([{"to": "/failures", "label": "See problem"}] if f else [])
    return _result("campaign", "\n".join(lines), campaign=name, links=links,
                   evidence=[{"label": "Spend", "value": a.m(c["spend"])}, {"label": "Revenue", "value": a.m(c["revenue"])},
                             {"label": "ROAS", "value": f"{c['roas']:.2f}x"}, {"label": "CTR", "value": f"{c['ctr_pct']:.2f}%"},
                             {"label": "Conversion rate", "value": f"{c['conversion_rate_pct']:.2f}%"}],
                   suggestions=[f"Should I pause {name}?" if not focus == "cut" else f"Should I increase {name}'s budget?",
                                "Compare it with my best campaign", "Where should I spend more?"])


def a_compare(a: Analysis, x: str, y: str) -> dict:
    cx, cy = a.campaigns[x], a.campaigns[y]
    better_roas = x if cx["roas"] >= cy["roas"] else y
    cheaper = x if (cx["cpa"] or float("inf")) <= (cy["cpa"] or float("inf")) else y
    worse = y if better_roas == x else x
    lines = [f"**{better_roas}** has the higher return ({a.campaigns[better_roas]['roas']:.2f}x vs {a.campaigns[worse]['roas']:.2f}x ROAS).",
             f"**{cheaper}** acquires customers more cheaply ({a.m(a.campaigns[cheaper]['cpa'])} per conversion)."]
    for n in (x, y):
        if n in a.fail_by:
            lines.append(f"- {n}: flagged as {a.fail_by[n]['severity']} ({a.fail_by[n]['diagnosis']['label'].lower()}).")
        elif n in a.opp_by:
            lines.append(f"- {n}: growth opportunity, score {a.opp_by[n]['score']}.")
    table = _campaign_table(a, [x, y], ("spend", "revenue", "roas", "cpa", "ctr", "conversion_rate", "conversions"))
    return _result("compare", "\n".join(lines), table=table, campaign=better_roas,
                   suggestions=[f"Tell me about {x}", f"Tell me about {y}", "Where should I spend more?"])


def a_metric(a: Analysis, metric: str, name: str | None) -> dict:
    m = METRICS[metric]
    if name:
        c = a.campaigns[name]
        v = c[m["key"]]
        bench_key = {"roas": "roas", "cpa": "cpa", "ctr": "ctr_pct", "conversion_rate": "conversion_rate_pct"}.get(metric)
        cmp = ""
        if bench_key and a.bench[bench_key]:
            d = _pct_change(v, a.bench[bench_key])
            cmp = f", {abs(d):.0f}% {'above' if d >= 0 else 'below'} the account average of {fmt_metric(metric, a.bench[bench_key], a.sym)}"
        return _result("metric", f"**{name}** {m['label']}: **{fmt_metric(metric, v, a.sym)}**{cmp}.", campaign=name,
                       suggestions=[f"Tell me about {name}", f"Which campaign has the best {m['label']}?"])
    o = a.summary["overall"]
    key = {"ctr": "ctr_pct", "conversion_rate": "conversion_rate_pct"}.get(metric, m["key"])
    v = o[key]
    ranked = sorted(a.campaigns.values(), key=lambda c: c[m["key"]], reverse=True)
    line = f"Your account {m['label']} is **{fmt_metric(metric, v, a.sym)}** for the period."
    if metric == "roas":
        line += f" That is {a.m(o['revenue'])} revenue on {a.m(o['spend'])} spend."
    if len(ranked) > 1 and not m.get("money") and metric not in ("conversions", "clicks", "impressions"):
        line += (f" By campaign it ranges from {fmt_metric(metric, ranked[-1][m['key']], a.sym)} ({ranked[-1]['campaign']}) "
                 f"to {fmt_metric(metric, ranked[0][m['key']], a.sym)} ({ranked[0]['campaign']}).")
    return _result("metric", line, table=_campaign_table(a, [c["campaign"] for c in ranked], tuple(dict.fromkeys([metric, "spend"]))),
                   suggestions=[f"Which campaign has the best {m['label']}?", f"What does {m['label']} mean?", "Give me an overview"])


def a_trend(a: Analysis, name: str | None) -> dict:
    t = a.summary["conversion_trend_pct"]
    if name:
        h = a.halves.get(name, {})
        cc, ct = h.get("conversion_change_pct"), h.get("ctr_change_pct")
        if cc is None:
            return _result("trend", f"{name} has too few active days to measure a trend.", campaign=name)
        lines = [f"**{name}**: conversions per day are {'up' if cc >= 0 else 'down'} **{abs(cc):.0f}%** in the recent half of the period."]
        if ct is not None:
            lines.append(f"Click-through rate is {'up' if ct >= 0 else 'down'} {abs(ct):.0f}%.")
        return _result("trend", "\n".join(lines), campaign=name, suggestions=[f"Tell me about {name}", "Which campaigns are declining?"])
    rows = [(n, h["conversion_change_pct"]) for n, h in a.halves.items() if h.get("conversion_change_pct") is not None]
    rising = sorted([r for r in rows if r[1] >= 10], key=lambda r: -r[1])
    falling = sorted([r for r in rows if r[1] <= -10], key=lambda r: r[1])
    lines = [f"Account conversions are **{'up' if t >= 0 else 'down'} {abs(t):.0f}%** in the second half of the period vs the first."]
    if rising:
        lines.append("Rising: " + ", ".join(f"{n} (+{v:.0f}%)" for n, v in rising) + ".")
    if falling:
        lines.append("Falling: " + ", ".join(f"{n} ({v:.0f}%)" for n, v in falling) + ".")
    if not rising and not falling:
        lines.append("No campaign moved by more than 10%.")
    return _result("trend", "\n".join(lines),
                   table={"columns": ["Campaign", "Conversions/day change"],
                          "rows": [[n, f"{'+' if v >= 0 else ''}{v:.0f}%"] for n, v in sorted(rows, key=lambda r: -r[1])]},
                   campaign=(falling or rising or [(None, 0)])[0][0],
                   suggestions=[f"Why is {falling[0][0]} declining?" if falling else "Where should I spend more?", "Give me an overview"])


def a_scenario(a: Analysis, amount: dict[str, float] | None, question: str) -> dict:
    current = a.summary["overall"]["spend"]
    if not amount:
        return _result("scenario", f"Give me a total budget or a change, for example \"what if I spend {a.m(current * 1.2)}\" "
                                   "or \"what if I increase budget by 20%\". Current spend for the period is " + a.m(current) + ".",
                       suggestions=["What if I increase budget by 20%?", "What if I cut budget by 10%?"])
    total = current * (1 + amount["pct"] / 100) if "pct" in amount else amount["amount"]
    if total <= 0:
        return _result("scenario", "The budget has to be more than zero.")
    strategy = "equal" if re.search(r"\b(equal|evenly|even)\b", question) else "preserve" if re.search(r"\b(same mix|current mix|proportional|keep)\b", question) else "performance"
    r = simulate_budget_from_campaigns(list(a.campaigns.values()), total, strategy, 30)
    delta = r["estimated_revenue_delta"]
    label = {"performance": "favouring your best performers", "preserve": "keeping your current mix", "equal": "split evenly"}[strategy]
    lines = [f"With **{a.m(total)}** for the period ({'+' if total >= current else ''}{_pct_change(total, current):.0f}% vs {a.m(current)} now), "
             f"{label}, estimated revenue is **{a.m(r['estimated_revenue'])}** ({'+' if delta >= 0 else ''}{a.m(delta)} vs this period).",
             "Biggest changes: " + ", ".join(f"{x['campaign']} ({'+' if x['budget_delta'] >= 0 else ''}{a.m(x['budget_delta'])})"
                                             for x in sorted(r["allocations"], key=lambda x: -abs(x["budget_delta"]))[:3]) + ".",
             "Each campaign moves by at most 30%, and this assumes past ROAS holds, so treat it as a rough guide."]
    return _result("scenario", "\n".join(lines),
                   table={"columns": ["Campaign", "Current", "Suggested", "Change", "Est. revenue"],
                          "rows": [[x["campaign"], a.m(x["current_spend"]), a.m(x["proposed_budget"]),
                                    f"{'+' if x['budget_delta'] >= 0 else ''}{a.m(x['budget_delta'])}", a.m(x["estimated_revenue"])] for x in r["allocations"]]},
                   suggestions=["What if I keep the current mix?", "Where should I spend more?", "What should I cut?"],
                   links=[{"to": "/opportunities", "label": "Open the budget calculator"}])


def a_define(a: Analysis, metric: str | None, question: str) -> dict:
    for term, text in CONCEPTS.items():
        if term in question:
            return _result("define", text, suggestions=["Where should I spend more?", "Which campaign is wasting money?"])
    if not metric:
        return a_help(a)
    m = METRICS[metric]
    key = {"ctr": "ctr_pct", "conversion_rate": "conversion_rate_pct"}.get(metric, m["key"])
    yours = fmt_metric(metric, a.summary["overall"][key], a.sym)
    return _result("define", f"{m['define']}\nYours for this period: **{yours}**.",
                   suggestions=[f"Which campaign has the best {m['label']}?", "Give me an overview"])


def a_help(a: Analysis, matched: bool = False) -> dict:
    names = list(a.campaigns)
    example = names[0] if names else "a campaign"
    text = ("I answer questions about the campaign data you loaded. Try asking:\n"
            "- How are we doing overall?\n- Where should I spend more?\n- Which campaign is wasting money?\n"
            f"- Should I pause {example}?\n- What if I spend 20% more?\n- Compare two campaigns")
    if not matched:
        text = "I couldn't match that to your data. " + text
    return _result("help", text, matched=matched,
                   suggestions=["How are we doing overall?", "Where should I spend more?", "Which campaign is wasting money?"])


# ---------------------------------------------------------------- router

def _answer_with_analysis(question: str, a: Analysis, context: dict[str, Any] | None = None) -> dict[str, Any]:
    q = " " + question.lower().strip() + " "
    names = list(a.campaigns)
    mentioned = find_campaigns(q, names)
    last = (context or {}).get("campaign")
    if not mentioned and last in a.campaigns and _has("pronoun", q):
        mentioned = [last]
    metric = find_metric(q)
    amount = parse_amount(q)
    direction = "asc" if _has("asc", q) else "desc" if _has("desc", q) else None

    if _has("greeting", q) and len(q.split()) <= 3:
        return a_help(a, matched=True)
    if _has("explain", q) and not mentioned and not _has(r"\b(my|our|account|overall|total)\b", q) \
            and (metric or any(t in q for t in CONCEPTS)) and not _has("scenario", q):
        return a_define(a, metric, q)
    if _has("scenario", q) or (amount and _has(r"\b(budget|spend|invest)\b", q) and _has(r"\b(if|would|could)\b", q)):
        return a_scenario(a, amount, q)
    if len(mentioned) >= 2 and (_has("compare", q) or " and " in q):
        return a_compare(a, mentioned[0], mentioned[1])
    if len(mentioned) == 1 and _has("compare", q) and _has(r"\b(best|top)\b", q):
        best = max((n for n in names if a.campaigns[n]["conversions"] >= 3), key=lambda n: a.campaigns[n]["roas"], default=None)
        if best and best != mentioned[0]:
            return a_compare(a, mentioned[0], best)
    if mentioned:
        name = mentioned[0]
        if _has("trend", q) and not _has("cut", q) and not _has("scale", q):
            return a_trend(a, name)
        if metric and not _has("detail", q) and not _has("cut", q) and not _has("scale", q):
            return a_metric(a, metric, name)
        focus = "cut" if _has("cut", q) else "scale" if (_has("scale", q) or _has(r"\b(increase|raise|more)\b", q)) else None
        return a_campaign(a, name, focus, q)
    if _has("cut", q) and not _has("scale", q):
        return a_cut(a)
    if _has("scale", q):
        return a_scale(a)
    if metric and (_has("best", q) or _has("worst", q) or direction) and not _has(r"\b(my|our|account|overall|total)\b", q):
        return a_rank(a, metric, want_good=not _has("worst", q), direction=direction)
    if _has("worst", q):
        return a_worst(a)
    if _has("best", q) and _has(r"\bcampaigns?\b|\bone\b|\bperform", q):
        return a_rank(a, "roas", want_good=True, direction=None)
    if _has("trend", q):
        return a_trend(a, None)
    if metric:
        return a_metric(a, metric, None)
    if _has("overview", q):
        return a_overview(a)
    return a_help(a)


def answer(question: str, records: list[dict[str, Any]], context: dict[str, Any] | None = None,
           currency_symbol: str = "₹") -> dict[str, Any]:
    return _answer_with_analysis(question, Analysis(records, currency_symbol), context)


def answer_from_stats(
    question: str,
    overall_summary: dict[str, Any],
    campaign_rows: list[dict[str, Any]],
    daily_rows: list[dict[str, Any]],
    context: dict[str, Any] | None = None,
    currency_symbol: str = "₹",
) -> dict[str, Any]:
    a = Analysis.from_stats(overall_summary, campaign_rows, daily_rows, currency_symbol)
    return _answer_with_analysis(question, a, context)


def _facts_from_analysis(a: Analysis, max_items: int = 30) -> dict[str, Any]:
    o = a.summary["overall"]
    top_campaigns = sorted(a.summary["campaigns"], key=lambda c: c["spend"], reverse=True)[:max_items]
    return {
        "period": {"start": a.period[0], "end": a.period[1], "days": a.period[2]},
        "account": {"spend": a.m(o["spend"]), "revenue": a.m(o["revenue"]), "roas": f"{o['roas']:.2f}x",
                    "cpa": a.m(o["cpa"]), "conversions": o["conversions"], "ctr": f"{o['ctr_pct']:.2f}%",
                    "conversion_rate": f"{o['conversion_rate_pct']:.2f}%",
                    "conversion_trend": f"{a.summary['conversion_trend_pct']:+.0f}% second half vs first",
                    "total_campaigns": len(a.summary["campaigns"]),
                    "total_records": a.summary["record_count"]},
        "campaigns": [{"name": c["campaign"], "spend": a.m(c["spend"]), "revenue": a.m(c["revenue"]), "roas": f"{c['roas']:.2f}x",
                       "cpa": a.m(c["cpa"]), "conversions": c["conversions"], "ctr": f"{c['ctr_pct']:.2f}%",
                       "conversion_rate": f"{c['conversion_rate_pct']:.2f}%"} for c in top_campaigns],
        "opportunities": [{"campaign": x["campaign"], "score": x["score"], "priority": x["priority"],
                           "why": [s["detail"] for s in x["signals"]], "action": x["recommendation"]["title"],
                           "add_budget": a.m(x["recommendation"]["budget_change"]),
                           "expected_extra_revenue": a.m(x["recommendation"]["expected_impact"]["revenue"])}
                          for x in a.opps["opportunities"][:max_items]],
        "failures": [{"campaign": x["campaign"], "severity": x["severity"], "diagnosis": x["diagnosis"]["label"],
                      "why": [s["detail"] for s in x["signals"]], "action": x["strategy"]["title"],
                      "budget_change": a.m(x["strategy"]["budget_change"]), "no_return_spend": a.m(x["money"]["at_risk"])}
                     for x in a.fails["failures"][:max_items]],
        "account_alerts": [x["title"] for x in a.fails["account_alerts"]],
    }


def facts_for_llm(records: list[dict[str, Any]], currency_symbol: str = "₹") -> dict[str, Any]:
    """Compact, pre-formatted facts an LLM may use. Numbers are formatted so they can be quoted as-is."""
    return _facts_from_analysis(Analysis(records, currency_symbol))


def facts_for_llm_from_stats(
    overall_summary: dict[str, Any],
    campaign_rows: list[dict[str, Any]],
    daily_rows: list[dict[str, Any]],
    currency_symbol: str = "₹",
) -> dict[str, Any]:
    return _facts_from_analysis(Analysis.from_stats(overall_summary, campaign_rows, daily_rows, currency_symbol))
