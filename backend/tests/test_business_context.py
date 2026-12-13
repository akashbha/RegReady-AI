"""Tests for Business Context Manager: normalization, immutability, nulls, and conflicts."""

import pytest

from app.core.exceptions import DomainValidationError
from app.modules.business_context import (
    BusinessContextManager,
    BusinessFactRecord,
    ConfirmationStatus,
    FactDataType,
    FactSchemaDefinition,
    FactUpdateInput,
    FactVerificationStatus,
    normalize_fact_value,
)


def _schemas() -> dict[str, FactSchemaDefinition]:
    return {
        "turnover": FactSchemaDefinition(
            fact_key="turnover",
            label="Turnover",
            data_type=FactDataType.DECIMAL_INR,
            units="INR",
            currency="INR",
            is_decision_critical=True,
        ),
        "employees": FactSchemaDefinition(
            fact_key="employees",
            label="Employees",
            data_type=FactDataType.INTEGER,
            units="employees",
            is_decision_critical=True,
        ),
        "solvents": FactSchemaDefinition(
            fact_key="solvents",
            label="Solvents",
            data_type=FactDataType.BOOLEAN,
        ),
        "inc_date": FactSchemaDefinition(
            fact_key="inc_date",
            label="Incorporation date",
            data_type=FactDataType.DATE,
        ),
        "sector": FactSchemaDefinition(
            fact_key="sector",
            label="Sector",
            data_type=FactDataType.ENUM,
            allowed_values=["manufacturing", "trading"],
        ),
        "tags": FactSchemaDefinition(
            fact_key="tags",
            label="Tags",
            data_type=FactDataType.STRING_LIST,
            allowed_values=["a", "b", "c"],
        ),
    }


def test_decimal_minor_units_and_float_rejection() -> None:
    schemas = _schemas()
    norm, paise = normalize_fact_value(schemas["turnover"], "5000000.25")
    assert norm == "5000000.25"
    assert paise == 500000025

    with pytest.raises(DomainValidationError, match="Float value rejected"):
        normalize_fact_value(schemas["turnover"], 5000000.25)

    with pytest.raises(DomainValidationError, match="negative"):
        normalize_fact_value(schemas["employees"], -1)


def test_distinguishes_missing_explicit_null_and_confirmed_negative() -> None:
    schemas = _schemas()
    facts: dict[str, BusinessFactRecord] = {}

    # 1. Explicit null
    rec_date, ver_date, _ = BusinessContextManager.apply_fact_update(
        case_id="case-1",
        existing_facts=facts,
        schema=schemas["inc_date"],
        update=FactUpdateInput(
            fact_key="inc_date",
            value=None,
            is_explicit_null=True,
            source_evidence_ref="turn:1",
            confirmation_status=ConfirmationStatus.CONFIRMED,
            verification_status=FactVerificationStatus.USER_CONFIRMED,
        ),
    )
    assert ver_date.is_explicit_null is True
    assert ver_date.normalized_value is None
    assert rec_date.verification_status == FactVerificationStatus.USER_CONFIRMED

    # 2. Confirmed negative boolean answer
    rec_bool, ver_bool, _ = BusinessContextManager.apply_fact_update(
        case_id="case-1",
        existing_facts=facts,
        schema=schemas["solvents"],
        update=FactUpdateInput(
            fact_key="solvents",
            value=False,
            source_evidence_ref="turn:2",
            confirmation_status=ConfirmationStatus.CONFIRMED,
            verification_status=FactVerificationStatus.USER_CONFIRMED,
        ),
    )
    assert ver_bool.normalized_value is False
    assert ver_bool.confirmation_status == ConfirmationStatus.CONFIRMED_NEGATIVE
    assert rec_bool.verification_status == FactVerificationStatus.USER_CONFIRMED


def test_user_confirmation_cannot_claim_documentary_verification() -> None:
    schemas = _schemas()
    with pytest.raises(DomainValidationError, match="independent documentary verification"):
        BusinessContextManager.apply_fact_update(
            case_id="case-1",
            existing_facts={},
            schema=schemas["turnover"],
            update=FactUpdateInput(
                fact_key="turnover",
                value="4000000.00",
                source_evidence_ref="turn:user-said-so",
                source_type="user_voice",
                verification_status=FactVerificationStatus.EVIDENCE_SUPPORTED,
            ),
        )


def test_immutable_versions_and_explicit_conflict_preservation() -> None:
    schemas = _schemas()
    facts: dict[str, BusinessFactRecord] = {}

    rec1, ver1, _ = BusinessContextManager.apply_fact_update(
        case_id="case-1",
        existing_facts=facts,
        schema=schemas["turnover"],
        update=FactUpdateInput(
            fact_key="turnover",
            value="4000000.00",
            source_evidence_ref="turn:1",
            idempotency_key="k-1",
        ),
    )
    facts["turnover"] = rec1

    # Idempotent replay returns exact same version
    rec_replay, ver_replay, was_replay = BusinessContextManager.apply_fact_update(
        case_id="case-1",
        existing_facts=facts,
        schema=schemas["turnover"],
        update=FactUpdateInput(
            fact_key="turnover",
            value="4000000.00",
            source_evidence_ref="turn:1",
            idempotency_key="k-1",
        ),
    )
    assert was_replay is True
    assert ver_replay.version_id == ver1.version_id
    assert len(rec_replay.versions) == 1

    # Conflicting documentary evidence preserves both versions and marks fact conflicting
    rec_conflict, ver2, _ = BusinessContextManager.apply_fact_update(
        case_id="case-1",
        existing_facts=facts,
        schema=schemas["turnover"],
        update=FactUpdateInput(
            fact_key="turnover",
            value="9500000.00",
            source_evidence_ref="doc:ledger-99",
            source_type="document",
            verification_status=FactVerificationStatus.EVIDENCE_SUPPORTED,
        ),
        record_as_conflict_if_different=True,
    )
    facts["turnover"] = rec_conflict
    assert rec_conflict.verification_status == FactVerificationStatus.CONFLICTING
    assert len(rec_conflict.versions) == 2
    assert len(rec_conflict.open_contradictions) == 1
    assert rec_conflict.versions[0].normalized_value == "4000000.00"
    assert ver2.normalized_value == "9500000.00"

    # Explicit user correction resolves contradiction and appends v3 superseding v1
    rec_resolved, ver3, _ = BusinessContextManager.apply_fact_update(
        case_id="case-1",
        existing_facts=facts,
        schema=schemas["turnover"],
        update=FactUpdateInput(
            fact_key="turnover",
            value="9500000.00",
            source_evidence_ref="turn:correction-3",
            source_type="user_edit",
            verification_status=FactVerificationStatus.USER_CONFIRMED,
            correction_reason="Confirmed audited ledger figure",
        ),
    )
    assert rec_resolved.verification_status == FactVerificationStatus.USER_CONFIRMED
    assert len(rec_resolved.versions) == 3
    assert ver3.superseded_version_id == ver1.version_id
    assert rec_resolved.is_version_superseded(ver1.version_id) is True
    assert all(c.resolution_status == "resolved" for c in rec_resolved.open_contradictions)
