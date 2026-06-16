"""Per-stratum income priors make the Context layer sharp (not one flat range)."""
from app.config import settings
from app.database import get_db, init_db
from app.seed import seed_core_data
from services.reference import resolve_reference
from services.response_service import store_collection_response
from models.platform import ReferenceDistribution

_NOOP = lambda events, payload: events  # noqa: E731


def _seed():
    init_db()
    db = next(get_db())
    try:
        seed_core_data(db, settings.PROJECT_ROOT)
    finally:
        db.close()


def test_resolver_picks_occupation_stratum():
    _seed()
    db = next(get_db())
    try:
        rows = db.query(ReferenceDistribution).all()
        unemployed = resolve_reference(rows, {"occupation": "Unemployed", "income": 70000})["income"]
        salaried = resolve_reference(rows, {"occupation": "Salaried", "income": 70000})["income"]
        assert unemployed["p95"] < salaried["p95"]
        assert "unemployed" in unemployed["stratum"].lower()
        # field-id-agnostic: a generated survey's value resolves the same way
        gen = resolve_reference(rows, {"LAB_001": "Unemployed"})["income"]
        assert gen["stratum"] == unemployed["stratum"]
    finally:
        db.close()


def _context_layer(result):
    return next(l for l in result["intelligence"]["layers"] if l["layer"] == "Context")


def test_income_70k_flags_context_for_unemployed_but_not_salaried():
    _seed()
    db = next(get_db())
    try:
        # ₹70,000 is INSIDE the flat all-households band (p95 80,000) but ABOVE
        # the Unemployed stratum ceiling (12,000) -> Context must flag it now.
        unemployed = store_collection_response(
            db,
            {"surveyId": "emp-2026", "answers": {"occupation": "Unemployed", "income": 70000, "age": 34}, "channel": "web", "speedMode": "normal", "elapsedSeconds": 90},
            event_publisher=_NOOP,
        )
        ctx_u = _context_layer(unemployed)
        assert ctx_u["status"] == "warn"
        assert "unemployed" in ctx_u["reason"].lower()

        # same ₹70,000 is well within the Salaried band -> Context passes
        salaried = store_collection_response(
            db,
            {"surveyId": "emp-2026", "answers": {"occupation": "Salaried", "income": 70000, "age": 34}, "channel": "web", "speedMode": "normal", "elapsedSeconds": 90},
            event_publisher=_NOOP,
        )
        ctx_s = _context_layer(salaried)
        assert ctx_s["status"] == "pass"
        assert ctx_s["confidence"] >= 70
    finally:
        db.close()
