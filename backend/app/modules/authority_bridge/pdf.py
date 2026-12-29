"""Render a read-only snapshot of one synthetic review request, without storage links."""

from html import escape
from io import BytesIO

import pymupdf

from app.modules.authority_bridge import EscalationDossierPacket, EscalationSummary
from app.modules.readiness_pack import SYNTHETIC_WATERMARK_TEXT


def _text(value: object) -> str:
    if isinstance(value, bool):
        return "Yes" if value else "No"
    return escape(str(value)).replace("\n", "<br>")


def _label(value: str) -> str:
    return _text(value.replace("_", " "))


def render_escalation_pdf(
    dossier: EscalationDossierPacket, request: EscalationSummary, accepted: list[str]
) -> bytes:
    """User-controlled content is text only. Render the selected request's own history."""
    body = [
        "<h1>Human review request</h1>",
        f"<b>{_text(dossier.business_name)}</b> &nbsp; / &nbsp; {_text(dossier.case_code)}",
        f"<p>Case revision {dossier.case_revision} | Request {_text(request.escalation_id)}</p>",
        f"<p>Status: {_label(request.status)} | Reason: {_label(request.trigger_reason)}",
        f" | Reviewer: {'assigned' if request.assigned_reviewer_id else 'unassigned'}</p>",
        "<h2>Question for review</h2>",
        f"<p>{_text(request.summary)}</p>",
    ]
    for question in request.requested_questions:
        body.append(f"<p>Reviewer question: {_text(question)}</p>")
    if request.clarification_response:
        body.append(f"<p>Applicant response: {_text(request.clarification_response)}</p>")
    if request.reviewer_notes:
        body.append(f"<p>Reviewer notes: {_text(request.reviewer_notes)}</p>")
    body.append("<h2>Decision history</h2>")
    for event in request.decision_history:
        if event.escalation_id == request.escalation_id and event.case_id == request.case_id:
            body.append(
                f"<p>{event.created_at.isoformat(timespec='seconds')} | "
                f"{_label(event.action_type)} | {_label(event.to_status or 'unspecified')}</p>"
            )
    if not request.decision_history:
        body.append("<p>No decisions recorded.</p>")
    body.append("<h2>Confirmed business details</h2>")
    for fact in dossier.confirmed_facts:
        body.append(
            f"<p><b>{_label(fact.fact_key)}</b> &nbsp; {_text(fact.normalized_value)} "
            f"{_text(fact.currency or fact.units or '')} ({_label(fact.verification_status)})</p>"
        )
    if not dossier.confirmed_facts:
        body.append("<p>No confirmed details yet.</p>")
    body.append("<h2>Supporting evidence</h2>")
    body.append("<p>Accepted documents: " + (", ".join(map(_label, accepted)) or "None") + "</p>")
    for item in dossier.missing_documents:
        body.append(f"<p>Missing: {_label(item)}</p>")
    for conflict in dossier.conflicting_evidence:
        body.append(f"<p>Discrepancy: {_text(conflict.description)}</p>")
    body.append("<h2>Requirements and synthetic sources</h2>")
    for rule in dossier.applicable_requirements:
        body.append(
            f"<p><b>{_text(rule.title)}</b> | {_label(rule.fulfilment)}"
            f"<br>{_text(rule.reason)} [{_text(rule.clause_reference)}]</p>"
        )
    for ref in dossier.supporting_citations:
        body.append(f"<p>{_text(ref.source_code)} | {_text(ref.clause_ref)}</p>")
    body.append("<p>Simulated review only. No official approval or submission.</p>")
    css = """
        body { font: 11pt sans-serif; color: #193c35; }
        h1 { font-size: 23pt; color: #065e47; }
        h2 { font-size: 14pt; color: #065e47; background-color: #e1f3ec; padding: 6pt; }
        p { margin: 6pt 0; }
    """
    story = pymupdf.Story(html="".join(body), user_css=css)
    buffer = BytesIO()
    writer = pymupdf.DocumentWriter(buffer)
    more = True
    while more:
        device = writer.begin_page(pymupdf.paper_rect("a4"))
        more, _ = story.place(pymupdf.Rect(36, 50, 559, 780))
        story.draw(device)
        writer.end_page()
    writer.close()
    with pymupdf.open(stream=buffer.getvalue(), filetype="pdf") as pdf:
        for page in pdf:
            page.insert_text((44, 33), "RegReady AI  /  Review request", fontsize=10)
            page.insert_text((44, 810), SYNTHETIC_WATERMARK_TEXT, fontsize=9, color=(0.6, 0, 0))
            page.insert_text((480, 810), f"Page {page.number + 1} of {len(pdf)}", fontsize=9)
        return pdf.tobytes(garbage=4, deflate=True)
