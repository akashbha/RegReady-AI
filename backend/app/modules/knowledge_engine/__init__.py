"""Contracts for Knowledge Engine: official-source ingestion & citation validation."""

from pydantic import BaseModel, Field


class SourceManifestEntry(BaseModel):
    """Tracks whether a regulatory source is synthetic or confirmed official authority."""

    source_code: str
    title: str
    issuing_authority: str
    version_label: str
    is_synthetic: bool
    ingestion_status: str


class ValidatedCitation(BaseModel):
    """Reference guaranteed to exist in source_clauses."""

    source_code: str
    clause_ref: str
    clause_hash: str
    excerpt: str = Field(max_length=500)
