from pathlib import Path

import pytest
from sqlalchemy.exc import SQLAlchemyError
from streamlit.testing.v1 import AppTest

from clausewise import auth, english_law as law
from clausewise.audit_engine import run_audit
from clausewise.config import reset_settings_cache
from clausewise.db import reset_engine
from clausewise.providers import HeuristicProvider


@pytest.fixture
def ui(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(tmp_path / "accounts.db"))
    monkeypatch.setenv("LLM_PROVIDER", "heuristic")
    reset_settings_cache()
    reset_engine()
    import streamlit as st
    st.cache_resource.clear()
    app = AppTest.from_file(Path(__file__).resolve().parents[1] / "app.py").run()
    yield app
    reset_engine()
    reset_settings_cache()


def signup(app, password="Example-Private-123"):
    app.radio[0].set_value("Create account").run()
    for widget, value in zip(app.text_input, ["Test Org", "Reviewer", "demo@example.test", password]):
        widget.set_value(value)
    return app.button(key="FormSubmitter:signup-Create account").click().run()


def button(app, label):
    return next(b for b in app.button if b.label == label)


def test_signup_review_logout_login(ui):
    signup(ui)
    assert ui.success and ui.header[0].value == "Review a contract"
    button(ui, "Load the sample").click().run()
    button(ui, "Run Shari'ah review").click().run()
    assert not ui.exception and any("SS-3" in x.value for x in ui.markdown)
    ui.radio[0].set_value("Conventional contract law").run()
    ui.selectbox[0].set_value("England and Wales")
    ui.selectbox[1].set_value(law.SERVICES)
    ui.text_area[0].set_value("7.1 We exclude liability for death caused by negligence.")
    button(ui, "Run conventional review").click().run()
    assert not ui.exception and any("CRA 2015 s.65" in x.value for x in ui.markdown)
    button(ui, "Sign out").click().run()
    signup(ui)
    assert "exists" in ui.error[0].value
    ui.radio[0].set_value("Sign in").run()
    ui.text_input[0].set_value("demo@example.test")
    ui.text_input[1].set_value("Example-Private-123")
    button(ui, "Sign in").click().run()
    assert ui.header[0].value == "Review a contract" and not ui.exception


def test_short_password(ui):
    signup(ui, "Short1")
    assert "12 characters" in ui.error[0].value


def test_storage_error(ui, monkeypatch):
    def unavailable(*args, **kwargs):
        raise SQLAlchemyError("private details")
    monkeypatch.setattr(auth, "create_session", unavailable)
    signup(ui)
    assert "storage" in ui.error[0].value and "private" not in ui.error[0].value
    monkeypatch.undo()
    # Database rollback is also covered by the successful transaction test.


@pytest.mark.parametrize("profile,clause,reference", [
    (law.SERVICES, "We exclude liability for death caused by negligence.", "s.65"),
    (law.SERVICES, "The duty of reasonable care and skill is excluded.", "s.57"),
    (law.GOODS, "We disclaim satisfactory quality.", "s.31"),
    (law.BUSINESS, "Liability for negligence is capped.", "s.2"),
    (law.BUSINESS, "We exclude liability for breach.", "s.3"),
    (law.BUSINESS, "The author assigns copyright to the client.", "s.90"),
    (law.SERVICES, "We may vary the terms at any time.", "s.62"),
    (law.SERVICES, "Nothing in this agreement excludes liability for death or personal injury caused by negligence.", None),
    (law.BUSINESS, "The parties meet monthly.", None),
    (law.BUSINESS, "We may vary the terms at any time.", None),
    (law.GOODS, "The duty of reasonable care and skill is excluded.", None),
])
def test_local_rules(profile, clause, reference):
    result = law.review("2.3 " + clause, profile)
    if reference:
        finding, = result.findings
        assert reference in finding.standard_id and finding.clause_ref == "2.3"
        assert clause in finding.clause_excerpt and finding.citation_ref.startswith("https://www.legislation.gov.uk/")
    else:
        assert not result.findings


def test_uncertain_inputs():
    assert law.review("", law.GOODS).status == "refused"
    assert law.review("Part one only", law.GOODS, truncated=True).status == "refused"
    with pytest.raises(ValueError):
        law.review("An agreement", "unknown")


def test_shariah_negation():
    result = run_audit("3.1 No default interest shall accrue.", provider=HeuristicProvider())
    assert not result.findings and result.status == "succeeded"


@pytest.mark.parametrize("place", ["the Province of Quebec", "Québec", "Scotland", "New York"])
def test_conflicting_governing_law_stops_statutory_review(place):
    result = law.review(f"The client only pays for authorized hours worked up to the time notice is received.\n"
                        f"8. Governing Law\nThis agreement is governed by the laws of {place}.\n"
                        "Client Signature: __________\nWe exclude liability for negligence.", law.BUSINESS)
    assert result.status == "refused" and result.refusal_reason == "governing_law_conflict"
    assert place in result.summary and "Payment on termination" in result.summary and "Execution" in result.summary
    assert not result.findings


def test_zero_hits_explains_coverage_without_treating_address_as_choice_of_law():
    result = law.review("The client lives in Quebec. This agreement is governed by the laws of England and Wales.", law.SERVICES)
    assert result.status == "succeeded" and not result.findings
    assert "No wording triggered" in result.summary and "CRA 2015 s.65" in result.summary


def test_governing_law_pause_visible_before_signoff(ui):
    signup(ui)
    ui.radio[0].set_value("Conventional contract law").run()
    ui.selectbox[0].set_value("England and Wales")
    ui.selectbox[1].set_value(law.SERVICES)
    ui.text_area[0].set_value("This agreement is governed by the laws of the Province of Quebec.")
    button(ui, "Run conventional review").click().run()
    assert not ui.exception and any("paused" in w.value for w in ui.warning)
    assert any("Quebec" in item.value for item in ui.markdown)
    assert not any(b.label == "Record disposition" for b in ui.button)


def test_quebec_retainer_workflow(ui):
    signup(ui)
    ui.radio[0].set_value("Conventional contract law").run()
    ui.selectbox[0].set_value(law.QUEBEC).run()
    ui.selectbox[1].set_value(law.RETAINER)
    ui.text_area[0].set_value("Either party may terminate this trial agreement at any time by written notice. "
                              "The Client will only pay for authorized hours actually worked up to the time notice is received.\n"
                              "This agreement is governed by the laws of the Province of Quebec.")
    button(ui, "Run conventional review").click().run()
    cards = " ".join(x.value for x in ui.markdown)
    assert not ui.exception and "code s.48" in cards and "code s.99" in cards and "CRA 2015" not in cards


def test_quebec_pack_limits():
    review = lambda text: law.review(text, law.RETAINER, jurisdiction=law.QUEBEC)
    assert review("The client may terminate at any time.").findings == []
    assert review("This agreement is governed by English law.").status == "refused"
    with pytest.raises(ValueError):
        law.review("The lawyer may withdraw.", law.GOODS, jurisdiction=law.QUEBEC)


def test_switch_from_paused_report_to_structured_quebec_review(ui):
    signup(ui)
    ui.radio[0].set_value("Conventional contract law").run()
    ui.selectbox[0].set_value("England and Wales").run()
    ui.selectbox[1].set_value(law.SERVICES)
    ui.text_area[0].set_value("Either party may terminate at any time by written notice. "
                              "The client pays for authorized hours.\nThis agreement is governed by the laws of Quebec.")
    button(ui, "Run conventional review").click().run()
    button(ui, "Review this as a Québec lawyer engagement").click().run()
    assert not ui.exception
    result = [item.value for item in ui.markdown]
    assert result.count("**Rule**") == 2 and result.count("**Proposed amendment**") == 2
    assert any("serious reasons" in item for item in result)
    assert ui.selectbox[0].value == law.QUEBEC


def test_express_prohibition_is_not_unrestricted_withdrawal():
    result = law.review("The lawyer may not terminate at any time.", law.RETAINER, jurisdiction=law.QUEBEC)
    assert not result.findings


@pytest.mark.parametrize("jurisdiction,profile", [("England and Wales", law.SERVICES), (law.QUEBEC, law.RETAINER)])
def test_report_pasted_back_is_not_contract_evidence(jurisdiction, profile):
    contract = ("The Client pays for authorized hours until receipt of notice.\n"
                "This agreement is governed by the laws of the Province of Quebec.")
    previous = law.review(contract, law.SERVICES)
    result = law.review(previous.summary, profile, jurisdiction=jurisdiction)
    assert result.status == "refused" and result.refusal_reason == "review_as_input"
    assert not result.findings and "Payment on termination" not in result.summary
    assert "original contract" in result.review_reason


def test_quoted_contract_still_offers_quebec_route():
    result = law.review("Clause 8 reads “This agreement is governed by the laws of the Province of Quebec”.", law.SERVICES)
    assert result.review_reason.startswith("For an English-language Québec")
    assert "””" not in result.summary


def test_quebec_fee_heading_alone_is_not_evidence():
    assert law.retainer_findings("3. Hourly Rate & Spending Cap\n4. Governing Law") == []


def test_fee_evidence_quotes_actual_rate_cap_and_authorisation():
    lines = ["The Lawyer will charge CAD 175.50 per hour.",
             "Fees shall not exceed $950 without prior approval.",
             "The client will only pay for authorized hours."]
    result = law.retainer_findings("3. Hourly Rate & Spending Cap\n" + "\n".join(lines))
    assert len(result) == 1
    assert result[0].clause_excerpt == "\n\n".join(lines)
    assert "175.50 per hour." in result[0].clause_excerpt
    assert "total invoice" in result[0].rationale and "approval record" in result[0].rationale


def test_only_configured_developer_workspace_can_run_fourth_review(ui, monkeypatch):
    from clausewise.db import session_scope
    from clausewise.models import Tenant
    from clausewise.repository import DocumentInput, execute_audit, record_usage, quota_decision_for
    from clausewise.errors import QuotaExceeded
    signup(ui)
    with session_scope() as session:
        owner = session.query(Tenant).one()
        other = auth.register_workspace(session, company="Other", full_name="Other", email="other@example.test", password="Example-Private-123").tenant
        for tenant in (owner, other):
            record_usage(session, tenant_id=tenant.id, kind="audit", quantity=3)
        session.flush()
        assert not quota_decision_for(session, owner).allowed
        monkeypatch.setenv("DEVELOPER_WORKSPACE_ID", owner.id)
        reset_settings_cache()
        doc = DocumentInput.from_text("The supplier charges an hourly rate of $100.")
        result = execute_audit(session, tenant=owner, document=doc, legal_profile=law.SERVICES, jurisdiction="England and Wales")
        session.flush()
        assert result.status == "succeeded" and quota_decision_for(session, owner).used == 4
        assert owner.plan == "free"
        with pytest.raises(QuotaExceeded):
            execute_audit(session, tenant=other, document=doc, legal_profile=law.SERVICES, jurisdiction="England and Wales")


def test_commercial_brief_anchors_claims_and_separates_forum():
    from clausewise.commercial import build_memo
    doc = ("Governed by the laws of Québec.\nClient will only pay for authorized hours.\n"
           "See clause 9 and Schedule B.\nClient Signature: __________")
    result = build_memo(doc, "Client / buyer", "CAD 450", "Payment", "Québec", [])
    issue, = result["issues"]
    assert issue["line"] == 2 and issue["quote"] in doc and "Your final bill" in issue["risk"]
    assert result["value"] == "CAD 450" and not result["forum"] and result["score"] == 5
    assert any("Schedule B" in item for item in result["hygiene"])
    assert any("reference: 9" in item for item in result["hygiene"])
    assert result["gaps"] and result["priorities_list"]
    assert not build_memo(doc + "\nNotice is deemed received on delivery.", "Both parties", "", "", "Québec", [])["gaps"]


def test_conventional_ui_persists_negotiation_brief(ui):
    signup(ui)
    ui.radio[0].set_value("Conventional contract law").run()
    ui.selectbox[0].set_value("England and Wales").run()
    ui.selectbox[1].set_value(law.SERVICES)
    ui.text_area[0].set_value("The supplier may change the price without notice.")
    button(ui, "Run conventional review").click().run()
    assert not ui.exception and any(e.value == "Commercial review" for e in ui.subheader)
    assert any("One-sided changes" in e.value for e in ui.markdown)
    assert any("Fallback position" in e.value for e in ui.markdown)


def test_public_board_demo_requires_no_credentials(ui):
    button(ui, "Explore a sample board review").click().run()
    assert not ui.exception
    assert {s.value for s in ui.subheader} >= {"1. Executive summary","2. Clause audit","6. Disclaimer"}
    from clausewise.db import session_scope
    from clausewise.models import Contract, UsageEvent
    with session_scope() as session:
        assert session.query(Contract).count() == session.query(UsageEvent).count() == 0


def test_board_exact_evidence_and_scoring():
    from ui.pages import SAMPLE_CONTRACT
    report = run_audit(SAMPLE_CONTRACT, provider=HeuristicProvider()).board_report
    rows = report["rows"]
    assert rows and all(row["quote"] in SAMPLE_CONTRACT and row["clause"] for row in rows)
    weights = {"Critical Issue Requiring Board Review":25,"Potential Issue":15,"Needs Board Review":7}
    assert report["score"] == min(100,sum(weights[row["severity"]] for row in rows))
    assert report["library"] > 0 and report["overlay"] == "GLOBAL"


def test_arabic_referral_preserves_source_and_bilingual_disagreement():
    doc = "1. Price: USD 500.\n١. الثمن ٦٠٠ دولار.\n٢. تستحق فوائد على المبلغ المتأخر"
    result = run_audit(doc, provider=HeuristicProvider(), jurisdiction="UK")
    report = result.board_report
    assert report["differences"] and "600" in report["differences"][0]
    row, = report["rows"]
    assert row["quote"] in doc and row["translation"] == "Interest is due on the overdue amount."
    assert row["clause"] == "C3" and "manual board check" in row["reference"]
    assert report["score"] == 7


def test_empty_arabic_screen_withholds_score():
    result = run_audit("اتفق الطرفان على هذا النص.",provider=HeuristicProvider())
    assert result.board_report["score"] is None


def test_report_confidence_boundary():
    from clausewise.board import build_report
    from clausewise.audit_engine import EngineFinding
    from clausewise.standards import get_pack
    f = EngineFinding(clause_excerpt="example",confidence=.39,severity="critical")
    record = build_report("example",[f],{},get_pack("GLOBAL"),"test")
    assert len(record["observations"]) == 1 and not record["rows"] and record["score"] == 0


def test_negotiation_prioritises_material_terms_over_renewal():
    from clausewise.commercial import build_memo
    doc = "The agreement automatically renews.\nThe forum is selected solely by the provider."
    memo = build_memo(doc,"Client / buyer","","renewal","England and Wales",[])
    assert memo["priorities_list"][0] == "Choice of forum by one party"
    assert memo["requests"][0] == memo["issues"][1]["amendment"]


def test_html_board_export_preserves_original_and_escapes_contract_markup():
    from ui.components import _report_html, _report_markdown
    text = "1. Buyer <example>\n2. تستحق فوائد على المبلغ المتأخر"
    report = run_audit(text,provider=HeuristicProvider()).board_report
    data = {"board":report,"title":"Trial","brand":"Example","meta":[]}
    html, md = _report_html(data), _report_markdown(data)
    for output in (html,md):
        assert "تستحق فوائد على المبلغ المتأخر" in output and "Reviewer sign-off" in output and "Bilingual check" in output
    assert "&lt;example&gt;" in html and "<example>" not in html


@pytest.mark.parametrize("wording",["The support allowance is ten visits per annum.",
    "The seller discloses a fixed mark-up of 5% on cost.","Sukuk documents are available for inspection.",
    "The parties exchanged a draft prior to the execution of the agreement."])
def test_neutral_terms_do_not_trigger_penalty_or_ownership_findings(wording):
    result = run_audit(wording,provider=HeuristicProvider())
    assert not result.findings
