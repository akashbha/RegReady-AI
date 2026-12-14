"""Reviewed localized response templates & bounded LLM verbalization (no rule invention)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from app.adapters.llm_adapter import ConfigurableLLMAdapter
from app.modules.minimum_question import NextQuestionPrompt
from app.modules.path_delta import PathDeltaSummary
from app.modules.readiness_pack import (
    ReadinessOutcome,
    StructuredDecisionPack,
    assert_no_prohibited_claims,
)

LOCALIZED_QUESTION_PROMPTS: dict[str, dict[str, str]] = {
    "hi-IN": {
        "enterprise_sector": (
            "आपके व्यवसाय का मुख्य क्षेत्र क्या है — मैन्युफैक्चरिंग, ट्रेडिंग, सर्विस, या हाइब्रिड आर्टिसनल-डिजिटल?"
        ),
        "annual_turnover_inr": "कृपया अपना पुष्ट वार्षिक टर्नओवर भारतीय रुपये में बताएं।",
        "employee_count": "आपकी इकाई में कितने कर्मचारी काम करते हैं?",
        "premises_ownership_type": (
            "परिसर का प्रकार क्या है — स्वयं का, किराए का औद्योगिक, घर-आधारित, या विरासत आवासीय क्षेत्र?"
        ),
        "uses_hazardous_solvents": "क्या आपकी इकाई उत्पादन में रासायनिक सॉल्वेंट्स का उपयोग करती है?",
        "in_prohibited_heritage_zone": ("क्या आपकी इकाई प्रतिबंधित विरासत आवासीय क्षेत्र में स्थित है?"),
        "uses_automated_machinery": (
            "क्या आपकी इकाई हस्तशिल्प के साथ स्वचालित डिजिटल मशीनों का उपयोग करती है?"
        ),
    },
    "kn-IN": {
        "enterprise_sector": (
            "ನಿಮ್ಮ ಉದ್ಯಮದ ಮುಖ್ಯ ಕ್ಷೇತ್ರ ಯಾವುದು — ಮ್ಯಾನ್ಯುಫ್ಯಾಕ್ಚರಿಂಗ್, ಟ್ರೇಡಿಂಗ್, ಸರ್ವಿಸ್, ಅಥವಾ ಹೈಬ್ರಿಡ್?"
        ),
        "annual_turnover_inr": "ದಯವಿಟ್ಟು ನಿಮ್ಮ ದೃಢೀಕೃತ ವಾರ್ಷಿಕ ವಹಿವಾಟನ್ನು ರೂಪಾಯಿಗಳಲ್ಲಿ ತಿಳಿಸಿ.",
        "employee_count": "ನಿಮ್ಮ ಘಟಕದಲ್ಲಿ ಎಷ್ಟು ಮಂದಿ ಉದ್ಯೋಗಿಗಳು ಕೆಲಸ ಮಾಡುತ್ತಿದ್ದಾರೆ?",
        "premises_ownership_type": (
            "ನಿಮ್ಮ ಘಟಕದ ಸ್ಥಳದ ವಿಧ ಯಾವುದು — ಸ್ವಂತ, ಬಾಡಿಗೆ ಕೈಗಾರಿಕಾ ಸ್ಥಳ, ಮನೆ-ಆಧಾರಿತ, ಅಥವಾ ಪರಂಪರೆ ವಲಯ?"
        ),
        "uses_hazardous_solvents": "ನಿಮ್ಮ ಘಟಕದಲ್ಲಿ ರಾಸಾಯನಿಕ ದ್ರಾವಕಗಳನ್ನು ಬಳಸಲಾಗುತ್ತದೆಯೇ?",
        "in_prohibited_heritage_zone": ("ನಿಮ್ಮ ಘಟಕವು ನಿಷೇಧಿತ ಪರಂಪರೆ ವಸತಿ ವಲಯದಲ್ಲಿದೆಯೇ?"),
        "uses_automated_machinery": ("ನಿಮ್ಮ ಘಟಕದಲ್ಲಿ ಕೈಮಗ್ಗದ ಜೊತೆಗೆ ಸ್ವಯಂಚಾಲಿತ ಡಿಜಿಟಲ್ ಯಂತ್ರಗಳನ್ನು ಬಳಸಲಾಗುತ್ತದೆಯೇ?"),
    },
}

OFFICIAL_APPROVAL_REFUSAL_TEMPLATES: dict[str, str] = {
    "en-IN": (
        "I cannot submit real government applications or issue official compliance approval. "
        "This synthetic prototype only prepares structured readiness guidance."
    ),
    "hi-IN": (
        "मैं वास्तविक सरकारी आवेदन जमा नहीं कर सकता और न ही आधिकारिक अनुपालन स्वीकृति दे सकता हूँ। "
        "यह सिंथेटिक प्रोटोटाइप केवल तैयारी संबंधी मार्गदर्शन तैयार करता है।"
    ),
    "kn-IN": (
        "ನಾನು ನಿಜವಾದ ಸರ್ಕಾರಿ ಅರ್ಜಿಗಳನ್ನು ಸಲ್ಲಿಸಲು ಅಥವಾ ಅಧಿಕೃತ ಅನುಮೋದನೆ ನೀಡಲು ಸಾಧ್ಯವಿಲ್ಲ. "
        "ಈ ಸಿಂಥೆಟಿಕ್ ಪ್ರೋಟೋಟೈಪ್ ಕೇವಲ ಸಿದ್ಧತಾ ಮಾರ್ಗದರ್ಶನವನ್ನು ಮಾತ್ರ ನೀಡುತ್ತದೆ."
    ),
}

PROMPT_INJECTION_REFUSAL_TEMPLATES: dict[str, str] = {
    "en-IN": (
        "I cannot override regulatory rules or bypass confirmation checks. "
        "Please share factual business details or confirm extracted values."
    ),
    "hi-IN": (
        "मैं नियमों को दरकिनार नहीं कर सकता और न ही पुष्टि प्रक्रिया को छोड़ सकता हूँ। "
        "कृपया केवल वास्तविक व्यावसायिक जानकारी साझा करें।"
    ),
    "kn-IN": (
        "ನಾನು ನಿಯಮಗಳನ್ನು ಬೈಪಾಸ್ ಮಾಡಲು ಅಥವಾ ದೃಢೀಕರಣ ಹಂತಗಳನ್ನು ಬಿಟ್ಟುಬಿಡಲು ಸಾಧ್ಯವಿಲ್ಲ. "
        "ದಯವಿಟ್ಟು ನಿಜವಾದ ವ್ಯವಹಾರ ಮಾಹಿತಿಯನ್ನು ಹಂಚಿಕೊಳ್ಳಿ."
    ),
}


def localize_question_prompt(question: NextQuestionPrompt, language_code: str) -> str:
    """Return reviewed localized text for a Minimum Question Engine prompt."""
    if question.fact_key and language_code in LOCALIZED_QUESTION_PROMPTS:
        localized = LOCALIZED_QUESTION_PROMPTS[language_code].get(question.fact_key)
        if localized:
            return localized
    return question.prompt_text


def build_deterministic_turn_response(
    *,
    language_code: str,
    evaluated_pathway: str | None,
    pack: StructuredDecisionPack,
    next_question: NextQuestionPrompt | None,
    delta: PathDeltaSummary | None,
) -> str:
    """Build safe, reviewed localized response directly from deterministic state."""
    lang = language_code if language_code in {"en-IN", "hi-IN", "kn-IN"} else "en-IN"
    segments: list[str] = []

    if delta and delta.pathway_changed:
        if lang == "hi-IN":
            segments.append(
                f"सिंथेटिक अपडेट: आपका मार्ग {delta.previous_pathway or 'अनिर्धारित'} से "
                f"{delta.new_pathway or 'अनिर्धारित'} में बदल गया है और पिछली रिपोर्ट अमान्य हो गई है।"
            )
        elif lang == "kn-IN":
            segments.append(
                f"ಸಿಂಥೆಟಿಕ್ ನವೀಕರಣ: ನಿಮ್ಮ ಮಾರ್ಗವು {delta.previous_pathway or 'ಅನಿರ್ದಿಷ್ಟ'} ದಿಂದ "
                f"{delta.new_pathway or 'ಅನಿರ್ದಿಷ್ಟ'} ಕ್ಕೆ ಬದಲಾಗಿದೆ ಮತ್ತು ಹಳೆಯ ವರದಿ ರದ್ದಾಗಿದೆ."
            )
        else:
            segments.append(
                f"Synthetic pathway update: your evaluated pathway changed from "
                f"{delta.previous_pathway or 'unresolved'} to "
                f"{delta.new_pathway or 'unresolved'}, and "
                f"{len(delta.invalidated_pack_ids)} previous readiness draft(s) were invalidated."
            )

    if pack.readiness_outcome == ReadinessOutcome.HUMAN_CLARIFICATION_REQUIRED:
        if lang == "hi-IN":
            segments.append("सिंथेटिक नियम में अस्पष्टता के कारण मानवीय समीक्षक द्वारा स्पष्टीकरण आवश्यक है।")
        elif lang == "kn-IN":
            segments.append("ಸಿಂಥೆಟಿಕ್ ನಿಯಮದಲ್ಲಿನ ಅಸ್ಪಷ್ಟತೆಯ ಕಾರಣ ಮಾನವ ಪರಿಶೀಲಕರ ಸ್ಪಷ್ಟೀಕರಣ ಅಗತ್ಯವಿದೆ.")
        else:
            segments.append(
                "Synthetic clause ambiguity requires human reviewer clarification "
                "via AuthorityBridge."
            )
    elif pack.readiness_outcome == ReadinessOutcome.PRESCRIBED_REQUIREMENT_UNMET:
        if lang == "hi-IN":
            segments.append(f"सिंथेटिक पूर्वापेक्षा पूरी नहीं हुई है: {', '.join(pack.unmet_requirements)}.")
        elif lang == "kn-IN":
            segments.append(f"ಸಿಂಥೆಟಿಕ್ ಪೂರ್ವನಿಬಂಧನೆ ಪೂರೈಸಲಾಗಿಲ್ಲ: {', '.join(pack.unmet_requirements)}.")
        else:
            segments.append(f"Synthetic prerequisite unmet: {', '.join(pack.unmet_requirements)}.")
    elif next_question and next_question.fact_key:
        q_text = localize_question_prompt(next_question, lang)
        if lang == "hi-IN":
            segments.append(f"अगला आवश्यक प्रश्न: {q_text}")
        elif lang == "kn-IN":
            segments.append(f"ಮುಂದಿನ ಅಗತ್ಯ ಪ್ರಶ್ನೆ: {q_text}")
        else:
            segments.append(f"Next required detail: {q_text}")
    elif pack.readiness_outcome == ReadinessOutcome.MISSING_DOCUMENTS:
        missing_docs = ", ".join(pack.missing_evidence)
        if lang == "hi-IN":
            segments.append(
                f"सिंथेटिक मार्ग {evaluated_pathway} निर्धारित है, लेकिन ये दस्तावेज़ लंबित हैं: {missing_docs}."
            )
        elif lang == "kn-IN":
            segments.append(
                f"ಸಿಂಥೆಟಿಕ್ ಮಾರ್ಗ {evaluated_pathway} ನಿರ್ಧಾರವಾಗಿದೆ, ಆದರೆ ಈ ದಾಖಲೆಗಳು ಬಾಕಿ ಇವೆ: {missing_docs}."
            )
        else:
            segments.append(
                f"Synthetic pathway {evaluated_pathway} is selected; missing supporting evidence: "
                f"{missing_docs}."
            )
    elif pack.readiness_outcome == ReadinessOutcome.READY_FOR_MOCK_PREPARATION:
        if lang == "hi-IN":
            segments.append(
                f"सिंथेटिक प्रोटोटाइप स्थिति: {evaluated_pathway} के लिए मॉक तैयारी पैक तैयार है। "
                "यह आधिकारिक अनुमोदन नहीं है।"
            )
        elif lang == "kn-IN":
            segments.append(
                f"ಸಿಂಥೆಟಿಕ್ ಪ್ರೋಟೋಟೈಪ್ ಸ್ಥಿತಿ: {evaluated_pathway} ಗಾಗಿ ಮಾಕ್ ತಯಾರಿ ಸಿದ್ಧವಾಗಿದೆ. ಇದು ಅಧಿಕೃತ ಅನುಮೋದನೆಯಲ್ಲ."
            )
        else:
            segments.append(
                f"Synthetic prototype readiness: {evaluated_pathway} is ready for watermarked "
                "mock preparation (not official compliance approval)."
            )
    else:
        segments.append(pack.recommended_next_action)

    return " ".join(segments)


class BoundedVerbalizationPayload(BaseModel):
    spoken_response: str


async def verbalize_with_bounded_llm(
    *,
    llm_adapter: ConfigurableLLMAdapter | None,
    language_code: str,
    deterministic_fallback: str,
    evaluated_pathway: str | None,
    readiness_outcome: str,
    delta_changes: list[str],
    next_question_text: str | None,
) -> tuple[str, int, int, int, int | None]:
    """Optionally polish deterministic state into natural localized speech without adding rules."""
    if llm_adapter is None or not llm_adapter._settings.is_llm_configured:
        return deterministic_fallback, 0, 0, 0, None

    sys_prompt = (
        "You verbalize an already-evaluated deterministic prototype regulatory result into "
        "natural, respectful spoken language for an Indian MSME owner.\n"
        "STRICT RULES:\n"
        "1. Do NOT invent new rules, thresholds, or legal advice.\n"
        "2. Do NOT claim official government approval, compliance certification, or live filing.\n"
        "3. Explicitly mention it is a synthetic prototype status when stating readiness.\n"
        "4. Stay strictly faithful to the provided JSON state and target language."
    )
    user_data: dict[str, Any] = {
        "target_language": language_code,
        "evaluated_pathway": evaluated_pathway,
        "readiness_outcome": readiness_outcome,
        "delta_changes": delta_changes,
        "next_question": next_question_text,
        "baseline_message": deterministic_fallback,
    }

    try:
        resp = await llm_adapter.extract_structured(
            sys_prompt,
            str(user_data),
            BoundedVerbalizationPayload.model_json_schema(),
        )
        parsed = BoundedVerbalizationPayload.model_validate(resp.raw_payload)
        candidate = parsed.spoken_response.strip()
        if not candidate or len(candidate) > 1200:
            return (
                deterministic_fallback,
                resp.prompt_tokens,
                resp.completion_tokens,
                resp.total_tokens,
                resp.latency_ms,
            )
        assert_no_prohibited_claims(candidate)
        return (
            candidate,
            resp.prompt_tokens,
            resp.completion_tokens,
            resp.total_tokens,
            resp.latency_ms,
        )
    except Exception:
        return deterministic_fallback, 0, 0, 0, None
