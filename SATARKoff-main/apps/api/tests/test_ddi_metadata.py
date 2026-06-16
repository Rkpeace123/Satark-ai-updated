"""Every survey/version auto-generates a DDI (MoSPI standard) identifier + metadata."""
import re

from app.database import get_db, init_db
from app.services.survey_service import build_ddi_metadata, create_survey, publish_survey

DDI_RE = re.compile(r"^DDI-IND-NSO-[A-Z]+-[A-Z][a-z]{2}\d{4}-[A-Z][a-z]{2}\d{4}$")


def _db():
    init_db()
    return next(get_db())


def test_ddi_format_and_domain_mapping():
    labour = build_ddi_metadata("labour", "Employment survey", version=1, year=2024)
    assert labour["id"] == "DDI-IND-NSO-PLFS-Jan2024-Dec2024"
    assert DDI_RE.match(labour["id"])
    assert labour["organisation"] == "NSO" and labour["ministry"] == "MoSPI"
    # the exact format from the spec
    assert build_ddi_metadata("enterprise", "ASUSE", 1, 2025)["id"] == "DDI-IND-NSO-ASUSE-Jan2025-Dec2025"
    assert build_ddi_metadata("agriculture", "Ag survey", 1, 2025)["surveyCode"] == "AGR"
    assert build_ddi_metadata("household consumption", "HCES", 1, 2024)["surveyCode"] == "HCES"


def test_create_stamps_ddi_and_publish_bumps_version():
    db = _db()
    try:
        row = create_survey(db, {"id": "ddi-test-1", "title": {"en": "Labour Survey"}, "domain": "labour",
                                 "question_graph": {"id": "ddi-test-1", "title": {"en": "Labour Survey"}, "nodes": [{"id": "q1", "type": "text", "q": {"en": "x?"}}], "branches": {}}}, "sdrd")
        ddi = (row.question_graph.get("metadata") or {}).get("ddi")
        assert ddi and DDI_RE.match(ddi["id"]) and ddi["version"] == 1
        original_id = ddi["id"]

        publish_survey(db, "ddi-test-1", "sdrd")
        db.refresh(row)
        ddi2 = (row.question_graph.get("metadata") or {}).get("ddi")
        # identifier is stable across versions; version field tracks the publish
        assert ddi2["id"] == original_id
        assert ddi2["version"] == row.version
    finally:
        db.close()
