"""Distribution Rate Case workbench (v1). Plain-language UI, Excel-first data entry.
Deployed 2026-10-14: exec insights, gas compare, company logos.
"""
import os
import re
import uuid
from datetime import date, datetime, timedelta
from io import BytesIO

from fastapi import FastAPI, Request, Depends, UploadFile, File, Form
from fastapi.responses import HTMLResponse, StreamingResponse, RedirectResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

import hashlib

import database
from database import init_db, get_db
from models import (Utility, ServiceArea, Case, ThreeWayPosition, TariffRider, Document,
                    EarnedROE, DiscoveryRequest, ExpertWitness, Scenario, ScenarioAdjustment,
                    Milestone, IntervenorPosition)
import seed as seed_module
import excel_templates
import excel_import
import charts

app = FastAPI(title="Rate Case Workbench")
templates = Jinja2Templates(directory=os.path.join(os.path.dirname(__file__), "templates"))
app.mount("/static", StaticFiles(directory=os.path.join(os.path.dirname(__file__), "static")), name="static")

# Company logos for the Compare page, keyed by utility name.
UTILITY_LOGOS = {
    "AES Ohio": "aes.svg",
    "AEP Ohio": "aep.svg",
    "AEP Ohio Transmission Company": "aep.svg",
    "Duke Energy Ohio (Electric)": "duke.svg",
    "Duke Energy Ohio (Gas)": "duke.svg",
    "FirstEnergy": "firstenergy.svg",
    "Columbia Gas of Ohio": "columbia.svg",
    "CenterPoint Energy Ohio": "nationalfuel.svg",
    "Enbridge Gas Ohio": "enbridge.svg",
}

STAGE_LABELS = {"as_filed": "As filed", "staff": "Staff", "final_or_stip": "Final / stipulation"}
STATUS_LABELS = {"decided": "Decided", "pending": "In progress",
                 "stipulated": "Settlement filed - waiting on decision"}
TYPE_LABELS = {"historical": "Historical", "prospective": "Prospective",
               "tariff": "Tariff", "rider": "Rider", "other": "Other proceeding"}
DISP_LABELS = {"roll_into_base": "Rolls into base rates", "standalone": "Stays separate",
               "undecided": "Undecided"}
RIDER_STATUS_LABELS = {"effective": "In rates now", "proposed": "Proposed", "terminated": "Ended"}
DR_TYPE_LABELS = {"data_request": "DR", "interrogatory": "Interrogatory",
                  "production": "Request for production", "admission": "Request for admission",
                  "deposition": "Deposition", "motion": "Motion", "other": "Other"}
DR_STATUS_LABELS = {"open": "Open", "in_progress": "In progress", "in_review": "In review",
                    "complete": "Complete", "withdrawn": "Withdrawn"}
EXPERT_SIDE_LABELS = {"utility": "Ours", "staff": "Staff", "intervenor": "Intervenor"}
EXPERT_STATUS_LABELS = {"retained": "Retained", "drafting": "Drafting", "filed": "Filed",
                        "testified": "Testified", "withdrawn": "Withdrawn"}
KIND_LABELS = {"hearing": "Hearing", "testimony": "Testimony due", "comments": "Comments due",
               "filing": "Filing due", "decision": "Decision", "deadline": "Deadline"}
TEST_PERIOD_LABELS = {"historic": "Historic test year",
                      "historic_adjusted": "Historic + pro forma adjustments",
                      "future_test_year": "Future test year",
                      "multiyear_plan": "Multi-year rate plan",
                      "formula_rate": "Formula rate"}
RB_METHOD_LABELS = {"average_13mo": "13-month average", "year_end": "Year-end"}
ROE_METHOD_LABELS = {"dcf": "DCF", "capm": "CAPM", "risk_premium": "Risk premium",
                     "comparable_earnings": "Comparable earnings", "other": "Other"}
RISK_LABELS = {"low": "Low — likely flies", "medium": "Medium — a fight",
               "high": "High — dead on arrival", "unrated": "Not rated yet"}
ADJ_CAT_LABELS = {"annualization": "Annualization", "normalization": "Normalization",
                  "known_measurable": "Known & measurable", "other": "Other"}

# Utility featured as the model at the top of the dashboard.
MODEL_UTILITY = "AES Ohio"

_pending_imports = {}  # token -> (kind, rows)


@app.on_event("startup")
def startup():
    init_db()
    db = database.SessionLocal()
    try:
        if db.query(Utility).count() == 0:
            seed_module.seed()
        else:
            # One-time correction: ensure gas utilities carry sector="gas"
            # (older seeds left them as electric/default).
            for name in ("Duke Energy Ohio (Gas)", "CenterPoint Energy Ohio",
                         "Enbridge Gas Ohio", "Columbia Gas of Ohio"):
                u = db.query(Utility).filter(Utility.name == name).first()
                if u and u.sector != "gas":
                    u.sector = "gas"
            # One-time correction: record the stated AES 25-0958 equity
            # ratios as numbers (transcribed from the capital-structure
            # strings already on file) so EPS translation can run. As-filed
            # stays blank: its "~52% (implied)" is derived, not stated.
            # Only fills blanks, never overwrites.
            from models import Case as _Case95, ThreeWayPosition as _TWP
            c95 = db.query(_Case95).filter(
                _Case95.docket == "25-0958-EL-AIR").first()
            if c95:
                for stage, ratios in (
                        ("staff", {"TY1 2027": 50.0, "TY2 2028": 50.0,
                                   "TY3 2029": 50.0}),
                        ("final_or_stip", {"TY1 2027": 53.37,
                                           "TY2 2028": 52.00,
                                           "TY3 2029": 50.50})):
                    for period, eq in ratios.items():
                        p = db.query(_TWP).filter(
                            _TWP.case_id == c95.id, _TWP.stage == stage,
                            _TWP.period == period).first()
                        if p and p.equity_ratio is None:
                            p.equity_ratio = eq
            # One-time correction: populate FirstEnergy 24-0468-EL-AIR positions
            # (as-filed $190M / 10.8% ROE; final $34M / 9.63% ROE per PUCO order).
            from models import Case, ThreeWayPosition
            c46 = db.query(Case).filter(Case.docket == "24-0468-EL-AIR").first()
            if c46:
                for stage, rev, roe, notes in [
                    ("as_filed", 190.0, 10.8, "As-filed 5/31/2024. $4.3B rate base."),
                    ("final_or_stip", 34.0, 9.63, "PUCO order 11/19/2025. Net $34M increase."),
                ]:
                    p = db.query(ThreeWayPosition).filter(
                        ThreeWayPosition.case_id == c46.id,
                        ThreeWayPosition.stage == stage,
                        ThreeWayPosition.period.is_(None)).first()
                    if not p:
                        p = ThreeWayPosition(case_id=c46.id, stage=stage, period=None)
                        db.add(p)
                    p.revenue_change = rev
                    p.roe = roe
                    p.notes = notes
            # One-time correction: Columbia Gas formal filing 26-0965-GA-AIR
            # (filed 10/19/2026) replaces the pre-filing TBD placeholder.
            from models import Document
            tbd = db.query(Case).filter(Case.docket == "TBD (pre-filing 2026-09-18)").first()
            if tbd:
                db.query(ThreeWayPosition).filter(ThreeWayPosition.case_id == tbd.id).delete()
                db.query(Document).filter(Document.case_id == tbd.id).delete()
                db.delete(tbd)
                db.flush()
            col = db.query(Utility).filter(Utility.name == "Columbia Gas of Ohio").first()
            c965 = db.query(Case).filter(Case.docket == "26-0965-GA-AIR").first()
            if col and not c965:
                c965 = Case(docket="26-0965-GA-AIR", utility_id=col.id,
                            case_type="historical", status="pending",
                            date_filed="2026-10-19",
                            notes="Formal base rate case application filed 10/19/2026. "
                                  "Companion dockets 26-0966-GA-ATA, 26-0967-GA-UNC, "
                                  "26-0968-GA-AAM.")
                db.add(c965)
                db.flush()
            if c965:
                for period, rev, cod in (("TY1 2028", 158.8, 5.18),
                                         ("TY2 2029", 103.2, 5.28),
                                         ("TY3 2030", 89.3, 5.37)):
                    p = db.query(ThreeWayPosition).filter(
                        ThreeWayPosition.case_id == c965.id,
                        ThreeWayPosition.stage == "as_filed",
                        ThreeWayPosition.period == period).first()
                    if not p:
                        db.add(ThreeWayPosition(
                            case_id=c965.id, stage="as_filed", period=period,
                            revenue_change=rev, roe=10.25, equity_ratio=51.50,
                            cost_of_debt=cod,
                            capital_structure="51.50% common equity / 48.50% long-term debt"))
            # Gap-fill for 26-0965-GA-AIR (2026-10-26): the block above created
            # the case and its three as-filed positions but left test_year,
            # position notes, and the FTY1 gross revenue requirement blank.
            # Fill them from the filed application (same figures as seed.py);
            # rate base stays blank — the pleading narrative does not state it.
            if c965:
                c965.test_year = "FTY1 CY2028; FTY2 CY2029; FTY3 CY2030"
                for period, notes in (
                    ("TY1 2028",
                     "ROE 10.25% (low end of 10.25-11.25% Brattle range, witness Ann "
                     "Bulkley). WACC 7.79%. FTY1 increase inclusive of capital-rider "
                     "roll-in = $604.5M (58.40%); the 158.8 figure recognizes rider "
                     "termination. Capex $1,101.9M; new SGS-2 rate class (300-600 Mcf); "
                     "MGP environmental cost recovery (deferral capped at $24,997,442.98). "
                     "Source: application pp.7-11 (doc pp.5-9)."),
                    ("TY2 2029",
                     "WACC 7.84%. Capex $1,055.0M. FTY2 increase 5.53% (4.50% incl. rider "
                     "roll-in framing: 6.25%). Source: application pp.7-11 (doc pp.5-9)."),
                    ("TY3 2030",
                     "WACC 7.88%. Capex $934.4M. FTY3 increase 4.50% (incl. rider roll-in "
                     "framing: 5.05%). Source: application pp.7-11 (doc pp.5-9).")):
                    p = db.query(ThreeWayPosition).filter(
                        ThreeWayPosition.case_id == c965.id,
                        ThreeWayPosition.stage == "as_filed",
                        ThreeWayPosition.period == period).first()
                    if p:
                        p.notes = notes
                        if period == "TY1 2028":
                            p.revenue_requirement = 604.5
            # Tier 2 open-docket records (2026-10-29): non-rate-case proceedings
            # tracked as milestones only — no rate-case build, no positions.
            # Same records as seed.py; create-if-missing so existing production
            # DBs (which never re-run seed) pick them up on startup.
            for docket, util_name, notes in (
                ("26-0974-EL-SSO", "AES Ohio",
                 "Tier 2 docket record — milestones only, no rate-case build. "
                 "AES Ohio Market Rate Offer / Standard Service Offer case. "
                 "Companion dockets 26-0975-EL-RDR, 26-0976-EL-AAM. "
                 "Staff Report was due 10/16/2026; intervention deadline closed "
                 "10/23/2026; prehearing 10/28/2026 (10 AM, Room 11-C). "
                 "Next milestone: evidentiary hearing 11/12/2026 (10 AM, Room 11-A)."),
                ("26-0755-EL-ATA", "Duke Energy Ohio (Electric)",
                 "Tier 2 docket record — milestones only, no rate-case build. "
                 "Duke Energy Ohio data-center / large-load tariff proposal "
                 "(metering and cost-responsibility options; OCC backs 100% "
                 "data-center payment of dedicated line-extension/substation costs). "
                 "Comments filed 10/22/2026. "
                 "Next milestone: replies and interventions due 11/12/2026."),
                ("26-0505-EL-FOR", "AES Ohio",
                 "Tier 2 docket record — milestones only, no rate-case build. "
                 "AES Ohio long-term forecast docket. ALJ Entry 10/14/2026 "
                 "(Marcelletti) granted expedited continuance. "
                 "Next milestones: intervenor testimony 12/14/2026; discovery "
                 "cutoff 12/28/2026; Staff testimony 1/5/2027; hearing 1/12/2027.")):
                u = db.query(Utility).filter(Utility.name == util_name).first()
                if u and not db.query(Case).filter(Case.docket == docket).first():
                    db.add(Case(docket=docket, utility_id=u.id,
                                case_type="other", status="pending", notes=notes))
            # Full 8-utility open-docket sweep (2026-11-02): shared with
            # seed.py so existing production DBs pick the sweep up on
            # startup. Create-if-missing, same as the pilot above.
            for docket, util_name, notes in seed_module.SWEEP_TIER2:
                u = db.query(Utility).filter(Utility.name == util_name).first()
                if u and not db.query(Case).filter(Case.docket == docket).first():
                    db.add(Case(docket=docket, utility_id=u.id,
                                case_type="other", status="pending", notes=notes))
            # Nov 17, 2026 DIS new-case sweep: shared with seed.py so
            # existing production DBs pick the new cases up on startup.
            # Create-if-missing, same as above. The AEP Ohio Transmission
            # Company utility is created first so its case (26-1078-EL-BNR)
            # is not skipped on DBs seeded before it existed.
            seed_module.get_or_create_utility(db, "AEP Ohio Transmission Company")
            for docket, util_name, notes in seed_module.SWEEP_TIER2_NOV17:
                u = db.query(Utility).filter(Utility.name == util_name).first()
                if u and not db.query(Case).filter(Case.docket == docket).first():
                    db.add(Case(docket=docket, utility_id=u.id,
                                case_type="other", status="pending", notes=notes))
            # Nov 27, 2026 DIS sweep + Columbia alt-regulation follow-up:
            # shared with seed.py so existing production DBs pick the new
            # cases up on startup. Create-if-missing, same as above.
            for docket, util_name, notes in seed_module.SWEEP_TIER2_NOV27:
                u = db.query(Utility).filter(Utility.name == util_name).first()
                if u and not db.query(Case).filter(Case.docket == docket).first():
                    db.add(Case(docket=docket, utility_id=u.id,
                                case_type="other", status="pending", notes=notes))
            # Phase 1 deadline machine (2026-10-29): structured milestones for
            # open cases, shared with seed.py so existing production DBs get
            # the same calendar. Create-if-missing, same as Tier 2 above.
            for docket, label, due, kind, notes in seed_module.PHASE1_MILESTONES:
                mc = db.query(Case).filter(Case.docket == docket).first()
                if mc and not db.query(Milestone).filter(
                        Milestone.case_id == mc.id, Milestone.label == label,
                        Milestone.due_date == due).first():
                    db.add(Milestone(case_id=mc.id, label=label, due_date=due,
                                     kind=kind, notes=notes))
            # One-time corrections for milestone notes on existing DBs
            # (ensure_milestone is create-if-missing only, so note updates
            # need explicit blocks). Mirrors seed.py; both are idempotent.
            # (a) Columbia 11/16/2026 supplementals: rename the milestone
            # seeded 11/17 under its "PAST DUE, filing unverified" label.
            # The seed.py rename never reached production (seed() only runs
            # on empty DBs) — this block applies it on startup.
            _c0965 = db.query(Case).filter(Case.docket == "26-0965-GA-AIR").first()
            if _c0965:
                _m0965 = db.query(Milestone).filter(
                    Milestone.case_id == _c0965.id,
                    Milestone.label.like("%PAST DUE, filing unverified%"),
                    Milestone.due_date == "2026-11-16").first()
                if _m0965:
                    _m0965.label = ("Supplemental documentation filed (EJO-4/EJO-5, "
                                    "corrected Exhibit F Attachment 1, TLS-3)")
                    _m0965.kind = "filing"
                    _m0965.notes = ("Filed 11/16/2026 by Eric B. Gallon for Columbia "
                                    "Gas of Ohio — six Gallon filings: Confidential "
                                    "Attachment EJO-4 and EJO-5; Confidential Rate of "
                                    "Return Summary Schedules D-1.B through D-5.B; "
                                    "Confidential Application — Exhibit F Attachment 1; "
                                    "Confidential Testimony — Attachment TLS-3 "
                                    "(Shaeffer); public versions of Exhibit F "
                                    "Attachment 1 and NiSource Schedule Ds. Also filed "
                                    "11/16/2026 by Matthew R. Pritchard for Columbia: "
                                    "Supplemental Information for Schedules B-3.2, "
                                    "B-3.3, B-4, C-3.2, C-3.3, C-3.5, C-3.6, E-3.3, "
                                    "E-4.1, E-4.2 and Schedules E-2.2 and E-2.3. "
                                    "Verified on DIS 11/17/2026; Pritchard filings "
                                    "verified on DIS 11/20/2026.")
            # (b) AES 26-0505 11/23/2026 notice-of-intent deadline passed
            # with zero notices filed.
            _m0505 = db.query(Milestone).join(Case).filter(
                Case.docket == "26-0505-EL-FOR",
                Milestone.label == "Notice of intent to intervene due",
                Milestone.due_date == "2026-11-23").first()
            if _m0505 and "ZERO notices" not in (_m0505.notes or ""):
                _m0505.notes = ((_m0505.notes + " " if _m0505.notes else "") +
                                "Deadline passed with ZERO notices of intent to "
                                "intervene filed in the docket as of 11/27/2026. "
                                "Verified on DIS 11/27/2026.")
            # Phase 3 intervenor positions (2026-11-02 DIS extraction):
            # verified rows only, shared with seed.py. Create-if-missing
            # on case + intervenor + issue.
            for row in seed_module.INTERVENOR_POSITIONS:
                (docket, intervenor, issue, summary, value, doc, sdate,
                 notes) = row
                ic = db.query(Case).filter(Case.docket == docket).first()
                if ic and not db.query(IntervenorPosition).filter(
                        IntervenorPosition.case_id == ic.id,
                        IntervenorPosition.intervenor == intervenor,
                        IntervenorPosition.issue == issue).first():
                    db.add(IntervenorPosition(
                        case_id=ic.id, intervenor=intervenor, issue=issue,
                        summary=summary, value_text=value, source_doc=doc,
                        source_date=sdate, notes=notes))
            # Gas position extraction (2026-10-29): positions for the seven
            # gas cases that had case rows but no build, shared with
            # seed.py. Create-if-missing so existing production DBs pick
            # them up on startup.
            for docket, stage, kw in seed_module.GAS_POSITIONS:
                gc = db.query(Case).filter(Case.docket == docket).first()
                if gc and not db.query(ThreeWayPosition).filter(
                        ThreeWayPosition.case_id == gc.id,
                        ThreeWayPosition.stage == stage,
                        ThreeWayPosition.period.is_(None)).first():
                    db.add(ThreeWayPosition(case_id=gc.id, stage=stage,
                                            period=None, **kw))
            # Correct the two case notes the extraction supersedes.
            c83 = db.query(Case).filter(Case.docket == "24-0832-GA-AIR").first()
            if c83 and c83.notes and "NOT verified from the application" in c83.notes:
                c83.notes = c83.notes.replace(
                    "Requested revenue ~$100M per secondary sources "
                    "(NOT verified from the application).",
                    "Requested $99.5M per State Affairs report of the filing.")
            c1097 = db.query(Case).filter(Case.docket == "25-1097-GA-AIR").first()
            if c1097 and c1097.notes and "144.6M" not in c1097.notes:
                c1097.notes = c1097.notes.replace(
                    "Requested vs. approved revenue not shown on docket card.",
                    "Stipulation proposes ~$144.6M at 7.14% overall return / "
                    "9.59% ROE vs ~$163.1M requested (Brakey Energy report).")
            db.commit()
    finally:
        db.close()


# ---------------------------------------------------------------- auth gate
# Set APP_PASSWORD in the environment to lock the app behind a team sign-in
# (required before any public hosting). The cookie holds a hash of the
# password, not the password itself. Leave APP_PASSWORD unset for open
# local/dev access.
_AUTH_COOKIE = "rcw_auth"
_AUTH_FREE_PATHS = {"/login", "/logout", "/healthz"}


def _app_password():
    return os.environ.get("APP_PASSWORD", "")


def _auth_token():
    pw = _app_password()
    return hashlib.sha256(pw.encode()).hexdigest() if pw else ""


def _is_authed(request: Request):
    return bool(_app_password()) and request.cookies.get(_AUTH_COOKIE) == _auth_token()


@app.middleware("http")
async def auth_gate(request: Request, call_next):
    if _app_password() and request.url.path not in _AUTH_FREE_PATHS and not _is_authed(request):
        return RedirectResponse(url="/login", status_code=303)
    return await call_next(request)


@app.get("/healthz")
def healthz():
    return JSONResponse({"ok": True})


@app.get("/login", response_class=HTMLResponse)
def login_form(request: Request):
    if not _app_password():
        return RedirectResponse("/", status_code=303)
    return templates.TemplateResponse(request, "login.html", {"request": request, "error": ""})


@app.post("/login")
def login(request: Request, password: str = Form("")):
    if _app_password() and password == _app_password():
        resp = RedirectResponse("/", status_code=303)
        resp.set_cookie(_AUTH_COOKIE, _auth_token(), httponly=True, samesite="lax",
                        max_age=30 * 24 * 3600)
        return resp
    return templates.TemplateResponse(
        request, "login.html",
        {"request": request, "error": "Hmm, that's not it — try again."},
        status_code=401)


@app.get("/logout")
def logout():
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie(_AUTH_COOKIE)
    return resp


# ---------------------------------------------------------------- helpers

def _case_sort_key(c):
    return (c.date_order or "", c.date_filed or "")


def latest_case_for(db, utility):
    cases = db.query(Case).filter(Case.utility_id == utility.id).all()
    if not cases:
        return None
    return max(cases, key=_case_sort_key)


def final_position(db, case):
    if not case:
        return None
    return (db.query(ThreeWayPosition)
            .filter(ThreeWayPosition.case_id == case.id,
                    ThreeWayPosition.stage == "final_or_stip")
            .order_by(ThreeWayPosition.period).first())


def dashboard_cards(db):
    cards = []
    for u in db.query(Utility).order_by(Utility.name).all():
        lc = latest_case_for(db, u)
        auth_case = None
        for c in sorted(db.query(Case).filter(Case.utility_id == u.id).all(),
                        key=_case_sort_key, reverse=True):
            if c.status != "pending" and final_position(db, c):
                auth_case = c
                break
        fp = final_position(db, auth_case) if auth_case else None
        n_cases = db.query(Case).filter(Case.utility_id == u.id).count()
        n_riders = db.query(TariffRider).filter(TariffRider.utility_id == u.id).count()
        cards.append({"utility": u, "latest": lc, "auth_case": auth_case, "auth": fp,
                      "n_cases": n_cases, "n_riders": n_riders,
                      "is_model": u.name == MODEL_UTILITY,
                      "logo": UTILITY_LOGOS.get(u.name)})
    # Model utility leads the dashboard.
    cards.sort(key=lambda c: (not c["is_model"], c["utility"].name))
    return cards


def position_grid(db, case):
    """{period_label: {stage: position}} preserving a sensible stage order."""
    stages = ["as_filed", "staff", "final_or_stip"]
    by_period = {}
    for p in db.query(ThreeWayPosition).filter(
            ThreeWayPosition.case_id == case.id).all():
        key = p.period or "Single year"
        by_period.setdefault(key, {})[p.stage] = p
    ordered = {}
    for key in sorted(by_period.keys(), key=lambda k: (k != "Single year", k)):
        ordered[key] = [(s, by_period[key].get(s)) for s in stages]
    return ordered


def _ty1_positions(db, case):
    """TY1-or-single-year positions by stage, the comparison basis used by
    charts and benchmarks (multi-year plans compare on Test Year 1)."""
    pos = {}
    for p in db.query(ThreeWayPosition).filter(
            ThreeWayPosition.case_id == case.id).all():
        if not p.period or "TY1" in (p.period or ""):
            pos[p.stage] = p
    return pos


DEFAULT_TAX_RATE = 21.0  # federal statutory rate (percent) — the default
# gross-up for $ per 10 bps; a position's own tax_rate overrides it.


def dollars_per_10bps(p):
    """Annual revenue requirement ($M) of 10 basis points of ROE, grossed
    up for income taxes: rate base x equity share x 0.10% / (1 - tax rate).
    None when rate base or equity ratio is missing — never a guessed number.
    The gross-up matters because the filed revenue requirement pays income
    taxes on the equity return; the pre-tax figure understates the stakes."""
    if not p or p.rate_base is None or p.equity_ratio is None:
        return None
    t = p.tax_rate if p.tax_rate is not None else DEFAULT_TAX_RATE
    return p.rate_base * (p.equity_ratio / 100.0) * 0.001 / (1 - t / 100.0)


def benchmark_rows(db, sector="all"):
    """Phase 1: one row per case with an as-filed position — what was asked,
    what was granted, and the haircut. Pending cases show asked with granted
    blank. Returns (rows, landing-zone medians)."""
    import statistics
    rows = []
    for c in db.query(Case).all():
        if sector != "all" and (c.utility.sector or "electric") != sector:
            continue
        pos = _ty1_positions(db, c)
        af, fn = pos.get("as_filed"), pos.get("final_or_stip")
        if not af:
            continue
        haircut = haircut_pct = give_roe = None
        if fn and af.revenue_change is not None and fn.revenue_change is not None:
            haircut = fn.revenue_change - af.revenue_change
            if af.revenue_change != 0:
                haircut_pct = haircut / abs(af.revenue_change) * 100
        if fn and af.roe is not None and fn.roe is not None:
            give_roe = fn.roe - af.roe
        rows.append({
            "case": c, "utility": c.utility, "asked": af, "final": fn,
            "staff": pos.get("staff"),
            "haircut": haircut, "haircut_pct": haircut_pct, "give_roe": give_roe,
            "bps": dollars_per_10bps(af),
        })
    rows.sort(key=lambda r: (r["utility"].name, r["case"].docket))
    granted_roes = [r["final"].roe for r in rows
                    if r["final"] and r["final"].roe is not None
                    and r["case"].status in ("decided", "stipulated")]
    haircuts = [r["haircut_pct"] for r in rows if r["haircut_pct"] is not None]
    landing = {
        "median_roe": statistics.median(granted_roes) if granted_roes else None,
        "median_haircut": statistics.median(haircuts) if haircuts else None,
        "n_granted": len(granted_roes),
    }
    return rows, landing


def benchmark_coverage(db, sector="all"):
    """Why a filtered benchmarks table can look thin: it only shows cases
    with an as-filed TY1/single-year position on file. Rate cases without
    one (positions never extracted — see their case notes) are listed here
    instead of silently vanishing. Tier 2 docket records are not rate cases
    and are excluded from both counts."""
    rows, _landing = benchmark_rows(db, sector)
    shown_ids = {r["case"].id for r in rows}
    total = []
    for c in db.query(Case).all():
        if c.case_type == "other":
            continue
        if sector != "all" and (c.utility.sector or "electric") != sector:
            continue
        total.append(c)
    dropped = sorted((c for c in total if c.id not in shown_ids),
                     key=lambda c: c.docket)
    return {"total": len(total), "shown": len(shown_ids), "dropped": dropped}


# ------------------------------------------------------------------ Phase 2:
# executive lens — EPS translation, portfolio totals, scenario sliders,
# board-brief PDF. Same case data as the regulatory view, at a different
# altitude: outcomes and dollars, not dockets and discovery.
#
# EPS method: equity earnings ($M) = rate base x equity share x ROE.
# ROE is an after-tax return, so no tax adjustment. EPS ($) = equity
# earnings / parent shares outstanding (millions). Shares are entered by
# hand on the utility page and never guessed; stages missing any input
# show a dash instead of an invented number.

def eps_translation(db, case):
    shares = case.utility.shares_outstanding_m
    pos = _ty1_positions(db, case)
    rows = []
    for stage in ("as_filed", "staff", "final_or_stip"):
        p = pos.get(stage)
        earnings = eps = bps = bps_eps = None
        if (p and p.rate_base is not None and p.equity_ratio is not None
                and p.roe is not None):
            earnings = p.rate_base * (p.equity_ratio / 100.0) * (p.roe / 100.0)
            if shares:
                eps = earnings / shares
        bps = dollars_per_10bps(p)
        if bps is not None and shares:
            bps_eps = bps / shares
        rows.append({"stage": stage, "earnings": earnings, "eps": eps,
                     "bps": bps, "bps_eps": bps_eps})
    give_earnings = give_eps = None
    if rows[0]["earnings"] is not None and rows[2]["earnings"] is not None:
        give_earnings = rows[2]["earnings"] - rows[0]["earnings"]
    if rows[0]["eps"] is not None and rows[2]["eps"] is not None:
        give_eps = rows[2]["eps"] - rows[0]["eps"]
    return {"rows": rows, "shares": shares, "give_earnings": give_earnings,
            "give_eps": give_eps}


def portfolio_totals(db):
    """Executive dashboard strip: TY1 asked vs granted across benchmarked
    cases, under the same coverage rule as the benchmarks page."""
    rows, _landing = benchmark_rows(db, "all")
    asked = sum(r["asked"].revenue_change or 0 for r in rows
                if r["asked"].revenue_change is not None)
    granted = sum(r["final"].revenue_change or 0 for r in rows
                  if r["final"] and r["final"].revenue_change is not None)
    return {"n": len(rows), "asked": asked, "granted": granted}


def slider_state(db, case, params):
    """What-if on the TY1 as-filed build. Levers come from query params and
    default to the as-filed values. Equity earnings and EPS need only rate
    base, ROE, and equity ratio, so they always compute; revenue
    requirement and overall return additionally need cost of debt and
    appear only when it is on file. Returns None when even the earnings
    inputs are incomplete; the page then points at the workbench instead
    of inventing defaults."""
    af = _ty1_positions(db, case).get("as_filed")
    if (not af or af.rate_base is None or af.roe is None
            or af.equity_ratio is None):
        return None

    def _f(name, default, lo, hi):
        try:
            v = float(params.get(name, default))
        except (TypeError, ValueError):
            v = default
        return min(hi, max(lo, v))

    roe = _f("roe", af.roe, 5.0, 15.0)
    equity = _f("equity", af.equity_ratio, 30.0, 70.0)
    rb_pct = _f("rb_pct", 100.0, 50.0, 150.0)
    rb = af.rate_base * rb_pct / 100.0
    earnings = rb * (equity / 100.0) * (roe / 100.0)
    base_earnings = (af.rate_base * (af.equity_ratio / 100.0)
                     * (af.roe / 100.0))
    shares = case.utility.shares_outstanding_m
    out = {"roe": roe, "equity": equity, "rb_pct": rb_pct,
           "rate_base": rb, "base_rate_base": af.rate_base,
           "earnings": earnings, "base_earnings": base_earnings,
           "delta_earnings": earnings - base_earnings,
           "eps": (earnings / shares if shares else None),
           "cod": None, "rr": None, "ror_pct": None, "base_rr": None,
           "delta_rr": None}
    if af.cost_of_debt is not None:
        cod = _f("cod", af.cost_of_debt, 2.0, 8.0)
        rr = rr_from_inputs(rb, equity, roe, cod, af.opex, af.depreciation,
                            af.taxes)
        out.update({"cod": cod, "rr": rr,
                    "ror_pct": _ror(equity, roe, cod) * 100.0,
                    "base_rr": af.revenue_requirement,
                    "delta_rr": (rr - af.revenue_requirement
                                 if af.revenue_requirement is not None
                                 else None)})
    return out


def board_brief_pdf(db, case):
    """One-page board brief: ask vs outcome, EPS, next dates. Reportlab is
    pure Python, so the Railway image needs nothing beyond requirements."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer,
                                    Table, TableStyle)
    styles = getSampleStyleSheet()
    title = styles["Title"]
    title.fontSize = 18
    body = styles["BodyText"]
    body.fontSize = 10
    body.leading = 14
    small = styles["BodyText"]
    small.fontSize = 8
    small.leading = 11
    small.textColor = colors.HexColor("#475569")

    def money(v):
        return f"${v:,.1f}M" if v is not None else "—"

    def pct(v):
        return f"{v:.2f}%" if v is not None else "—"

    story = [Paragraph(f"{case.utility.name} — {case.docket}", title),
             Paragraph("Board brief &middot; " +
                       STATUS_LABELS.get(case.status, case.status) +
                       (f" &middot; Filed {case.date_filed}"
                        if case.date_filed else "") +
                       (f" &middot; {case.test_year}" if case.test_year else ""),
                       body),
             Spacer(1, 0.15 * inch)]
    pos = _ty1_positions(db, case)
    period = ((pos.get("as_filed") or pos.get("staff")
               or pos.get("final_or_stip")) or None)
    period_label = period.period if period else "Single year"
    table_data = [["Ask vs outcome (" + period_label + ")", "As filed",
                   "Staff", "Final / stipulation"]]
    for label, attr, fmt in (("Revenue change / yr", "revenue_change", money),
                             ("ROE", "roe", pct),
                             ("Rate base", "rate_base", money)):
        table_data.append([label] + [
            fmt(getattr(pos.get(s), attr, None)) if pos.get(s) else "—"
            for s in ("as_filed", "staff", "final_or_stip")])
    t = Table(table_data, colWidths=[2.2 * inch, 1.5 * inch, 1.5 * inch,
                                     1.5 * inch])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f2a5c")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1),
         [colors.white, colors.HexColor("#f8fafc")]),
    ]))
    story += [t, Spacer(1, 0.2 * inch)]
    eps = eps_translation(db, case)
    if any(r["earnings"] is not None for r in eps["rows"]):
        story.append(Paragraph("EPS translation", styles["Heading2"]))
        story.append(Paragraph(
            "Equity earnings = rate base &times; equity share &times; ROE; "
            "EPS divides by parent shares outstanding. An approximation: it "
            "assumes the authorized equity return flows to parent EPS.",
            body))
        eps_data = [["", "As filed", "Staff", "Final / stipulation"]]
        eps_data.append(["Equity earnings"] + [
            money(r["earnings"]) for r in eps["rows"]])
        eps_data.append(["EPS"] + [
            (f"${r['eps']:.2f}" if r["eps"] is not None else "—")
            for r in eps["rows"]])
        et = Table(eps_data, colWidths=[2.2 * inch, 1.5 * inch, 1.5 * inch,
                                        1.5 * inch])
        et.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f2a5c")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1),
             [colors.white, colors.HexColor("#f8fafc")]),
        ]))
        story += [et]
        if eps["give_earnings"] is not None:
            story.append(Paragraph(
                f"Give vs asked: {money(eps['give_earnings'])}" +
                (f" ({eps['give_eps']:+.2f} per share)"
                 if eps["give_eps"] is not None else "") + ".", body))
        story.append(Spacer(1, 0.2 * inch))
    upcoming = sorted(case.milestones, key=lambda m: m.due_date or "9999")[:3]
    story.append(Paragraph("What happens next", styles["Heading2"]))
    if upcoming:
        for m in upcoming:
            story.append(Paragraph(f"{m.due_date or 'Date TBD'} — {m.label}",
                                   body))
    else:
        story.append(Paragraph("No dated milestones on file.", body))
    story.append(Spacer(1, 0.25 * inch))
    story.append(Paragraph(
        "Prepared from the Rate Case Workbench. Verify dates and figures "
        "against PUCO DIS before relying on them.", small))
    buf = BytesIO()
    SimpleDocTemplate(buf, pagesize=letter, leftMargin=0.75 * inch,
                      rightMargin=0.75 * inch, topMargin=0.6 * inch,
                      bottomMargin=0.6 * inch,
                      title=f"{case.docket} board brief").build(story)
    return buf.getvalue()


def _fmt_money(v):
    if v is None:
        return None
    return ("+" if v >= 0 else "-") + f"${abs(v):.1f}M"


def _fmt_pct(v):
    return None if v is None else f"{v:.2f}%"


def settlement_bridge(db, case):
    """Phase 1: as-filed -> staff -> final walk, per period, for the case
    page. Only periods with an as-filed position and at least one later
    stage get a bridge; asked-only pending cases show nothing."""
    bridge = {}
    for period, cols in position_grid(db, case).items():
        pos = dict(cols)
        af, st, fn = pos.get("as_filed"), pos.get("staff"), pos.get("final_or_stip")
        if not af or (not st and not fn):
            continue
        rows = []
        for label, attr, fmt in (("Revenue change", "revenue_change", _fmt_money),
                                 ("ROE", "roe", _fmt_pct),
                                 ("Equity ratio", "equity_ratio", _fmt_pct),
                                 ("Rate base", "rate_base", _fmt_money)):
            a, s, f = (getattr(af, attr), getattr(st, attr) if st else None,
                       getattr(fn, attr) if fn else None)
            if a is None and s is None and f is None:
                continue
            give = (f - a) if (fn and a is not None and f is not None) else None
            give_str = None
            if give is not None:
                give_str = (f"{give:+.2f} pp" if attr in ("roe", "equity_ratio")
                            else _fmt_money(give))
            rows.append({"label": label, "asked": fmt(a), "staff": fmt(s),
                         "final": fmt(f), "give": give_str})
        if rows:
            bridge[period] = rows
    return bridge


def deadline_items(db):
    """Phase 1: one timeline — case milestones + open discovery items +
    pending expert testimony, sorted by date. Items without a date stay in
    their own pages."""
    items = []
    for m in db.query(Milestone).all():
        items.append({"date": m.due_date, "label": m.label, "kind": m.kind,
                      "docket": m.case.docket, "case_id": m.case_id,
                      "utility": m.case.utility.name, "source": "milestone",
                      "notes": m.notes})
    for r in db.query(DiscoveryRequest).filter(
            ~DiscoveryRequest.status.in_(excel_import.DR_DONE)).all():
        if not r.due_date:
            continue
        items.append({"date": r.due_date,
                      "label": (f"{DR_TYPE_LABELS.get(r.request_type, r.request_type)} "
                                f"{r.number or ''} from {r.requesting_party}").strip(),
                      "kind": "deadline", "docket": r.case.docket, "case_id": r.case_id,
                      "utility": r.case.utility.name, "source": "discovery",
                      "notes": r.assigned_to or None})
    for e in db.query(ExpertWitness).filter(
            ~ExpertWitness.status.in_(["testified", "withdrawn"])).all():
        if not e.testimony_due:
            continue
        items.append({"date": e.testimony_due,
                      "label": f"{e.name} testimony" + (f" — {e.topic}" if e.topic else ""),
                      "kind": "testimony", "docket": e.case.docket, "case_id": e.case_id,
                      "utility": e.case.utility.name, "source": "expert",
                      "notes": e.assigned_to or None})
    items.sort(key=lambda i: (i["date"] or "9999", i["docket"], i["label"]))
    return items


def upcoming_deadlines(db, n=5):
    today = date.today().isoformat()
    return [i for i in deadline_items(db) if (i["date"] or "9999") >= today][:n]


def countdown_rows(db, today=None):
    """Phase 3: next-filing countdown — each utility's next dated step and
    how many days out it sits, built on the Phase 1 deadline machine (the
    same items /deadlines shows). A utility with no dated next step is
    listed as undated, never given a guessed date. `today` is injectable
    so tests pin the clock instead of depending on the real calendar."""
    today = today or date.today()
    today_s = today.isoformat()
    by_utility = {}
    for i in deadline_items(db):
        by_utility.setdefault(i["utility"], []).append(i)
    rows = []
    for u in db.query(Utility).order_by(Utility.name).all():
        uitems = by_utility.get(u.name, [])
        upcoming = [i for i in uitems if (i["date"] or "9999") >= today_s]
        overdue = [i for i in uitems if (i["date"] or "9999") < today_s]
        nxt = upcoming[0] if upcoming else None  # deadline_items is date-sorted
        days = (date.fromisoformat(nxt["date"]) - today).days if nxt else None
        if days is None:
            label = "No dated next step on file"
        elif days == 0:
            label = "Today"
        elif days == 1:
            label = "Tomorrow"
        else:
            label = f"In {days} days"
        rows.append({"utility": u.name, "utility_id": u.id, "next": nxt,
                     "days": days, "days_label": label,
                     "overdue_count": len(overdue),
                     "upcoming_count": len(upcoming)})
    rows.sort(key=lambda r: (r["days"] is None, r["days"] or 0, r["utility"]))
    return rows


# ---------------------------------------------------------------- pages

def _docket_type(docket):
    """Final docket segment, e.g. 'RDR' for 25-0110-EL-RDR."""
    parts = (docket or "").split("-")
    return parts[-1] if len(parts) >= 4 else ""


def tracker_rows(db):
    """Phase 3: rider/deferral tracker — exact joins only, never a guessed
    link. Review proceedings are pending RDR cases; deferral proceedings
    are pending Tier 2 records whose own notes mention deferral; rider
    rows link to an authority case only when that docket exists in the
    app. A rider whose review proceeding is not on file stays unlinked."""
    pending = db.query(Case).filter(Case.status == "pending").all()
    by_docket = {c.docket: c for c in db.query(Case).all()}

    def next_date(case):
        dates = [m.due_date for m in case.milestones if m.due_date]
        return min(dates) if dates else None

    review = [{"case": c, "next_date": next_date(c)}
              for c in pending if _docket_type(c.docket) == "RDR"]
    deferral = [{"case": c, "next_date": next_date(c)}
                for c in pending
                if c.case_type == "other" and "deferr" in (c.notes or "").lower()]
    riders = (db.query(TariffRider).join(Utility)
              .order_by(Utility.name, TariffRider.name).all())
    undecided = [{"rider": r, "authority_case": by_docket.get(r.authority_docket)}
                 for r in riders if r.disposition == "undecided"]
    open_auth = [{"rider": r, "authority_case": by_docket[r.authority_docket]}
                 for r in riders
                 if r.authority_docket in by_docket
                 and by_docket[r.authority_docket].status == "pending"]
    review.sort(key=lambda x: (x["case"].utility.name, x["case"].docket))
    deferral.sort(key=lambda x: (x["case"].utility.name, x["case"].docket))
    return {"review_cases": review, "deferral_cases": deferral,
            "undecided_riders": undecided, "open_authority": open_auth}


# Phase 3: precedent library by issue (taxonomy approved 2026-11-02).
PRECEDENT_ISSUES = [
    ("roe", "ROE"),
    ("equity_ratio", "Capital structure (equity ratio)"),
    ("rate_base", "Rate base"),
    ("cost_of_debt", "Cost of debt"),
    ("rider_disposition", "Rider roll-in vs. standalone"),
    ("test_period", "Test period"),
    ("cost_allocation", "Cost allocation"),
]
ISSUE_LABELS = dict(PRECEDENT_ISSUES)
_NUMERIC_ISSUE_ATTR = {"roe": "roe", "equity_ratio": "equity_ratio",
                       "rate_base": "rate_base", "cost_of_debt": "cost_of_debt"}


def precedent_rows(db):
    """Phase 3: decided cases reorganized by issue — the precedent
    library. Numeric issues read final vs. asked off the three-way
    positions; rider disposition joins riders to their decided authority
    case by exact docket; test period and cost allocation read the
    case's own data. Pending and stipulated cases are not precedent:
    only decided cases appear."""
    sections = {k: {"key": k, "label": label, "rows": []}
                for k, label in PRECEDENT_ISSUES}
    for c in db.query(Case).filter(Case.status == "decided").all():
        final = next((p for p in c.positions if p.stage == "final_or_stip"), None)
        asked = next((p for p in c.positions if p.stage == "as_filed"), None)
        if final is not None:
            for key, attr in _NUMERIC_ISSUE_ATTR.items():
                f = getattr(final, attr)
                a = getattr(asked, attr) if asked is not None else None
                if f is None and a is None:
                    continue
                if key == "rate_base":
                    fmt = _fmt_money
                    give = _fmt_money(f - a) if (a is not None and f is not None) else None
                else:
                    fmt = lambda v: f"{v:.2f}%"
                    give = (f"{f - a:+.2f} pp"
                            if (a is not None and f is not None) else None)
                sections[key]["rows"].append({
                    "case": c, "asked": fmt(a) if a is not None else None,
                    "final": fmt(f) if f is not None else None, "give": give})
        for r in db.query(TariffRider).filter(
                TariffRider.authority_docket == c.docket).all():
            sections["rider_disposition"]["rows"].append({"case": c, "rider": r})
        sections["test_period"]["rows"].append({
            "case": c, "test_year": c.test_year, "case_type": c.case_type,
            "date_order": c.date_order})
        classes = [cc for cc in c.customer_classes
                   if cc.alloc_rate_base is not None]
        if classes:
            sections["cost_allocation"]["rows"].append({"case": c, "classes": classes})
    for s in sections.values():
        s["rows"].sort(key=lambda x: (x["case"].utility.name, x["case"].docket))
    return [sections[k] for k, _ in PRECEDENT_ISSUES]


def intervenor_rows(db):
    """Phase 3: intervenor positions grouped by case, plus the extraction
    queue — open Tier 1 base rate cases with no positions on file yet.
    The queue is the honest state: positions land here only as verified
    from DIS filings, never inferred."""
    grouped = {}
    for p in (db.query(IntervenorPosition).join(Case).join(Utility)
              .order_by(Utility.name, Case.docket, IntervenorPosition.intervenor,
                        IntervenorPosition.issue).all()):
        grouped.setdefault(p.case_id, {"case": p.case, "positions": []})
        grouped[p.case_id]["positions"].append(p)
    queue = (db.query(Case).join(Utility)
             .filter(Case.status.in_(["pending", "stipulated"]),
                     Case.case_type.in_(["historical", "prospective"]))
             .order_by(Utility.name, Case.docket).all())
    queue = [c for c in queue if c.id not in grouped]
    return {"grouped": sorted(grouped.values(),
                               key=lambda g: (g["case"].utility.name,
                                              g["case"].docket)),
            "queue": queue}


# External navigation tools every utility team needs one tap away.
EXTERNAL_TOOLS = [
    {"name": "PJM", "url": "https://www.pjm.com/",
     "hint": "Wholesale markets & transmission"},
    {"name": "FERC", "url": "https://www.ferc.gov/",
     "hint": "Federal energy regulation"},
    {"name": "PUCO DIS", "url": "https://dis.puc.state.oh.us/",
     "hint": "Docket filings & documents"},
]

# Legal authorities counsel reaches for when building the case.
LEGAL_AUTHORITIES = [
    {"name": "ORC 4909.15", "url": "https://codes.ohio.gov/ohio-revised-code/section-4909.15",
     "hint": "Test periods & rate-case standards"},
    {"name": "ORC 4909.18", "url": "https://codes.ohio.gov/ohio-revised-code/section-4909.18",
     "hint": "Future / forecasted test periods"},
    {"name": "OAC 4901-7-01", "url": "https://codes.ohio.gov/oac/4901-7-01",
     "hint": "Filing requirements (SFR schedules)"},
    {"name": "ORC 4928.83", "url": "https://codes.ohio.gov/ohio-revised-code/section-4928.83",
     "hint": "Hosting capacity & reliability"},
]


def dis_url(docket):
    """Stable PUCO DIS case-record link for a docket like '25-0958-EL-AIR'."""
    from urllib.parse import quote
    return f"https://dis.puc.state.oh.us/CaseRecord.aspx?CaseNo={quote(docket)}"


_DOCKET_RE = re.compile(r"^\d{2}-\d{3,4}-[A-Z]{2,4}-[A-Z]{2,4}$")


def is_docket(value):
    """True when the string looks like a real PUCO docket (not a TBD placeholder)."""
    return bool(value) and bool(_DOCKET_RE.match(value.strip()))


def monogram(name):
    """Short logo tile text, e.g. 'AES Ohio' -> 'AES', 'Duke Energy Ohio' -> 'DE'."""
    parts = name.split()
    if parts and len(parts[0]) <= 4 and parts[0].isupper():
        return parts[0]
    return "".join(p[0] for p in parts[:2]).upper()


def _sdate(s):
    """Parse a YYYY-MM-DD string to a date, or None."""
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return None


def _ror(equity_ratio, roe, cost_of_debt):
    """Overall rate of return (decimal) from capital structure."""
    eq = (equity_ratio or 0) / 100.0
    return eq * (roe or 0) / 100.0 + (1 - eq) * (cost_of_debt or 0) / 100.0


def rr_from_inputs(rate_base, equity_ratio, roe, cost_of_debt,
                   opex, depreciation, taxes, adjustments=0.0):
    """Revenue requirement ($M) from explicit inputs. Single source of
    truth for the executive math; scenario_math delegates to it."""
    ror = _ror(equity_ratio, roe, cost_of_debt)
    return_on_rb = (rate_base or 0) * ror
    return (return_on_rb + (opex or 0) + (depreciation or 0)
            + (taxes or 0) + (adjustments or 0))


def scenario_math(s):
    """Revenue requirement = rate base x overall return + O&M + depreciation
    + taxes + adjustments. Every methodology choice is a lever on this."""
    ror = _ror(s.equity_ratio, s.roe, s.cost_of_debt)
    adj_total = sum(a.amount or 0 for a in s.adjustments)
    rr = rr_from_inputs(s.rate_base, s.equity_ratio, s.roe, s.cost_of_debt,
                        s.opex, s.depreciation, s.taxes, adj_total)
    return {"ror_pct": ror * 100.0, "return_on_rb": (s.rate_base or 0) * ror,
            "adj_total": adj_total, "revenue_requirement": rr}


# ------------------------------------------------------------------ COSS /
# rate design / bill impacts
#
# The chain: (1) take a revenue requirement's components (from the
# as-filed position or any scenario); (2) allocate rate base, O&M,
# depreciation and taxes to customer classes by the COSS percentages;
# (3) compute each class's return from its allocated rate base at the
# source ROR; (4) design rates — the user sets customer and demand
# charges (policy choices) and the engine solves the energy charge as
# the plug that recovers the class RR; (5) bill impacts fall out of
# current vs proposed rates at representative usage.

COSS_COMPONENTS = ["rate_base", "opex", "depreciation", "taxes"]
COSS_LABELS = {"rate_base": "Rate base", "opex": "O&M",
               "depreciation": "Depreciation", "taxes": "Taxes"}


def rr_source_components(src):
    """Pull allocatable components ($M) and ROR (decimal) from a
    ThreeWayPosition or Scenario."""
    eq = (src.equity_ratio or 0) / 100.0
    ror = eq * (src.roe or 0) / 100.0 + (1 - eq) * (src.cost_of_debt or 0) / 100.0
    return {"rate_base": src.rate_base or 0, "opex": src.opex or 0,
            "depreciation": src.depreciation or 0, "taxes": src.taxes or 0,
            "ror": ror}


def class_revenue_requirements(classes, comp):
    """Allocate components to classes. Returns {class_id: dict} with
    allocated $M per component, the computed return, and class RR."""
    out = {}
    for c in classes:
        rb = comp["rate_base"] * (c.alloc_rate_base or 0) / 100.0
        ox = comp["opex"] * (c.alloc_opex or 0) / 100.0
        dp = comp["depreciation"] * (c.alloc_depreciation or 0) / 100.0
        tx = comp["taxes"] * (c.alloc_taxes or 0) / 100.0
        ret = rb * comp["ror"]
        out[c.id] = {"rate_base": rb, "return": ret, "opex": ox,
                     "depreciation": dp, "taxes": tx,
                     "total": ret + ox + dp + tx}
    return out


def design_rates(c, class_rr):
    """Solve the proposed energy charge ($/kWh) as the plug: class RR
    minus customer- and demand-charge recovery, divided by annual kWh.
    Returns the full proposed rate set plus check figures ($M)."""
    cust_rev = (c.prop_customer_charge or 0) * (c.customers or 0) * 12 / 1e6
    dem_rev = (c.prop_demand_charge or 0) * (c.kw_billing or 0) * 12 / 1e6
    kwh = c.kwh_annual or 0
    residual = class_rr - cust_rev - dem_rev
    energy = residual * 1e6 / kwh if kwh else None
    return {"customer_charge": c.prop_customer_charge or 0,
            "demand_charge": c.prop_demand_charge or 0,
            "energy_charge": energy,
            "customer_revenue": cust_rev, "demand_revenue": dem_rev,
            "energy_revenue": residual,
            "check_total": cust_rev + dem_rev + residual}


def monthly_bill(customer_charge, demand_charge, energy_charge, kwh, kw=0):
    """One monthly bill. Returns None when the energy charge is unknown."""
    if energy_charge is None:
        return None
    return ((customer_charge or 0) + (demand_charge or 0) * (kw or 0)
            + energy_charge * kwh)


def bill_impacts(c, class_rr):
    """Typical-bill impacts at low / typical / high usage (50% / 100% /
    200% of class-average monthly use). Returns a list of dicts."""
    rates = design_rates(c, class_rr)
    n = c.customers or 0
    avg_kwh = (c.kwh_annual or 0) / n / 12 if n else 0
    avg_kw = (c.kw_billing or 0) / n if n else 0
    out = []
    for label, mult in (("Low", 0.5), ("Typical", 1.0), ("High", 2.0)):
        kwh, kw = avg_kwh * mult, avg_kw * mult
        cur = monthly_bill(c.cur_customer_charge, c.cur_demand_charge,
                           c.cur_energy_charge, kwh, kw)
        prop = monthly_bill(rates["customer_charge"], rates["demand_charge"],
                            rates["energy_charge"], kwh, kw)
        if cur is None or prop is None or not cur:
            chg, pct = None, None
        else:
            chg, pct = prop - cur, (prop - cur) / cur * 100
        out.append({"level": label, "kwh": kwh, "kw": kw,
                    "current": cur, "proposed": prop,
                    "change": chg, "pct": pct})
    return out


def validate_coss_allocations(classes):
    """Allocation percentages must sum to 100 per component (within
    rounding tolerance). Returns a list of plain-language errors."""
    errors = []
    for comp in COSS_COMPONENTS:
        total = sum(getattr(c, "alloc_" + comp) or 0 for c in classes)
        if abs(total - 100.0) > 0.05:
            errors.append(
                "The %s allocation adds up to %.2f%% across classes — "
                "it needs to total 100%%. Check the Alloc %s %% column."
                % (COSS_LABELS[comp], total, COSS_LABELS[comp]))
    return errors


def parse_adjustments(text):
    """Parse pasted adjustment lines: 'name | amount' or
    'name | category | amount'. Amounts are $M, + or -. All-or-nothing."""
    adjs, errors = [], []
    for i, line in enumerate((text or "").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) == 2:
            name, cat, amt_s = parts[0], "other", parts[1]
        elif len(parts) == 3:
            name, cat, amt_s = parts
            if cat not in ADJ_CAT_LABELS:
                errors.append(f"Adjustment line {i}: category '{cat}' isn't one of "
                              f"{', '.join(ADJ_CAT_LABELS)} — leave it out to file under Other.")
                continue
        else:
            errors.append(f"Adjustment line {i}: write it as 'name | amount', "
                          f"e.g. 'Union contract | 12.5'. Amounts are millions of dollars, + or -.")
            continue
        try:
            amount = float(amt_s.replace(",", "").replace("$", ""))
        except ValueError:
            errors.append(f"Adjustment line {i}: '{amt_s}' isn't a number — "
                          f"amounts are millions of dollars, + or -.")
            continue
        if not name:
            errors.append(f"Adjustment line {i}: give the adjustment a name.")
            continue
        adjs.append({"name": name, "category": cat, "amount": amount})
    return adjs, errors


def _num(form, key, label, errors, lo=None, hi=None, required=True, default=None):
    raw = (form.get(key) or "").strip()
    if not raw:
        if required:
            errors.append(f"{label} is missing — enter a number.")
            return None
        return default
    try:
        v = float(raw.replace(",", "").replace("$", "").replace("%", ""))
    except ValueError:
        errors.append(f"{label} '{raw}' isn't a number I recognize.")
        return None
    if lo is not None and v < lo or hi is not None and v > hi:
        errors.append(f"{label} of {v} looks off — keep it between {lo} and {hi}.")
        return None
    return v


def regulatory_attention(db):
    """Where the bottlenecks are, for Regulatory Affairs.

    Returns open discovery items split into overdue / due within 7 days /
    unassigned, plus expert testimony due within 30 days (or already past).
    """
    today = date.today()
    week_out = today + timedelta(days=7)
    month_out = today + timedelta(days=30)
    open_dr = (db.query(DiscoveryRequest)
               .filter(~DiscoveryRequest.status.in_(excel_import.DR_DONE))
               .all())
    overdue, due_soon, unassigned = [], [], []
    for r in open_dr:
        d = _sdate(r.due_date)
        if d and d < today:
            overdue.append(r)
        elif d and d <= week_out:
            due_soon.append(r)
        if not (r.assigned_to or "").strip():
            unassigned.append(r)
    experts = (db.query(ExpertWitness)
               .filter(~ExpertWitness.status.in_(["testified", "withdrawn"]))
               .all())
    expert_due = []
    for e in experts:
        d = _sdate(e.testimony_due)
        if d and d <= month_out:
            expert_due.append(e)
    by_due = lambda r: (r.due_date or "9999")
    return {
        "today": today.isoformat(),
        "n_open": len(open_dr),
        "overdue": sorted(overdue, key=by_due),
        "due_soon": sorted(due_soon, key=by_due),
        "unassigned": sorted(unassigned, key=by_due),
        "expert_due": sorted(expert_due, key=lambda e: (e.testimony_due or "9999")),
        "n_experts": len(experts),
    }


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request, db: Session = Depends(get_db)):
    lens = request.query_params.get("lens", "regulatory")
    if lens not in ("regulatory", "executive"):
        lens = "regulatory"
    cards = dashboard_cards(db)
    exec_money = {}
    for c in cards:
        if c["latest"]:
            pos = _ty1_positions(db, c["latest"])
            af = pos.get("as_filed")
            fn = pos.get("final_or_stip")
            exec_money[c["utility"].id] = {
                "asked": af.revenue_change if af else None,
                "final": fn.revenue_change if fn else None}
    return templates.TemplateResponse(request, "dashboard.html", {
        "request": request, "cards": cards, "lens": lens,
        "portfolio": portfolio_totals(db), "exec_money": exec_money,
        "status_labels": STATUS_LABELS, "type_labels": TYPE_LABELS,
        "attention": regulatory_attention(db),
        "deadlines": upcoming_deadlines(db, 5),
        "dr_status_labels": DR_STATUS_LABELS, "dr_type_labels": DR_TYPE_LABELS})


@app.get("/utilities/{utility_id}", response_class=HTMLResponse)
def utility_page(request: Request, utility_id: int, db: Session = Depends(get_db)):
    u = db.query(Utility).filter(Utility.id == utility_id).first()
    if not u:
        return HTMLResponse("Utility not found.", status_code=404)
    cases = db.query(Case).filter(Case.utility_id == u.id).all()
    pending = sorted(
        [c for c in cases if c.status in ("pending", "stipulated")],
        key=_case_sort_key, reverse=True)
    tariffs = sorted(
        [r for r in db.query(TariffRider).filter(
            TariffRider.utility_id == u.id, TariffRider.kind == "tariff").all()],
        key=lambda r: r.name)
    riders = sorted(
        [r for r in db.query(TariffRider).filter(
            TariffRider.utility_id == u.id, TariffRider.kind == "rider").all()],
        key=lambda r: r.name)
    n_positions = db.query(ThreeWayPosition).join(Case).filter(
        Case.utility_id == u.id).count()
    n_undecided = sum(1 for r in tariffs + riders if r.disposition == "undecided")
    # Returns at a glance: authorized ROE from the latest decided case's
    # final/stipulated position vs. actual earned ROE by year.
    auth_roe = auth_docket = auth_cap = auth_case_id = None
    decided = sorted([c for c in cases if c.status == "decided" and c.date_order],
                     key=lambda c: c.date_order, reverse=True)
    for c in decided:
        finals = [p for p in c.positions
                  if p.stage == "final_or_stip" and p.roe is not None]
        if finals:
            finals.sort(key=lambda p: 0 if not p.period else 1)
            p = finals[0]
            auth_roe, auth_docket, auth_cap = p.roe, c.docket, p.capital_structure
            auth_case_id = c.id
            break
    earned_rows = sorted(
        db.query(EarnedROE).filter(EarnedROE.utility_id == u.id).all(),
        key=lambda e: e.year, reverse=True)
    return templates.TemplateResponse(request, "utility.html", {
        "request": request, "utility": u, "is_model": u.name == MODEL_UTILITY,
        "monogram": monogram(u.name),
        "pending": pending, "tariffs": tariffs, "riders": riders,
        "external_tools": EXTERNAL_TOOLS, "legal": LEGAL_AUTHORITIES,
        "dis_url": dis_url, "is_docket": is_docket,
        "n_positions": n_positions, "n_undecided": n_undecided,
        "auth_roe": auth_roe, "auth_docket": auth_docket, "auth_cap": auth_cap,
        "auth_case_id": auth_case_id, "earned_rows": earned_rows,
        "status_labels": STATUS_LABELS, "type_labels": TYPE_LABELS,
        "disp_labels": DISP_LABELS, "rider_status_labels": RIDER_STATUS_LABELS})


@app.get("/cases", response_class=HTMLResponse)
def case_list(request: Request, db: Session = Depends(get_db)):
    cases = db.query(Case).all()
    cases.sort(key=_case_sort_key, reverse=True)
    return templates.TemplateResponse(request, "cases.html", {
        "request": request, "cases": cases,
        "status_labels": STATUS_LABELS, "type_labels": TYPE_LABELS})


@app.get("/cases/{case_id}", response_class=HTMLResponse)
def case_detail(request: Request, case_id: int, db: Session = Depends(get_db)):
    case = db.query(Case).filter(Case.id == case_id).first()
    if not case:
        return HTMLResponse("Case not found.", status_code=404)
    lens = request.query_params.get("lens", "regulatory")
    if lens not in ("regulatory", "executive"):
        lens = "regulatory"
    grid = position_grid(db, case)
    bps_grid = {period: {stage: dollars_per_10bps(pos)
                         for stage, pos in cols}
                for period, cols in grid.items()}
    return templates.TemplateResponse(request, "case_detail.html", {
        "request": request, "case": case, "grid": grid, "bps_grid": bps_grid,
        "stage_labels": STAGE_LABELS, "status_labels": STATUS_LABELS,
        "type_labels": TYPE_LABELS, "dis_url": dis_url, "is_docket": is_docket,
        "bridge": settlement_bridge(db, case), "kind_labels": KIND_LABELS,
        "dr_type_labels": DR_TYPE_LABELS, "dr_status_labels": DR_STATUS_LABELS,
        "expert_status_labels": EXPERT_STATUS_LABELS,
        "expert_side_labels": EXPERT_SIDE_LABELS, "lens": lens,
        "ty1": _ty1_positions(db, case), "eps": eps_translation(db, case),
        "sliders": slider_state(db, case, request.query_params),
        "next_milestones": sorted(
            case.milestones, key=lambda m: m.due_date or "9999")[:3]})


@app.get("/cases/{case_id}/brief.pdf")
def board_brief(request: Request, case_id: int, db: Session = Depends(get_db)):
    case = db.query(Case).filter(Case.id == case_id).first()
    if not case:
        return HTMLResponse("Case not found.", status_code=404)
    return Response(content=board_brief_pdf(db, case),
                    media_type="application/pdf",
                    headers={"Content-Disposition":
                             f'inline; filename="{case.docket}-board-brief.pdf"'})


@app.post("/utilities/{utility_id}/shares")
async def utility_shares(request: Request, utility_id: int,
                         db: Session = Depends(get_db)):
    u = db.query(Utility).filter(Utility.id == utility_id).first()
    if not u:
        return HTMLResponse("Utility not found.", status_code=404)
    form = await request.form()
    raw = (form.get("shares_outstanding_m") or "").strip()
    try:
        u.shares_outstanding_m = float(raw) if raw else None
    except ValueError:
        u.shares_outstanding_m = None
    u.shares_source = (form.get("shares_source") or "").strip() or None
    db.commit()
    return RedirectResponse(f"/utilities/{utility_id}", status_code=303)


@app.get("/discovery", response_class=HTMLResponse)
def discovery_center(request: Request, db: Session = Depends(get_db),
                     status: str = "", assignee: str = "", case_id: str = ""):
    """Regulatory Affairs command center: every DR and expert, who owns it,
    what's due, and where the bottlenecks are."""
    q = db.query(DiscoveryRequest)
    if status in excel_import.DR_STATUSES:
        q = q.filter(DiscoveryRequest.status == status)
    if assignee == "__unassigned__":
        q = q.filter((DiscoveryRequest.assigned_to == None) |  # noqa: E711
                      (DiscoveryRequest.assigned_to == ""))
    elif assignee:
        q = q.filter(DiscoveryRequest.assigned_to == assignee)
    if case_id.isdigit():
        q = q.filter(DiscoveryRequest.case_id == int(case_id))
    items = sorted(q.all(), key=lambda r: (r.due_date or "9999"))
    assignees = sorted({r.assigned_to for r in db.query(DiscoveryRequest).all()
                        if (r.assigned_to or "").strip()})
    cases = db.query(Case).order_by(Case.docket).all()
    experts = sorted(db.query(ExpertWitness).all(),
                     key=lambda e: (e.testimony_due or "9999"))
    return templates.TemplateResponse(request, "discovery.html", {
        "request": request, "items": items, "experts": experts,
        "attention": regulatory_attention(db),
        "dr_type_labels": DR_TYPE_LABELS, "dr_status_labels": DR_STATUS_LABELS,
        "dr_statuses": excel_import.DR_STATUSES,
        "expert_side_labels": EXPERT_SIDE_LABELS,
        "expert_status_labels": EXPERT_STATUS_LABELS,
        "assignees": assignees, "cases": cases,
        "f_status": status, "f_assignee": assignee, "f_case": case_id})


def _as_filed(db, case):
    return (db.query(ThreeWayPosition)
            .filter(ThreeWayPosition.case_id == case.id,
                    ThreeWayPosition.stage == "as_filed")
            .order_by(ThreeWayPosition.period).first())


def _scenario_ctx(db, case, errors=None, form=None):
    af = _as_filed(db, case)
    scenarios = (db.query(Scenario).filter(Scenario.case_id == case.id)
                 .order_by(Scenario.id).all())
    with_math = sorted(((s, scenario_math(s)) for s in scenarios),
                       key=lambda sm: sm[1]["revenue_requirement"], reverse=True)
    prefill = {"rate_base": af.rate_base if af and af.rate_base is not None else "",
               "roe": af.roe if af and af.roe is not None else "",
               "equity_ratio": af.equity_ratio if af and af.equity_ratio is not None else "",
               "cost_of_debt": af.cost_of_debt if af and af.cost_of_debt is not None else "",
               "opex": af.opex if af and af.opex is not None else "",
               "depreciation": af.depreciation if af and af.depreciation is not None else "",
               "taxes": af.taxes if af and af.taxes is not None else ""}
    prefilled = af is not None and any(v != "" for v in prefill.values())
    return {"case": case, "scenarios": with_math, "as_filed": af,
            "prefill": prefill, "prefilled": prefilled,
            "errors": errors or [], "form": form or {},
            "sens": None, "sens_errors": [],
            "sens_q": {"sens": "", "low": "", "high": "", "step": ""},
            "test_period_labels": TEST_PERIOD_LABELS, "rb_method_labels": RB_METHOD_LABELS,
            "roe_method_labels": ROE_METHOD_LABELS, "risk_labels": RISK_LABELS,
            "adj_cat_labels": ADJ_CAT_LABELS}


def roe_sensitivity(s, low, high, step_bps):
    """Revenue requirement at each ROE step, everything else held constant.
    Returns (rows, per_10bp) where rows = [(roe, rr, delta_vs_base)]."""
    eq = (s.equity_ratio or 0) / 100.0
    debt_c = (s.cost_of_debt or 0) / 100.0
    base_fixed = ((s.opex or 0) + (s.depreciation or 0) + (s.taxes or 0)
                  + sum(a.amount or 0 for a in s.adjustments))
    rb = s.rate_base or 0
    per_10bp = rb * eq * 0.001
    base_rr = scenario_math(s)["revenue_requirement"]
    rows = []
    r = low
    while r <= high + 1e-9 and len(rows) < 101:
        ror = eq * r / 100.0 + (1 - eq) * debt_c
        rr = rb * ror + base_fixed
        rows.append((round(r, 3), rr, rr - base_rr))
        r += step_bps / 100.0
    return rows, per_10bp


@app.get("/cases/{case_id}/scenarios", response_class=HTMLResponse)
def scenario_workbench(request: Request, case_id: int, db: Session = Depends(get_db)):
    case = db.query(Case).filter(Case.id == case_id).first()
    if not case:
        return HTMLResponse("Case not found.", status_code=404)
    ctx = _scenario_ctx(db, case)
    # ROE sensitivity toggles: ?sens=<scenario_id>&low=9.0&high=10.5&step=10
    sens, sens_errors = None, []
    q = request.query_params
    if "sens" in q:
        s = db.query(Scenario).filter(Scenario.id == q["sens"],
                                      Scenario.case_id == case.id).first()
        if not s:
            sens_errors.append("Pick one of this case's scenarios for the sensitivity run.")
        else:
            try:
                low = float(q.get("low", (s.roe or 9.5) - 1.0))
                high = float(q.get("high", (s.roe or 9.5) + 1.0))
                step = float(q.get("step", 10))
            except (TypeError, ValueError):
                low = high = step = None
                sens_errors.append("Low, high, and step need to be numbers.")
            if low is not None:
                if not (0 <= low < high <= 20):
                    sens_errors.append("Keep the ROE range between 0 and 20, low below high.")
                elif not (0 < step <= 200):
                    sens_errors.append("Keep the step between 1 and 200 basis points.")
                else:
                    rows, per_10bp = roe_sensitivity(s, low, high, step)
                    af = ctx["as_filed"]
                    af_rr = af.revenue_requirement if af else None
                    sens = {"scenario": s, "rows": rows, "per_10bp": per_10bp,
                            "low": low, "high": high, "step": step,
                            "base_rr": scenario_math(s)["revenue_requirement"],
                            "af_rr": af_rr}
    ctx["sens"] = sens
    ctx["sens_errors"] = sens_errors
    ctx["sens_q"] = {k: q.get(k, "") for k in ("sens", "low", "high", "step")}
    return templates.TemplateResponse(request, "scenarios.html",
                                      {"request": request, **ctx})


@app.post("/cases/{case_id}/scenarios")
async def scenario_create(request: Request, case_id: int, db: Session = Depends(get_db)):
    case = db.query(Case).filter(Case.id == case_id).first()
    if not case:
        return HTMLResponse("Case not found.", status_code=404)
    form = dict(await request.form())
    errors = []
    name = (form.get("name") or "").strip()
    if not name:
        errors.append("Give the scenario a name — e.g. 'Year-end RB, 10.1% ROE'.")
    tp = form.get("test_period_type") or "historic_adjusted"
    if tp not in TEST_PERIOD_LABELS:
        errors.append("Pick a test period type from the list.")
    rbm = form.get("rate_base_method") or "average_13mo"
    if rbm not in RB_METHOD_LABELS:
        errors.append("Pick a rate base measurement from the list.")
    roem = form.get("roe_method") or "dcf"
    if roem not in ROE_METHOD_LABELS:
        errors.append("Pick an ROE method from the list.")
    dc = (form.get("date_certain") or "").strip() or None
    if dc and not _sdate(dc):
        errors.append(f"Date certain '{dc}' isn't a real date — use YYYY-MM-DD or leave it blank.")
    roe = _num(form, "roe", "ROE", errors, lo=0, hi=20)
    eq = _num(form, "equity_ratio", "Equity ratio", errors, lo=0, hi=100)
    debt = _num(form, "cost_of_debt", "Cost of debt", errors, lo=0, hi=25)
    rb = _num(form, "rate_base", "Rate base", errors, lo=0, hi=1e6)
    opex = _num(form, "opex", "Operating expenses", errors, lo=-1e6, hi=1e6,
                required=False, default=0)
    depr = _num(form, "depreciation", "Depreciation", errors, lo=-1e6, hi=1e6,
                required=False, default=0)
    taxes = _num(form, "taxes", "Taxes", errors, lo=-1e6, hi=1e6,
                 required=False, default=0)
    risk = form.get("risk_level") or "unrated"
    if risk not in RISK_LABELS:
        errors.append("Pick a litigation-risk rating from the list.")
    adjs, aerrs = parse_adjustments(form.get("adjustments_text"))
    errors.extend(aerrs)
    if errors:
        return templates.TemplateResponse(request, "scenarios.html",
                                          {"request": request,
                                           **_scenario_ctx(db, case, errors, form)},
                                          status_code=400)
    s = Scenario(case_id=case.id, name=name, test_period_type=tp,
                 rate_base_method=rbm, date_certain=dc, roe_method=roem,
                 roe=roe, equity_ratio=eq, cost_of_debt=debt, rate_base=rb,
                 opex=opex, depreciation=depr, taxes=taxes, risk_level=risk,
                 risk_note=(form.get("risk_note") or "").strip() or None,
                 notes=(form.get("notes") or "").strip() or None)
    db.add(s)
    db.flush()
    for a in adjs:
        db.add(ScenarioAdjustment(scenario_id=s.id, **a))
    db.commit()
    return RedirectResponse(f"/cases/{case_id}/scenarios", status_code=303)


@app.post("/scenarios/{scenario_id}/risk")
async def scenario_set_risk(request: Request, scenario_id: int,
                            db: Session = Depends(get_db)):
    s = db.query(Scenario).filter(Scenario.id == scenario_id).first()
    if not s:
        return HTMLResponse("Scenario not found.", status_code=404)
    form = await request.form()
    risk = form.get("risk_level") or "unrated"
    if risk in RISK_LABELS:
        s.risk_level = risk
        s.risk_note = (form.get("risk_note") or "").strip() or None
        db.commit()
    return RedirectResponse(f"/cases/{s.case_id}/scenarios", status_code=303)


@app.post("/scenarios/{scenario_id}/delete")
def scenario_delete(scenario_id: int, db: Session = Depends(get_db)):
    s = db.query(Scenario).filter(Scenario.id == scenario_id).first()
    if not s:
        return HTMLResponse("Scenario not found.", status_code=404)
    case_id = s.case_id
    db.delete(s)
    db.commit()
    return RedirectResponse(f"/cases/{case_id}/scenarios", status_code=303)


def _coss_source(request, db, case):
    """Resolve the RR source for COSS pages: ?src=as_filed (default) or
    ?src=scenario:<id>. Returns (label, components dict, error)."""
    q = request.query_params.get("src", "as_filed")
    if q.startswith("scenario:"):
        try:
            sid = int(q.split(":", 1)[1])
        except ValueError:
            return None, None, "That scenario ID didn't parse - pick one from the list."
        s = db.query(Scenario).filter(Scenario.id == sid,
                                      Scenario.case_id == case.id).first()
        if not s:
            return None, None, "Pick one of this case's scenarios."
        return f"Scenario: {s.name}", rr_source_components(s), None
    pos = db.query(ThreeWayPosition).filter(
        ThreeWayPosition.case_id == case.id,
        ThreeWayPosition.stage == "as_filed").first()
    if not pos:
        return None, None, ("No as-filed position yet for this case - add one with the "
                            "positions template, or pick a scenario above.")
    return "As filed", rr_source_components(pos), None


def _coss_context(request, db, case):
    """Shared context for the COSS / rates / bills pages."""
    classes = sorted(case.customer_classes, key=lambda c: (c.sort_order or 0, c.name or ""))
    scenarios = db.query(Scenario).filter(Scenario.case_id == case.id).all()
    src_label, comp, src_error = _coss_source(request, db, case)
    alloc_errors = validate_coss_allocations(classes) if classes and not src_error else []
    class_rr = class_revenue_requirements(classes, comp) if comp and not alloc_errors else {}
    return {"request": request, "case": case, "classes": classes,
            "scenarios": scenarios, "src": request.query_params.get("src", "as_filed"),
            "src_label": src_label, "src_error": src_error,
            "alloc_errors": alloc_errors, "comp": comp, "class_rr": class_rr,
            "type_labels": TYPE_LABELS}


@app.get("/cases/{case_id}/coss", response_class=HTMLResponse)
def coss_page(request: Request, case_id: int, db: Session = Depends(get_db)):
    """Cost-of-service allocation: revenue requirement components by class."""
    case = db.query(Case).filter(Case.id == case_id).first()
    if not case:
        return HTMLResponse("Case not found.", status_code=404)
    ctx = _coss_context(request, db, case)
    ctx["coss_labels"] = COSS_LABELS
    return templates.TemplateResponse(request, "coss.html", ctx)


@app.get("/cases/{case_id}/rates", response_class=HTMLResponse)
def rates_page(request: Request, case_id: int, db: Session = Depends(get_db)):
    """Rate design: current vs proposed rates per class, with the proposed
    energy charge solved as the plug."""
    case = db.query(Case).filter(Case.id == case_id).first()
    if not case:
        return HTMLResponse("Case not found.", status_code=404)
    ctx = _coss_context(request, db, case)
    designed = {c.id: design_rates(c, ctx["class_rr"][c.id]["total"])
                for c in ctx["classes"] if c.id in ctx["class_rr"]}
    ctx["designed"] = designed
    return templates.TemplateResponse(request, "rates.html", ctx)


@app.get("/cases/{case_id}/bills", response_class=HTMLResponse)
def bills_page(request: Request, case_id: int, db: Session = Depends(get_db)):
    """Bill impacts: typical bills at low / typical / high usage per class."""
    case = db.query(Case).filter(Case.id == case_id).first()
    if not case:
        return HTMLResponse("Case not found.", status_code=404)
    ctx = _coss_context(request, db, case)
    impacts = {c.id: bill_impacts(c, ctx["class_rr"][c.id]["total"])
               for c in ctx["classes"] if c.id in ctx["class_rr"]}
    ctx["impacts"] = impacts
    return templates.TemplateResponse(request, "bills.html", ctx)


# ------------------------------------------------------------------ Executive
# insights: when to file, what to ask for.
#
# The C-suite asks two questions the workbench didn't answer. (1) What
# does delay cost? Every month without new rates forfeits 1/12 of the
# annual revenue increase — money that is gone forever, never recovered
# in a later case. (2) Which levers matter? Perturb each RR input by a
# standard increment and rank by dollar impact, so leadership aims
# testimony at the three biggest levers instead of tuning the model.

def _exec_inputs(src):
    """The seven RR inputs off a ThreeWayPosition or Scenario ($M / %)."""
    adj = sum(a.amount or 0 for a in getattr(src, "adjustments", None) or [])
    return {"rate_base": src.rate_base or 0, "equity_ratio": src.equity_ratio or 0,
            "roe": src.roe or 0, "cost_of_debt": src.cost_of_debt or 0,
            "opex": src.opex or 0, "depreciation": src.depreciation or 0,
            "taxes": src.taxes or 0, "adjustments": adj}


EXEC_LEVERS = [
    ("roe", "ROE", "+10 bps", lambda v: v + 0.10),
    ("equity_ratio", "Equity ratio", "+1 pt", lambda v: v + 1.0),
    ("rate_base", "Rate base", "+$100M", lambda v: v + 100.0),
    ("cost_of_debt", "Cost of debt", "+10 bps", lambda v: v + 0.10),
    ("opex", "O&M expense", "+$10M", lambda v: v + 10.0),
    ("depreciation", "Depreciation", "+$10M", lambda v: v + 10.0),
    ("taxes", "Taxes", "+$10M", lambda v: v + 10.0),
]


def lever_ranking(src):
    """Bump each lever by its standard increment, recompute RR through the
    shared engine, and rank by absolute dollar impact ($M)."""
    base = _exec_inputs(src)
    base_rr = rr_from_inputs(**base)
    rows = []
    for key, label, incr_label, bump in EXEC_LEVERS:
        bumped = dict(base)
        bumped[key] = bump(base[key])
        delta = rr_from_inputs(**bumped) - base_rr
        rows.append({"key": key, "label": label, "increment": incr_label,
                     "delta": delta})
    rows.sort(key=lambda r: abs(r["delta"]), reverse=True)
    return {"base_rr": base_rr, "inputs": base, "levers": rows}


def delay_analysis(src_rr, src_inputs, current_revenue, months):
    """Cost of waiting. If today's authorized revenue is known, each month
    of delay forfeits 1/12 of the annual increase. Always shows the
    foregone return on rate base as the profit lens."""
    ror = _ror(src_inputs["equity_ratio"], src_inputs["roe"],
               src_inputs["cost_of_debt"])
    foregone_monthly = (src_inputs["rate_base"] * ror) / 12.0
    out = {"src_rr": src_rr, "ror_pct": ror * 100.0,
           "foregone_return_monthly": foregone_monthly,
           "current_revenue": current_revenue, "months": months,
           "increase": None, "monthly": None, "rows": []}
    if current_revenue is not None:
        increase = src_rr - current_revenue
        monthly = increase / 12.0
        out["increase"] = increase
        out["monthly"] = monthly
        out["rows"] = [(m, m * monthly) for m in range(1, months + 1)]
    return out


@app.get("/cases/{case_id}/exec", response_class=HTMLResponse)
def exec_page(request: Request, case_id: int, db: Session = Depends(get_db)):
    """Executive insights: cost of regulatory delay + ranked RR levers."""
    case = db.query(Case).filter(Case.id == case_id).first()
    if not case:
        return HTMLResponse("Case not found.", status_code=404)
    af = _as_filed(db, case)
    scenarios = (db.query(Scenario).filter(Scenario.case_id == case.id)
                 .order_by(Scenario.id).all())
    q = request.query_params
    # Source: "as_filed" (default) or a scenario id.
    src_key = q.get("src", "as_filed")
    src, src_label, src_rr, src_inputs = None, "", None, None
    errors = []
    if src_key == "as_filed":
        src, src_label = af, "As filed"
    else:
        try:
            sid = int(src_key)
        except (TypeError, ValueError):
            sid = None
        src = next((s for s in scenarios if s.id == sid), None) if sid else None
        src_label = src.name if src else ""
        if not src:
            errors.append("Pick this case's as-filed position or one of its scenarios.")
    if src:
        src_inputs = _exec_inputs(src)
        if isinstance(src, Scenario):
            src_rr = scenario_math(src)["revenue_requirement"]
        else:
            src_rr = (af.revenue_requirement if af.revenue_requirement
                      else rr_from_inputs(**src_inputs))
    # Today's authorized revenue = as-filed RR minus the requested increase.
    current_revenue = None
    if (af and af.revenue_requirement not in (None, 0)
            and af.revenue_change not in (None, 0)):
        current_revenue = af.revenue_requirement - af.revenue_change
    try:
        months = int(q.get("months", 12))
    except (TypeError, ValueError):
        months = 12
    months = max(1, min(months, 60))
    delay = (delay_analysis(src_rr, src_inputs, current_revenue, months)
             if src else None)
    levers = lever_ranking(src) if src else None
    has_build = bool(src) and any(v for k, v in src_inputs.items()
                                  if k != "adjustments")
    return templates.TemplateResponse(request, "exec.html", {
        "request": request, "case": case, "as_filed": af,
        "scenarios": scenarios, "src_key": src_key, "src_label": src_label,
        "delay": delay, "levers": levers, "months": months,
        "has_build": has_build, "errors": errors,
        "q": {"src": src_key, "months": str(months)},
    })


@app.get("/riders", response_class=HTMLResponse)
def rider_list(request: Request, db: Session = Depends(get_db)):
    riders = (db.query(TariffRider).join(Utility)
              .order_by(Utility.name, TariffRider.name).all())
    return templates.TemplateResponse(request, "riders.html", {
        "request": request, "riders": riders, "disp_labels": DISP_LABELS,
        "rider_status_labels": RIDER_STATUS_LABELS})


@app.get("/charts", response_class=HTMLResponse)
def chart_page(request: Request, db: Session = Depends(get_db)):
    sector = request.query_params.get("sector", "all")
    if sector not in ("all", "electric", "gas"):
        sector = "all"
    cases = db.query(Case).all()
    if sector != "all":
        cases = [c for c in cases if (c.utility.sector or "electric") == sector]
    rev_groups, roe_groups = [], []
    for c in sorted(cases, key=lambda x: x.docket):
        pos = {p.stage: p for p in c.positions if not p.period or "TY1" in (p.period or "")}
        af, fn = pos.get("as_filed"), pos.get("final_or_stip")
        short = c.utility.name.replace(" Energy Ohio", "").replace(" Ohio", "")
        label = f"{short}"
        sub = c.docket.replace("-EL-AIR", "").replace("-GA-AIR", "")
        logo = UTILITY_LOGOS.get(c.utility.name)
        if af and af.revenue_change is not None and fn and fn.revenue_change is not None:
            rev_groups.append({"label": label, "sub": sub, "logo": logo,
                               "bars": [(af.revenue_change, charts.SLATE),
                                        (fn.revenue_change, charts.BLUE)]})
        if af and af.roe is not None and fn and fn.roe is not None:
            roe_groups.append({"label": label, "sub": sub, "logo": logo,
                               "bars": [(af.roe, charts.AMBER), (fn.roe, charts.GREEN)]})
    rev_svg = charts.grouped_bars(rev_groups, charts.money)
    roe_svg = charts.grouped_bars(roe_groups, charts.pct)
    return templates.TemplateResponse(request, "charts.html", {
        "request": request, "rev_svg": rev_svg, "roe_svg": roe_svg,
        "sector": sector,
        "rev_legend": charts.legend([(charts.SLATE, "As filed"), (charts.BLUE, "Final / stipulation")]),
        "roe_legend": charts.legend([(charts.AMBER, "Requested"), (charts.GREEN, "Authorized / settled")])})


@app.get("/benchmarks", response_class=HTMLResponse)
def benchmark_page(request: Request, db: Session = Depends(get_db)):
    """Phase 1: peer benchmarking — asked vs. granted, haircuts, and the
    Ohio landing zone, as a table the charts page can't show."""
    sector = request.query_params.get("sector", "all")
    if sector not in ("all", "electric", "gas"):
        sector = "all"
    rows, landing = benchmark_rows(db, sector)
    return templates.TemplateResponse(request, "benchmarks.html", {
        "request": request, "rows": rows, "landing": landing, "sector": sector,
        "coverage": benchmark_coverage(db, sector)})


@app.get("/deadlines", response_class=HTMLResponse)
def deadline_page(request: Request, db: Session = Depends(get_db)):
    """Phase 1: the deadline machine — every dated obligation across every
    case, overdue first, then upcoming."""
    today = date.today().isoformat()
    items = deadline_items(db)
    overdue = [i for i in items if (i["date"] or "9999") < today]
    upcoming = [i for i in items if (i["date"] or "9999") >= today]
    return templates.TemplateResponse(request, "deadlines.html", {
        "request": request, "overdue": overdue, "upcoming": upcoming,
        "today": today, "kind_labels": KIND_LABELS})


@app.get("/countdown", response_class=HTMLResponse)
def countdown_page(request: Request, db: Session = Depends(get_db)):
    """Phase 3: next-filing countdown — each utility's next dated step and
    how many days out it sits, nearest first. Dates are tracked facts;
    verify against PUCO DIS before filing around them."""
    return templates.TemplateResponse(request, "countdown.html", {
        "request": request, "rows": countdown_rows(db),
        "today": date.today().isoformat(), "kind_labels": KIND_LABELS})


@app.get("/tracker", response_class=HTMLResponse)
def tracker_page(request: Request, db: Session = Depends(get_db)):
    """Phase 3: rider/deferral tracker — open rider-review proceedings,
    deferral proceedings, riders with no disposition call, and riders
    whose authority case is still open. Links are exact docket matches;
    nothing is linked by guesswork."""
    return templates.TemplateResponse(request, "tracker.html", {
        "request": request, "t": tracker_rows(db),
        "disp_labels": DISP_LABELS,
        "rider_status_labels": RIDER_STATUS_LABELS})


@app.get("/precedents", response_class=HTMLResponse)
def precedents_page(request: Request, db: Session = Depends(get_db)):
    """Phase 3: precedent library — decided cases reorganized by issue.
    Only decided cases appear; pending and stipulated cases are not
    precedent yet."""
    return templates.TemplateResponse(request, "precedents.html", {
        "request": request, "sections": precedent_rows(db),
        "disp_labels": DISP_LABELS})


@app.get("/intervenors", response_class=HTMLResponse)
def intervenors_page(request: Request, db: Session = Depends(get_db)):
    """Phase 3: intervenor positions by case, plus the extraction queue
    of open Tier 1 cases with no positions on file yet."""
    return templates.TemplateResponse(request, "intervenors.html", {
        "request": request, "rows": intervenor_rows(db),
        "issue_labels": ISSUE_LABELS})


# ---------------------------------------------------------------- import

@app.get("/import", response_class=HTMLResponse)
def import_page(request: Request):
    return templates.TemplateResponse(request, "import.html", {
        "request": request, "templates": excel_templates.TEMPLATES})


@app.get("/templates/{kind}")
def download_template(kind: str):
    if kind not in excel_templates.TEMPLATES:
        return HTMLResponse("Unknown template.", status_code=404)
    filename, builder, _label = excel_templates.TEMPLATES[kind]
    buf = builder()
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@app.post("/import/{kind}", response_class=HTMLResponse)
async def upload_import(request: Request, kind: str, file: UploadFile = File(...),
                        db: Session = Depends(get_db)):
    if kind not in excel_import.VALIDATORS:
        return HTMLResponse("Unknown import type.", status_code=404)
    label = excel_templates.TEMPLATES[kind][2]
    try:
        raw = await file.read()
    except Exception:
        raw = b""
    if not raw:
        return templates.TemplateResponse(request, "import_result.html", {
            "request": request, "kind": kind, "label": label,
            "errors": ["That upload came through empty. Please choose an .xlsx file and try again."],
            "rows": [], "token": None})
    rows, errors = excel_import.VALIDATORS[kind](BytesIO(raw), db)
    if errors:
        return templates.TemplateResponse(request, "import_result.html", {
            "request": request, "kind": kind, "label": label,
            "errors": errors, "rows": [], "token": None})
    if not rows:
        return templates.TemplateResponse(request, "import_result.html", {
            "request": request, "kind": kind, "label": label,
            "errors": ["I didn't find any data rows to import. Fill in at least one row on the "
                       "'Data - fill this in' sheet (the example row doesn't count) and try again."],
            "rows": [], "token": None})
    token = uuid.uuid4().hex
    _pending_imports[token] = (kind, rows)
    return templates.TemplateResponse(request, "import_result.html", {
        "request": request, "kind": kind, "label": label,
        "errors": [], "rows": rows, "token": token})


@app.post("/import/{kind}/confirm", response_class=HTMLResponse)
def confirm_import(request: Request, kind: str, token: str = Form(...),
                   db: Session = Depends(get_db)):
    label = excel_templates.TEMPLATES.get(kind, ("", None, kind))[2]
    pending = _pending_imports.pop(token, None)
    if not pending or pending[0] != kind:
        return templates.TemplateResponse(request, "import_result.html", {
            "request": request, "kind": kind, "label": label,
            "errors": ["That import preview expired. Please upload the file again."],
            "rows": [], "token": None})
    _kind, rows = pending
    try:
        n = excel_import.LOADERS[_kind](db, rows)
    except Exception as e:  # never show a traceback to the user
        return templates.TemplateResponse(request, "import_result.html", {
            "request": request, "kind": kind, "label": label,
            "errors": [f"Something went wrong saving the data ({e}). Nothing was loaded. "
                       f"Please try again or check the file."],
            "rows": [], "token": None})
    return templates.TemplateResponse(request, "import_done.html", {
        "request": request, "label": label, "count": n})


@app.post("/seed")
def reseed(db: Session = Depends(get_db)):
    seed_module.seed()
    return RedirectResponse("/", status_code=303)
