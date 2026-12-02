"""Local issue spotting for selected liability terms in England and Wales."""
import re
from dataclasses import dataclass

from .audit_engine import AuditOutcome, EngineFinding, score_findings
from .redaction import redact
from .standards import clause_ref_at

GOODS = "Trader supplying goods to a consumer"
SERVICES = "Trader supplying services to a consumer"
BUSINESS = "Business-to-business supply"
PROFILES = (GOODS, SERVICES, BUSINESS)


@dataclass(frozen=True)
class Rule:
    profiles: tuple
    reference: str
    path: str
    subject: str
    test: str
    action: str
    requires_limit: bool = True


RULES = (
    Rule((GOODS, SERVICES), "CRA 2015 s.65(1)", "2015/15/section/65",
         r"death|personal injury", "A trader cannot exclude or restrict liability for death or personal injury resulting from negligence. Confirm causation and check section 66 exceptions.",
         "Preserve liability for death or personal injury resulting from negligence in every applicable cap and exclusion."),
    Rule((SERVICES,), "CRA 2015 s.57(1)", "2015/15/section/57",
         r"reasonable (?:care and skill|skill and care)", "Section 57(1) prevents exclusion of the section 49 service duty. For a monetary restriction assess section 57(3) separately.",
         "Preserve the obligation to perform services with reasonable care and skill and check the remedies language."),
    Rule((GOODS,), "CRA 2015 s.31(1)", "2015/15/section/31",
         r"satisfactory quality|fit(?:ness)? for (?:a |any |their )?(?:particular )?purpose|as described",
         "Check whether this wording restricts liability for the statutory goods requirements, including quality, fitness or description. Identify which requirement the facts engage.",
         "Remove any exclusion of the applicable statutory goods rights from the warranty and remedies clauses."),
    Rule((BUSINESS,), "UCTA 1977 s.2", "1977/50/section/2",
         r"negligen(?:ce|t)", "Check business liability and statutory scope. Section 2(1) bars exclusions for death or personal injury from negligence. For other loss, section 2(2) requires reasonableness.",
         "Carve out death and personal injury caused by negligence. Assess any remaining cap against section 11, including resources and insurance where relevant."),
    Rule((BUSINESS,), "UCTA 1977 s.3", "1977/50/section/3",
         r"breach|non.performance|different performance", "Establish whether one party dealt on the other's written standard terms. If so, test the relevant exclusion or claimed right of non-performance against reasonableness.",
         "Identify the standard terms, negotiation history and commercial reasons for the allocation before proposing a narrower remedy."),
    Rule(PROFILES, "CDPA 1988 s.90(3)", "1988/48/section/90",
         r"assign\w*.{0,100}copyright|copyright.{0,100}assign\w*",
         "An assignment of copyright must be in writing and signed by or on behalf of the assignor. The assignment wording alone cannot establish execution or title.",
         "Check the executed signature page, identify the rights owner and distinguish an assignment from a licence.", False),
    Rule((GOODS, SERVICES), "CRA 2015 s.62 and Sch.2 para.11", "2015/15/schedule/2/paragraph/11",
         r"(?:vary|amend|change|alter).{0,70}(?:at any time|sole discretion|without (?:notice|reason)|unilaterally)",
         "A unilateral variation may raise a fairness issue. Check for a valid reason specified in the agreement, the Schedule 2 qualifications, and the section 62 good-faith and significant-imbalance test.",
         "Specify objective reasons, limit the scope of changes and check notice and cancellation rights in the linked terms.", False),
)

LIMIT = re.compile(r"\b(exclud\w*|except\w*|limit\w*|restrict\w*|disclaim\w*|waiv\w*|cap(?:ped)?|no liability|not (?:be )?liable|no warranty|without liability)\b", re.I)


LAW_CLAUSE = re.compile(
    r"\b(?:governed by|governed and construed (?:by|in accordance with)|"
    r"construed in accordance with)\s+(?:the\s+)?(?:laws? of\s+)?"
    r"(?P<law>[^.;:\n]{2,100})", re.I
)
ENGLISH_LAW = re.compile(r"(?:England(?: and Wales)?|English law)(?: alone)?$", re.I)


QUEBEC = "Québec"
RETAINER = "Legal services provided by a Québec lawyer"
QC_LAW = re.compile(r"(?:the )?(?:province of )?qu[eé]bec(?:,? Canada)?", re.I)
QC_SOURCE = "https://www.legisquebec.gouv.qc.ca/en/pdf/cr/B-1%2C%20R.%203.1.pdf"


# Select operative wording independently of the withdrawal sentence extractor.
# In particular, a period inside an hourly rate must survive quotation.
FEE_TOPICS = (
    ("rate", r"hourly rate|per hour|/\s*(?:hr|hour)|an hour"),
    ("cap", r"spending cap|budget|maximum (?:fee|amount)|not (?:to )?exceed|capped at"),
    ("hours", r"authori[sz]ed hours"),
    ("approval", r"written (?:approval|consent|authori[sz]ation)|prior approval"),
    ("fees", r"legal fees|disbursements|professional fees"),
)
OPERATIVE_TERM = re.compile(r"[$£€]\s*\d|\d[\d,.]*\s*(?:CAD|USD|dollars)|\b(?:shall|must|will|may|agrees?|pays?|requires?|includes?|excludes?|billed|charged|payable)\b", re.I)


def fee_evidence(text: str):
    selected = {}
    for line in re.finditer(r"[^\n]+", text):
        for sentence in re.finditer(r".+?(?:[.!?](?=\s|$)|$)", line.group()):
            quote = sentence.group().strip()
            if not OPERATIVE_TERM.search(quote):
                continue
            for topic, pattern in FEE_TOPICS:
                if topic not in selected and re.search(pattern, quote, re.I):
                    selected[topic] = (line.start() + sentence.start(), quote)
    return selected


def retainer_findings(text: str) -> list[EngineFinding]:
    findings = []
    checks = (
        (r"(?:either party|(?:the )?lawyer|both parties).{0,90}?(?:terminate|withdraw|cease acting).{0,80}?(?:at any time|without cause)",
         "48", 10, "Narrow the lawyer’s right to withdraw",
         "A Québec lawyer who chooses to withdraw must have serious reasons and must avoid doing so at an inopportune time.",
         "The withdrawal language appears to give the lawyer an unrestricted exit. Written notice tells the client how the engagement ends; it does not supply a serious reason or resolve whether the timing would leave the client exposed before a deadline. Read any qualifications elsewhere in the engagement before reaching a conclusion.",
         "The Client may end this engagement by written notice. The Lawyer may withdraw only as permitted or required by applicable law and professional obligations. For discretionary withdrawal, the Lawyer must have serious reasons and the timing must be appropriate."),
    )
    for pattern, section, page, topic, rule, explanation, action in checks:
        for match in re.finditer(pattern, text, re.I):
            start = max(text.rfind(".", 0, match.start()), text.rfind("\n", 0, match.start())) + 1
            end = re.search(r"[.\n]|$", text[match.end():])
            excerpt = text[start:match.end() + end.end()].strip()
            if section == "48" and re.search(r"\b(?:may not|must not|cannot|shall not|never)\s+(?:terminate|withdraw|cease acting)", match.group(), re.I):
                continue
            findings.append(EngineFinding(clause_ref=clause_ref_at(text, match.start()),
                clause_excerpt=excerpt, issue_type="Statutory review", severity="advisory",
                standard_id=f"Québec lawyers' code s.{section}", standard_title=topic,
                citation_ref=f"{QC_SOURCE}#page={page}", citation_status="cited",
                rationale=rule + "\n\n" + explanation, remedial_wording=action, detected_by="rule"))
            break
    evidence = fee_evidence(text)
    if evidence:
        passages = sorted(set(evidence.values()))
        application = []
        if "rate" in evidence:
            application.append("Use the quoted hourly term to check the time entries on the invoice.")
        if "cap" in evidence:
            application.append("Check the cap against the total invoice, including how the agreement treats expenses and taxes.")
        if "approval" in evidence or "hours" in evidence:
            application.append("For disputed hours, compare the approval record with the time entries. Check who approved the work and when.")
        if not application:
            application.append("Reconcile the quoted fee or expense term with the fee schedule supplied to the client.")
        application.append("The signed terms and correspondence are relevant to whether the client understood the arrangement and received updates.")
        rule = ("Before accepting an engagement, the lawyer must give the client useful information about the financial terms "
                "and obtain agreement, subject to the already-informed exception. The lawyer must also report circumstances "
                "that could significantly change the anticipated cost.")
        refs = dict.fromkeys(clause_ref_at(text, pos) for pos, _ in passages)
        findings.append(EngineFinding(clause_ref=", ".join(filter(None, refs)),
            clause_excerpt="\n\n".join(q for _, q in passages), issue_type="Statutory review", severity="advisory",
            standard_id="Québec lawyers' code s.99", standard_title="Review the fee and approval terms",
            citation_ref=f"{QC_SOURCE}#page=19", citation_status="cited",
            rationale=rule + "\n\n" + " ".join(application),
            remedial_wording="If the agreement does not already address cost changes, consider adding: "
                            "“The Lawyer will promptly explain any significant change in anticipated cost and record the Client’s instructions before undertaking additional work outside the agreed scope.”",
            detected_by="rule"))
    return findings


def drafting_notes(text: str) -> list[str]:
    notes = []
    for line in text.splitlines():
        if re.search(r"authori[sz]ed hours", line, re.I) and re.search(r"notice", line, re.I):
            notes.append(f"Payment on termination — “{line.strip()[:350]}”\n"
                         "The payment cut-off depends on when notice is received. Check who can authorise hours, "
                         "what record proves approval, and how receipt is timestamped if the parties disagree.")
            break
    if re.search(r"(?:signature|printed name|date)\s*:\s*(?:_{3,}|\[[^\]]+\])", text, re.I):
        notes.append("Execution — the supplied text contains blank signature details or name placeholders. "
                     "Check the signed copy and dates before relying on this version. A blank template alone cannot establish whether the parties signed elsewhere.")
    return notes


def review(text: str, profile: str, truncated: bool = False, jurisdiction: str = "England and Wales") -> AuditOutcome:
    if jurisdiction not in ("England and Wales", QUEBEC):
        raise ValueError("Unsupported governing law.")
    qc = jurisdiction == QUEBEC
    if profile not in ((RETAINER,) if qc else PROFILES):
        raise ValueError("Select a supported contract and party type.")
    result = redact(text)
    outcome = AuditOutcome(status="succeeded", provider="statutory-screen", model="QC-retainer-v2" if qc else "EW-contract-v1",
                           risk_status="Unassessed", redaction_note=result.summary(),
                           review_reason="Check definitions, cross-references, exceptions and the full agreement with a qualified reviewer.")
    if truncated or not result.text.strip():
        outcome.status = "refused"
        outcome.refusal_reason = "incomplete_text"
        outcome.summary = "A complete readable agreement is needed."
        return outcome
    # Screen the unmodified input for our own report signatures before quoting it.
    if ("The app paused the statutory review because it cannot confirm that the selected rules apply." in text
            or "This English-language screen checks discretionary withdrawal and financial terms under sections 48 and 99." in text
            or "No wording triggered the selected statutory checks. This leaves enforceability undetermined." in text
            or ("The payment cut-off depends on when notice is received." in text
                and "what record proves approval" in text)):
        outcome.status = "refused"
        outcome.refusal_reason = "review_as_input"
        outcome.summary = "The submitted text contains an earlier Clausewise analysis."
        outcome.review_reason = "Replace it with the original contract or upload the agreement. For a Québec lawyer engagement, choose Québec under Governing law."
        return outcome
    notes = drafting_notes(result.text)
    for match in LAW_CLAUSE.finditer(result.text):
        excerpt = match.group().strip().rstrip('”’"').strip()
        named = re.split(r",|\s+and (?:shall|the parties|construed)\b", match["law"], maxsplit=1, flags=re.I)[0].strip().strip('“”‘’"').strip()
        if not (QC_LAW if qc else ENGLISH_LAW).fullmatch(named):
            outcome.status = "refused"
            outcome.refusal_reason = "governing_law_conflict"
            outcome.summary = (f'The document says “{excerpt}”. You selected {jurisdiction}. '
                               "The app paused the statutory review because it cannot confirm that the selected rules apply.")
            if notes:
                outcome.summary += "\n\nDrafting observations from the supplied text\n\n" + "\n\n".join(notes)
            outcome.review_reason = "Confirm the governing law in the executed agreement. Seek a reviewer qualified in that jurisdiction."
            if not qc and QC_LAW.fullmatch(named):
                outcome.review_reason = "For an English-language Québec lawyer engagement, select Québec under Governing law and confirm the parties before rerunning."
            return outcome
    if qc:
        outcome.findings = retainer_findings(result.text)
        _, _, outcome.counts = score_findings(outcome.findings)
        outcome.summary = (f"Québec lawyer engagement · {len(outcome.findings)} issue areas flagged. "
                           "This English-language screen checks discretionary withdrawal and financial terms under sections 48 and 99. "
                           "It does not assess the whole mandate or court permission to withdraw.")
        if notes:
            outcome.summary += "\n\nDrafting observations\n\n" + "\n\n".join(notes)
        return outcome
    # Only clear a narrowly worded preservation, and keep qualified carve-outs
    # visible for review (a following qualification may reverse their effect).
    for segment in re.finditer(r"[^\n]+", result.text):
        for sentence in re.finditer(r".+?(?:[.!?](?=\s+[A-Z]|$)|$)", segment.group()):
            clause = sentence.group().strip()
            preserved = re.match(r"^(?:[0-9.]+\s+)?nothing (?:in this (?:contract|agreement) )?(?:shall )?(?:exclude|limit)s?(?: or (?:exclude|limit)s?)? (?:our |the supplier.s )?liability for death or personal injury (?:caused by|resulting from) (?:our |the supplier.s )?negligence[.]?$", clause, re.I)
            if preserved:
                continue
            for rule in RULES:
                if rule.requires_limit and not LIMIT.search(clause):
                    continue
                if profile not in rule.profiles or not re.search(rule.subject, clause, re.I):
                    continue
                outcome.findings.append(EngineFinding(
                    clause_ref=clause_ref_at(result.text, segment.start() + sentence.start()) or f"text offset {segment.start() + sentence.start()}",
                    clause_excerpt=clause, issue_type="Statutory review", severity="advisory",
                    standard_id=rule.reference, standard_title="England and Wales",
                    citation_ref="https://www.legislation.gov.uk/ukpga/" + rule.path,
                    citation_status="cited", rationale=rule.test + "\n\n" + (
                        f"The wording “{LIMIT.search(clause).group()}” appears alongside “{re.search(rule.subject, clause, re.I).group()}”. Read the full provision and any exceptions to establish whether it removes, caps or preserves liability."
                        if rule.requires_limit else rule.action),
                    remedial_wording=rule.action, detected_by="rule"))
    _, _, outcome.counts = score_findings(outcome.findings)
    checked = ", ".join(rule.reference for rule in RULES if profile in rule.profiles)
    outcome.summary = (f"England and Wales · {profile}. "
                       + (f"{len(outcome.findings)} statutory findings appear below." if outcome.findings else
                          "No wording triggered the selected statutory checks. This leaves enforceability undetermined.")
                       + f"\n\nProvisions screened: {checked}.")
    if notes:
        outcome.summary += "\n\nDrafting observations from the supplied text\n\n" + "\n\n".join(notes)
    return outcome
