from services.intelligence_adapter import evaluate_intelligence_contract

# ── Regression guard ──────────────────────────────────────────────────────
# Exact, locked verdict bands + per-method confidences for the canonical demo
# cases. If a future change silently moves a verdict or a method's confidence,
# these break loudly. Numbers run on the adapter defaults (flat reference band).
GENUINE = {"occupation": "Salaried", "income": "25000", "age": "34", "household": "4"}
SUSPICIOUS = {"occupation": "Unemployed", "income": "200000", "age": "34", "household": "4"}


def _methods(result):
    return {m["name"]: m for m in result["methods"]}


def test_regression_guard_genuine_exact_bands():
    r = evaluate_intelligence_contract(answers=GENUINE, speed_mode="normal", elapsed_seconds=85)
    assert r["trustLevel"] == "Green"
    assert r["confidence"] == 100.0
    assert r["flaggedBy"] == []
    m = _methods(r)
    assert m["Completeness"]["confidence"] == 100.0
    assert m["Range"]["confidence"] == 100.0
    assert m["Cross-field"]["confidence"] == 100.0
    assert m["Context"]["confidence"] == 98.4
    assert m["Behaviour"]["confidence"] == 100.0


def test_regression_guard_suspicious_exact_bands():
    r = evaluate_intelligence_contract(answers=SUSPICIOUS, speed_mode="too-fast", elapsed_seconds=4)
    assert r["trustLevel"] == "Red"
    assert r["confidence"] == 46.0
    assert set(r["flaggedBy"]) == {"Cross-field", "Context", "Behaviour"}
    m = _methods(r)
    assert m["Completeness"]["confidence"] == 100.0
    assert m["Range"]["confidence"] == 100.0
    assert m["Cross-field"]["confidence"] == 10.0
    assert m["Context"]["confidence"] == 10.0
    assert m["Behaviour"]["confidence"] == 11.9


def test_regression_guard_is_deterministic():
    a = evaluate_intelligence_contract(answers=SUSPICIOUS, speed_mode="too-fast", elapsed_seconds=4)
    b = evaluate_intelligence_contract(answers=SUSPICIOUS, speed_mode="too-fast", elapsed_seconds=4)
    assert a == b  # identical input -> identical output


def test_genuine_response_lands_green_above_90():
    result = evaluate_intelligence_contract(
        answers={"occupation": "Salaried", "income": "25000", "age": "34", "household": "4"},
        speed_mode="normal",
        elapsed_seconds=85,
    )

    assert result["trustLevel"] == "Green"
    assert result["confidence"] >= 90


def test_suspicious_response_lands_red_below_50_with_reasons():
    result = evaluate_intelligence_contract(
        answers={
            "occupation": "Unemployed",
            "income": "200000",
            "age": "34",
            "q1": "99",
            "q2": "99",
            "q3": "99",
            "q4": "99",
        },
        speed_mode="too-fast",
        elapsed_seconds=4,
    )

    reasons = " ".join(result["native_trust"]["reasons"]).lower()
    assert result["trustLevel"] == "Red"
    assert result["confidence"] < 50
    assert "contradicts" in reasons
    assert "median" in reasons or "pace" in reasons


def test_minimal_suspicious_response_lands_red_below_50():
    result = evaluate_intelligence_contract(
        answers={
            "occupation": "Unemployed",
            "income": "200000",
            "age": "34",
            "household": "4",
        },
        speed_mode="too-fast",
        elapsed_seconds=4,
    )

    reasons = " ".join(result["native_trust"]["reasons"]).lower()
    assert result["trustLevel"] == "Red"
    assert result["confidence"] < 50
    assert "contradicts" in reasons
    assert "median" in reasons or "pace" in reasons
