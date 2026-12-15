"""Business Context Manager: normalized, immutable, versioned business facts."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from app.core.exceptions import DomainValidationError


class FactDataType(StrEnum):
    """Supported strongly typed fact representations."""

    DECIMAL_INR = "decimal_inr"
    INTEGER = "integer"
    BOOLEAN = "boolean"
    DATE = "date"
    ENUM = "enum"
    STRING = "string"
    STRING_LIST = "string_list"


class ConfirmationStatus(StrEnum):
    """Explicit confirmation state distinguishing missing, null, and negative answers."""

    UNCONFIRMED = "unconfirmed"
    CONFIRMED = "confirmed"
    CONFIRMED_NEGATIVE = "confirmed_negative"
    REJECTED = "rejected"


class FactVerificationStatus(StrEnum):
    """Verification lifecycle separating user confirmation from documentary evidence."""

    UNKNOWN = "unknown"
    EXTRACTED = "extracted"
    USER_CONFIRMED = "user_confirmed"
    EVIDENCE_SUPPORTED = "evidence_supported"
    CONFLICTING = "conflicting"
    SUPERSEDED = "superseded"
    # Phase 1 enum compatibility alias
    EXTRACTED_CANDIDATE = "extracted_candidate"
    DOCUMENT_SUPPORTED = "document_supported"
    REJECTED = "rejected"


class FactSchemaDefinition(BaseModel):
    """Typed schema governing normalization and validation for one fact_key."""

    fact_key: str = Field(pattern="^[a-z0-9_]+$")
    label: str
    data_type: FactDataType
    units: str | None = None
    currency: str | None = None
    allowed_values: list[str] = Field(default_factory=list)
    is_decision_critical: bool = False
    description: str = ""


class BusinessFactVersion(BaseModel):
    """Immutable version snapshot for a structured business fact."""

    version_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    fact_id: str
    case_id: str
    fact_key: str = Field(pattern="^[a-z0-9_]+$")
    data_type: FactDataType
    version_no: int = Field(ge=1)
    normalized_value: Any = None
    raw_value: Any = None
    minor_units_paise: int | None = None
    units: str | None = None
    currency: str | None = None
    is_explicit_null: bool = False
    source_evidence_ref: str
    source_document_id: str | None = None
    source_type: str = Field(
        pattern="^(user_voice|user_text|user_edit|document|system|synthetic_fixture)$"
    )
    confirmation_status: ConfirmationStatus
    verification_status: FactVerificationStatus
    is_decision_critical: bool = False
    superseded_version_id: str | None = None
    correction_reason: str | None = None
    idempotency_key: str | None = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class FactContradiction(BaseModel):
    """Explicit contradiction preserved rather than silently overwritten."""

    contradiction_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    case_id: str
    fact_key: str
    version_a_id: str
    version_b_id: str
    conflict_description: str
    resolution_status: str = Field(default="open", pattern="^(open|resolved)$")
    resolved_by_version_id: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    resolved_at: datetime | None = None


class BusinessFactRecord(BaseModel):
    """Canonical head record for a single fact_key within a business case."""

    fact_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    case_id: str
    fact_key: str = Field(pattern="^[a-z0-9_]+$")
    data_type: FactDataType
    current_version_id: str | None = None
    is_decision_critical: bool = False
    verification_status: FactVerificationStatus = FactVerificationStatus.UNKNOWN
    versions: list[BusinessFactVersion] = Field(default_factory=list)
    open_contradictions: list[FactContradiction] = Field(default_factory=list)

    def current_version(self) -> BusinessFactVersion | None:
        """Return active version unless no version exists."""
        if not self.versions:
            return None
        if self.current_version_id:
            for ver in self.versions:
                if ver.version_id == self.current_version_id:
                    return ver
        return self.versions[-1]

    def is_version_superseded(self, version_id: str) -> bool:
        """Return True if any later version explicitly superseded ``version_id``."""
        return any(ver.superseded_version_id == version_id for ver in self.versions)

    def has_open_contradictions(self) -> bool:
        """Return True only when unresolved contradictions remain on this fact."""
        return any(c.resolution_status == "open" for c in self.open_contradictions)


def normalize_fact_value(
    schema: FactSchemaDefinition,
    raw_value: Any,
    *,
    is_explicit_null: bool = False,
) -> tuple[Any, int | None]:
    """Normalize and validate fact input strictly without floating-point coercion.

    Returns ``(normalized_value_json_safe, minor_units_paise_or_none)``.
    """
    if is_explicit_null:
        if raw_value is not None:
            raise DomainValidationError(
                f"Fact '{schema.fact_key}' marked explicit null must have value None."
            )
        return None, None

    if raw_value is None:
        raise DomainValidationError(
            f"Fact '{schema.fact_key}' cannot be None unless is_explicit_null=True."
        )

    if isinstance(raw_value, float):
        raise DomainValidationError(
            f"Float value rejected for '{schema.fact_key}'; supply exact Decimal, int, or string."
        )

    dt = schema.data_type
    if dt == FactDataType.DECIMAL_INR:
        try:
            dec = raw_value if isinstance(raw_value, Decimal) else Decimal(str(raw_value).strip())
        except (InvalidOperation, ValueError) as exc:
            raise DomainValidationError(
                f"Invalid monetary decimal for '{schema.fact_key}': {raw_value!r}"
            ) from exc
        if not dec.is_finite() or dec < Decimal("0"):
            raise DomainValidationError(
                f"Monetary amount for '{schema.fact_key}' must be finite and non-negative."
            )
        quantized = dec.quantize(Decimal("0.01"))
        paise = int((quantized * 100).to_integral_exact())
        return str(quantized), paise

    if dt == FactDataType.INTEGER:
        if isinstance(raw_value, bool):
            raise DomainValidationError(f"Boolean is invalid for integer fact '{schema.fact_key}'.")
        try:
            if isinstance(raw_value, str) and not raw_value.strip().lstrip("+-").isdigit():
                raise ValueError("non-integer string")
            parsed = int(raw_value)
        except (ValueError, TypeError) as exc:
            raise DomainValidationError(
                f"Invalid integer for '{schema.fact_key}': {raw_value!r}"
            ) from exc
        if parsed < 0:
            raise DomainValidationError(
                f"Integer fact '{schema.fact_key}' cannot be negative: {parsed}."
            )
        return parsed, None

    if dt == FactDataType.BOOLEAN:
        if isinstance(raw_value, bool):
            return raw_value, None
        if isinstance(raw_value, str):
            lowered = raw_value.strip().lower()
            if lowered in {"true", "yes"}:
                return True, None
            if lowered in {"false", "no"}:
                return False, None
        raise DomainValidationError(f"Invalid boolean for '{schema.fact_key}': {raw_value!r}")

    if dt == FactDataType.DATE:
        if isinstance(raw_value, date) and not isinstance(raw_value, datetime):
            return raw_value.isoformat(), None
        if isinstance(raw_value, str):
            try:
                parsed_date = date.fromisoformat(raw_value.strip())
                return parsed_date.isoformat(), None
            except ValueError as exc:
                raise DomainValidationError(
                    f"Invalid ISO date (YYYY-MM-DD) for '{schema.fact_key}': {raw_value!r}"
                ) from exc
        raise DomainValidationError(f"Invalid date for '{schema.fact_key}': {raw_value!r}")

    if dt == FactDataType.ENUM:
        val_str = str(raw_value).strip()
        if schema.allowed_values and val_str not in schema.allowed_values:
            raise DomainValidationError(
                f"Value '{val_str}' not in allowed enum values for '{schema.fact_key}': "
                f"{schema.allowed_values}"
            )
        return val_str, None

    if dt == FactDataType.STRING:
        val_str = str(raw_value).strip()
        if not val_str:
            raise DomainValidationError(f"String fact '{schema.fact_key}' cannot be blank.")
        return val_str, None

    if dt == FactDataType.STRING_LIST:
        if not isinstance(raw_value, list):
            raise DomainValidationError(f"Expected list for '{schema.fact_key}'.")
        cleaned = [str(item).strip() for item in raw_value if str(item).strip()]
        if schema.allowed_values:
            invalid = [item for item in cleaned if item not in schema.allowed_values]
            if invalid:
                raise DomainValidationError(
                    f"Invalid list values for '{schema.fact_key}': {invalid}"
                )
        return sorted(set(cleaned)), None

    raise DomainValidationError(f"Unsupported fact data type: {dt}")


class FactUpdateInput(BaseModel):
    """Validated command to record, confirm, correct, or flag a fact version."""

    fact_key: str = Field(pattern="^[a-z0-9_]+$")
    value: Any = None
    is_explicit_null: bool = False
    source_evidence_ref: str = Field(min_length=1)
    source_type: str = Field(
        default="user_text",
        pattern="^(user_voice|user_text|user_edit|document|system|synthetic_fixture)$",
    )
    confirmation_status: ConfirmationStatus = ConfirmationStatus.CONFIRMED
    verification_status: FactVerificationStatus = FactVerificationStatus.USER_CONFIRMED
    correction_reason: str | None = None
    idempotency_key: str | None = None


class BusinessContextManager:
    """Manages immutable BusinessFactVersions, confirmation semantics, and contradictions."""

    @staticmethod
    def _validate_verification_evidence_rule(update: FactUpdateInput) -> None:
        if update.verification_status in {
            FactVerificationStatus.EVIDENCE_SUPPORTED,
            FactVerificationStatus.DOCUMENT_SUPPORTED,
        }:
            if update.source_type != "document" or not update.source_evidence_ref.startswith(
                "doc:"
            ):
                raise DomainValidationError(
                    "User confirmation cannot be treated as independent documentary verification. "
                    "Set source_type='document' and a 'doc:<id>' reference for evidence_supported."
                )

    @classmethod
    def apply_fact_update(
        cls,
        *,
        case_id: str,
        existing_facts: dict[str, BusinessFactRecord],
        schema: FactSchemaDefinition,
        update: FactUpdateInput,
        record_as_conflict_if_different: bool = False,
    ) -> tuple[BusinessFactRecord, BusinessFactVersion, bool]:
        """Append an immutable version for ``update`` or return idempotently.

        Returns ``(updated_fact_record, new_or_existing_version, was_idempotent_replay)``.
        """
        cls._validate_verification_evidence_rule(update)

        existing = existing_facts.get(schema.fact_key)
        if existing and update.idempotency_key:
            for prior in existing.versions:
                if prior.idempotency_key == update.idempotency_key:
                    return existing, prior, True

        normalized, paise = normalize_fact_value(
            schema,
            update.value,
            is_explicit_null=update.is_explicit_null,
        )

        # Normalize negative boolean confirmation status cleanly
        confirmation = update.confirmation_status
        if (
            schema.data_type == FactDataType.BOOLEAN
            and normalized is False
            and confirmation == ConfirmationStatus.CONFIRMED
        ):
            confirmation = ConfirmationStatus.CONFIRMED_NEGATIVE

        fact_record = (
            existing.model_copy(deep=True)
            if existing
            else BusinessFactRecord(
                case_id=case_id,
                fact_key=schema.fact_key,
                data_type=schema.data_type,
                is_decision_critical=schema.is_decision_critical,
                verification_status=FactVerificationStatus.UNKNOWN,
            )
        )

        prior_version = fact_record.current_version()
        next_version_no = len(fact_record.versions) + 1

        # Detect contradiction rather than silently overwriting when flagged
        # (for example, document extraction disagrees with confirmed user fact)
        has_conflict = (
            record_as_conflict_if_different
            and prior_version is not None
            and prior_version.verification_status
            in {
                FactVerificationStatus.USER_CONFIRMED,
                FactVerificationStatus.EVIDENCE_SUPPORTED,
                FactVerificationStatus.DOCUMENT_SUPPORTED,
            }
            and (
                prior_version.normalized_value != normalized
                or prior_version.is_explicit_null != update.is_explicit_null
            )
        )

        new_status = (
            FactVerificationStatus.CONFLICTING if has_conflict else update.verification_status
        )
        new_version = BusinessFactVersion(
            fact_id=fact_record.fact_id,
            case_id=case_id,
            fact_key=schema.fact_key,
            data_type=schema.data_type,
            version_no=next_version_no,
            normalized_value=normalized,
            raw_value=update.value if not isinstance(update.value, Decimal) else str(update.value),
            minor_units_paise=paise,
            units=schema.units,
            currency=schema.currency,
            is_explicit_null=update.is_explicit_null,
            source_evidence_ref=update.source_evidence_ref,
            source_document_id=(
                update.source_evidence_ref.split("doc:", 1)[1]
                if (
                    update.source_type == "document"
                    and update.source_evidence_ref.startswith("doc:")
                )
                else None
            ),
            source_type=update.source_type,
            confirmation_status=confirmation,
            verification_status=new_status,
            is_decision_critical=schema.is_decision_critical,
            superseded_version_id=prior_version.version_id
            if (prior_version and not has_conflict)
            else None,
            correction_reason=update.correction_reason,
            idempotency_key=update.idempotency_key,
        )

        if prior_version and not has_conflict:
            # Keep prior version immutable (matching DB trigger); close any open contradictions
            if new_status in {
                FactVerificationStatus.USER_CONFIRMED,
                FactVerificationStatus.EVIDENCE_SUPPORTED,
            }:
                resolved_list: list[FactContradiction] = []
                for c in fact_record.open_contradictions:
                    if c.resolution_status == "open":
                        resolved_list.append(
                            c.model_copy(
                                update={
                                    "resolution_status": "resolved",
                                    "resolved_by_version_id": new_version.version_id,
                                    "resolved_at": datetime.now(UTC),
                                }
                            )
                        )
                    else:
                        resolved_list.append(c)
                fact_record.open_contradictions = resolved_list

        fact_record.versions.append(new_version)

        if has_conflict and prior_version is not None:
            contradiction = FactContradiction(
                case_id=case_id,
                fact_key=schema.fact_key,
                version_a_id=prior_version.version_id,
                version_b_id=new_version.version_id,
                conflict_description=(
                    f"Incoming {update.source_type} value {normalized!r} conflicts with active "
                    f"version {prior_version.version_no} value {prior_version.normalized_value!r}."
                ),
            )
            fact_record.open_contradictions.append(contradiction)
            fact_record.verification_status = FactVerificationStatus.CONFLICTING
            # Keep current_version_id pointing at prior until conflict is resolved
        else:
            fact_record.current_version_id = new_version.version_id
            fact_record.verification_status = new_status

        return fact_record, new_version, False
