"""Build the board record from the screened text and the active registry."""
import re
from collections import Counter
from datetime import datetime, timezone

ARABIC = re.compile(r"[\u0621-\u064a]")
NUMBERED = re.compile(r"(?m)^[ \t]*(?:(?:clause|article|section|البند|المادة)\s+)?\d+(?:[.٫]\d+)*(?:[.)،:-]|(?=\s))\s+", re.I)
FIELDS = {
    "Party roles": r"buyer|seller|financier|bank|lessor|lessee|investor|client|mudarib|المشتري|البائع|المؤجر|المستأجر",
    "Subject matter": r"asset|property|goods|services?|equipment|الأصل|السلعة|العقار",
    "Price or payment structure": r"price|instalment|installment|markup|USD|GBP|CAD|AED|SAR|[$£€]|الثمن|السعر|القسط",
    "Ownership and loss": r"ownership|title passes|risk of loss|asset loss|ملكية|تبعة الهلاك",
    "Term or termination": r"duration|terminat|expires?|withdraw|إنهاء|مدة العقد",
    "Dispute resolution": r"arbitrat|jurisdiction|mediat|courts?|تحكيم|المحكمة",
}
QUESTIONS = {
    "Riba": "What payment becomes due solely because time passes, and who receives it?",
    "Penalty": "Who ultimately receives the late charge, and what accounting evidence confirms its destination?",
    "Ownership": "Which dated documents establish title and responsibility for loss before delivery?",
    "Gharar": "Where are the subject matter, price and delivery obligations made definite?",
    "Maysir": "What underlying exchange supports the payout independently of a chance event?",
    "Guarantee": "Who gives the guarantee, what triggers it, and which losses remain with the investor?",
    "Commercial": "Who may exercise this right, and what protection does the other party receive?",
    "Other": "What additional evidence does the board need to resolve this clause?",
}
CATEGORY = {"RIBA":"Riba","PENALTY_ROUTING":"Penalty","MAYSIR":"Maysir","GHARAR":"Gharar","PRICE_CERTAINTY":"Gharar",
            "GUARANTEE":"Guarantee","PROFIT_GUARANTEE":"Guarantee","ASSET_OWNERSHIP":"Ownership","RISK_TRANSFER":"Ownership",
            "SEQUENCING":"Ownership","TERMINATION":"Commercial","TAKAFUL_SURPLUS":"Guarantee"}
POINTS = {"critical":25,"high":15,"medium":7,"advisory":7,"referred":7}
LABEL = {"critical":"Critical Issue Requiring Board Review","high":"Potential Issue"}
SIGNOFF = "Compliance determinations rest with your Shariah board and legal counsel."
DISCLAIMER = "Clausewise produces assistive machine-generated reviews. It is not a fatwa, not a Shariah ruling and not legal advice."
OVERLAYS = {"GLOBAL":"AAOIFI library screening only.", "UK":"Ask counsel which FCA rules apply and how the governing-law and dispute clauses operate.",
            "AE-CBUAE":"Check applicable UAE legislation, supervisory requirements and the adopted standards edition.",
            "SA-SAMA":"Check applicable SAMA requirements and Saudi rules governing penalties and title transfer."}


def segments(text):
    starts = [match.start() for match in NUMBERED.finditer(text)]
    if not starts:
        starts = [m.start() for m in re.finditer(r"(?m)^\s*\S", text)]
    bounds = sorted({0, *starts, len(text)})
    return [(lo, hi) for lo, hi in zip(bounds, bounds[1:]) if text[lo:hi].strip()]


DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬", "01234567890123456789.,")
AMOUNT = re.compile(r"(?:[£$€]|CAD|USD|GBP|SAR|AED|EUR)\s*([0-9][0-9,]*(?:\.[0-9]+)?)|([0-9][0-9,]*(?:\.[0-9]+)?)\s*(?:ريال|درهم|دولار|جنيه|يورو)", re.I)


def bilingual_numbers(text, spans):
    """Compare monetary numerals only for uniquely paired, identically numbered passages."""
    pairs = {}
    for lo, hi in spans:
        line = text[lo:hi].strip().translate(DIGITS)
        label = NUMBERED.match(line)
        if not label:
            continue
        body = line[label.end():]
        side = "Arabic" if ARABIC.search(body) else "English"
        ref = re.search(r"\d+(?:\.\d+)*",label.group()).group()
        pairs.setdefault(ref,{}).setdefault(side,[]).append(body)
    notes = []
    for ref, versions in pairs.items():
        if any(len(versions.get(side, [])) != 1 for side in ("Arabic","English")):
            continue
        amounts = []
        for side in ("Arabic","English"):
            amounts.append([next(n for n in match.groups() if n).replace(",","") for match in AMOUNT.finditer(versions[side][0])])
        if all(amounts) and amounts[0] != amounts[1]:
            notes.append(f"Clause {ref} · Arabic monetary figures {', '.join(amounts[0])}; English monetary figures {', '.join(amounts[1])}. Verify currency, unit and which version controls.")
    return notes


def build_report(text, findings, rules, pack, version, partial=False):
    from .extraction import detect_document_type
    spans = segments(text)
    rows, weak = [], []
    scores = Counter()
    facts = {}
    for label, pattern in FIELDS.items():
        match = re.search(pattern, text, re.I)
        if match:
            start = max(text.rfind("\n", 0, match.start())+1, match.start()-65)
            end = text.find("\n", match.end())
            facts[label] = text[start:min(end if end >= 0 else len(text), match.end()+100)].strip()
    for f in findings:
        pos = text.find(f.clause_excerpt)
        if pos < 0 or not f.clause_excerpt:
            continue
        indexes = [i for i,(lo,hi) in enumerate(spans,1) if lo < pos+len(f.clause_excerpt) and hi > pos]
        category = CATEGORY.get(f.issue_type, "Other")
        spec = rules.get(f.standard_id)
        mapped = bool(spec and f.citation_status == "cited")
        confidence = min(f.confidence, 0.69) if not mapped else f.confidence
        row = dict(clause=", ".join(f"C{i}" for i in indexes), quote=f.clause_excerpt, category=category,
                   translation=getattr(f,"translation","") if ARABIC.search(f.clause_excerpt) else "",
                   severity=LABEL.get(f.severity,"Needs Board Review"), confidence=round(confidence*100),
                   basis="Text matched a configured screening rule." if f.detected_by=="rule" else "Model estimate from the quoted wording.",
                   reference=(f"{spec.standard_id} · {spec.title} · {spec.citation_ref}" if mapped else "Standard not verified in loaded library — requires manual board check"),
                   reason=f.rationale, question=QUESTIONS[category], redraft=f.remedial_wording)
        if confidence < .4:
            weak.append(row)
        else:
            rows.append(row)
            scores[category] += POINTS.get(f.severity,7)
    rows.sort(key=lambda r: (r['severity'] != LABEL['critical'], r['severity'] != LABEL['high']))
    kind = detect_document_type(text)
    for pattern, label in ((r"diminishing musharak|المشاركة المتناقصة","Diminishing Musharaka"),(r"murabaha[h]? to (?:the )?purchase orderer|المرابحة للآمر بالشراء","Murabaha to Purchase Orderer"),(r"مرابحة","Murabaha"),(r"مضاربة","Mudaraba"),(r"مشاركة","Musharaka"),(r"إجارة","Ijarah"),(r"استصناع","Istisna"),(r"عقد السلم","Salam"),(r"وكالة","Wakala"),(r"tenancy agreement|عقد إيجار","Tenancy"),(r"service agreement|عقد خدمات","Service Agreement"),(r"conventional loan agreement","Conventional Loan")):
        if re.search(pattern,text,re.I):
            kind = label
            break
    arabic = bool(ARABIC.search(text))
    missing = [k for k in FIELDS if k not in facts]
    if kind.lower() in ("mudaraba","mudarabah","musharaka","musharakah") and not re.search(r"profit.sharing ratio|share of (?:actual )?profits|نسبة الربح",text,re.I):
        missing.append("Agreed share of realised profit")
    if kind == "general":
        missing.insert(0,"Transaction type")
    return dict(type=kind if kind != "general" else "Unknown", facts=facts, missing=missing, rows=rows, observations=weak,
                score=None if partial or (arabic and not rows) else min(sum(scores.values()),100),
                categories={k:min(scores[k],100) for k in QUESTIONS}, clauses=len(spans), partial=partial, arabic=arabic, differences=bilingual_numbers(text,spans) if arabic else [],
                overlay=pack.code, overlay_note=OVERLAYS.get(pack.code,pack.label), library=len(rules), version=version,
                date=datetime.now(timezone.utc).date().isoformat())

# These literal indicators raise questions for the board. None establish a standard citation.
INDICATORS = (
    ("MAYSIR",r"payout (?:is )?determined solely by (?:chance|lottery)|تحدد الجائزة بالقرعة", "Is the payout dependent solely on chance?", "Document the underlying consideration and refer the payout mechanism to the board."),
    ("GHARAR",r"(?:price|asset|delivery date) (?:is |shall be )?to be agreed later|يحدد الثمن لاحقا", "An essential term appears to be deferred.", "Specify the relevant amount, asset or delivery date before execution."),
    ("RIBA",r"تستحق فوائد على المبلغ المتأخر", "The wording calls for interest on an overdue sum.", "Identify the recipient and submit the payment mechanism for board review."),
    ("TERMINATION",r"(?:may|can) (?:change|increase) (?:the )?(?:price|fees) without notice|يجوز زيادة السعر دون إشعار", "The wording permits a unilateral financial change.", "Require advance notice and written agreement for a change to the agreed price."),
)
GLOSSES = {"تحدد الجائزة بالقرعة":"The prize is determined by drawing lots.", "يحدد الثمن لاحقا":"The price is determined later.",
           "تستحق فوائد على المبلغ المتأخر":"Interest is due on the overdue amount.", "يجوز زيادة السعر دون إشعار":"The price may be increased without notice."}


def board_referrals(text, existing):
    from .audit_engine import EngineFinding
    from .standards import clause_ref_at
    for issue,pattern,reason,action in INDICATORS:
        for m in re.finditer(pattern,text,re.I):
            if re.search(r"(?:not|never|لا|لن)\s+$",text[max(0,m.start()-15):m.start()],re.I):
                continue
            if any(f.issue_type==issue and m.group() in f.clause_excerpt for f in existing):
                continue
            yield EngineFinding(clause_ref=clause_ref_at(text,m.start()), clause_excerpt=m.group(), issue_type=issue,
                                severity="referred", confidence=.55, rationale=reason, remedial_wording=action,
                                detected_by="rule", translation=GLOSSES.get(m.group(),""))


def sections(report):
    """Use the same report for the UI and downloadable board working paper."""
    rows = report["rows"]
    facts = report["facts"]
    score = report["score"]
    summary = [
        ("Contract type detected", report["type"]),
        ("Parties / role evidence", facts.get("Party roles","Confirm parties and capacities")),
        ("Price / payment evidence", facts.get("Price or payment structure","Confirm amount and schedule")),
        ("Shariah Risk Score – Assistive Only", f"{score}/100" if score is not None else "Withheld · insufficient coverage"),
        ("Board action", "Review " + ", ".join(f"{r['clause']} ({r['category']})" for r in rows[:3]) if rows else "No supported issue identified. Board confirmation is required."),
    ]
    yield "1. Executive summary", summary
    cards = []
    for r in rows + report["observations"]:
        label = "Observation – Low Confidence" if r in report["observations"] else r["severity"]
        cards.append((f"{r['clause']} · {r['category']} · {label}",r["quote"]))
        if ARABIC.search(r["quote"]):
            cards.append(("English translation · verify before relying",r["translation"] or "Qualified translation required."))
        cards.extend([("Rule",r["reference"]),("Confidence",f"{r['confidence']}% · {r['basis']}"),
                      ("Why it matters",r["reason"]),("Question for the board",r["question"]),("Suggested redraft",r["redraft"] or "Hold for board drafting instructions.")])
    yield "2. Clause audit",cards or [("Findings","No evidence-backed match within this screen.")]
    yield "3. Missing clauses", [("Confirm in full agreement and schedules",k) for k in report["missing"]] or [("Coverage","Evidence located for all identification fields. Confirm completeness.")]
    yield "4. Bilingual check",[("Language review","Arabic script detected. Compare obligations, amounts, dates and the prevailing-language clause with a bilingual reviewer. Equivalence remains unverified." if report["arabic"] else "No Arabic script detected in the extracted text.")] + [("Possible amount discrepancy",note) for note in report.get("differences",[])]
    yield "5. Audit trail for board",[("Screening record",f"{report['date']} UTC · {report['clauses']} text segments · {len(rows)} findings · {len(report['observations'])} low-confidence observations"),
                                      ("Active standards",f"{report['library']} entries · registry {report['version']}"),
                                      ("Jurisdiction overlay",report['overlay']+" · "+report['overlay_note']),
                                      ("Scoring","Critical 25 · potential 15 · board review 7 · capped at 100. Category totals are screening indicators."),
                                      ("Category scores"," · ".join(f"{k} {v}" for k,v in report["categories"].items()) if score is not None else "Withheld"),
                                      ("Coverage","Incomplete model coverage; board review required." if report["partial"] else "Automated screening of extracted text; verify source and incorporated schedules.")]
    yield "6. Disclaimer",[("Reviewer responsibility",DISCLAIMER+" "+SIGNOFF)]
