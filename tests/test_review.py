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
