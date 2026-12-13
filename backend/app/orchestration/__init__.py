"""Bounded LangGraph workflow contract for Phase 1.

Full executable graph edges and checkpoint persistence activate in Phases 2-5.
"""

from typing import Literal, TypedDict

WORKFLOW_NODE_ORDER: tuple[str, ...] = (
    "ingest_input",
    "transcribe_if_audio",
    "extract_candidate_facts",
    "check_critical_confirmation",
    "evaluate_deterministic_rules",
    "decide_next_step",
    "persist_checkpoint",
)


class BoundedCaseWorkflowState(TypedDict, total=False):
    """Typed state passed across bounded LangGraph nodes."""

    case_id: str
    preferred_language: str
    channel: Literal["voice", "text"]
    raw_input: str
    prompt_injection_flagged: bool
    awaiting_user_confirmation: bool
    escalation_required: bool
    next_question_fact_key: str | None
    last_rule_execution_id: str | None
