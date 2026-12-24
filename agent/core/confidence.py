"""Level 1 confidence from verified observations, independent of hypothesis ranking."""


def confidence(*, independent_sources, ruled_out_share, timeline, direct, contradiction, dropped):
    factors = {
        "independent_sources": 0.30 if independent_sources >= 2 else 0,
        "ruled_out_share": 0.25 * ruled_out_share,
        "timeline_consistent": 0.25 if timeline else 0,
        "direct_evidence": 0.20 if direct else 0,
        "contradiction": -0.15 if contradiction else 0,
        "dropped_claim": -0.10 if dropped else 0,
    }
    score = round(max(0, min(1, sum(factors.values()))), 3)
    return {"level": "high" if score >= 0.75 else "medium" if score >= 0.50 else "low",
            "score": score, "breakdown": factors}
