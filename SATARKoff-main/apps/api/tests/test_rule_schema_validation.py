"""Malformed validation rules are rejected at write time (can never silently skip)."""
import pytest
from fastapi import HTTPException

from app.database import get_db, init_db
from app.services.validation_service import (
    create_validation_rule,
    update_validation_rule,
    validate_rule_params,
)


def _db():
    init_db()
    return next(get_db())


def test_well_formed_cross_field_is_accepted():
    validate_rule_params("cross_field", {
        "if_field": "occupation", "if_op": "eq", "if_value": "Unemployed",
        "then_field": "income", "then_op": "lte", "then_value": 50000,
    })  # no raise


def test_cross_field_missing_if_field_is_rejected():
    with pytest.raises(HTTPException) as exc:
        validate_rule_params("cross_field", {
            # 'field' instead of 'if_field' — the classic silent-skip bug
            "field": "occupation", "if_op": "eq", "if_value": "Unemployed",
            "then_field": "income", "then_op": "lte", "then_value": 50000,
        })
    assert exc.value.status_code == 400


def test_invalid_operator_is_rejected():
    with pytest.raises(HTTPException):
        validate_rule_params("cross_field", {
            "if_field": "occupation", "if_op": "EQUALS", "if_value": "Unemployed",
            "then_field": "income", "then_op": "lte", "then_value": 50000,
        })


def test_range_requires_min_or_max():
    with pytest.raises(HTTPException):
        validate_rule_params("range", {"field": "age"})
    validate_rule_params("range", {"field": "age", "max": 95})  # ok


def test_unknown_rule_type_is_rejected():
    with pytest.raises(HTTPException):
        validate_rule_params("magic", {"field": "x"})


def test_create_endpoint_rejects_malformed_rule():
    db = _db()
    try:
        with pytest.raises(HTTPException) as exc:
            create_validation_rule(db, {"survey_id": "emp-2026", "field": "income", "rule_type": "cross_field", "params": {"field": "occupation"}})
        assert exc.value.status_code == 400
        # a well-formed one is accepted
        ok = create_validation_rule(db, {
            "survey_id": "emp-2026", "field": "income", "rule_type": "cross_field",
            "params": {"if_field": "occupation", "if_op": "eq", "if_value": "Unemployed", "then_field": "income", "then_op": "lte", "then_value": 50000},
        })
        assert ok["rule_type"] == "cross_field"
    finally:
        db.close()
