"""Criteria shown by the pattern inspector, matching chart_patterns defaults."""

RULES = {
    "range_breakout": "Close above the previous 40-bar high.",
    "range_breakdown": "Close below the previous 40-bar low.",
    "failed_breakout": "High breaks the prior 40-bar high and close finishes below that level.",
    "failed_breakdown": "Low breaks the prior 40-bar low and close finishes above that level.",
    "support_retest": "Within five bars of a breakout, low returns within 1.5% of broken resistance and close holds it.",
    "resistance_retest": "Within five bars of a breakdown, high returns within 1.5% of broken support and close stays beneath it.",
    "bull_flag": "10-bar pole above +4%, then a tighter 10-close range and normalized slope between −0.003 and 0.",
    "bear_flag": "10-bar pole below −4%, then a tighter 10-close range and normalized slope between 0 and 0.003.",
    "bullish_pennant": "Symmetrical triangle after a 10-bar rise greater than 4%, measured 10 bars ago.",
    "bearish_pennant": "Symmetrical triangle after a 10-bar decline greater than 4%, measured 10 bars ago.",
    "ascending_triangle": "Flat highs and materially rising lows.",
    "descending_triangle": "Materially falling highs and flat lows.",
    "symmetrical_triangle": "Materially falling highs and rising lows.",
    "consolidation": "40-bar high divided by low is below 1.03.",
    "trend_channel": "High and low slopes have matching signs and differ by less than 0.000375.",
    "rising_wedge": "Both slopes rise materially and lows rise faster.",
    "falling_wedge": "Both slopes fall materially and highs fall faster.",
    "trend_reversal": "Product of the preceding 30-bar and most recent 10-bar return is below −0.000225.",
    "gap_continuation": "Open minus prior close and close minus open have matching nonzero signs. Includes adjacent intraday bars.",
    "gap_reversal": "Open minus prior close and close minus open have opposite signs. Includes adjacent intraday bars.",
    "doji": "Body at most 10% of positive range.",
    "hammer": "Nonzero body, lower wick at least twice body, upper wick at most one body.",
    "shooting_star": "Nonzero body, upper wick at least twice body, lower wick at most one body.",
    "bullish_engulfing": "Up body contains the preceding down body.",
    "bearish_engulfing": "Down body contains the preceding up body.",
    "inside_bar": "High lower and low higher than previous bar.",
    "outside_bar": "High higher and low lower than previous bar.",
    "cup_handle": "Four 10-close sections. Rims within 1.5%, trough over 3% lower, handle in upper half under rim, close above both rims.",
}


def criteria(name):
    if name in RULES:
        rule = RULES[name]
    elif "shoulders" in name:
        rule = "Three confirmed extrema. Outside pair within 1.5%, middle beyond both by 1.5%, at least two opposite pivots and a closing neckline break."
    elif name.startswith(("double", "triple")):
        rule = "Two or three confirmed extrema within 1.5% of the first, separated by opposite pivots with a closing break of the intervening neckline."
    elif name.startswith("trendline_break"):
        rule = "Close clears the line extrapolated through the last two confirmed highs (up) or lows (down)."
    else:
        rule = "Last two confirmed pivots form " + name.replace("_", " ") + "."
    return (
        rule
        + " Pivot studies require three subsequent bars and a 40-bar lookback. Flat means absolute relative slope under 0.000375. Shading shows context or a fitted envelope."
    )
