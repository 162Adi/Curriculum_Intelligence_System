"""Normalized, validated scoring contract for the autonomous workflow."""
import math


def calculate_gap(importance: float, coverage: float) -> dict:
    if not all(math.isfinite(v) and 0 <= v <= 1 for v in (importance, coverage)):
        raise ValueError("Importance and coverage must be finite numbers between 0 and 1.")
    score = round(importance * (1 - coverage), 3)
    severity = "CRITICAL" if score >= .70 else "HIGH" if score >= .45 else "MEDIUM" if score >= .25 else "LOW"
    return {"score": score, "severity": severity}
