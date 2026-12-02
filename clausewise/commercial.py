"""Evidence-led drafting checks. Commercial proposals do not determine enforceability."""
import re

from .english_law import LAW_CLAUSE
from .redaction import redact

TOPICS = {
    "Fees and payment": r"fees?|hourly|payment|invoic\w*|spending cap",
    "Scope and deliverables": r"scope|deliverables?|services",
    "Term and termination": r"terminat\w*|withdraw\w*|duration|renew\w*",
    "Liability and indemnities": r"liabilit\w*|indemn\w*",
    "Intellectual property": r"copyright|intellectual property|licen[sc]\w*",
    "Confidentiality": r"confidential\w*|non.disclosure",
    "Exclusivity and competition": r"exclusiv\w*|non.compete",
    "Warranties": r"warrant\w*",
    "Force majeure": r"force majeure|beyond.{1,20}control",
    "Dispute resolution": r"arbitrat\w*|courts?|mediat\w*|dispute resolution",
}
# A hit identifies wording for negotiation, never a statutory breach.
CHECKS = (
    ("High", "Uncapped liability", r"\b(?:unlimited liability|liability (?:is|shall be) unlimited)\b",
     "The exposed party could face a claim larger than the contract price. Identify who bears the obligation and compare it with available insurance.",
     "Subject to liabilities that cannot lawfully be limited, each party’s aggregate liability under this agreement is limited to the fees paid or payable under it.",
     "Negotiate a higher separate cap for specifically identified risks."),
    ("High", "One-sided changes", r"\b(?:vary|amend|change)\b.{0,65}\b(?:sole discretion|without (?:prior )?notice)\b",
     "The other party could change the bargain after work begins. Identify which services, rates or obligations the power reaches.",
     "A change to fees, scope or delivery dates takes effect only when both parties agree to it in writing.",
     "Permit administrative changes on notice, with express consent for changes to price or scope."),
    ("Medium", "Payment on termination", r"\bonly pay for authori[sz]ed hours\b",
     "A dispute over who approved time or when notice arrived can change the final invoice. Reconcile approvals, time entries and the notice receipt.",
     "On termination, the Client shall pay at the agreed rates for authorised work performed before receipt of notice, subject to the agreed cap. The final invoice shall identify each approval and time entry.",
     "Accept email approvals from named contacts and reconcile disputed entries separately from the undisputed invoice."),
    ("Medium", "Automatic renewal", r"\b(?:automatically renew\w*|renew\w* automatically)\b",
     "A missed notice window may commit the parties to another paid term. Check renewal price, period and cancellation mechanics.",
     "Renewal requires written agreement by both parties before the current term expires.",
     "Allow renewal if the supplier gives a reminder stating the renewal price, deadline and cancellation method."),
    ("High", "Discretionary acceptance", r"acceptance.{0,65}sole discretion",
     "Payment can depend on a subjective approval even when the work meets specification.",
     "The Client shall review the deliverable against the written specification within ten business days and identify material nonconformities in writing.",
     "Allow a longer review period with escalation to an independent assessor."),
    ("High", "Assignment of existing tools", r"assigns? (?:all |its )*(?:background|pre-existing) intellectual property",
     "The supplier could lose tools already used on other projects.",
     "Each party retains its pre-existing materials. The Client receives an ongoing licence to embedded materials sufficient to use the agreed deliverables.",
     "Schedule the retained tools and separately price any agreed transfer."),
    ("High", "Unrestricted disclosure", r"may disclose confidential information to any third party",
     "Disclosure could extend beyond people delivering the engagement.",
     "Limit disclosure to authorised recipients who need access and owe confidentiality duties, subject to legally required disclosures.",
     "Identify approved recipients by name and require equivalent written duties."),
    ("High", "Open-ended exclusivity", r"exclusive(?:ly| services)?.{0,55}(?:in perpetuity|indefinitely)",
     "The restriction could prevent later work long after this engagement ends.",
     "Exclusivity expires on completion and applies only to the named accounts and services in the order.",
     "Agree a fixed sunset and a minimum purchase commitment."),
    ("Medium", "Absolute performance warranty", r"(?:warrants?|guarantees?).{0,65}(?:error.free|uninterrupted)",
     "Any interruption could trigger a claim even if the supplier met the specification.",
     "The Provider warrants material conformity with the specification and shall promptly correct material defects, without limiting mandatory rights.",
     "Use a measurable service level and an agreed remedy for repeated failures."),
    ("Medium", "Indefinite suspension", r"force majeure.{0,90}indefinitely",
     "A lengthy disruption could leave the buyer committed without delivery.",
     "The affected party shall give prompt notice and mitigate the disruption. Either party may terminate affected services after thirty days of interruption.",
     "Agree a longer period with an interim right to obtain substitute supply."),
    ("High", "Choice of forum by one party", r"(?:forum|venue|court).{0,65}(?:selected|chosen) solely by",
     "The other party could select an expensive or inaccessible forum after a dispute arises.",
     "The parties shall agree the dispute forum in writing before execution, subject to mandatory rules.",
     "Identify two acceptable forums and specify which disputes each may hear."),
    ("High", "Indemnity regardless of fault", r"indemnif.{0,100}regardless of fault",
     "The indemnifier could bear losses caused by the protected party.",
     "Each party shall indemnify the other against third-party claims to the extent caused by its own negligence or wilful misconduct.",
     "Limit the indemnity to named risks and agree defence and settlement controls."),
)


def build_memo(text, role, value, priorities, jurisdiction, findings):
    text = redact(text).text
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    def matches(pattern):
        return [line for line in lines if re.search(pattern, line, re.I)]

    laws = [m.group().strip() for m in LAW_CLAUSE.finditer(text)]
    forums = matches(r"(?:courts? of|seat of arbitration|exclusive jurisdiction of|arbitration (?:in|at))")
    coverage = {topic: len(matches(r"\b(?:" + pattern + r")\b")) for topic, pattern in TOPICS.items()}
    issues = []
    for rank, title, pattern, consequence, amendment, fallback in CHECKS:
        for number, line in enumerate(text.splitlines(), 1):
            if not re.search(pattern, line, re.I):
                continue
            match = re.search(pattern, line, re.I)
            if re.search(r"(?:shall not|will not|must not|may not|no)\s+$",line[:match.start()],re.I):
                continue
            if jurisdiction == "Québec" and title == "Uncapped liability":
                amendment = "Nothing in this agreement restricts civil liability for the lawyer’s performance of the mandate."
                fallback = "Clarify the scope of services and how a client may report a claim."
            excerpt = line[max(0, match.start()-120):match.end()+180]
            if title == "Payment on termination":
                if role == "Client / buyer":
                    consequence = "Your final bill depends on the provider proving which work you authorised before notice arrived. Ask for the approval and time entry for each disputed item."
                elif role == "Provider / freelancer":
                    consequence = "You could lose payment for work started on oral instructions. Secure written approval and keep delivery records before committing more time."
            issues.append(dict(rank=rank, title=title, quote=excerpt, line=number, risk=consequence,
                               amendment=amendment, fallback=fallback))
    gaps = []
    if matches(r"authori[sz]ed hours") and not matches(r"(?:notice.{0,50}deemed received|deemed.{0,25}recei(?:ved|pt)|acknowledg\w*.{0,30}receipt)"):
        gaps.append(("Notice receipt", "No receipt mechanism matched the screen. Confirm the notices clause and any incorporated terms.",
                     "A termination notice may be emailed to the designated address. The recipient shall acknowledge receipt promptly. Each party shall retain the notice and its delivery record."))
    hygiene = []
    for line in lines:
        if re.search(r"\[[^\]\n]{1,55}\]|(?:signature|date)\s*:\s*_{3,}", line, re.I):
            hygiene.append("Uncompleted field: " + line[:160])
    for label in sorted(set(re.findall(r"\b(?:schedule|annex)\s+[A-Z0-9]+\b", text,re.I))):
        if not re.search(r"^\s*" + re.escape(label) + r"\b", text, re.I|re.M):
            hygiene.append("Referenced attachment to locate: " + label)
    for ref in sorted(set(re.findall(r"\b(?:clause|section)\s+(\d+(?:\.\d+)*)", text,re.I))):
        if not re.search(r"^\s*(?:(?:clause|section)\s+)?" + re.escape(ref) + r"(?:[.)]?\s|$)", text, re.I|re.M):
            hygiene.append("Check internal reference: " + ref)
    # Defined labels with quotation marks are stronger evidence than capitalization alone.
    defined = set(re.findall(r'[“"]([A-Z][A-Za-z ]{1,40})[”"]\s+(?:means|refers to)', text))
    for term in sorted(set(re.findall(r"(?:the|each) ([A-Z][a-z]+(?: [A-Z][a-z]+)+)", text)) - defined):
        if not re.search(re.escape(term) + r"\s+(?:means|is defined as)", text, re.I):
            hygiene.append("Locate definition or verify ordinary meaning: " + term)
    priority_terms = set(re.findall(r"[a-z]{4,}", priorities.lower()))
    severity_weights = {"critical":9,"high":7,"medium":5,"advisory":3}
    positions = [(severity_weights.get(f.severity,3), f.standard_title if jurisdiction == "Québec" else f.standard_id, f.remedial_wording) for f in findings]
    positions.extend((7 if issue["rank"] == "High" else 5, issue["title"], issue["amendment"]) for issue in issues)
    positions.extend((4,title,wording) for title, _, wording in gaps)
    positions.sort(key=lambda pos: (-pos[0], -len(priority_terms.intersection(pos[1].lower().split()))))
    proposals = {}
    for _, title, wording in positions:
        proposals.setdefault(title, wording)
    priorities_list = list(proposals)[:3]
    scored = [7 if i["rank"] == "High" else 5 for i in issues]
    scored.extend({"critical": 9, "high": 7, "medium": 5, "advisory": 3}.get(f.severity, 3) for f in findings)
    if gaps:
        scored.append(4)
    score = max(scored, default=None)
    return dict(requests=[proposals[k] for k in priorities_list], score=score, role=role, value=redact(value).text, priorities=redact(priorities).text, jurisdiction=jurisdiction,
                law=laws[:4], forum=forums[:4], coverage=coverage, hygiene=hygiene[:25], issues=issues, gaps=gaps,
                priorities_list=priorities_list)
