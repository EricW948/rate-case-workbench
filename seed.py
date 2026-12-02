"""Seed the database from the v1 research files. Idempotent: safe to re-run.

Sources (no invented data; gaps left null and noted):
- dis-docs/extraction/electric-outcomes.md   (six decided electric cases)
- dis-docs/25-0958-EL-AIR/comparison.md     (AES prospective three-way + riders)
- dis-docs/26-0347-EL-AIR/as-filed-snapshot.md (FirstEnergy prospective as-filed)
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import database
from database import init_db
from models import Utility, ServiceArea, Case, ThreeWayPosition, TariffRider, Document, EarnedROE, DiscoveryRequest, ExpertWitness, Milestone, IntervenorPosition


# Stock tickers for the dashboard/landing pages (display only).
TICKERS = {
    "AES Ohio": "NYSE: AES",
    "AEP Ohio": "Nasdaq: AEP",
    "AEP Ohio Transmission Company": "Nasdaq: AEP",
    "Duke Energy Ohio (Electric)": "NYSE: DUK",
    "Duke Energy Ohio (Gas)": "NYSE: DUK",
    "FirstEnergy": "NYSE: FE",
    "Columbia Gas of Ohio": "NYSE: NI",
    "CenterPoint Energy Ohio": "NYSE: NFG",
    "Enbridge Gas Ohio": "NYSE: ENB",
}
PARENTS = {
    "AES Ohio": "AES Corporation",
    "AEP Ohio": "American Electric Power",
    "AEP Ohio Transmission Company": "American Electric Power",
    "Duke Energy Ohio (Electric)": "Duke Energy",
    "Duke Energy Ohio (Gas)": "Duke Energy",
    "FirstEnergy": "FirstEnergy Corp.",
    "Columbia Gas of Ohio": "NiSource",
    "CenterPoint Energy Ohio": "National Fuel Gas Company",
    "Enbridge Gas Ohio": "Enbridge Inc.",
}


def get_or_create_utility(db, name, sector="electric"):
    u = db.query(Utility).filter(Utility.name == name).first()
    if not u:
        u = Utility(name=name, sector=sector)
        db.add(u)
        db.flush()
    if sector and u.sector != sector:
        u.sector = sector
    ticker = TICKERS.get(name)
    if ticker and u.ticker != ticker:
        u.ticker = ticker
    parent = PARENTS.get(name)
    if parent and u.parent_company != parent:
        u.parent_company = parent
    return u


def ensure_intervenor_position(db, case, intervenor, issue, summary,
                               value_text=None, source_doc=None,
                               source_date=None, notes=None):
    """Create-if-missing by case + intervenor + issue, so re-running seed
    (or the startup migration) never duplicates a position."""
    p = db.query(IntervenorPosition).filter(
        IntervenorPosition.case_id == case.id,
        IntervenorPosition.intervenor == intervenor,
        IntervenorPosition.issue == issue).first()
    if not p:
        db.add(IntervenorPosition(case_id=case.id, intervenor=intervenor,
                                  issue=issue, summary=summary,
                                  value_text=value_text, source_doc=source_doc,
                                  source_date=source_date, notes=notes))
        db.flush()
    return p


def ensure_milestone(db, case, label, due_date, kind="deadline", notes=None):
    """Phase 1 deadline machine: create-if-missing, keyed case + label + date."""
    m = db.query(Milestone).filter(
        Milestone.case_id == case.id, Milestone.label == label,
        Milestone.due_date == due_date).first()
    if not m:
        m = Milestone(case_id=case.id, label=label, due_date=due_date,
                      kind=kind, notes=notes)
        db.add(m)
    return m


# Phase 1 (2026-10-29): dated obligations on open cases, from tracked dockets.
# Never invent dates: AES 25-0958 (decision date unknown) and Columbia 26-0965
# (no dated milestones on record) have none.
# Nov 27 refresh (2026-12-02): Duke deposition notices 11/23, Columbia Staff R&R
# 11/23, AES 26-0974 transcript 11/23, FE Staff report filed 11/30, Duke
# prehearing 01/06/2027, Duke Gas dates (Staff report 01/11, prehearing 03/16,
# hearing 03/30), FE prehearing 02/18/2027.
PHASE1_MILESTONES = [
    ("26-0974-EL-SSO", "Testimony in support of stipulation due", "2026-11-09", "testimony", "Stipulation and Recommendation filed 11/05/2026; ALJ Entry orders supporting testimony by 11/09/2026."),
    ("26-0974-EL-SSO", "Evidentiary hearing (10 AM, Room 11-A)", "2026-11-12", "hearing", "AES SSO evidentiary hearing."),
    ("26-0755-EL-ATA", "Replies and interventions due", "2026-11-12", "comments", "Duke Rate DC replies and interventions due."),
    ("26-0965-GA-AIR", "Supplemental documentation filed (EJO-4/EJO-5, corrected Exhibit F Attachment 1, TLS-3)", "2026-11-16", "filing", "Filed 11/16/2026 by Eric B. Gallon for Columbia Gas of Ohio — six Gallon filings: Confidential Attachment EJO-4 and EJO-5; Confidential Rate of Return Summary Schedules D-1.B through D-5.B; Confidential Application — Exhibit F Attachment 1; Confidential Testimony — Attachment TLS-3 (Shaeffer); public versions of Exhibit F Attachment 1 and NiSource Schedule Ds. Also filed 11/16/2026 by Matthew R. Pritchard for Columbia: Supplemental Information for Schedules B-3.2, B-3.3, B-4, C-3.2, C-3.3, C-3.5, C-3.6, E-3.3, E-4.1, E-4.2 and Schedules E-2.2 and E-2.3. Verified on DIS 11/17/2026; Pritchard filings verified on DIS 11/20/2026."),
    ("25-1097-GA-AIR", "Post-hearing reply briefs filed", "2026-11-20", "filing", "OCC Reply Brief in Opposition to the Stipulation (19 pp.); Enbridge Post-Hearing Reply Brief (56 pp.); NOPEC Reply Brief (16 pp.); Staff Reply Brief (24 pp.). Verified on DIS 11/20/2026."),
    ("26-0505-EL-FOR", "Notice of intent to intervene due", "2026-11-23", "deadline", "Per ALJ Entry 10/14/2026 (Fayne). Verified on DIS 11/20/2026. Deadline passed with ZERO notices of intent to intervene filed in the docket as of 11/27/2026. Verified on DIS 11/27/2026."),
    ("26-0132-EL-AIR", "Notices of Deposition Duces Tecum filed", "2026-11-23", "filing", "Six notices by Tammy M. Meyer for Duke Energy Ohio: Walmart Inc. (6 pp.); The Kroger Co. (6 pp.); University of Cincinnati (6 pp.); Ohio Energy Leadership Council (6 pp.); Ohio Manufacturers' Association Energy Group (6 pp.); Office of the Ohio Consumers' Counsel (7 pp.). Verified on DIS 11/27/2026."),
    ("26-0965-GA-AIR", "Staff Review and Recommendation filed \u2014 application complete", "2026-11-23", "filing", "Filed 11/23/2026 by Matthew D. Snider for PUCO Staff, 3 pp.; Staff finds Columbia cured the deficiencies in its 11/09/2026 completeness letter and recommends the Commission find the application complete under R.C. 4903.27, 4909.19(C), 4909.193, and 4904.421. No Commission entry adopting the recommendation and no intervention ruling as of 11/27/2026. Verified on DIS 11/27/2026."),
    ("26-0974-EL-SSO", "Transcript of 11/12/2026 hearing filed", "2026-11-23", "filing", "Filed 11/23/2026 by Ken Spencer for Armstrong & Okey, Inc., 23 pp. No order after 11/12/2026. Verified on DIS 11/27/2026."),
    ("26-0347-EL-AIR", "PUCO Staff report due", "2026-11-30", "deadline", "Per July 1, 2026 ALJ Entry (DocID e6d8d067-4428-4042-8b54-3bc709c57e00). Not yet filed as of 11/17/2026. Verified on DIS 11/17/2026."),
    ("26-0347-EL-AIR", "PUCO Staff report filed", "2026-11-30", "filing", "Staff Report of Investigation filed 11/30/2026 at 2:39 PM by Matthew D. Snider for PUCO Staff, 1,523 pp. (DocID 16a8479d-75e5-4145-8d42-197e521fb25c). Staff positions not yet extracted into the three-way comparison \u2014 as-filed positions stand until then. Verified on DIS 12/02/2026."),
    ("26-0132-EL-AIR", "Local public hearing \u2014 Middletown (6 PM)", "2026-12-01", "hearing", "Duke Energy Ohio (Electric) local public hearing."),
    ("26-0347-EL-AIR", "Local public hearing \u2014 Cleveland (5 PM)", "2026-12-02", "hearing", "Lausche State Office Building, Plaza Level, 615 W. Superior Ave., Cleveland. ALJ Entry 11/05/2026."),
    ("26-0505-EL-FOR", "Motions to intervene due", "2026-12-07", "deadline", "Per ALJ Entry 10/14/2026 (Fayne). Verified on DIS 11/20/2026."),
    ("26-0347-EL-AIR", "Local public hearing \u2014 Akron (5 PM)", "2026-12-09", "hearing", "Akron-Summit County Public Library, 60 S. High St., Akron. ALJ Entry 11/05/2026."),
    ("26-0132-EL-AIR", "Local public hearings \u2014 Cincinnati/Hamilton (12:30 PM and 6 PM)", "2026-12-10", "hearing", "Duke Energy Ohio (Electric) local public hearings."),
    ("26-0505-EL-FOR", "Intervenor testimony due", "2026-12-14", "testimony", "AES forecast intervenor testimony due."),
    ("26-0347-EL-AIR", "Local public hearing \u2014 Toledo (6 PM)", "2026-12-17", "hearing", "First Floor, Commissioners' Hearing Room, One Government Center, Toledo (room corrected 11/06/2026 \u2014 not Suite 800). ALJ Entry 11/05/2026."),
    ("26-0505-EL-FOR", "Discovery cutoff", "2026-12-28", "deadline", "AES forecast discovery cutoff."),
    ("26-0505-EL-FOR", "Staff testimony due", "2027-01-05", "testimony", "AES forecast Staff testimony due."),
    ("26-0132-EL-AIR", "Prehearing conference", "2027-01-06", "hearing", "10:00 a.m., Hearing Room 11-A, 180 East Broad St., Columbus. Per 05/13/2026 Attorney Examiner Entry. Verified on DIS 11/27/2026."),
    ("26-0635-GA-AIR", "PUCO Staff report due", "2027-01-11", "deadline", "Per 08/12/2026 Attorney Examiner Entry. Verified on DIS 11/27/2026."),
    ("26-0505-EL-FOR", "Evidentiary hearing", "2027-01-12", "hearing", "AES forecast evidentiary hearing."),
    ("26-0132-EL-AIR", "Evidentiary hearing", "2027-01-20", "hearing", "Docket states no start time; 10 AM is the standard PUCO start \u2014 verify."),
    ("26-0347-EL-AIR", "Prehearing conference", "2027-02-18", "hearing", "10:00 a.m., Hearing Room 11-A, 180 East Broad St., Columbus. Per 07/01/2026 Attorney Examiner Entry. Verified on DIS 11/27/2026."),
    ("26-0347-EL-AIR", "Evidentiary hearing commences", "2027-03-01", "hearing", "ALJ Entry 11/05/2026."),
    ("26-0635-GA-AIR", "Prehearing conference", "2027-03-16", "hearing", "10:00 a.m., Hearing Room 11-C, 180 East Broad St., Columbus. Per 08/12/2026 Attorney Examiner Entry. Verified on DIS 11/27/2026."),
    ("26-0635-GA-AIR", "Evidentiary hearing", "2027-03-30", "hearing", "10:00 a.m., offices of the Commission. Per 08/12/2026 Attorney Examiner Entry. Verified on DIS 11/27/2026."),
]


# Gas position extraction (2026-10-29): three-way positions for the seven
# gas cases that previously had case rows but no positions, researched
# from PUCO hearing notices, OCC alerts, company SEC filings, State
# Affairs, and the Brakey Energy report. Figures marked "approximately"
# in their source stay approximate here; ranges live in notes, never as
# invented point figures; anything not found stays blank. The 24-0832
# final position is NOT listed — it is already on file from the O&O.
# (docket, stage, {position kwargs})
GAS_POSITIONS = [
    ("18-0298-GA-AIR", "as_filed", dict(
        revenue_change=34.0,
        notes="Filed 3/30/2018 per CenterPoint SEC 8-K: $34M base-rate "
              "increase request for VEDO's 17-county distribution business.")),
    ("18-0298-GA-AIR", "final_or_stip", dict(
        revenue_change=22.7,
        notes="O&O 8/28/2019 adopted the Jan 2019 stipulation: increase of "
              "nearly $22.7M; overall rate of return 7.48% (The Fly report "
              "of the order). ROE and rate base not on file.")),
    ("21-0637-GA-AIR", "as_filed", dict(
        revenue_change=221.429, roe=10.95,
        notes="Application 6/30/2021: $221,429,000 increase per PUCO "
              "hearing notice; requested ROE 10.95% per SFR schedules "
              "(via Paldrin snapshot). ")),
    ("21-0637-GA-AIR", "staff", dict(
        notes="Staff Report: recommended increase $35,197,000–$57,554,000 "
              "per PUCO hearing notice (range, no point figure recorded). ")),
    ("21-0637-GA-AIR", "final_or_stip", dict(
        revenue_change=68.0, roe=9.60, equity_ratio=50.6,
        rate_base=3510.0,
        notes="O&O 1/26/2023 modified/adopted stipulation: about $68M "
              "increase; ROE 9.60%, equity 50.6%, rate base $3.51B per "
              "Paldrin snapshot verified against the O&O. Affirmed by "
              "the Ohio Supreme Court 6/25/2026 (2026-Ohio-2381). ")),
    ("22-0507-GA-AIR", "as_filed", dict(
        revenue_change=49.0, roe=10.3,
        notes="Application 6/30/2022 per Duke SEC filings: approximately "
              "$49M base-rate increase, ROE 10.3%. ")),
    ("22-0507-GA-AIR", "staff", dict(
        equity_ratio=52.32,
        notes="Staff Report 12/21/2022 per Duke SEC filings: recommended "
              "$24–36M increase (range), equity 52.32%, ROE range "
              "9.03–10.04%. ")),
    ("22-0507-GA-AIR", "final_or_stip", dict(
        revenue_change=32.0, roe=9.6, equity_ratio=52.32,
        notes="Stipulation 4/28/2023 (all parties except OCC), O&O "
              "11/1/2023 approving as filed: approximately $32M increase, "
              "equity 52.32%, ROE 9.6% (Duke SEC filings). ")),
    ("23-0894-GA-AIR", "as_filed", dict(
        revenue_change=212.0,
        notes="Application 10/31/2023: $212M proposed increase per OCC "
              "(30% distribution hike). ")),
    ("23-0894-GA-AIR", "final_or_stip", dict(
        revenue_change=-26.3, roe=9.79,
        notes="O&O 6/26/2025: $26M rate decrease (Paldrin: -$26.3M "
              "verified against the O&O); approved ROE 9.79%. Appealed "
              "to the Ohio Supreme Court (No. 2025-1622); Commission "
              "orders final. ")),
    ("24-0832-GA-AIR", "as_filed", dict(
        revenue_change=99.5,
        notes="Application 10/29/2024: $99.5M annual base distribution "
              "increase per State Affairs report of the filing. ")),
    ("24-0832-GA-AIR", "staff", dict(
        notes="Staff recommended a $25.1–34.6M increase per State "
              "Affairs report (range, no point figure recorded). ")),
    ("25-1097-GA-AIR", "as_filed", dict(
        revenue_change=163.1,
        notes="Application 12/31/2025: roughly $163.1M requested per "
              "Brakey Energy report of the 9/15/2026 stipulation filing. "
              "Staff Report issued 7/6/2026; figure not yet extracted. ")),
    ("26-0635-GA-AIR", "as_filed", dict(
        revenue_change=102.0, roe=10.5, equity_ratio=53.14,
        notes="Application filed 6/29/2026 per Duke 10-Q: approximately "
              "$102M annualized base-rate increase, ROE 10.5%, equity "
              "53.14%. Staff Report due 1/11/2027; hearing 3/30/2027. ")),
]

# Full 8-utility open-docket sweep (2026-11-02, PUCO DIS inventory):
# Tier 2 milestones-only records, same pattern as the pilot. Dates below
# are DIS "open dates", NOT filing dates — Case.date_filed stays blank,
# never inferred. No upcoming hearing/testimony/comment dates were stated
# in DIS for these dockets as of the inventory, except where a note says
# otherwise. Scope per Eric's 11/2/2026 call: live proceedings only, plus
# the 14 individual AEC reasonable arrangements; routine annual RDR
# true-ups and one-off ATA tariff sheets excluded; decided cases that DIS
# still shows "open" excluded (they already live as Tier 1 builds). SSO
# live-status verification 11/2/2026: only Duke 24-0278 verified live;
# AEP 23-0023, AES 22-0900, FE 25-0092, FE 23-0301 are decided-but-unclosed
# and excluded.
# (docket, utility name, notes)
SWEEP_TIER2 = [
    ("26-0501-EL-FOR", "AEP Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "AEP Ohio long-term forecast report. DIS open date 01/02/2026."),
    ("25-1039-EL-ATR", "AEP Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Transfer of Ohio Valley Electric Corporation (OVEC) interests to an "
     "affiliate. DIS open date 11/03/2025. Approved by Finding & Order "
     "12/17/2025; notice of transfer filed 06/02/2026."),
    ("25-0110-EL-RDR", "AEP Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Review of the Distribution Investment Rider. "
     "DIS open date 03/11/2025."),
    ("23-1017-EL-UNC", "AEP Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Commission review of the Phase 3 GridSMART project. "
     "DIS open date 11/01/2023."),
    ("26-0612-EL-UNC", "AEP Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Significantly Excessive Earnings Test (SEET) for 2025. "
     "DIS open date 05/15/2026."),
    ("25-0550-EL-UNC", "AEP Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Significantly Excessive Earnings Test (SEET) for 2024. "
     "DIS open date 05/14/2025."),
    ("24-0364-EL-UNC", "AEP Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "PIPP generation procurement. DIS open date 04/11/2024."),
    ("26-1024-EL-RDR", "AES Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Recovery of storm-related service restoration costs. "
     "DIS open date 10/01/2026."),
    ("25-0900-EL-RDR", "AES Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Storm-related cost recovery. DIS open date 10/01/2025."),
    ("26-0541-EL-RDR", "AES Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Review of the Alternative Energy Rider. DIS open date 05/22/2026."),
    ("26-0961-EL-UNC", "AES Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Settlement agreement proceeding; settlement agreement filed "
     "09/21/2026, OCC motion to intervene 10/01/2026. "
     "DIS open date 09/21/2026."),
    ("26-0033-GA-UNC", "CenterPoint Energy Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Notice of transaction involving Vectren Energy Delivery of Ohio "
     "d/b/a CenterPoint Energy Ohio. DIS open date 01/09/2026."),
    ("23-1020-GA-RDR", "CenterPoint Energy Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Tax Savings Credit Rider adjustment. DIS open date 09/29/2023."),
    ("24-0820-GA-RDR", "CenterPoint Energy Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Energy Efficiency Funding Rider. DIS open date 07/01/2024."),
    ("26-0121-GA-UNC", "Columbia Gas of Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Natural gas supply procurement for the Standard Choice Offer. "
     "DIS open date 01/02/2026."),
    ("23-0503-EL-FOR", "Duke Energy Ohio (Electric)",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Long-term forecast and resource plan. DIS open date 01/03/2023."),
    ("25-0154-EL-RDR", "Duke Energy Ohio (Electric)",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Power Future Initiatives Rider. DIS open date 03/31/2025."),
    ("24-0637-EL-RDR", "Duke Energy Ohio (Electric)",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Annual review of the Distribution Capital Investment Rider. "
     "DIS open date 07/05/2024."),
    ("26-0118-GA-UNC", "Duke Energy Ohio (Gas)",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Natural gas supply procurement for SSO customers. "
     "DIS open date 01/02/2026."),
    ("26-0029-GA-UNC", "Duke Energy Ohio (Gas)",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Implementation of the Tax Cuts and Jobs Act of 2017. "
     "DIS open date 01/30/2026."),
    ("25-0139-GA-UNC", "Duke Energy Ohio (Gas)",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Alternate supplier for PIPP customers. DIS open date 02/14/2025."),
    ("26-0119-GA-UNC", "Enbridge Gas Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Natural gas supply procurement for SSO and SCO customers. "
     "DIS open date 01/02/2026."),
    ("26-0504-EL-FOR", "FirstEnergy",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Long-term forecast report (joint Ohio Edison / CEI / Toledo "
     "Edison). DIS open date 01/02/2026."),
    ("26-0798-EL-UNC", "FirstEnergy",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Prudency review of deferred storm restoration costs; auditor Aadi "
     "Advisory LLC selected 09/17/2026. DIS open date 07/29/2026."),
    ("25-0240-EL-UNC", "FirstEnergy",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Quadrennial review of ESP III. DIS open date 03/14/2025."),
    ("23-0893-EL-RDR", "FirstEnergy",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "2023 review of the Delivery Capital Recovery Rider. DIS open date "
     "not stated in the 11/2/2026 inventory."),
    ("22-0892-EL-RDR", "FirstEnergy",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "2022 review of the Delivery Capital Recovery Rider. DIS open date "
     "not stated in the 11/2/2026 inventory."),
    ("26-0706-EL-AEC", "AEP Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Reasonable arrangement with Belden Brick. "
     "DIS open date 06/16/2026."),
    ("25-1096-EL-AEC", "AEP Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Reasonable arrangement case; customer not named in the 11/2/2026 "
     "DIS inventory. DIS open date 11/24/2025."),
    ("25-0134-EL-AEC", "AEP Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Reasonable arrangement case; customer not named in the 11/2/2026 "
     "DIS inventory. DIS open date 02/12/2025."),
    ("25-0133-EL-AEC", "AEP Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Reasonable arrangement case; customer not named in the 11/2/2026 "
     "DIS inventory. DIS open date 02/12/2025."),
    ("24-0734-EL-AEC", "AEP Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Reasonable arrangement case; customer not named in the 11/2/2026 "
     "DIS inventory. DIS open date 07/19/2024."),
    ("24-0383-EL-AEC", "AEP Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Reasonable arrangement with 500 N 4th Street LLC d/b/a Standard "
     "Power. DIS open date 04/12/2024."),
    ("24-0025-EL-AEC", "AEP Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Reasonable arrangement with JSW Steel USA Ohio. "
     "DIS open date 01/10/2024."),
    ("23-0948-EL-AEC", "AEP Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Reasonable arrangement with SAI US. DIS open date 10/13/2023."),
    ("23-0891-EL-AEC", "AEP Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Reasonable arrangement with New Albany Data Center, LLC. "
     "DIS open date 09/28/2023."),
    ("23-0866-EL-AEC", "AEP Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Reasonable arrangement with Crown56, LLC. "
     "DIS open date 09/13/2023."),
    ("23-0858-EL-AEC", "AEP Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Reasonable arrangement with Amazon Data Services, Inc. "
     "DIS open date 11/14/2023."),
    ("26-0748-EL-AEC", "Duke Energy Ohio (Electric)",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Economic development / reasonable arrangement case; customer not "
     "named in the 11/2/2026 DIS inventory. DIS open date 07/08/2026."),
    ("26-0680-EL-AEC", "Duke Energy Ohio (Electric)",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Economic development / reasonable arrangement case with the "
     "University of Cincinnati. DIS open date 06/22/2026."),
    ("24-0146-EL-AEC", "FirstEnergy",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Reasonable arrangement with Viking Data Center and Ohio Edison "
     "Company. DIS open date 02/21/2024."),
    ("24-0278-EL-SSO", "Duke Energy Ohio (Electric)",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Standard service offer case; Opinion & Order 05/14/2025 adopted "
     "the stipulation, with ongoing 2026 implementation filings (SCR "
     "tariff sheets, hosting-capacity map notice, stakeholder session). "
     "DIS open date 03/25/2024. Verified LIVE 11/2/2026 — the only one "
     "of five checked SSOs still substantively active."),
    ("26-1014-GA-UNC", "Columbia Gas of Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Application to change the carrying charge calculation for Rider "
     "DSM (demand side management rider). DIS open date 09/25/2026."),
    ("26-0579-GA-UNC", "Columbia Gas of Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Annual report of pipeline safety program deferred expenses, filed "
     "05/29/2026; Staff Review and Recommendation 08/27/2026. "
     "DIS open date 05/29/2026."),
]


# Nov 17, 2026 DIS new-case sweep (Advanced Search, open dates
# 11/14–11/17/2026; verified live ~3:35 PM ET): 12 in-scope new
# proceedings. Same Tier 2 pattern as SWEEP_TIER2 — case rows only,
# milestones-only, no rate-case build; dates below are DIS "open dates",
# NOT filing dates, so Case.date_filed stays blank, never inferred. No
# upcoming hearing/testimony/comment dates were stated in DIS for these
# dockets as of the sweep. Companion dockets are standalone rows (each
# is a separate DIS case) with the companion relationship stated in the
# notes. The PIPP cases are one rider proposal per utility, docketed
# under separate purpose codes (PIP/ATA/AAM). (docket, utility name,
# notes)
SWEEP_TIER2_NOV17 = [
    ("26-1108-EL-BLN", "AES Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Application for a Certificate of Environmental Compatibility and "
     "Public Need for the Darby to Meadow 138 kV Transmission Line "
     "Project (Parts 1–4), filed by Robert J. Adams. "
     "DIS open date 11/16/2026. Verified on DIS 11/17/2026."),
    ("26-1156-EL-ATA", "Duke Energy Ohio (Electric)",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Application to Amend its Pole Attachment Tariff, filed by Emily "
     "Olive. DIS open date 11/16/2026. Verified on DIS 11/17/2026."),
    ("26-1163-EL-CSS", "AES Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Complaint: Virginia A. Townsend v. AES Ohio, alleged unfair and "
     "unjust billing practices. DIS open date 11/16/2026. Verified on "
     "DIS 11/17/2026."),
    ("26-1165-EL-PIP", "AEP Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Application for Approval of the Proposed Percentage of Income "
     "Payment Plan (PIPP) Rider, filed by Steven T. Nourse. Companion "
     "accounting-authority docket 26-1166-EL-AAM (same PIPP Rider "
     "application). Ohio Energy Group filed motions to intervene "
     "11/17/2026. DIS open date 11/16/2026. Verified on DIS 11/17/2026."),
    ("26-1166-EL-AAM", "AEP Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Accounting-authority companion to 26-1165-EL-PIP (AEP Ohio PIPP "
     "Rider application); application to change accounting methods. "
     "DIS open date 11/16/2026. Verified on DIS 11/17/2026."),
    ("26-1169-EL-PIP", "AES Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Application to Adjust its Percentage of Income Payment Plan "
     "(PIPP) Rider and for Approval of Tariff Amendments and "
     "Accounting Authority, filed by Christopher C. Hollon. Companion "
     "dockets: 26-1170-EL-ATA (tariff approval) and 26-1171-EL-AAM "
     "(accounting authority), same PIPP application. Ohio Energy Group "
     "filed motions to intervene 11/17/2026. DIS open date 11/16/2026. "
     "Verified on DIS 11/17/2026."),
    ("26-1170-EL-ATA", "AES Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Tariff-approval companion to 26-1169-EL-PIP (AES Ohio PIPP Rider "
     "application). DIS open date 11/16/2026. Verified on DIS 11/17/2026."),
    ("26-1171-EL-AAM", "AES Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Accounting-authority companion to 26-1169-EL-PIP (AES Ohio PIPP "
     "Rider application). DIS open date 11/16/2026. Verified on DIS "
     "11/17/2026."),
    ("26-1167-EL-BLN", "AEP Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Pre-Application Notification Letter for a Certificate of "
     "Environmental Compatibility and Public Need for the "
     "Stuart–Beatty (A) 345kV Transmission Line Adjustment Project, "
     "filed by Jared M. Klaus. DIS open date 11/17/2026. Verified on "
     "DIS 11/17/2026."),
    ("26-1168-EL-BNR", "AEP Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Pre-Application Notification of the Construction Notice for a "
     "Certificate of Environmental Compatibility and Public Need for "
     "the Stuart–Point O 345kV Transmission Line Adjustment Project, "
     "filed by Jared M. Klaus. DIS open date 11/17/2026. Verified on "
     "DIS 11/17/2026."),
    ("26-1177-GA-CSS", "Enbridge Gas Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Complaint: Robert Boyd v. The East Ohio Gas Company d/b/a "
     "Enbridge Gas Ohio, alleged unfair and unjust billing practices. "
     "DIS open date 11/17/2026. Verified on DIS 11/17/2026."),
    ("26-1078-EL-BNR", "AEP Ohio Transmission Company",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "AEP Ohio Transmission Company, Inc. — a separate legal entity "
     "from Ohio Power Company d/b/a AEP Ohio (distribution utility). "
     "Pre-Application Notification Letter for a Certificate of "
     "Environmental Compatibility and Public Need for the Kiber "
     "Temporary 138 kV Switch Project; expedited review requested, "
     "filed by Lawrence B. Hughes. DIS open date 11/17/2026. "
     "Verified on DIS 11/17/2026."),
]


# Nov 27, 2026 DIS new-case sweep + follow-up: same Tier 2 pattern as the
# Nov 17 sweep, driven by this constant so main.py's startup migration
# shares it (no duplicated notes to drift). 26-1089 is the only new
# in-scope proceeding opened 11/21–11/27/2026; 26-0227/26-0228 are the
# Columbia alternative-form-of-regulation dockets confirmed open and
# post-hearing in the Nov 20 follow-up (DIS open dates not stated in
# that check — left out, never inferred).
SWEEP_TIER2_NOV27 = [
    ("26-1089-EL-BNR", "AEP Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "OPCo: Hyatt – Genoa 138 kV Line Relocation Project; construction "
     "notification report (Pre-Application Notification Letter filed "
     "11/24/2026; Construction Notice Report, Part I of I, filed "
     "11/25/2026, both by Lawrence B. Hughes). DIS open date 11/24/2026. "
     "Verified on DIS 11/27/2026."),
    ("26-0227-GA-ALT", "Columbia Gas of Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Application for approval of an alternative form of regulation. "
     "Joint Stipulation and Recommendation filed 10/26/2026; transcript "
     "of hearing held 10/30/2026 filed 11/10/2026. Post-hearing, pending "
     "a Commission order. DIS open date not stated in this check — do not "
     "infer. Verified on DIS 11/27/2026."),
    ("26-0228-GA-AAM", "Columbia Gas of Ohio",
     "Tier 2 docket record — milestones only, no rate-case build. "
     "Accounting authority companion to the alternative-form-of-regulation "
     "application in 26-0227-GA-ALT. Transcript of hearing held 10/30/2026 "
     "filed 11/10/2026. Post-hearing, pending a Commission order. DIS open "
     "date not stated in this check — do not infer. Verified on DIS "
     "11/27/2026."),
]


# Phase 3 intervenor positions (2026-11-02 DIS extraction): verified rows
# only — (docket, intervenor, issue, summary, value_text, source_doc,
# source_date, notes). Deliberately NOT seeded: OEG's Duke objection
# (large-load tariff language only, outside the taxonomy); RESA's Duke
# objections (content not extracted); OCC/NOPEC Enbridge opposition
# values (testimony located 9/25/2026, values not extracted); AES
# pre-settlement testimony (6/18/2026, not extracted). Columbia 26-0965,
# FirstEnergy 26-0347, and Duke Gas 26-0635 have no intervenor positions
# on file yet and stay in the extraction queue.
INTERVENOR_POSITIONS = [
    # ---- AES Ohio 25-0958-EL-AIR: all brief-filing intervenors support
    # the stipulation, so one row per issue carries the stipulation terms.
    ("25-0958-EL-AIR",
     "Stipulation signatories (OCC, OMAEG, OEG, OELC, Kroger, City of "
     "Dayton, Walmart, OPAE, OEC, ELPC, CUB Ohio)",
     "roe", "Support the stipulation: ROE 9.50% in all three test years.",
     "9.50% ROE",
     "Stipulation and Recommendation (7/21/2026); initial briefs in "
     "support (8/21/2026)", "2026-08-21",
     "Signatory parties per OMAEG Initial Post-Hearing Brief; RESA, IGS, "
     "Constellation, NOPEC, NEP non-opposing. Pre-settlement intervenor "
     "testimony/objections filed 6/18/2026 not extracted here."),
    ("25-0958-EL-AIR",
     "Stipulation signatories (OCC, OMAEG, OEG, OELC, Kroger, City of "
     "Dayton, Walmart, OPAE, OEC, ELPC, CUB Ohio)",
     "equity_ratio", "Support the stipulation: equity glide 53.37% (2027), "
     "52.00% (2028), 50.50% (2029).", "53.37% / 52.00% / 50.50% equity",
     "Stipulation and Recommendation (7/21/2026); initial briefs in "
     "support (8/21/2026)", "2026-08-21", None),
    ("25-0958-EL-AIR",
     "Stipulation signatories (OCC, OMAEG, OEG, OELC, Kroger, City of "
     "Dayton, Walmart, OPAE, OEC, ELPC, CUB Ohio)",
     "rate_base", "Support the stipulation: rate base $1,801,831,762 "
     "(2027), $1,960,860,762 (2028), $2,083,297,091 (2029).",
     "$1,801.8M / $1,960.9M / $2,083.3M",
     "Stipulation and Recommendation (7/21/2026); initial briefs in "
     "support (8/21/2026)", "2026-08-21", None),
    ("25-0958-EL-AIR",
     "Stipulation signatories (OCC, OMAEG, OEG, OELC, Kroger, City of "
     "Dayton, Walmart, OPAE, OEC, ELPC, CUB Ohio)",
     "cost_of_debt", "Support the stipulation: long-term debt cost 4.79% "
     "(2027), 4.98% (2028), 5.08% (2029).", "4.79% / 4.98% / 5.08%",
     "Stipulation and Recommendation (7/21/2026); initial briefs in "
     "support (8/21/2026)", "2026-08-21", None),
    ("25-0958-EL-AIR",
     "Stipulation signatories (OCC, OMAEG, OEG, OELC, Kroger, City of "
     "Dayton, Walmart, OPAE, OEC, ELPC, CUB Ohio)",
     "rider_disposition", "Support the stipulation: DIR, IIR, PRO, "
     "Customer Programs, SCRR, RCR, and Energy Efficiency riders all set "
     "to zero effective 1/1/2027 (rolled into base rates).",
     "7 riders rolled into base rates 1/1/2027",
     "Stipulation and Recommendation (7/21/2026); initial briefs in "
     "support (8/21/2026)", "2026-08-21", None),
    ("25-0958-EL-AIR",
     "Stipulation signatories (OCC, OMAEG, OEG, OELC, Kroger, City of "
     "Dayton, Walmart, OPAE, OEC, ELPC, CUB Ohio)",
     "test_period", "Support the stipulation: three prospective test "
     "years 2027, 2028, 2029.", "TYs 2027/2028/2029",
     "Stipulation and Recommendation (7/21/2026); initial briefs in "
     "support (8/21/2026)", "2026-08-21", None),
    ("25-0958-EL-AIR",
     "Stipulation signatories (OCC, OMAEG, OEG, OELC, Kroger, City of "
     "Dayton, Walmart, OPAE, OEC, ELPC, CUB Ohio)",
     "cost_allocation", "Support the stipulation: cost allocation per "
     "Staff Report class allocations; $12.00 residential customer "
     "charge.", "$12.00 residential customer charge",
     "Stipulation and Recommendation (7/21/2026); initial briefs in "
     "support (8/21/2026)", "2026-08-21", None),
    # ---- Duke Energy Ohio (Electric) 26-0132-EL-AIR: objections filed
    # 10/21/2026; no briefs yet.
    ("26-0132-EL-AIR", "OCC", "roe",
     "Proposes ROE 9.30% (range 9.05%–9.55%), vs Staff range "
     "9.34%–9.85%; exclude issuance costs from ROE; ROR no more than "
     "7.00% (vs Staff 7.21%).", "9.30% ROE (9.05%–9.55%)",
     "Objections to Staff Report", "2026-10-21", None),
    ("26-0132-EL-AIR", "OCC", "equity_ratio",
     "Proposes equity ratio 50% or less, vs Staff 51.45%.",
     "50% or less equity", "Objections to Staff Report", "2026-10-21",
     None),
    ("26-0132-EL-AIR", "OCC", "cost_allocation",
     "Opposes Staff revenue apportionment as unjust to residential; "
     "evaluate classifying distribution plant as 100% demand-related "
     "(vs Staff minimum-system); opposes $10 residential customer "
     "charge.", None, "Objections to Staff Report", "2026-10-21", None),
    ("26-0132-EL-AIR", "Kroger", "roe",
     "ROE at the lower end of the Staff range (9.34%) or lower; ROR at "
     "the lower end (7.08%) or lower.", "9.34% ROE or lower",
     "Objections to Staff Report", "2026-10-21", None),
    ("26-0132-EL-AIR", "Kroger", "rate_base",
     "Remove capitalized incentives ($2.72M) and prepaid pension asset "
     "($5.41M) from rate base.", "Exclude $2.72M + $5.41M",
     "Objections to Staff Report", "2026-10-21", None),
    ("26-0132-EL-AIR", "Kroger", "rider_disposition",
     "Eliminate Rider DCI or meaningfully lower its caps (Duke proposed "
     "$30M/$26M caps).", "Eliminate or lower Rider DCI caps",
     "Objections to Staff Report", "2026-10-21", None),
    ("26-0132-EL-AIR", "Kroger", "cost_allocation",
     "Supports minimum-system cost classification (cost causation); "
     "opposes rate allocations raising Primary/Secondary charges.",
     None, "Objections to Staff Report", "2026-10-21", None),
    ("26-0132-EL-AIR", "OMAEG", "roe",
     "Revenue requirement and ROR excessive; no specific ROE value "
     "stated in objections.", None, "Objections to Staff Report",
     "2026-10-21", None),
    ("26-0132-EL-AIR", "OMAEG", "rider_disposition",
     "Opposes Rider DCI cap increases.", None,
     "Objections to Staff Report", "2026-10-21", None),
    ("26-0132-EL-AIR", "Walmart", "roe",
     "Objects to Staff ROE including an 8bp issuance-cost adder.",
     "No 8bp issuance-cost adder", "Objection to Staff Report",
     "2026-10-21", None),
    ("26-0132-EL-AIR", "University of Cincinnati", "roe",
     "Staff ROE range excessive; no specific value stated.", None,
     "Objections to Staff Report", "2026-10-21",
     "Also seeks rejection of Duke's 40 MW+ large-load tariff revisions, "
     "transmission charges aligned with costs, and interruptible rates."),
    ("26-0132-EL-AIR", "City of Cincinnati", "cost_allocation",
     "Revenue requirement too high; affordability; opposes increases "
     "for Rate RS, RSLI, DS, and DP.", None,
     "Objections to Staff Report", "2026-10-21", None),
    ("26-0132-EL-AIR", "OELC", "roe",
     "Staff ROE range 9.34%–9.85% excessively high; wants lower ROE; "
     "opposes issuance-cost adjustment.", "Below 9.34%–9.85% range",
     "Objections to Staff Report", "2026-10-21",
     "Also objects on digital-payment fees, storm expense, 40 MW "
     "requirements, and interruptible tariff."),
    # ---- Enbridge Gas Ohio 25-1097-GA-AIR: contested stipulation; the
    # signatory intervenors' positions are the stipulation terms.
    ("25-1097-GA-AIR",
     "Stipulation signatories (OEG, OELC, RESA, IGS, Gas Workers Union "
     "Local G-555)",
     "roe", "Support the stipulation: ROE 9.59%.", "9.59% ROE",
     "Stipulation and Recommendation", "2026-09-15",
     "Contested stipulation; OCC and NOPEC oppose — their opposition "
     "testimony (9/25/2026) values not yet extracted."),
    ("25-1097-GA-AIR",
     "Stipulation signatories (OEG, OELC, RESA, IGS, Gas Workers Union "
     "Local G-555)",
     "cost_of_debt", "Support the stipulation: long-term debt cost "
     "4.39%.", "4.39%",
     "Stipulation and Recommendation", "2026-09-15", None),
    ("25-1097-GA-AIR",
     "Stipulation signatories (OEG, OELC, RESA, IGS, Gas Workers Union "
     "Local G-555)",
     "equity_ratio", "Support the stipulation: capital structure "
     "52.87% equity / 47.13% debt; ROR 7.14%.", "52.87% equity",
     "Stipulation and Recommendation", "2026-09-15", None),
    ("25-1097-GA-AIR",
     "Stipulation signatories (OEG, OELC, RESA, IGS, Gas Workers Union "
     "Local G-555)",
     "rate_base", "Support the stipulation: rate base $5,102,302,261 "
     "(June 30, 2026 date certain).", "$5,102.3M",
     "Stipulation and Recommendation", "2026-09-15", None),
    ("25-1097-GA-AIR",
     "Stipulation signatories (OEG, OELC, RESA, IGS, Gas Workers Union "
     "Local G-555)",
     "rider_disposition", "Support the stipulation: PSMP deferral "
     "balances amortized over 30 years (up from 10).",
     "PSMP deferral over 30 years",
     "Stipulation and Recommendation", "2026-09-15", None),
    ("25-1097-GA-AIR",
     "Stipulation signatories (OEG, OELC, RESA, IGS, Gas Workers Union "
     "Local G-555)",
     "test_period", "Support the stipulation: test period ending "
     "6/30/2026; revenue requirement $1,094,417,287 (deficiency "
     "$144,562,071).", "Test year ending 6/30/2026",
     "Stipulation and Recommendation", "2026-09-15", None),
    ("25-1097-GA-AIR",
     "Stipulation signatories (OEG, OELC, RESA, IGS, Gas Workers Union "
     "Local G-555)",
     "cost_allocation", "Support the stipulation: cost allocation per "
     "Staff Report (Joint Exhibit 3.0).", None,
     "Stipulation and Recommendation", "2026-09-15", None),
]


def get_or_create_case(db, docket, utility, **kw):
    c = db.query(Case).filter(Case.docket == docket).first()
    if not c:
        c = Case(docket=docket, utility_id=utility.id, **kw)
        db.add(c)
        db.flush()
    return c


def upsert_position(db, case, stage, period=None, **kw):
    q = db.query(ThreeWayPosition).filter(
        ThreeWayPosition.case_id == case.id,
        ThreeWayPosition.stage == stage,
        ThreeWayPosition.period == period,
    )
    p = q.first()
    if not p:
        p = ThreeWayPosition(case_id=case.id, stage=stage, period=period)
        db.add(p)
    for k, v in kw.items():
        setattr(p, k, v)
    return p


def upsert_rider(db, utility, name, **kw):
    r = db.query(TariffRider).filter(
        TariffRider.utility_id == utility.id, TariffRider.name == name
    ).first()
    if not r:
        r = TariffRider(utility_id=utility.id, name=name)
        db.add(r)
    for k, v in kw.items():
        setattr(r, k, v)
    return r


def upsert_earned_roe(db, utility, year, earned_roe, source, notes=None):
    rec = db.query(EarnedROE).filter(
        EarnedROE.utility_id == utility.id, EarnedROE.year == year).first()
    if not rec:
        rec = EarnedROE(utility_id=utility.id, year=year)
        db.add(rec)
        db.flush()  # make the pending row visible to the next upsert's query
    rec.earned_roe = earned_roe
    rec.source = source
    rec.notes = notes
    return rec


def upsert_document(db, case, doc_type, **kw):
    d = db.query(Document).filter(
        Document.case_id == case.id, Document.doc_type == doc_type
    ).first()
    if not d:
        d = Document(case_id=case.id, docket=case.docket, doc_type=doc_type)
        db.add(d)
    for k, v in kw.items():
        setattr(d, k, v)
    return d


def upsert_discovery(db, case, request_type, requesting_party, set_number, number, **kw):
    """Natural key: case + type + party + set + number."""
    r = db.query(DiscoveryRequest).filter(
        DiscoveryRequest.case_id == case.id,
        DiscoveryRequest.request_type == request_type,
        DiscoveryRequest.requesting_party == (requesting_party or None),
        DiscoveryRequest.set_number == (set_number or None),
        DiscoveryRequest.number == (number or None),
    ).first()
    if not r:
        r = DiscoveryRequest(case_id=case.id, request_type=request_type,
                             requesting_party=requesting_party, set_number=set_number,
                             number=number)
        db.add(r)
        db.flush()  # make the pending row visible to the next upsert's query
    for k, v in kw.items():
        setattr(r, k, v)
    return r


def upsert_expert(db, case, name, **kw):
    e = db.query(ExpertWitness).filter(
        ExpertWitness.case_id == case.id, ExpertWitness.name == name
    ).first()
    if not e:
        e = ExpertWitness(case_id=case.id, name=name)
        db.add(e)
        db.flush()  # make the pending row visible to the next upsert's query
    for k, v in kw.items():
        setattr(e, k, v)
    return e


def seed():
    init_db()
    db = database.SessionLocal()

    # ---- Utilities & service areas ----
    aep = get_or_create_utility(db, "AEP Ohio")
    # Separate legal entity from Ohio Power Company d/b/a AEP Ohio
    # (distribution utility); carries the AEP transmission-company cases
    # such as 26-1078-EL-BNR.
    aep_trans = get_or_create_utility(db, "AEP Ohio Transmission Company")
    # Duke Energy Ohio is split into separate gas and electric utilities.
    # The pre-split "Duke Energy Ohio" row (electric cases) is renamed in place.
    old_duke = db.query(Utility).filter(Utility.name == "Duke Energy Ohio").first()
    if old_duke:
        old_duke.name = "Duke Energy Ohio (Electric)"
        db.flush()
    duke_elec = get_or_create_utility(db, "Duke Energy Ohio (Electric)")
    duke_gas = get_or_create_utility(db, "Duke Energy Ohio (Gas)", sector="gas")
    aes = get_or_create_utility(db, "AES Ohio")
    fe = get_or_create_utility(db, "FirstEnergy")
    centerpoint = get_or_create_utility(db, "CenterPoint Energy Ohio", sector="gas")
    # Ownership changed 2026-10-01: CenterPoint Energy sold its Ohio gas business to
    # National Fuel Gas Company (NYSE: NFG) for $2.62B - $1.42B cash plus a $1.20B
    # promissory note at 6.5%. All approvals are complete, including PUCO review.
    # Legal entity is now National Fuel Gas Distribution of Ohio, LLC (formerly
    # Vectren Energy Delivery of Ohio, LLC d/b/a CenterPoint Energy Ohio, tariff
    # P.U.C.O. No. 5). Footprint: ~335k customers, ~5,900 miles of pipeline,
    # 16 counties (Dayton/Miami Valley). Source: PR Newswire via Morningstar,
    # 10/01/2026.
    centerpoint.notes = ("Closed 10/01/2026: CenterPoint Energy sold its Ohio gas "
                         "business to National Fuel Gas Company (NYSE: NFG) for "
                         "$2.62B ($1.42B cash + $1.20B promissory note at 6.5%). "
                         "Legal entity: National Fuel Gas Distribution of Ohio, LLC "
                         "(formerly Vectren Energy Delivery of Ohio, LLC d/b/a "
                         "CenterPoint Energy Ohio; tariff P.U.C.O. No. 5). Footprint: "
                         "~335k customers, ~5,900 miles of pipeline, 16 counties "
                         "(Dayton/Miami Valley). All approvals complete, including "
                         "PUCO review. Source: PR Newswire via Morningstar, "
                         "10/01/2026.")
    # "Dominion Energy Ohio" no longer exists: the utility is The East Ohio Gas
    # Company d/b/a Enbridge Gas Ohio (parent Enbridge Inc.). Rename in place.
    old_dom = db.query(Utility).filter(Utility.name == "Dominion Energy Ohio").first()
    if old_dom:
        old_dom.name = "Enbridge Gas Ohio"
        db.flush()
    enbridge = get_or_create_utility(db, "Enbridge Gas Ohio", sector="gas")
    for sa_name in ["Ohio Edison", "The Cleveland Electric Illuminating Company",
                    "The Toledo Edison Company"]:
        if not db.query(ServiceArea).filter(
            ServiceArea.utility_id == fe.id, ServiceArea.name == sa_name
        ).first():
            db.add(ServiceArea(utility_id=fe.id, name=sa_name))

    # ---- 25-0392-EL-AIR : AEP Ohio (historical, decided 4/1/2026) ----
    c = get_or_create_case(db, "25-0392-EL-AIR", aep, case_type="historical",
                           status="decided", date_order="2026-04-01",
                           notes="Settlement adopted.")
    upsert_position(db, c, "as_filed", revenue_change=405.2, roe=10.9,
                    notes="As recited in O&O: +$405,215,077 (~41%); overall return 7.64%; "
                          "net $97.4M base-rate increase after rider roll-ins.")
    upsert_position(db, c, "staff", revenue_change=288.0, roe=9.59,
                    notes="Midpoint of Staff recommendation; Staff ROE range 9.33-9.84%.")
    upsert_position(db, c, "final_or_stip", revenue_requirement=1300.0, revenue_change=320.1,
                    roe=9.84, capital_structure="49.12% debt / 50.88% equity",
                    notes="Gross +$320.1M is mostly rider roll-ins; NET new base-rate revenue "
                          "is +$11.1M. With $105M excess-ADIT credit over 18 months the net "
                          "customer effect is a decrease during the refund period. LT debt cost 4.27%.")
    upsert_document(db, c, "order", page_count=76)

    # ---- 20-585-EL-AIR : AEP Ohio (historical, decided 11/17/2021) ----
    c = get_or_create_case(db, "20-585-EL-AIR", aep, case_type="historical",
                           status="decided", date_order="2021-11-17",
                           notes="Settlement adopted.")
    upsert_position(db, c, "as_filed", revenue_change=42.281, roe=10.15,
                    notes="As recited in O&O: +$42.281M (+3.5% avg annual total revenue); ROR 7.90%.")
    upsert_position(db, c, "staff", revenue_change=247.45, roe=9.27,
                    notes="Midpoints of Staff ranges (increase $237.2M-$257.7M; ROE 8.76-9.78%). "
                          "Note basis mismatch: net of rider roll-ins, Staff's recommendation "
                          "is a net DECREASE of $122.6M-$102.1M.")
    upsert_position(db, c, "final_or_stip", revenue_requirement=955.101, revenue_change=294.729,
                    roe=9.7, capital_structure="45.57% debt / 54.43% equity",
                    rate_base=3088.389,
                    notes="Overall ROR 7.28%; LT debt cost 4.4%. Residential customer charge "
                          "$14/mo as-filed -> $10/mo stipulated.")
    upsert_document(db, c, "order", page_count=95)

    # ---- 21-0887-EL-AIR : Duke Energy Ohio (historical, decided 12/14/2022) ----
    c = get_or_create_case(db, "21-0887-EL-AIR", duke_elec, case_type="historical",
                           status="decided", date_order="2022-12-14",
                           notes="Joint stipulation adopted.")
    upsert_position(db, c, "as_filed", revenue_change=54.7, roe=10.3,
                    notes="As recited in O&O: +$54.7M (+10% avg annual total revenue; ~3.3% "
                          "total-bill increase); ROR 7.26%.")
    upsert_position(db, c, "staff", revenue_change=8.57, roe=9.345,
                    notes="Midpoints of Staff ranges (increase $1.86M-$15.28M; ROE 8.84-9.85%).")
    upsert_position(db, c, "final_or_stip", revenue_requirement=578.116, revenue_change=22.594,
                    roe=9.5, capital_structure="50.50% equity / 49.50% LT debt",
                    rate_base=2037.893,
                    notes="Overall ROR 6.86%; below Duke's then-current authorized ROE of 9.84%.")
    upsert_document(db, c, "order", page_count=103)

    # ---- 17-0032-EL-AIR : Duke Energy Ohio (historical, decided 12/19/2018) ----
    c = get_or_create_case(db, "17-0032-EL-AIR", duke_elec, case_type="historical",
                           status="decided", date_order="2018-12-19",
                           notes="Global settlement of 10 cases incl. ESP; outcome was a net decrease.")
    upsert_position(db, c, "as_filed", revenue_change=15.4,
                    notes="As recited in O&O: +$15.4M (+3.18% over current revenues); "
                          "proposed ROR 7.82%. As-filed ROE not stated in O&O.")
    upsert_position(db, c, "staff", revenue_change=-23.65, roe=9.73,
                    notes="Midpoints of Staff ranges (decrease $18.36M-$28.93M; ROE 9.22-10.24%).")
    upsert_position(db, c, "final_or_stip", revenue_change=-19.0, roe=9.84,
                    notes="Reduction in base distribution revenue of OVER $19M. Stipulated ROE "
                          "9.84%; capital structure not stated in O&O. Secondary reports cite "
                          "a 7.54% overall rate of return and a ~$1.57/mo typical-residential "
                          "(1,000 kWh) bill increase - not shown on the docket card.")
    upsert_document(db, c, "order", page_count=119)
    c.date_filed = "2017-01-31"

    # Research refinements for 21-0887 (verified 2026-10-01 via tariff Sheet 85 footer).
    c21887 = db.query(Case).filter(Case.docket == "21-0887-EL-AIR").first()
    if c21887:
        c21887.date_filed = "2021-09-01"
        if "Sheet 85" not in (c21887.notes or ""):
            c21887.notes = ((c21887.notes or "") +
                            " Order date confirmed by tariff Sheet 85 footer: 'Filed pursuant "
                            "to an Order dated December 14, 2022 in Case No. 21-0887-EL-AIR'.")

    # ---- 26-0132-EL-AIR : Duke Energy Ohio (Electric) (pending base rate case) ----
    # Verified on DIS 2026-10-01. Revenue figure is secondary-source only.
    c = get_or_create_case(db, "26-0132-EL-AIR", duke_elec, case_type="historical",
                           status="pending", date_filed="2026-02-27",
                           date_staff_report="2026-09-21",
                           notes="Staff Report filed 9/21/2026. Local public hearings scheduled "
                                 "12/1/2026 and 12/10/2026 (Middletown, Cincinnati, Hamilton).")
    upsert_position(db, c, "as_filed", revenue_change=90.0,
                    notes="UNVERIFIED revenue figure: ~$90M annual per openratebase summary; "
                          "OCC factsheet reports Duke seeks ~38% increase in distribution "
                          "charges (~$8.32/month for a typical residential customer). Neither "
                          "figure appears on the DIS docket card.")
    upsert_position(db, c, "staff",
                    notes="Staff Report filed 9/21/2026; figures not extracted yet.")

    # ---- Duke Energy Ohio (Electric) rider inventory ----
    # From the electric tariff's "Sheet No. 85 - Applicable Riders" (Rev. 85.2);
    # every authority docket verified on its DIS case-record card 2026-10-01.
    for name, auth, extra in [
        ("Rider ETCJA - Electric Tax Cuts and Jobs Act Rider", "18-1186-EL-ATA",
         "F&O 2/20/2019 approving TCJA tariff."),
        ("Rider ESRR - Electric Service Reliability Rider", "25-0014-EL-RDR",
         "Entry 5/28/2025 (vegetation management cost recovery)."),
        ("Rider PF - Power Future Initiatives Rider", "25-0154-EL-RDR",
         "F&O 3/18/2026 (Phase IV)."),
        ("Rider USR - Universal Service Fund Rider", "25-0607-EL-USF",
         "Statewide USF case (Ohio Dept. of Development); O&O 12/17/2025; Duke USR "
         "tariff pages eff. 1/2026 filed in it. Duke's own 23-0454-EL-USF was voided."),
        ("Rider UE-GEN - Uncollectible Expense, Electric Generation", "26-0699-EL-UEX",
         "Opened 6/30/2026 to adjust the UE-GEN rate."),
        ("Rider BTR - Base Transmission Rider", "26-0719-EL-RDR",
         "F&O 9/17/2026."),
        ("Rider SGF - Solar Generation Fund Rider", "25-0547-EL-RDR",
         "Rate set to $0 effective 8/14/2025 per 8/6/2025 Entry (subject to final "
         "reconciliation); still listed as an applicable rider."),
        ("Rider DSR - Distribution Storm Rider", "24-0072-EL-RDR",
         "F&O 10/2/2024 (major storm expense recovery)."),
        ("Rider DCI - Distribution Capital Investment Rider", "24-0637-EL-RDR",
         "Annual review case (audit of 7/1/2023-6/30/2024 costs)."),
        ("Rider DR-ECF - Economic Competitiveness Fund Rider", "17-1263-EL-SSO",
         "Duke's 2017 ESP/SSO case; OMA 2024 summary cites it for the DR-ECF charge "
         "effective 7/1/2020."),
        ("Rider UE-ED - Uncollectible Expense, Electric Distribution", "26-0698-EL-UEX",
         "Opened 6/30/2026 to set the UE-ED rate."),
        ("Rider AER-R - Alternative Energy Recovery Rider", "22-1063-EL-RDR",
         "Opened 12/1/2022."),
        ("Rider RC - Retail Capacity Rider", "24-0278-EL-SSO",
         "Current SSO case, status OPEN (RC/RE/SCR tariff updates filed here)."),
        ("Rider RE - Retail Energy Rider", "24-0278-EL-SSO",
         "Same SSO case as RC."),
        ("Rider SCR - Supplier Cost Reconciliation Rider", "24-0278-EL-SSO",
         "Same SSO case as RC."),
        ("Rider EE-PDRR - Energy Efficiency and Peak Demand Response Recovery Rate",
         "16-0576-EL-POR",
         "EE/PDR portfolio case; later applications 19-0678-EL-POR (voided), "
         "20-1013-EL-POR and 24-0045-EL-POR (withdrawn) did not supersede it."),
        ("Rider DDR - Distribution Decoupling Rider", "24-0141-EL-RDR",
         "F&O 10/15/2024."),
        ("Rider PSR - Price Stabilization Rider", "17-0032-EL-AIR",
         "Non-bypassable OVEC rider; continued by the 12/19/2018 order in the "
         "electric base rate case."),
        ("Rider LGR - Legacy Generation Rider", "25-0547-EL-RDR",
         "Rate set to $0 effective 8/14/2025 per 8/6/2025 Entry (subject to final "
         "reconciliation); still listed as an applicable rider."),
    ]:
        upsert_rider(db, duke_elec, name, kind="rider", status="effective",
                     disposition="undecided", authority_docket=auth, notes=extra)
    # OET: statutory pass-through; original authority docket could not be verified.
    upsert_rider(db, duke_elec, "Rider OET - Ohio Excise Tax Rider", kind="rider",
                 status="effective", disposition="undecided", authority_docket=None,
                 notes="Statutory kWh-tax pass-through (R.C. 5727.81) in effect since the "
                       "early 2000s. Original authority docket could not be verified - not "
                       "invented.")

    # ---- 24-1009-EL-AIR : AES Ohio (historical, decided 11/5/2025) ----
    c = get_or_create_case(db, "24-1009-EL-AIR", aes, case_type="historical",
                           status="decided", date_order="2025-11-05",
                           notes="Settlement adopted. Date certain 9/30/2024; test year 6/1/2024-5/31/2025.")
    upsert_position(db, c, "as_filed", revenue_requirement=547.115, revenue_change=235.2,
                    notes="Implied increase ~$235.2M; ROR 7.97%. As-filed ROE not stated in O&O. "
                          "As-filed residential customer charge $22.12/mo.")
    upsert_position(db, c, "staff",
                    notes="No explicit Staff revenue or ROE figure in O&O; only that the "
                          "stipulation is 'only slightly higher' than Staff's proposed range.")
    upsert_position(db, c, "final_or_stip", revenue_requirement=483.123, revenue_change=167.966,
                    roe=9.999, capital_structure="46.13% LT debt / 53.87% common equity",
                    rate_base=1252.369,
                    notes="Overall ROR 7.46%; LT debt cost 4.49%. Residential customer charge "
                          "held at $9.75/mo; $25 reconnection fee eliminated. $36M prepaid "
                          "pension excluded from rate base per Staff.")
    upsert_document(db, c, "order", page_count=23)

    # ---- 20-1651-EL-AIR : AES Ohio (historical, decided 12/14/2022) ----
    c = get_or_create_case(db, "20-1651-EL-AIR", aes, case_type="historical",
                           status="decided", date_order="2022-12-14",
                           notes="Contested case (no stipulation).")
    upsert_position(db, c, "as_filed", revenue_change=120.8, roe=10.5,
                    notes="As recited in O&O: +$120.8M (+49.4% over test-year operating "
                          "revenues); ROR 7.71%.")
    upsert_position(db, c, "staff", revenue_change=67.05,
                    notes="Midpoint of amended Staff range ($64.27M-$69.82M). Staff recommended "
                          "against 10.5% ROE; no Staff ROE figure stated.")
    upsert_position(db, c, "final_or_stip", revenue_requirement=320.560, revenue_change=75.617,
                    roe=9.999, capital_structure="53.87% equity / 46.13% debt",
                    rate_base=783.478,
                    notes="Overall ROR 7.43%; LT debt cost 4.4%. PROVISIONAL ONLY - ESP I rate "
                          "freeze barred implementation; no new tariffs effective under this order.")
    upsert_document(db, c, "order", page_count=92)

    # ---- 25-0958-EL-AIR : AES Ohio (PROSPECTIVE, stipulated - no final order) ----
    c = get_or_create_case(
        db, "25-0958-EL-AIR", aes, case_type="prospective", status="stipulated",
        date_filed="2025-11-10", date_staff_report="2026-05-19",
        test_year="TY1 CY2027; TY2 CY2028; TY3 CY2029",
        notes="First HB 15 forecasted-test-period TYRP (R.C. 4909.15(C)(1)(a) + 4909.18). "
              "Stipulation filed 7/21/2026; Commission decision outstanding. "
              "13-month average rate bases. Companions: 25-0959-EL-AAM, 25-0960-EL-ATA, 25-0961-EL-RDR.")
    ty = [("TY1 2027", 657.47, 169.82, 612.43, 113.85, 643.86 - 0, 0, 622.53, 123.95,
           1773.20, 1775.95, 1801.83),
          ("TY2 2028", 700.51, 41.38, 643.86, 28.39, 0, 0, 656.15, 30.52,
           1953.13, 1934.03, 1960.86),
          ("TY3 2029", 727.56, 26.25, 667.91, 22.27, 0, 0, 679.31, 21.34,
           2092.41, 2055.64, 2083.30)]
    # Equity cap glide stated in the stipulation, per test year.
    glide = {"TY1 2027": 53.37, "TY2 2028": 52.00, "TY3 2029": 50.50}
    for (per, f_rr, f_ch, s_rr, s_ch, _s2, _s3, t_rr, t_ch, f_rb, s_rb, t_rb) in ty:
        upsert_position(db, c, "as_filed", period=per, revenue_requirement=f_rr,
                        revenue_change=f_ch, roe=10.10, capital_structure="~52% equity (implied)",
                        rate_base=f_rb,
                        notes="~$94.5M of the 2027 deficiency is ESP rider roll-in, not new money.")
        upsert_position(db, c, "staff", period=per, revenue_requirement=s_rr,
                        revenue_change=s_ch, roe=9.40, equity_ratio=50.0,
                        capital_structure="50% equity / 50% debt",
                        rate_base=s_rb, notes="Staff ROE range 9.15-9.66.")
        upsert_position(db, c, "final_or_stip", period=per, revenue_requirement=t_rr,
                        revenue_change=t_ch, roe=9.50, equity_ratio=glide[per],
                        capital_structure="Equity cap glide: 53.37 / 52.00 / 50.50",
                        rate_base=t_rb,
                        notes="Stipulation (7/21/2026): ROE 9.50% reset annually before PIMs; "
                              "pension asset partially restored (+$25M/$26M/$27M savings-generating "
                              "portion). No final order yet.")
    base = os.path.expanduser("~/workspace/rate-case-app/dis-docs/25-0958-EL-AIR")
    upsert_document(db, c, "application", page_count=20,
                    file_path=os.path.join(base, "application.pdf"))
    upsert_document(db, c, "staff_report", page_count=384,
                    file_path=os.path.join(base, "staff-report.pdf"))
    upsert_document(db, c, "stipulation", page_count=66,
                    file_path=os.path.join(base, "stipulation.pdf"))
    # Verified 2026-10-01 from current aes-ohio.com tariff sheets' "Filed pursuant
    # to" lines; every docket confirmed on PUCO DIS. Caveats: Tax Savings Credit
    # cites 24-1009-EL-AIR as the most recent authorizing docket, not the rider's
    # original 2018 federal-tax-reform establishment; True-Up's docket is
    # open/pending with no tariff sheet yet.
    aes_rider_authority = {
        "Rider DIR": ("22-0900-EL-SSO", "D36, 5th rev, eff. 7-1-2026; ESP IV O&O 8/9/2023"),
        "Rider IIR": ("21-1110-EL-RDR", "D29, 6th rev, eff. 7-1-2026; F&O 2/23/2022"),
        "Rider PRO": ("22-0900-EL-SSO", "D32, 5th rev, eff. 4-1-2026; ESP IV O&O 8/9/2023"),
        "Customer Programs Rider": ("22-0900-EL-SSO", "D37, 4th rev, eff. 6-1-2026; ESP IV O&O 8/9/2023"),
        "Rider SCRR": ("22-0900-EL-SSO", "D30, 4th rev, eff. 6-1-2026; ESP IV O&O 8/9/2023"),
        "Rider RCR": ("22-0900-EL-SSO", "D31, 2nd rev, eff. 9-1-2023; ESP IV O&O 8/9/2023"),
        "Energy Efficiency Rider": ("17-1398-EL-POR", "D38; EE/PDR portfolio plan F&O 12/30/2020"),
    }
    for rider in ["Rider DIR", "Rider IIR", "Rider PRO", "Customer Programs Rider",
                  "Rider SCRR", "Rider RCR", "Energy Efficiency Rider"]:
        auth, src = aes_rider_authority[rider]
        upsert_rider(db, aes, rider, kind="rider", status="terminated",
                     disposition="roll_into_base", authority_docket=auth,
                     notes="Rolled into base rates 1/1/2027 upon ESP termination (R.C. 4928.1410); "
                           "rates set to zero. Part of ~$94.5M roll-in. "
                           f"Authority {auth} per current tariff sheet ({src}).")
    upsert_rider(db, aes, "Tax Savings Credit Rider", kind="rider", status="effective",
                 disposition="standalone", authority_docket="24-1009-EL-AIR",
                 notes="Continues under stipulation. Most recent authorizing docket "
                       "per D41 (8th rev, eff. 11-6-2025; O&O 11/5/2025), not the rider's "
                       "original establishment.")
    upsert_rider(db, aes, "Economic Development Rider", kind="rider", status="effective",
                 disposition="standalone", authority_docket="23-0279-EL-RDR",
                 notes="Continues under stipulation. Authority 23-0279-EL-RDR per D39 "
                       "(2nd rev, eff. 9-1-2023; F&O 5/17/2023).")
    upsert_rider(db, aes, "True-Up Rider", kind="rider", status="proposed",
                 disposition="undecided", authority_docket="25-0961-EL-RDR",
                 notes="Stipulated true-up vehicle; first true-up proceeding no later than "
                       "5/1/2028. Docket 25-0961-EL-RDR is open/pending (joint application "
                       "11/10/2025 with 25-0958-EL-AIR, -0959, -0960); no tariff sheet yet.")

    # ---- 26-0347-EL-AIR : FirstEnergy OE/CEI/TE (PROSPECTIVE, as-filed only) ----
    c = get_or_create_case(
        db, "26-0347-EL-AIR", fe, case_type="prospective", status="pending",
        date_filed="2026-05-22",
        test_year="TY1 7/1/2027-6/30/2028; TY2 7/1/2028-6/30/2029; TY3 7/1/2029-6/30/2030",
        notes="Three-year rate plan (TYRP) under R.C. 4909.18. DIS Date Opened 4/22/2026 "
              "reflects the pre-filing notice; application filed 5/22/2026 and deemed "
              "complete 7/1/2026. NO Staff Report yet. 13-month average rate bases "
              "(June-June). Companions: 26-0348-EL-ATA, 26-0349-EL-AAM, 26-0350-EL-UNC. "
              "Joint filing for Ohio Edison, CEI, and Toledo Edison. Recent activity: "
              "third-party intervention motions (Sept 2026).")
    # Rate bases per FirstEnergy's own as-filed materials (IR summary
    # Ohio-2026-TYRP.pdf, 5/30/2026 for TY1; RateBase citing FE's spring 2026
    # investor update for OE TY2/TY3). ROE 10.20%, 53% equity, all companies.
    fe_filed = [
        ("Ohio Edison", "TY1", 848.4, 99.8, 5100), ("Ohio Edison", "TY2", None, 27.8, 5500),
        ("Ohio Edison", "TY3", None, 36.2, 5900),
        ("CEI", "TY1", 769.8, 121.4, 4500), ("CEI", "TY2", None, 17.0, None),
        ("CEI", "TY3", None, 26.1, None),
        ("Toledo Edison", "TY1", 236.9, 32.8, 1500), ("Toledo Edison", "TY2", None, 14.0, None),
        ("Toledo Edison", "TY3", None, 17.1, None),
    ]
    for co, per, rr, ch, rb in fe_filed:
        rb_note = (f" Rate base ${rb/1000:.1f}B ({per}) per FE IR summary Ohio-2026-TYRP.pdf "
                   "(5/30/2026)." if rb and per == "TY1" else
                   (f" Rate base ${rb/1000:.1f}B ({per}) per RateBase citing FE spring 2026 "
                    "investor update." if rb else
                    " Rate base not yet published for this rate year."))
        upsert_position(db, c, "as_filed", period=f"{co} {per}",
                        revenue_requirement=rr, revenue_change=ch, roe=10.20,
                        equity_ratio=53.0, rate_base=rb,
                        capital_structure="53% equity / 47% debt",
                        notes=f"As-filed {co}. ROE 10.20% on 53% equity. "
                              f"No Staff Report yet.{rb_note}")
    upsert_document(db, c, "application", page_count=21,
                    file_path=os.path.expanduser(
                        "~/workspace/rate-case-app/dis-docs/26-0347-EL-AIR/application.pdf"))
    # One-time rename of the short rider names seeded before 2026-10-01.
    for short, full in [("Rider AMI", "Advanced Metering Infrastructure / Modern Grid"),
                        ("Rider DCR", "Delivery Capital Recovery"),
                        ("Rider DUN", "Distribution Uncollectible"),
                        ("Rider PUR", "PIPP Uncollectible")]:
        rr = db.query(TariffRider).filter(TariffRider.utility_id == fe.id,
                                          TariffRider.name == short).first()
        if rr:
            rr.name = full
            db.flush()
    for rider, auth in [("Advanced Metering Infrastructure / Modern Grid", "25-1105-EL-RDR"),
                        ("Delivery Capital Recovery", "25-0929-EL-RDR"),
                        ("Distribution Uncollectible", "25-1104-EL-RDR"),
                        ("PIPP Uncollectible", "25-1104-EL-RDR")]:
        upsert_rider(db, fe, rider, kind="rider", status="proposed",
                     disposition="roll_into_base", authority_docket=auth,
                     notes="ESP IV rider proposed to roll into base rates and reset to zero "
                           f"in 26-0347-EL-AIR. Authority: {auth}.")

    # ---- 24-0468-EL-AIR : FirstEnergy (prior base case; positions not yet extracted) ----
    c46 = get_or_create_case(db, "24-0468-EL-AIR", fe, case_type="historical", status="decided",
                             date_filed="2024-05-31", date_order="2025-11-19",
                             notes="Prior joint base rate case (OE/CEI/TE). Positions not yet "
                                   "extracted into the app.")
    # DIS status nuance: after the 4th Entry on Rehearing (06/10/2026) the case was
    # appealed to the Supreme Court of Ohio (No. 2026-1056, notice filed 08/10/2026),
    # so DIS shows it OPEN-OPEN on appeal; Commission orders are issued.
    c46.notes = ("Prior joint base rate case (OE/CEI/TE). Positions not yet extracted into "
                 "the app. DIS shows OPEN-OPEN: appealed to the Supreme Court of Ohio "
                 "(No. 2026-1056, notice 08/10/2026) after the 4th Entry on Rehearing "
                 "(06/10/2026); Commission orders are issued.")
    # Positions for 24-0468-EL-AIR (from PUCO order 11/19/2025 and OCC):
    # As-filed: $190M increase, 10.8% ROE. Final: $34M net increase, 9.63% ROE.
    upsert_position(db, c46, "as_filed", revenue_change=190.0, roe=10.8,
                    rate_base=4300.0, notes="As-filed 5/31/2024. $4.3B rate base.")
    upsert_position(db, c46, "final_or_stip", revenue_change=34.0, roe=9.63,
                    notes="PUCO order 11/19/2025. Net $34M increase; $108M overhead disallowed.")

    # ---- FirstEnergy Ohio: current tariff rider inventory ----
    # From the 2026 tariff books (OE P.U.C.O. No. 11, CEI No. 13, TE No. 8), riders
    # table of contents; authority dockets verified on DIS 2026-10-01. Riders whose
    # most recent authorizing docket could not be identified carry no authority
    # docket (never invented). operating_company is set only where a rider is
    # company-specific; blank = all three Ohio operating companies.
    _ROLLIN = {"Advanced Metering Infrastructure / Modern Grid",
               "Delivery Capital Recovery", "Distribution Uncollectible",
               "PIPP Uncollectible"}  # already seeded above as proposed/roll_into_base
    for name, opco, auth, extra in [
        ("Partial Service", "Ohio Edison", None, "Sheet 24."),
        ("Summary", None, None, "Sheet 80."),
        ("Residential Distribution Credit", None, None, "Sheet 81."),
        ("Transmission and Ancillary Services", None, None, "Sheet 83."),
        ("Alternative Energy Resource", None, "25-1136-EL-RDR",
         "Rider AER tariff update filed 12/02/2025."),
        ("School Distribution Credit", None, None, "Sheet 85."),
        ("Business Distribution Credit", None, None, "Sheet 86."),
        ("Hospital Net Energy Metering", None, None, "Sheet 87."),
        ("Economic Development (4a)", "The Toledo Edison Company", None, "Sheet 88."),
        ("Peak Time Rebate Program", "The Illuminating Company", None, "Sheet 88."),
        ("Residential Critical Peak Pricing", "The Illuminating Company", None, "Sheet 89."),
        ("Percentage of Income Payment Plan Rider", None, None, "Sheet 90."),
        ("Tax Savings Adjustment", None, "25-1107-EL-RDR",
         "Rider TSA update filed 11/26/2025."),
        ("State kWh Tax", None, None, "Sheet 92."),
        ("Net Energy Metering", None, None, "Sheet 93/94."),
        ("Grandfathered Contract", "The Illuminating Company", None, "Sheet 94."),
        ("Delta Revenue Recovery", None, "25-1109-EL-RDR",
         "Update to Riders DRR et al. filed 11/26/2025."),
        ("Demand Side Management", None, None, "Sheet 97."),
        ("Reasonable Arrangement", None, None, "Sheet 98."),
        ("Economic Load Response Program", None, None, "Sheet 101."),
        ("Generation Cost Reconciliation", None, "25-1104-EL-RDR",
         "Rider GCR update filed 12/02/2025."),
        ("Fuel", None, None, "Sheet 105."),
        ("Line Extension Cost Recovery", None, None, "Sheet 107."),
        ("Delivery Service Improvement", None, None, "Sheet 108."),
        ("Non-Distribution Uncollectible", None, "25-1104-EL-RDR",
         "Rider NDU update filed 12/02/2025."),
        ("Experimental Real Time Pricing", None, "25-1109-EL-RDR", "Rider RTP."),
        ("CEI Delta Revenue Recovery", "The Illuminating Company", None, "Sheet 112."),
        ("Experimental Critical Peak Pricing", None, "25-1109-EL-RDR", "Rider CPP."),
        ("Generation Service", None, "26-0543-EL-RDR",
         "Rider GEN update; F&O 05/27/2026."),
        ("Demand Side Management and Energy Efficiency", None, "25-1106-EL-RDR",
         "Rider DSE tariff update filed 11/26/2025."),
        ("Economic Development", None, "25-1104-EL-RDR",
         "Rider EDR update filed 12/02/2025."),
        ("Deferred Generation Cost Recovery", None, None, "Sheet 117."),
        ("Deferred Fuel Cost Recovery", None, None, "Sheet 118."),
        ("Non-Market-Based Services", None, "26-0035-EL-RDR",
         "Rider NMB update; F&O 03/18/2026, rehearing entry 05/13/2026."),
        ("Residential Deferred Distribution Cost Recovery", None, None, "Sheet 120."),
        ("Non-Residential Deferred Distribution Cost Recovery", None, None, "Sheet 121."),
        ("Customer Credit Recovery", None, None, "Sheet 122."),
        ("Residential Generation Credit", None, None, "Sheet 123."),
        ("Phase-In Recovery", None, None, "Sheet 125."),
        ("Government Directives Recovery", None, None, "Sheet 126."),
        ("Automated Meter Opt Out", None, None, "Sheet 128."),
        ("Ohio Renewable Resources", None, None, "Sheet 129."),
        ("Commercial High Load Factor Experimental TOU", None, "25-1109-EL-RDR",
         "Rider HLF."),
        ("Conservation Support Rider", None, None, "Sheet 133."),
        ("County Fairs and Agricultural Societies", None, "25-1111-EL-RDR",
         "Rider CFA tariff update filed 11/26/2025."),
        ("Legacy Generation Resource", None, "24-1062-EL-RDR",
         "Rider LGR update filed 12/02/2024; compliance tariffs approved 08/06/2025."),
        ("Solar Generation Fund", None, None, "Sheet 136."),
        ("Consumer Rate Credit", None, "25-1137-EL-RDR",
         "Rider CRC tariff update filed 12/01/2025."),
        ("Electric Vehicle Charging", None, "26-0163-EL-RDR",
         "Rider EVC update filed 02/25/2026."),
    ]:
        if name in _ROLLIN:
            continue  # kept as proposed / roll_into_base from the 26-0347 block above
        upsert_rider(db, fe, name, kind="rider", status="effective",
                     disposition="standalone", operating_company=opco,
                     authority_docket=auth,
                     notes=(f"Authority: {auth}. {extra}" if auth
                            else f"Most recent authorizing docket not identified. {extra}"))

    # ---- Columbia Gas of Ohio (NiSource) ----
    # Tariff/rider inventory sourced from the company's current tariff
    # (P.U.C.O. No. 2, Sixty-Sixth Revised Sheet No. 1c, issued Jun. 29, 2026);
    # each sheet names its authority docket.
    col = get_or_create_utility(db, "Columbia Gas of Ohio", sector="gas")
    get_or_create_case(db, "21-0637-GA-AIR", col, case_type="historical", status="decided",
                       date_filed="2021-06-30", date_order="2023-01-26",
                       notes="2021 base rate case (et al.): requested $220M+; approved $68M. "
                             "Residential fixed charge stepping to $58/mo by 2027. Affirmed by "
                             "the Ohio Supreme Court 6/25/2026 (2026-Ohio-2381). Positions not "
                             "yet extracted into the app.")
    # Retire the pre-filing placeholder: the formal application was filed 10/19/2026
    # under 26-0965-GA-AIR (verified on DIS 10/20/2026). Delete the bare TBD row so
    # existing DBs don't keep a stale duplicate; it never had positions or documents.
    tbd = db.query(Case).filter(Case.docket == "TBD (pre-filing 2026-09-18)").first()
    if tbd:
        db.delete(tbd)
        db.flush()

    # Formal application filed 10/19/2026, verified on DIS 10/20/2026
    # (was tracked pre-filing as "TBD (pre-filing 2026-09-18)").
    c = get_or_create_case(db, "26-0965-GA-AIR", col, case_type="historical",
                           status="pending", date_filed="2026-10-19",
                           test_year="FTY1 CY2028; FTY2 CY2029; FTY3 CY2030",
                           notes="Formal base rate case application filed 10/19/2026: "
                                 "\"Application for Authority to Increase Rates, to Modify Tariffs, "
                                 "for Approval of a Demand Side Management Program, and for Approval "
                                 "to Change Accounting Methods\" (286 pp; Melissa L. Thompson for "
                                 "Columbia Gas of Ohio). Companion dockets 26-0966-GA-ATA, "
                                 "26-0967-GA-UNC, 26-0968-GA-AAM. Preliminary proposal filed "
                                 "9/18/2026 (Columbus Dispatch, 9/25/2026): residential base rate "
                                 "would rise to $68.05/mo in 2028, $72.92 in 2029, $77.12 in 2030; "
                                 "typical 10 mcf bill estimated at $137.56 vs $122.77 today. "
                                 "~1.5M customers in 61 counties. OCC and OMAEG intervening. "
                                 "PUCO decision expected summer 2027.")
    # Friday refresh 2026-11-17: Staff incompleteness finding, waiver denial,
    # OEG intervention (per the refresh note; the 11/16 supplemental filing
    # status is tracked on the milestone, not here).
    c0965 = db.query(Case).filter(Case.docket == "26-0965-GA-AIR").first()
    if c0965 and "not complete" not in (c0965.notes or ""):
        c0965.notes = ((c0965.notes or "") +
                       " Staff Review and Recommendation 11/09/2026 found the "
                       "application not complete. ALJ Entry 11/10/2026 denied "
                       "Columbia's partial-waiver request and required "
                       "supplemental documentation (EJO-4/EJO-5, corrected "
                       "Exhibit F Attachment A, TLS-3) by 11/16/2026; filing "
                       "unverified as of 11/17/2026. Ohio Energy Group moved "
                       "to intervene 11/09/2026.")
    # DIS verification 2026-11-17: the supplementals WERE filed 11/16/2026.
    # Correct the sentence seeded earlier today (idempotent; no-op once
    # corrected) and fix the exhibit name — DIS calls it Attachment 1.
    if c0965 and "filing unverified as of 11/17/2026" in (c0965.notes or ""):
        c0965.notes = c0965.notes.replace(
            "Exhibit F Attachment A, TLS-3) by 11/16/2026; filing unverified "
            "as of 11/17/2026.",
            "Exhibit F Attachment 1, TLS-3) by 11/16/2026; filed 11/16/2026 "
            "by Eric B. Gallon (six Gallon filings, plus two Pritchard "
            "filings). Verified on DIS 11/17/2026.")
    # As-filed numbers from the 10/19/2026 application (DIS DocID
    # 160ef78a-38ef-4a3b-8b6d-ec9ff1bbb01e), read 10/20/2026:
    # - Three forecasted test years (TYRP): FTY1 = CY2028, FTY2 = CY2029, FTY3 = CY2030.
    #   Approved by ALJ Entry 10/16/2026 (Todd M. Williams); rate base for each FTY is
    #   the 13-month average as of the last day of the FTY. Statutory basis: Sub. HB 15
    #   + Sub. SB 103 extending forecasted-test-period ratemaking to gas (R.C. 4909.15(C)(1)(a)).
    # - revenue_change below is the increase RECOGNIZING termination of capital riders
    #   (FTY1 $158.8M, 9.37%). Inclusive of the capital-rider roll-in (IRP, PHMSA IRP,
    #   CEP) into base rates, the FTY1 ask is $604.5M (58.40%) — a one-time transition
    #   from rider-based capital recovery to the forward-looking TYRP framework.
    # - Rate base $ figure is not stated in the application pleading narrative
    #   (detail lives in supporting schedules) — left blank, not invented.
    upsert_position(db, c, "as_filed", period="TY1 2028", revenue_change=158.8,
                    revenue_requirement=604.5,
                    roe=10.25, equity_ratio=51.50, cost_of_debt=5.18,
                    capital_structure="51.50% common equity / 48.50% long-term debt",
                    notes="ROE 10.25% (low end of 10.25-11.25% Brattle range, witness Ann "
                          "Bulkley). WACC 7.79%. FTY1 increase inclusive of capital-rider "
                          "roll-in = $604.5M (58.40%); the 158.8 figure recognizes rider "
                          "termination. Capex $1,101.9M; new SGS-2 rate class (300-600 Mcf); "
                          "MGP environmental cost recovery (deferral capped at $24,997,442.98). "
                          "Source: application pp.7-11 (doc pp.5-9).")
    upsert_position(db, c, "as_filed", period="TY2 2029", revenue_change=103.2,
                    roe=10.25, equity_ratio=51.50, cost_of_debt=5.28,
                    capital_structure="51.50% common equity / 48.50% long-term debt",
                    notes="WACC 7.84%. Capex $1,055.0M. FTY2 increase 5.53% (4.50% incl. rider "
                          "roll-in framing: 6.25%). Source: application pp.7-11 (doc pp.5-9).")
    upsert_position(db, c, "as_filed", period="TY3 2030", revenue_change=89.3,
                    roe=10.25, equity_ratio=51.50, cost_of_debt=5.37,
                    capital_structure="51.50% common equity / 48.50% long-term debt",
                    notes="WACC 7.88%. Capex $934.4M. FTY3 increase 4.50% (incl. rider roll-in "
                          "framing: 5.05%). Source: application pp.7-11 (doc pp.5-9).")
    for name, kind, auth, extra in [
        ("Monthly Delivery Charge (base tariff)", "tariff", "21-0637-GA-AIR",
         "Base delivery charge, $36.36/mo (SGS)."),
        ("Non-Temperature Balancing Service Fee", "tariff", "21-0637-GA-AIR",
         "$0.2700/Mcf."),
        ("Standard Choice Offer Rider", "rider", "26-0121-GA-UNC", "$0.5481/Ccf."),
        ("PIP Plan Tariff Schedule Rider", "rider", "26-0421-GA-PIP", "$0.2612/Mcf."),
        ("Uncollectible Expense Rider", "rider", "26-0321-GA-UEX", "$0.1509/Mcf. "
         "Tariff sheet prints 26-321-GA-UEX; normalized to DIS 4-digit form."),
        ("CHOICE/SCO Reconciliation Rider", "rider", "26-0121-GA-UNC", "$0.3310/Mcf."),
        ("Infrastructure Replacement Program Rider", "rider", "25-1058-GA-RDR",
         "$6.37/mo."),
        ("Capital Expenditure Program (CEP) Rider", "rider", "25-0621-GA-RDR",
         "$6.14/mo."),
        ("PHMSA Rider", "rider", "25-0981-GA-RDR", "$1.05/mo."),
        ("Demand Side Management Rider", "rider", "25-1059-GA-RDR", "$0.0633/Mcf."),
        ("Infrastructure Development Rider", "rider", "25-0521-GA-AIR", "$0.87/mo."),
    ]:
        upsert_rider(db, col, name, kind=kind, status="effective",
                     disposition="standalone", authority_docket=auth,
                     notes=f"Authority: {auth}. {extra}")

    # ---- Enbridge Gas Ohio (The East Ohio Gas Company d/b/a Enbridge Gas Ohio) ----
    # Formerly Dominion Energy Ohio; parent is now Enbridge Inc. (NYSE: ENB).
    # Rider inventory from enbridgegas.com/ohio/rates-and-tariffs; every docket
    # verified on its DIS case-record card 2026-10-01.
    for name, auth, extra in [
        ("Interim Emergency and Temporary PIP Plan Rider", "26-0419-GA-PIP",
         "PIP rider; tariff sheet F-PIP 1 filed 07/14/2026."),
        ("Uncollectible Expense Rider", "26-0319-GA-UEX",
         "Approved by Finding & Order 07/08/2026; tariff sheets filed 07/15/2026."),
        ("Operational Balancing Rider (OBR)", "26-0219-GA-EXR",
         "Annual OBR + Transportation Migration Rider Part B audit case; revised "
         "sheet OBR 1 filed 08/06/2026."),
        ("Transportation Surcredit Rider", "23-0894-GA-AIR",
         "Current sheet filed under 23-0894 authority; effective 11/01/2025."),
        ("Gross Receipts Tax and Excise Tax Riders", "23-0894-GA-AIR",
         "Current sheet filed under 23-0894 authority; effective 11/01/2025."),
        ("Demand Side Management Rider", "25-1091-GA-RDR",
         "Adjustment approved by Finding & Order 04/29/2026."),
        ("Pipeline Infrastructure Replacement (PIR) Cost Recovery Charge",
         "25-1090-GA-RDR",
         "Adjustment approved by Finding & Order 04/29/2026."),
        ("Infrastructure Development Rider (IDR)", "26-0519-GA-IDR",
         "Annual IDR rate adjustment case filed 01/02/2026."),
        ("Tax Savings Credit Rider", "23-0894-GA-AIR",
         "Originally established in 18-1098-GA-UNC (O&O 08/08/2018); current "
         "sheet references the 23-0894 Finding and Order."),
        ("Capital Expenditure Program (CEP) Rider", "26-0619-GA-RDR",
         "Annual CEP rider case filed 01/02/2026."),
    ]:
        upsert_rider(db, enbridge, name, kind="rider", status="effective",
                     disposition="standalone", authority_docket=auth,
                     notes=f"Authority: {auth}. {extra}")

    # ---- 25-1097-GA-AIR : Enbridge Gas Ohio (pending base rate case) ----
    c = get_or_create_case(db, "25-1097-GA-AIR", enbridge, case_type="historical",
                           status="pending", date_filed="2025-12-31",
                           date_staff_report="2026-07-06",
                           notes="Notice of intent 11/26/2025; application filed 12/31/2025 "
                                 "(accepted for filing Feb 2026). Staff Report 07/06/2026. Joint "
                                 "Stipulation filed 09/11/2026 is CONTESTED (OCC and NOPEC "
                                 "testimony opposing, 09/16-09/25/2026). No final order. "
                                 "Stipulation proposes ~$144.6M at 7.14% overall return / "
                                 "9.59% ROE vs ~$163.1M requested (Brakey Energy report).")
    # ---- 23-0894-GA-AIR : Enbridge Gas Ohio (most recent completed base case) ----
    c = get_or_create_case(db, "23-0894-GA-AIR", enbridge, case_type="historical",
                           status="decided", date_filed="2023-10-31", date_order="2025-06-26",
                           notes="O&O 06/26/2025 approving rate increase and alternative rate "
                                 "plan; rehearing entries 08/20/2025 and 10/15/2025; tariffs "
                                 "effective 11/01/2025. DIS shows case OPEN solely because of "
                                 "pending Supreme Court of Ohio appeal (No. 2025-1622, filed "
                                 "12/12/2025); Commission orders are final. Requested vs. "
                                 "approved revenue not shown on docket card.")

    # ---- Duke Energy Ohio (Gas) ----
    # Rider inventory from duke-energy.com gas tariff sheets (47-89); every docket
    # verified on its DIS case-record card 2026-10-01. Dockets use DIS 4-digit form.
    for name, auth, extra in [
        ("Rate NGV - Natural Gas Vehicle Fueling Rider", "22-0507-GA-AIR",
         "Tariff sheet 47."),
        ("Rider EFBS - Enhanced Firm Balancing Service", "21-0903-GA-EXM",
         "Tariff sheet 50."),
        ("Rider DRR - Default Recovery Rider", "22-0507-GA-AIR",
         "Tariff sheet 60."),
        ("Rider GTCJA - Gas Tax Cuts and Jobs Act Rider", "18-1830-GA-UNC",
         "Tariff sheet 61."),
        ("Rider X - Main Extension Policy", "22-0507-GA-AIR",
         "Tariff sheet 62."),
        ("Rider PIPP - Percentage of Income Payment Plan", "26-0418-GA-PIP",
         "Annual PIPP rider application filed 05/28/2026; tariff sheet 63."),
        ("Rider ETR - Ohio Excise Tax Liability Rider", "22-0507-GA-AIR",
         "Tariff sheet 64."),
        ("Rider GSR - Gas Surcredit Rider", "22-0507-GA-AIR",
         "Tariff sheet 66."),
        ("Rider UE-G - Uncollectible Expense Rider", "26-0318-GA-UEX",
         "Adjustment approved by Finding & Order 07/08/2026; tariff sheet 67."),
        ("Rider STR - State Tax Rider", "22-0507-GA-AIR",
         "Tariff sheet 68."),
        ("Rider SSO - Standard Service Offer", "26-0052-GA-ATA",
         "F&O 03/18/2026 approving gas tariff amendments; tariff sheet 72."),
        ("Rider SSOR - Standard Service Offer Rate", "21-0903-GA-EXM",
         "Tariff sheet 73."),
        ("Rider SSOCR - Standard Service Offer Cost Reconciliation Rider",
         "21-0903-GA-EXM", "Tariff sheet 74."),
        ("Rider CCCR - Contract Commitment Cost Recovery Rider", "22-0507-GA-AIR",
         "Tariff sheet 76."),
        ("Rider ATC - Auction Transition Cost Rider", "21-0903-GA-EXM",
         "Tariff sheet 77."),
        ("Rider SBC - Storage Balancing Charge", "26-0052-GA-ATA",
         "Tariff sheet 78."),
        ("Rider SBS - Optional Summary Billing Service Pilot", "22-0507-GA-AIR",
         "Tariff sheet 83."),
        ("Rider CEP - Capital Expenditure Program Rider", "25-0618-GA-RDR",
         "Active infrastructure-replacement rider; adjustment approved by F&O "
         "10/15/2025; tariff sheet 84."),
        ("Rider FTDC - Firm Transportation Development Cost Rider", "22-0507-GA-AIR",
         "Tariff sheet 87."),
        ("Infrastructure Development Rider - IDR", "26-0518-GA-IDR",
         "Annual IDR case; updated tariff sheets 04/20/2026; tariff sheet 89."),
    ]:
        upsert_rider(db, duke_gas, name, kind="rider", status="effective",
                     disposition="standalone", authority_docket=auth,
                     notes=f"Authority: {auth}. {extra}")
    # Withdrawn / cancelled riders, kept for a complete disposition picture.
    for name, auth, extra in [
        ("Rider AMRP - Accelerated Main Replacement Program", "22-0507-GA-AIR",
         "Withdrawn by Order 11/01/2023; tariff sheet 65 cancelled."),
        ("Rider MGP - Manufactured Gas Plant Rider", "18-1830-GA-UNC",
         "Withdrawn by Order 04/20/2022; tariff sheet 69 cancelled."),
        ("Rider GCR - Gas Cost Recovery", "21-0903-GA-EXM",
         "Cancelled/withdrawn starting April 2026 billing cycle; tariff sheet 70."),
        ("Rider GCRR - Gas Cost Recovery Rate", "21-0903-GA-EXM",
         "Cancelled/withdrawn starting April 2026 billing cycle; tariff sheet 71."),
        ("Rider FBS - Firm Balancing Service", "21-0903-GA-EXM",
         "Cancelled/withdrawn after 05/31/2025; tariff sheet 75."),
        ("Rider AU - Advanced Utility Rider", "19-0664-GA-RDR",
         "Withdrawn by Order 02/10/2021; tariff sheet 88 cancelled."),
    ]:
        upsert_rider(db, duke_gas, name, kind="rider", status="terminated",
                     disposition="standalone", authority_docket=auth,
                     notes=f"Authority: {auth}. {extra}")

    # ---- 26-0635-GA-AIR : Duke Energy Ohio (Gas) (pending base rate case) ----
    c = get_or_create_case(db, "26-0635-GA-AIR", duke_gas, case_type="historical",
                           status="pending", date_filed="2026-05-29",
                           notes="Application deemed complete 08/12/2026 (ALJ entry). Staff "
                                 "Report due 01/11/2027; evidentiary hearing scheduled "
                                 "03/30/2027. Direct testimony filed 06/29-06/30/2026; OCC and "
                                 "Ohio Energy Group intervened. Companion cases: 26-0636-GA-ALT, "
                                 "26-0637-GA-ATA, 26-0638-GA-AAM. No final order.")
    # ---- 22-0507-GA-AIR : Duke Energy Ohio (Gas) (most recent completed) ----
    c = get_or_create_case(db, "22-0507-GA-AIR", duke_gas, case_type="historical",
                           status="decided", date_filed="2022-05-31", date_order="2023-11-01",
                           notes="O&O 11/01/2023 adopting the 04/28/2023 joint stipulation "
                                 "resolving all issues. Companion cases 22-0508-GA-ALT, "
                                 "22-0509-GA-ATA, 22-0510-GA-AAM. DIS still shows OPEN because "
                                 "OCC appealed (notice 10/25/2024); Supreme Court Judgment Entry "
                                 "06/23/2026 concluded the appeal. Requested vs. approved "
                                 "revenue not shown on docket card.")

    # ---- AEP Ohio (Ohio Power Company; aepohio.com has rebranded to Ohio Power ----
    # ---- Company, still an AEP subsidiary) ----
    # Rider inventory with most recent verified authority docket per rider (DIS,
    # 2026-10-01). AEP Ohio operates Columbus Southern Power and Ohio Power rate
    # zones under a single Ohio Power Company tariff (PUCO No. 21/22); zone-level
    # differences could not be verified (current tariff book PDFs are broken on
    # aepohio.com), so operating_company is left blank. No EL-UEX/EL-USF/EL-IDR/
    # EL-EFC/EL-FAC dockets exist for Ohio Power Company.
    for name, auth, extra in [
        ("Basic Transmission Cost Rider (BTCR)", "26-0047-EL-RDR",
         "Update approved by F&O 03/18/2026; interim update approved 09/17/2026."),
        ("Economic Development Cost Recovery Rider (EDCRR/EDR)", "26-0815-EL-RDR",
         "Rate adjustment approved by F&O 09/30/2026."),
        ("Storm Damage Recovery Rider (SDRR)", "26-0549-EL-RDR",
         "PUCO Staff review filed 09/16/2026; open."),
        ("Generation Energy Rider & Generation Capacity Rider", "26-0548-EL-RDR",
         "Updated tariffs approved by F&O 05/27/2026."),
        ("gridSMART Rider", "26-0547-EL-RDR",
         "Quarterly updates; open."),
        ("Distribution Investment Rider (DIR)", "26-0143-EL-RDR",
         "Annual audit/review case; related 25-1180-EL-RDR (2026 DIR work plan)."),
        ("Energy Efficiency Rider", "26-0086-EL-RDR",
         "Smart City Rider folded in per 24-0691-EL-RDR F&O 04/02/2025."),
        ("Enhanced Service Reliability Rider (ESRR)", "26-1027-EL-RDR",
         "Filed 09/30/2026; open."),
        ("Tax Savings Credit Rider", "24-0341-EL-RDR",
         "O&O 04/01/2026 adopting joint stipulation; rehearing denied 05/27/2026; "
         "PUCO Tariff No. 22 effective 04/10/2026."),
        ("Alternative Energy Rider (AER)", "23-0251-EL-RDR",
         "Management/performance & financial audit case for 2018-2022 activity; open."),
        ("Solar Generation Fund Rider (SGFR)", "22-1052-EL-RDR",
         "Updated tariffs approved by F&O 12/14/2022 effective 01/01/2023."),
        ("Pilot Throughput Balancing Adjustment Rider", "22-0159-EL-RDR",
         "Most recent verified docket; current effectiveness not re-confirmed."),
    ]:
        upsert_rider(db, aep, name, kind="rider", status="effective",
                     disposition="standalone", authority_docket=auth,
                     notes=f"Authority: {auth}. {extra}")

    # ---- 20-0585-EL-AIR : AEP Ohio (most recent completed base case) ----
    # Already seeded above as 20-585-EL-AIR with pilot-extracted positions; the new
    # research (2026-10-01) adds: DIS shows OPEN-OPEN due to post-order activity
    # (Supreme Court of Ohio Case No. 2023-0464 appeal referenced in filings).
    c585 = db.query(Case).filter(Case.docket == "20-585-EL-AIR").first()
    if c585:
        c585.notes = ("O&O 11/17/2021 adopting stipulation. DIS shows OPEN-OPEN due to "
                      "post-order activity (Supreme Court of Ohio Case No. 2023-0464 "
                      "appeal referenced in filings); Commission orders are issued. "
                      "Requested vs. approved revenue not shown on docket card.")
    # New research on 25-0392-EL-AIR (2026-10-01): Entry on Rehearing 05/27/2026
    # denied rehearing (OCC, Ohio Environmental Council); compliance tariffs
    # (PUCO No. 22) filed 04/08/2026. DIS still shows it OPEN; it is the only
    # active EL-AIR case for Ohio Power Company.
    c392 = db.query(Case).filter(Case.docket == "25-0392-EL-AIR").first()
    if c392:
        c392.date_filed = "2025-04-10"
        c392.notes = ("O&O 04/01/2026 adopting the joint stipulation and recommendation. "
                      "Entry on Rehearing 05/27/2026 denying rehearing (OCC, Ohio "
                      "Environmental Council); compliance tariffs (PUCO No. 22) filed "
                      "04/08/2026. DIS shows the case OPEN; it is the only active "
                      "EL-AIR case for Ohio Power Company.")

    # ---- CenterPoint Energy Ohio (National Fuel Gas Distribution of Ohio, LLC) ----
    # Rider inventory from tariff P.U.C.O. No. 5 Table of Contents (Sheets 30-48);
    # dockets verified on DIS 2026-10-01. The utility uses standing annual docket
    # series (0120-UNC, 0220-EXR, 0320-UEX, 0420-PIP, 0520-IDR, 0620-RDR, 0720-RDR,
    # 0820-RDR, 1020-RDR). Entire tariff book reissued 01/09/2026 under 24-0832.
    for name, kind, status, auth, extra in [
        ("Capital Expenditure Program Rider", "rider", "effective", "26-0620-GA-RDR",
         "Finding & Order 08/19/2026."),
        ("Tax Adjustment Rider", "rider", "effective", "26-1020-GA-RDR",
         "Filed 09/28/2026; open."),
        ("Uncollectible Expense Rider", "rider", "effective", "26-0320-GA-UEX",
         "Filed 01/02/2026; open."),
        ("PIPP Rider", "rider", "effective", "26-0420-GA-PIP",
         "Filed 01/02/2026; open."),
        ("Exit Transition Cost (ETC) Rider", "rider", "effective", "26-0220-GA-EXR",
         "Annual ETC filing, filed 12/31/2025; open."),
        ("Standard Choice Offer (SCO) Rider", "rider", "effective", "26-0120-GA-UNC",
         "Monthly SCO/ECF tariff sheets; F&O 01/22/2026."),
        ("Distribution Replacement Rider (DRR)", "rider", "effective", "26-0720-GA-RDR",
         "Filed 05/01/2026; open."),
        ("Energy Efficiency Funding Rider (EEFR)", "rider", "effective",
         "26-0820-GA-RDR", "Filed 07/01/2026; open."),
        ("Energy Conversion Factor (ECF)", "tariff", "effective", "26-0120-GA-UNC",
         "Filed together with SCO Rider monthly; F&O 01/22/2026."),
        ("Infrastructure Development Rider (IDR)", "rider", "effective",
         "26-0520-GA-IDR", "Filed 01/02/2026; open."),
        ("Gross Receipts Excise Tax Rider", "rider", "effective", "24-0832-GA-AIR",
         "Current sheet cites the 24-0832 O&O of 01/07/2026; no separate rider "
         "proceeding found in DIS."),
        ("S.B. 287 Excise Tax Rider", "rider", "effective", "24-0832-GA-AIR",
         "Current sheet cites the 24-0832 O&O of 01/07/2026; no separate rider "
         "proceeding found in DIS."),
        ("Gas Cost Recovery Rider", "rider", "terminated", "08-0220-GA-GCR",
         "SUSPENDED per tariff; last docket filed 12/31/2007."),
        ("Migration Cost Rider", "rider", "terminated", None,
         "SUSPENDED per tariff; no active docket."),
        ("Balancing Cost Rider", "rider", "terminated", None,
         "SUSPENDED per tariff; no active docket."),
    ]:
        upsert_rider(db, centerpoint, name, kind=kind, status=status,
                     disposition="standalone", authority_docket=auth,
                     notes=((f"Authority: {auth}. {extra}") if auth else extra))

    # ---- 24-0832-GA-AIR : CenterPoint Energy Ohio (recent; O&O 01/07/2026) ----
    c = get_or_create_case(db, "24-0832-GA-AIR", centerpoint, case_type="historical",
                           status="decided", date_filed="2024-10-29",
                           date_order="2026-01-07",
                           notes="Notices of intent 08/27/2024; application 10/29/2024. "
                                 "O&O 01/07/2026 (50 pp.) modified and adopted the "
                                 "stipulation resolving all issues. DIS shows OPEN "
                                 "(compliance/tariff phase; revised tariff pages filed "
                                 "01/09/2026). Companions: 24-0833-GA-ALT, 24-0834-GA-AAM, "
                                 "24-0835-GA-ATA. Requested $99.5M per State Affairs "
                                 "report of the filing.")
    upsert_position(db, c, "final_or_stip", revenue_requirement=371.442,
                    revenue_change=59.740, rate_base=1437.626,
                    notes="Per O&O: revenue requirement $371,441,948; deficiency "
                          "(increase) $59,740,346; rate base $1,437,626,151 "
                          "(12/31/2024); test-period operating income $102,103,628.")
    # ---- 18-0298-GA-AIR : CenterPoint Energy Ohio (most recent completed) ----
    c = get_or_create_case(db, "18-0298-GA-AIR", centerpoint, case_type="historical",
                           status="decided", date_filed="2018-02-21",
                           date_order="2019-08-28",
                           notes="O&O 08/28/2019 (85 pp.) adopted the stipulation; Second "
                                 "Entry on Rehearing 12/04/2019 denied rehearing. Case "
                                 "closed 09/01/2023. Requested vs. approved revenue not "
                                 "extracted.")

    # ---- Earned ROE (actual, not authorized) ----
    # Only 6 figures could be verified (2026-10-01 research): all from the secondary
    # source below, citing S&P Global/RRA. Everything else was NOT FOUND - the primary
    # source (PUCO SEET application PDFs on DIS) has no extractable text layer.
    # Source is recorded on every row; nothing here is estimated.
    GABELLI_SRC = ("Gabelli Funds, 'U.S. Utilities - Powering the Future' (6/30/2025), "
                   "Table 6 'Highest Earning Electric Utilities Based on ROE's', citing "
                   "S&P Global/RRA - SECONDARY SOURCE, not PUCO SEET methodology")
    aep = db.query(Utility).filter(Utility.name == "AEP Ohio").first()
    fe = db.query(Utility).filter(Utility.name == "FirstEnergy").first()
    for year, val in [(2022, 9.70), (2023, 9.86), (2024, 9.41)]:
        upsert_earned_roe(db, aep, year, val, GABELLI_SRC)
    for year, val in [(2022, 15.14), (2023, 15.40), (2024, 8.48)]:
        upsert_earned_roe(db, fe, year, val, GABELLI_SRC,
                          notes="Ohio Edison Co. only - not CEI or Toledo Edison.")

    # Tier 2 open-docket records (2026-10-29): non-rate-case proceedings tracked
    # as milestones only — no rate-case build, no positions. They surface on the
    # utility Pending Cases ("Active dockets") tab via status="pending" with
    # case_type="other" ("Other proceeding"). Filed dates are left blank where
    # the tracked record does not state them — never invented. Milestones are
    # as tracked Oct 2026; verify current status on DIS before relying on dates.
    get_or_create_case(
        db, "26-0974-EL-SSO", aes, case_type="other", status="pending",
        notes="Tier 2 docket record — milestones only, no rate-case build. "
              "AES Ohio Market Rate Offer / Standard Service Offer case. "
              "Companion dockets 26-0975-EL-RDR, 26-0976-EL-AAM. "
              "Staff Report was due 10/16/2026; intervention deadline closed "
              "10/23/2026; prehearing 10/28/2026 (10 AM, Room 11-C). "
              "Stipulation and Recommendation filed 11/05/2026; testimony in "
              "support due 11/09/2026; evidentiary hearing 11/12/2026 "
              "(10 AM, Room 11-A).")
    # Friday refresh 2026-11-17: 11/12 hearing held; no order as of 11/17.
    c0974 = db.query(Case).filter(Case.docket == "26-0974-EL-SSO").first()
    if c0974 and "Hearing held 11/12/2026" not in (c0974.notes or ""):
        c0974.notes = ((c0974.notes or "") +
                       " Hearing held 11/12/2026 (10 AM, Room 11-A); no order, "
                       "entry, or transcript posted as of 11/17/2026 (DIS "
                       "unverified). Only post-hearing filing known: 11/12/2026 "
                       "Notice of Appearance of Additional Counsel (Proano for "
                       "Ohio Energy Leadership Council).")
    get_or_create_case(
        db, "26-0755-EL-ATA", duke_elec, case_type="other", status="pending",
        notes="Tier 2 docket record — milestones only, no rate-case build. "
              "Duke Energy Ohio data-center / large-load tariff proposal "
              "(metering and cost-responsibility options; OCC backs 100% "
              "data-center payment of dedicated line-extension/substation costs). "
              "Comments filed 10/22/2026. "
              "Next milestone: replies and interventions due 11/12/2026.")
    # Friday refresh 2026-11-17: 11/12 reply comments and Staff position.
    c0755 = db.query(Case).filter(Case.docket == "26-0755-EL-ATA").first()
    if c0755 and "Reply comments filed 11/12/2026" not in (c0755.notes or ""):
        c0755.notes = ((c0755.notes or "") +
                       " Reply comments filed 11/12/2026 by 11 parties; ELPC "
                       "and RESA moved to intervene 11/12/2026; City of "
                       "Cincinnati moved to intervene out of time 11/13/2026. "
                       "PUCO Staff reply comments: no minimum stay is needed "
                       "for data-center SSO customers — 'Rate DC customers "
                       "should procure generation from a CRES as expeditiously "
                       "as possible' — and Staff would support the AES SSO "
                       "settlement's data-center SSO design at Duke "
                       "(EnergyChoiceMatters, Nov 13, 2026). No new date, "
                       "entry, or order. Still OPEN.")
    get_or_create_case(
        db, "26-0505-EL-FOR", aes, case_type="other", status="pending",
        notes="Tier 2 docket record — milestones only, no rate-case build. "
              "AES Ohio long-term forecast docket. ALJ Entry 10/14/2026 "
              "(Marcelletti) granted expedited continuance. "
              "Next milestones: intervenor testimony 12/14/2026; discovery "
              "cutoff 12/28/2026; Staff testimony 1/5/2027; hearing 1/12/2027.")

    # Full 8-utility open-docket sweep (2026-11-02): same Tier 2 pattern,
    # driven by the SWEEP_TIER2 constant so main.py's startup migration
    # shares it (no duplicated notes to drift).
    for docket, util_name, notes in SWEEP_TIER2:
        u = db.query(Utility).filter(Utility.name == util_name).first()
        if u:
            get_or_create_case(db, docket, u, case_type="other",
                               status="pending", notes=notes)

    # Phase 3 intervenor positions (2026-11-02 DIS extraction): verified
    # rows only, shared with main.py's startup migration.
    for row in INTERVENOR_POSITIONS:
        docket, intervenor, issue, summary, value, doc, sdate, notes = row
        c = db.query(Case).filter(Case.docket == docket).first()
        if c:
            ensure_intervenor_position(db, c, intervenor, issue, summary,
                                       value, doc, sdate, notes)

    # Nov 17, 2026 DIS new-case sweep: same Tier 2 pattern, driven by
    # the SWEEP_TIER2_NOV17 constant so main.py's startup migration
    # shares it (no duplicated notes to drift).
    for docket, util_name, notes in SWEEP_TIER2_NOV17:
        u = db.query(Utility).filter(Utility.name == util_name).first()
        if u:
            get_or_create_case(db, docket, u, case_type="other",
                               status="pending", notes=notes)

    # Nov 27, 2026 DIS sweep + Columbia alt-regulation follow-up: same
    # Tier 2 pattern, driven by SWEEP_TIER2_NOV27.
    for docket, util_name, notes in SWEEP_TIER2_NOV27:
        u = db.query(Utility).filter(Utility.name == util_name).first()
        if u:
            get_or_create_case(db, docket, u, case_type="other",
                               status="pending", notes=notes)

    # DIS verification 2026-11-17 (live check ~3:05 PM ET): the Columbia
    # 11/16 supplementals WERE filed. Rename the milestone seeded earlier
    # today under its "PAST DUE, filing unverified" label BEFORE the
    # PHASE1 loop runs, so ensure_milestone (match on case + label + date)
    # finds the renamed row instead of creating a duplicate. No-op on
    # fresh DBs and on re-runs once corrected.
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
            # Flush now: SessionLocal has autoflush=False, so without this
            # the loop below would not see the renamed row and would
            # create a duplicate under the new label.
            db.flush()
    # Phase 1 milestones (2026-10-29): dated obligations on open cases.
    for docket, label, due, kind, notes in PHASE1_MILESTONES:
        mc = db.query(Case).filter(Case.docket == docket).first()
        if mc:
            ensure_milestone(db, mc, label, due, kind, notes)

    # Friday refresh 2026-11-17: mark the two 11/12 past milestones as done.
    # (ensure_milestone is create-if-missing only, so the held/filed fact
    # is recorded on the milestone notes here, idempotently.)
    m0974 = db.query(Milestone).join(Case).filter(
        Case.docket == "26-0974-EL-SSO",
        Milestone.label == "Evidentiary hearing (10 AM, Room 11-A)",
        Milestone.due_date == "2026-11-12").first()
    if m0974 and "Held 11/12/2026" not in (m0974.notes or ""):
        m0974.notes = ((m0974.notes + " " if m0974.notes else "") +
                       "Held 11/12/2026; no order posted as of 11/17/2026 "
                       "(DIS unverified).")
    m0755 = db.query(Milestone).join(Case).filter(
        Case.docket == "26-0755-EL-ATA",
        Milestone.label == "Replies and interventions due",
        Milestone.due_date == "2026-11-12").first()
    if m0755 and "Filed 11/12/2026" not in (m0755.notes or ""):
        m0755.notes = ((m0755.notes + " " if m0755.notes else "") +
                       "Filed 11/12/2026: reply comments by 11 parties; "
                       "ELPC/RESA interventions; City of Cincinnati out-of-"
                       "time intervention 11/13/2026. Staff: no minimum stay; "
                       "data centers to CRES as expeditiously as possible.")

    # Friday refresh 2026-11-27: the AES 26-0505 notice-of-intent deadline
    # passed with zero notices filed. ensure_milestone is create-if-missing
    # only, so the fact is recorded on the existing milestone's notes here,
    # idempotently. (Fresh DBs get it from the PHASE1 list text directly.)
    m0505 = db.query(Milestone).join(Case).filter(
        Case.docket == "26-0505-EL-FOR",
        Milestone.label == "Notice of intent to intervene due",
        Milestone.due_date == "2026-11-23").first()
    if m0505 and "ZERO notices" not in (m0505.notes or ""):
        m0505.notes = ((m0505.notes + " " if m0505.notes else "") +
                       "Deadline passed with ZERO notices of intent to "
                       "intervene filed in the docket as of 11/27/2026. "
                       "Verified on DIS 11/27/2026.")

    # Gas position extraction (2026-10-29): positions for the seven gas
    # cases that had case rows but no build. Upsert is idempotent.
    for docket, stage, kw in GAS_POSITIONS:
        c = db.query(Case).filter(Case.docket == docket).first()
        if c:
            upsert_position(db, c, stage, **kw)

    db.commit()
    db.close()
    print("Seed complete.")


if __name__ == "__main__":
    seed()
