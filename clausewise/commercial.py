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
    priorities_list = list(dict.fromkeys([f.standard_title for f in findings if f.standard_title] +
                                         [i["title"] for i in issues] + [g[0] for g in gaps]))
    priorities_list.sort(key=lambda title: -len(priority_terms.intersection(title.lower().split())))
    priorities_list = priorities_list[:3]
    scored = [7 if i["rank"] == "High" else 5 for i in issues]
    scored.extend({"critical": 9, "high": 7, "medium": 5, "advisory": 3}.get(f.severity, 3) for f in findings)
    if gaps:
        scored.append(4)
    score = max(scored, default=None)
    return dict(score=score, role=role, value=redact(value).text, priorities=redact(priorities).text, jurisdiction=jurisdiction,
                law=laws[:4], forum=forums[:4], coverage=coverage, hygiene=hygiene[:25], issues=issues, gaps=gaps,
                priorities_list=priorities_list)
