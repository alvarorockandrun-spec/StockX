"""Five comparable 0–100 scores, an overall score and a plain-language stance.

Each metric is ranked twice, against the whole universe and against the same
sector, and the two ranks are averaged.  That stops a whole sector looking
good or bad for structural reasons while still rewarding real differences.

The weights follow the replay of 2011-2025 (``scripts/validate_model.py``): what
companies did with their share count was the quality measure that went with
better returns most steadily, and past price strength told nothing.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

# score → [(column, weight, higher_is_better)]
RECIPES: dict[str, list[tuple[str, float, bool]]] = {
    "value": [("value_gap", 0.50, True), ("earnings_yield_fwd", 0.10, True), ("ebitda_yield", 0.05, True),
              ("fcf_yield_after_sbc", 0.20, True), ("shareholder_yield", 0.15, True)],
    "quality": [("return_on_capital", 0.30, True), ("operating_margin", 0.08, True),
                ("gross_margin", 0.06, True), ("cash_conversion", 0.10, True),
                ("margin_volatility", 0.12, False), ("share_change", 0.22, False),
                ("piotroski_pct", 0.12, True)],
    "growth": [("growth_view", 0.34, True), ("rev_next_growth", 0.18, True),
               ("eps_next_growth", 0.14, True), ("revenue_cagr", 0.20, True),
               ("revenue_ttm_growth", 0.14, True)],
    "health": [("net_debt_ebitda", 0.36, False), ("interest_cover", 0.26, True),
               ("altman_z", 0.22, True), ("current_ratio", 0.06, True),
               ("capital_strength", 0.60, True), ("roa_financial", 0.40, True)],
    "momentum": [("momentum", 0.34, True), ("trend_score", 0.24, True), ("relative_1y", 0.12, True),
                 ("eps_revision", 0.30, True)],
}
OVERALL = {"value": 0.40, "quality": 0.28, "growth": 0.12, "momentum": 0.10, "health": 0.10}
SCORE_LABELS = {"value": "Value", "quality": "Quality", "growth": "Growth", "health": "Financial health",
                "momentum": "Momentum"}


def _rank(values: pd.Series, higher: bool) -> pd.Series:
    r = values.rank(pct=True, method="average")
    n = values.notna().sum()
    r = (r - 0.5 / n) if n else r
    return (r if higher else 1 - r) * 100


def add_scores(table: pd.DataFrame) -> pd.DataFrame:
    t = table.copy()
    sector = t["sector"].fillna("")
    big = sector.map(sector.value_counts()) >= 8
    for score, recipe in RECIPES.items():
        total, weight = pd.Series(0.0, index=t.index), pd.Series(0.0, index=t.index)
        for column, w, higher in recipe:
            if column not in t:
                continue
            raw = pd.to_numeric(t[column], errors="coerce").replace([np.inf, -np.inf], np.nan)
            overall = _rank(raw, higher)
            within = raw.groupby(sector).transform(lambda s: _rank(s, higher)).where(big)
            blended = overall if score in ("momentum", "growth") else (
                0.5 * overall + 0.5 * within.fillna(overall))
            have = blended.notna()
            total[have] += blended[have] * w
            weight[have] += w
        full = sum(w for _, w, _ in recipe)
        enough = 0.35 if score != "health" else 0.25
        t[score] = (total / weight).where(weight >= enough * min(full, 1.0))
    parts = pd.DataFrame({k: t[k] for k in OVERALL})
    w = pd.Series(OVERALL)
    blend = parts.fillna(50.0).mul(w).sum(axis=1).where(parts["value"].notna() | parts["quality"].notna())
    t["overall"] = _rank(blend, True)
    stance = t.apply(stance_for, axis=1)
    t["stance"], t["stance_why"] = [s.label for s in stance], [s.why for s in stance]
    return t


@dataclass(frozen=True)
class Stance:
    label: str
    why: str


STANCES = {
    "Strong candidate": "good", "Candidate": "good", "Good business, fair price": "neutral",
    "Great business, wait for a better price": "warn", "Cheap for a reason": "warn",
    "Looks cheap, weak evidence": "warn", "Neutral": "neutral",
    "Expensive": "bad", "Avoid": "bad", "Not enough data": "neutral",
}


def stance_for(r: pd.Series) -> Stance:
    """Combine price and quality into one sentence a person can act on."""
    verdict, quality, health = r["verdict"], r.get("quality"), r.get("health")
    if verdict == "Not enough data" or pd.isna(quality):
        return Stance("Not enough data", "Too little reliable data for a view")
    health = 50.0 if pd.isna(health) else health
    momentum = 50.0 if pd.isna(r.get("momentum")) else r["momentum"]
    weak_forecast = pd.notna(r.get("eps_revision")) and r["eps_revision"] < -0.05
    cheap, dear = "undervalued" in verdict.lower(), "overvalued" in verdict.lower()
    if cheap:
        if quality < 35 or health < 18 or (weak_forecast and momentum < 25):
            reason = ("profit forecasts are being cut" if weak_forecast and momentum < 25 else
                      "the balance sheet is stretched" if health < 18 else
                      "returns and margins are below average")
            return Stance("Cheap for a reason", f"Below fair value, but {reason}")
        if r["confidence"] == "Low":
            return Stance("Looks cheap, weak evidence",
                          "Below the fair-value estimate, but that estimate is unusually uncertain")
        if verdict == "Undervalued" and quality >= 55:
            return Stance("Strong candidate", "Trades well below fair value and the business is above average")
        return Stance("Candidate", "Trades below fair value with no major weakness in the accounts")
    if dear:
        if quality >= 65:
            return Stance("Great business, wait for a better price",
                          "Above-average business, but the price already assumes more than that")
        if quality < 45 and verdict == "Overvalued":
            return Stance("Avoid", "Expensive for a below-average business")
        return Stance("Expensive", "The price is above what the business supports")
    if quality >= 65:
        return Stance("Good business, fair price", "Above-average business at roughly fair value")
    return Stance("Neutral", "Price and quality are both close to average")
