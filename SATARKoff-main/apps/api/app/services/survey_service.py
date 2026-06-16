"""Survey CRUD + publish — pure SQLAlchemy, no intelligence imports.

Boundary contract: this module MUST NOT import from app.intelligence.verdict.*.
A test (tests/test_import_boundary.py) enforces this.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Dict, Optional
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy.orm import Session

from models.survey import Survey, SurveyVersion


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ── DDI metadata (MoSPI / NSO standard identifier) ────────────────────────
# Format: DDI-IND-NSO-<CODE>-<StartMonYYYY>-<EndMonYYYY>
#   e.g.  DDI-IND-NSO-ASUSE-Jan2025-Dec2025
_DOMAIN_CODE = {
    "labour": "PLFS", "employment": "PLFS", "agriculture": "AGR", "agri": "AGR",
    "household": "HCES", "consumption": "HCES", "expenditure": "HCES",
    "time": "TUS", "health": "HLT", "education": "EDU",
    "enterprise": "ASUSE", "unincorporated": "ASUSE", "business": "ASUSE",
    "migration": "MIG", "housing": "HSG",
}


def _survey_code(domain: str | None, title: str | None) -> str:
    text = f"{domain or ''} {title or ''}".lower()
    for needle, code in _DOMAIN_CODE.items():
        if needle in text:
            return code
    base = re.sub(r"[^A-Za-z]", "", (domain or title or "GEN")).upper()
    return base[:5] or "GEN"


def build_ddi_metadata(
    domain: str | None,
    title: str | None,
    version: int,
    year: int | None = None,
    start_month: str = "Jan",
    end_month: str = "Dec",
    start_year: int | None = None,
    end_year: int | None = None,
) -> Dict[str, Any]:
    year = year or _now().year
    start_year = start_year or year
    end_year = end_year or year
    code = _survey_code(domain, title)
    period_start = f"{start_month}{start_year}"
    period_end = f"{end_month}{end_year}"
    ident = f"DDI-IND-NSO-{code}-{period_start}-{period_end}"
    return {
        "id": ident,
        "country": "IND",
        "ministry": "MoSPI",
        "organisation": "NSO",
        "surveyCode": code,
        "periodStart": period_start,
        "periodEnd": period_end,
        "period": f"{period_start}-{period_end}",
        "version": version,
        "standard": "DDI",
        "generatedAt": _now().isoformat(),
    }


def _apply_ddi(graph: Any, domain: str | None, title: str | None, version: int) -> None:
    """Stamp/refresh the DDI metadata block on a survey graph in place."""
    if not isinstance(graph, dict):
        return
    meta = graph.setdefault("metadata", {})
    existing = meta.get("ddi") or {}
    ddi = build_ddi_metadata(domain, title, version)
    if existing.get("id"):  # keep the original identifier; only bump the version
        ddi["id"] = existing["id"]
        ddi["period"] = existing.get("period", ddi["period"])
        ddi["periodStart"] = existing.get("periodStart", ddi["periodStart"])
        ddi["periodEnd"] = existing.get("periodEnd", ddi["periodEnd"])
        ddi["surveyCode"] = existing.get("surveyCode", ddi["surveyCode"])
    meta["ddi"] = ddi


def _extract_title(payload: Dict[str, Any]) -> str:
    title = payload.get("title")
    if isinstance(title, dict):
        return title.get("en") or next(iter(title.values()), "Untitled Survey")
    return str(title) if title else "Untitled Survey"


def create_survey(db: Session, payload: Dict[str, Any], user_id: str) -> Survey:
    survey_id = (payload.get("id") or payload.get("survey_id") or f"sdrd-{uuid4().hex[:10]}").strip()
    if db.query(Survey).filter(Survey.survey_id == survey_id).first():
        raise HTTPException(status_code=409, detail=f"Survey '{survey_id}' already exists")

    title = _extract_title(payload)
    graph = payload.get("question_graph") or payload.get("graph") or {
        "id": survey_id,
        "title": payload.get("title") or {"en": title},
        "nodes": payload.get("nodes") or [],
        "branches": payload.get("branches") or {},
    }
    _apply_ddi(graph, payload.get("domain", "general"), title, 1)
    row = Survey(
        survey_id=survey_id,
        title=title,
        description=payload.get("description", ""),
        domain=payload.get("domain", "general"),
        status="draft",
        survey_data=graph,
        question_graph=graph,
        version=1,
        created_by=user_id,
        tags=payload.get("tags") or [],
        total_questions=len((graph.get("nodes") or []) if isinstance(graph, dict) else []),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def update_survey(db: Session, survey_id: str, payload: Dict[str, Any]) -> Survey:
    row = db.query(Survey).filter(Survey.survey_id == survey_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Survey not found")
    if row.status == "published":
        raise HTTPException(status_code=409, detail="Cannot edit a published survey; create a new draft")

    if "question_graph" in payload or "nodes" in payload or "branches" in payload:
        graph = payload.get("question_graph")
        if graph is None:
            graph = {
                "id": survey_id,
                "title": payload.get("title") or row.title,
                "nodes": payload.get("nodes") or (row.question_graph or {}).get("nodes", []),
                "branches": payload.get("branches") or (row.question_graph or {}).get("branches", {}),
            }
        row.question_graph = graph
        row.survey_data = graph
        if isinstance(graph, dict):
            row.total_questions = len(graph.get("nodes") or [])

    if "title" in payload:
        row.title = _extract_title(payload)
    if "description" in payload:
        row.description = payload["description"]
    if "tags" in payload:
        row.tags = payload["tags"] or []
    if "domain" in payload:
        row.domain = payload["domain"]

    row.updated_at = _now()
    db.commit()
    db.refresh(row)
    return row


def publish_survey(db: Session, survey_id: str, user_id: str, graph: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    row = db.query(Survey).filter(Survey.survey_id == survey_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Survey not found")

    # Publishing edits to an already-published survey is a VERSION BUMP, not an
    # in-place edit: apply the supplied graph here and snapshot it as a new
    # SurveyVersion (published surveys themselves stay immutable per version).
    if graph:
        row.question_graph = graph
        row.survey_data = graph
        if isinstance(graph, dict):
            row.total_questions = len(graph.get("nodes") or [])

    graph = row.question_graph or row.survey_data
    if not graph:
        raise HTTPException(status_code=409, detail="Cannot publish empty survey")

    new_version = (row.version or 1) + 1 if row.status == "published" else (row.version or 1)

    # Refresh the DDI metadata block for this published version.
    _apply_ddi(graph, row.domain, row.title, new_version)
    row.question_graph = graph
    row.survey_data = graph

    snapshot = SurveyVersion(
        survey_id=survey_id,
        version=new_version,
        question_graph=graph,
        published_by=user_id,
    )
    db.add(snapshot)

    row.status = "published"
    row.version = new_version
    row.published_at = _now()
    db.commit()
    db.refresh(row)

    return {
        "survey_id": survey_id,
        "status": row.status,
        "version": row.version,
        "published_at": row.published_at.isoformat() if row.published_at else None,
    }


def get_survey(db: Session, survey_id: str) -> Optional[Survey]:
    return db.query(Survey).filter(Survey.survey_id == survey_id).first()
