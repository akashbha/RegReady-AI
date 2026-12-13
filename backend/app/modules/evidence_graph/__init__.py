"""Contracts for EvidenceGraph: linking facts, documents, sources, rules, and conclusions."""

from enum import StrEnum

from pydantic import BaseModel, Field


class EvidenceNodeType(StrEnum):
    """Node categories in the regulatory evidence graph."""

    FACT_VERSION = "fact_version"
    DOCUMENT = "document"
    SOURCE_CLAUSE = "source_clause"
    RULE_EXECUTION = "rule_execution"
    LEDGER_ITEM = "ledger_item"


class EvidenceEdge(BaseModel):
    """Directed traceability edge inside a business case."""

    from_type: EvidenceNodeType
    from_id: str
    relationship: str = Field(
        pattern="^(supports|contradicts|cites|evaluates|derives|invalidates)$"
    )
    to_type: EvidenceNodeType
    to_id: str
