"""Generate realistic multi-page college circular PDFs for ArikkAI demos/tests."""

from __future__ import annotations

from pathlib import Path

from fpdf import FPDF


class NoticePDF(FPDF):
    def __init__(self, title: str, ref_no: str, issue_date: str, total_pages_hint: int = 2):
        super().__init__(format="A4")
        self.title_text = title
        self.ref_no = ref_no
        self.issue_date = issue_date
        self.total_pages_hint = total_pages_hint
        self.set_auto_page_break(auto=True, margin=20)
        self.set_margins(15, 15, 15)

    def header(self):
        # Letterhead banner
        self.set_fill_color(20, 40, 80)
        self.rect(10, 8, 190, 22, "F")
        self.set_xy(10, 10)
        self.set_text_color(255, 255, 255)
        self.set_font("Helvetica", "B", 14)
        self.cell(190, 8, "KITE COLLEGE OF ENGINEERING & TECHNOLOGY", align="C", ln=1)
        self.set_font("Helvetica", "", 9)
        self.set_x(10)
        self.cell(190, 6, "Office of the Controller of Examinations / Student Affairs", align="C", ln=1)
        self.set_text_color(0, 0, 0)
        self.ln(4)
        self.set_font("Helvetica", "B", 12)
        self.multi_cell(0, 7, self.title_text, align="C")
        self.set_font("Helvetica", "", 9)
        self.cell(95, 6, f"Ref No: {self.ref_no}", ln=0)
        self.cell(95, 6, f"Issue Date: {self.issue_date}", align="R", ln=1)
        self.line(10, self.get_y(), 200, self.get_y())
        self.ln(3)

    def footer(self):
        self.set_y(-18)
        self.line(10, self.get_y(), 200, self.get_y())
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(80, 80, 80)
        self.cell(95, 6, "This is a system-generated circular for official circulation.", ln=0)
        self.cell(95, 6, f"Page {self.page_no()} of {{nb}}", align="R", ln=1)
        self.set_text_color(0, 0, 0)

    def section(self, heading: str):
        self.set_font("Helvetica", "B", 11)
        self.set_fill_color(235, 240, 248)
        self.cell(0, 8, heading, ln=1, fill=True)
        self.ln(1)

    def body(self, text: str):
        self.set_font("Helvetica", "", 10)
        self.multi_cell(0, 5.5, text)
        self.ln(1)

    def bullet_list(self, items: list[str]):
        self.set_font("Helvetica", "", 10)
        for item in items:
            x = self.get_x()
            self.cell(5, 5.5, "-", ln=0)
            self.multi_cell(0, 5.5, item)
            self.set_x(x)
        self.ln(1)

    def key_value_table(self, headers: list[str], rows: list[list[str]], col_widths: list[float]):
        self.set_font("Helvetica", "B", 9)
        for i, h in enumerate(headers):
            self.cell(col_widths[i], 7, h, border=1, fill=True)
        self.ln()
        self.set_font("Helvetica", "", 9)
        self.set_fill_color(248, 250, 252)
        for r_idx, row in enumerate(rows):
            fill = r_idx % 2 == 0
            max_h = 7
            # simple row height estimate
            for i, cell in enumerate(row):
                lines = max(1, self.get_string_width(cell) / max(1, col_widths[i] - 2))
                max_h = max(max_h, 6 * (int(lines) + 1))
            max_h = min(max_h, 14)
            for i, cell in enumerate(row):
                self.cell(col_widths[i], max_h, cell, border=1, fill=fill)
            self.ln()
        self.ln(2)

    def note_box(self, title: str, lines: list[str], fill=(255, 245, 235)):
        self.set_fill_color(*fill)
        self.set_font("Helvetica", "B", 10)
        self.set_x(self.l_margin)
        self.cell(0, 7, f" {title}", ln=1, fill=True)
        self.set_font("Helvetica", "", 9)
        for line in lines:
            self.set_x(self.l_margin)
            self.multi_cell(0, 5.5, f"- {line}", fill=True)
        self.ln(2)

    def signoff(self):
        self.ln(4)
        self.set_font("Helvetica", "", 10)
        self.body("For strict compliance by all concerned students and departments.")
        self.ln(6)
        self.set_font("Helvetica", "B", 10)
        self.cell(0, 6, "Sd/-", ln=1)
        self.cell(0, 6, "Controller of Examinations / Student Affairs Officer", ln=1)
        self.set_font("Helvetica", "", 9)
        self.cell(0, 6, "KITE College of Engineering & Technology", ln=1)


def make_notice_01(out: Path) -> None:
    pdf = NoticePDF(
        "END SEMESTER EXAMINATION CIRCULAR (JANUARY 2027)",
        "KITE/EXAM/2027/01",
        "2027-01-10",
    )
    pdf.alias_nb_pages()
    pdf.add_page()
    pdf.body(
        "All eligible B.Tech students are hereby informed that the End Semester Examinations for the January 2027 session will be conducted as per the schedule below. "
        "Students must carry a printed Hall Ticket and valid College ID card to every exam session. Reporting time is 30 minutes before the scheduled start."
    )
    pdf.section("Exam Timetable")
    pdf.key_value_table(
        ["Date", "Time", "Subject / Event", "Venue", "Remarks"],
        [
            ["2027-01-18", "09:30 AM", "Theory Exam: CS301 AI Fundamentals", "Block A Hall 201", "Hall Ticket mandatory"],
            ["2027-01-20", "09:30 AM", "Theory Exam: CS305 Data Engineering", "Block A Hall 203", "Seats per roll no."],
            ["2027-01-22", "10:00 AM", "AI Lab Practical (External)", "AI Lab 3", "Record + ID required"],
        ],
        [24, 22, 62, 35, 47],
    )
    pdf.section("Hall Ticket & Attendance Rules")
    pdf.bullet_list([
        "Hall Ticket download window closes on 2027-01-17 05:00 PM from the exam portal.",
        "Minimum attendance required: 75% in each subject to appear for End Semester and Practical exams.",
        "Students must carry College ID card, Hall Ticket, and transparent stationery pouch.",
        "Late entry after 15 minutes from exam start time will not be permitted.",
    ])
    pdf.note_box("IMPORTANT NOTE", [
        "Verify subject code and seating block one day before the exam.",
        "Mobile phones/smart watches are strictly prohibited inside exam halls.",
    ])
    pdf.signoff()

    pdf.add_page()
    pdf.section("Practical Exam Instructions")
    pdf.body(
        "The AI Lab Practical (External) will be evaluated by an internal and external examiner panel. "
        "Students must report to AI Lab 3 at 09:40 AM for system allocation and attendance verification."
    )
    pdf.bullet_list([
        "Bring signed lab observation and final record.",
        "Dress code: college uniform with ID card.",
        "No sharing of calculators, cables, or stationery during practical evaluation.",
        "Viva voce will be conducted immediately after the practical task.",
    ])
    pdf.section("Seating & Conduct")
    pdf.key_value_table(
        ["Item", "Requirement"],
        [
            ["Hall Ticket", "Printed copy mandatory for every session"],
            ["ID Proof", "College ID card (original)"],
            ["Stationery", "Transparent pouch, blue/black pens"],
            ["Reporting", "30 minutes before scheduled time"],
        ],
        [50, 140],
    )
    pdf.signoff()

    pdf.add_page()
    pdf.section("Fine Print / Compliance (Read Carefully)")
    pdf.note_box("FINE PRINT / PENALTY", [
        "Condonation form is applicable only for students with attendance between 65% and 74%.",
        "Condonation form + Rs. 1,500 fee due 2027-01-16 03:00 PM at Exam Cell Window 2. No requests after deadline.",
        "Students below 65% attendance are not eligible for condonation and cannot appear for exams.",
        "Non-programmable calculators only; On-Duty (OD) leave is NOT valid on End-Semester or Practical Exam dates.",
    ], fill=(255, 240, 240))
    pdf.body(
        "Any mismatch in Hall Ticket details must be reported to the Exam Cell by 2027-01-15 04:00 PM. "
        "Students are responsible for checking notice board updates for room changes."
    )
    pdf.signoff()
    pdf.output(str(out))


def make_notice_02(out: Path) -> None:
    pdf = NoticePDF(
        "MERIT-CUM-MEANS SCHOLARSHIP NOTICE (2026-27)",
        "KITE/SCH/2027/02",
        "2027-01-09",
    )
    pdf.alias_nb_pages()
    pdf.add_page()
    pdf.body(
        "Applications are invited for the Merit-cum-Means Scholarship for deserving students. "
        "The scholarship is worth Rs. 25,000/year and will be credited after verification of documents."
    )
    pdf.section("Eligibility Criteria")
    pdf.bullet_list([
        "Strictly for 2nd & 3rd year students only.",
        "Minimum CGPA requirement: CGPA >= 8.0 in the latest semester results.",
        "Annual family income must be within the limit notified by the scholarship committee.",
        "Students currently availing Hostel Fee Waiver or State Post-Matric Scholarship are ineligible.",
    ])
    pdf.section("Required Documents")
    pdf.bullet_list([
        "Income Certificate (latest, competent authority).",
        "Previous Sem Marksheets (self-attested copies).",
        "Bonafide Certificate from department.",
        "College ID card copy and bank passbook first page.",
    ])
    pdf.note_box("DEADLINE / SUBMISSION", [
        "Application submission deadline: 2027-01-18 04:00 PM at Admin Block Room 104.",
        "Incomplete applications or missing documents will be rejected without review.",
        "Late submission will not be accepted under any circumstance.",
    ])
    pdf.signoff()

    pdf.add_page()
    pdf.section("Selection & Disbursement")
    pdf.body(
        "The scholarship committee will shortlist candidates based on CGPA, income eligibility, and document verification. "
        "If applications exceed available slots, priority will be given to higher CGPA and earlier valid submission."
    )
    pdf.key_value_table(
        ["Stage", "Date / Detail"],
        [
            ["Application Deadline", "2027-01-18 04:00 PM (Admin Block Room 104)"],
            ["Verification Window", "2027-01-19 to 2027-01-21"],
            ["Provisional List", "2027-01-23 05:00 PM"],
        ],
        [60, 130],
    )
    pdf.note_box("IMPORTANT NOTE", [
        "Bring originals for verification when called.",
        "Scholarship amount: Rs. 25,000/year (subject to approval).",
    ])
    pdf.signoff()
    pdf.output(str(out))


def make_notice_03(out: Path) -> None:
    pdf = NoticePDF(
        "NATIONAL AI HACKATHON & INNOVATION SYMPOSIUM 2027",
        "KITE/CSE/2027/03",
        "2027-01-08",
    )
    pdf.alias_nb_pages()
    pdf.add_page()
    pdf.body(
        "The Department of AI & DS, in association with the Innovation Council, is hosting a flagship 24-hour National GenAI Hackathon. "
        "Teams will build practical AI solutions for campus and societal problems. Prize pool: Rs. 1,00,000."
    )
    pdf.section("Event Highlights")
    pdf.bullet_list([
        "24-hour National GenAI Hackathon with mentoring rounds.",
        "Prize pool worth Rs. 1,00,000 (winner, runner-up, special jury awards).",
        "Industry jury from AI startups and product companies.",
        "Certificates for all shortlisted finalists.",
    ])
    pdf.section("Key Dates")
    pdf.key_value_table(
        ["Milestone", "Date/Time", "Venue"],
        [
            ["Registration closes", "2027-01-15 11:59 PM", "Online portal"],
            ["Shortlist announcement", "2027-01-17 06:00 PM", "Department website"],
            ["Hackathon kick-off", "2027-01-22 09:00 AM", "Main Auditorium"],
            ["Final demo & jury", "2027-01-23 09:00 AM", "Main Auditorium"],
        ],
        [55, 55, 80],
    )
    pdf.signoff()

    pdf.add_page()
    pdf.section("Team Rules")
    pdf.bullet_list([
        "Team size: 2 to 4 students.",
        "At least one member must be from AI&DS/CSE/IT.",
        "Bring college ID card and laptop with charger.",
        "Use of open-source libraries is allowed with proper attribution.",
    ])
    pdf.note_box("PARTICIPATION NOTE", [
        "Official On-Duty (OD) attendance credit will be approved for all shortlisted finalists.",
        "Participants must follow the code of conduct and venue safety instructions.",
    ], fill=(235, 248, 255))
    pdf.signoff()

    pdf.add_page()
    pdf.section("Submission Requirements")
    pdf.bullet_list([
        "Problem statement PDF/slide deck.",
        "GitHub repository link with README.",
        "2-minute demo video link (optional but recommended).",
        "Team details form signed by mentor.",
    ])
    pdf.body(
        "For queries, contact hackathon@kite.edu or visit the AI&DS department office during working hours."
    )
    pdf.signoff()
    pdf.output(str(out))


def make_notice_04(out: Path) -> None:
    pdf = NoticePDF(
        "HOSTEL FEE & MESS RENEWAL CIRCULAR (JAN 2027)",
        "KITE/HOSTEL/2027/04",
        "2027-01-10",
    )
    pdf.alias_nb_pages()
    pdf.add_page()
    pdf.body(
        "This circular applies to hostel residents for the January 2027 semester renewal. "
        "Mandatory for Hostellers ONLY. Day Scholars are explicitly exempted from this hostel fee and mess renewal process."
    )
    pdf.section("Payment & Deadline")
    pdf.key_value_table(
        ["Item", "Details"],
        [
            ["Payment deadline", "2027-01-18 05:00 PM"],
            ["Mode", "Online fee portal / Accounts office challan"],
            ["Late fine", "Rs. 100/day late fine up to Rs. 2,000 cap"],
            ["Eligibility", "Hostellers ONLY (Day Scholars exempted)"],
        ],
        [60, 130],
    )
    pdf.section("Required Documents")
    pdf.bullet_list([
        "Signed Anti-Ragging Affidavit (student + parent).",
        "Parent Consent Form for hostel stay and local outings.",
        "Mess Clearance Slip for previous month.",
        "Hostel ID card copy.",
    ])
    pdf.note_box("WARNING / FINE PRINT", [
        "Failure to pay by deadline attracts Rs. 100/day late fine up to Rs. 2,000 cap.",
        "Rooms may be reallocated if renewal is not completed on time.",
    ], fill=(255, 242, 242))
    pdf.signoff()

    pdf.add_page()
    pdf.section("Hostel Fee Waiver / Notes")
    pdf.body(
        "Hostel Fee Waiver option is available for eligible hostellers as per institute policy. "
        "Students applying for waiver must submit supporting documents to the Hostel Office before payment due date."
    )
    pdf.bullet_list([
        "Hostel Fee Waiver applicants must attach approval request letter.",
        "Mess menu preferences must be submitted through the hostel portal.",
        "For account issues, contact hostel.office@kite.edu.",
    ])
    pdf.note_box("IMPORTANT NOTE", [
        "This notice is not applicable to Day Scholars.",
        "Keep payment receipt and submit a copy to Hostel Office.",
    ])
    pdf.signoff()
    pdf.output(str(out))


def make_notice_05(out: Path) -> None:
    pdf = NoticePDF(
        "REVISED LAB ASSESSMENT ADDENDUM (JAN 2027)",
        "KITE/EXAM/2027/01-ADD",
        "2027-01-12",
    )
    pdf.alias_nb_pages()
    pdf.add_page()
    pdf.body(
        "This is an official addendum referencing Notice 01 (Ref: KITE/EXAM/2027/01). "
        "Students must note the revised schedule and submission requirements for the AI Lab Practical assessment."
    )
    pdf.section("Revised Schedule (Supersedes Notice 01)")
    pdf.key_value_table(
        ["Item", "Earlier (Notice 01)", "Revised (This Addendum)"],
        [
            ["AI Lab Practical (2027-01-22)", "10:00 AM at AI Lab 3", "08:30 AM sharp at AI Lab 3"],
            ["Reporting Time", "09:40 AM", "08:00 AM sharp"],
            ["Evaluation Mode", "As notified", "Practical + Viva (same day)"],
        ],
        [55, 65, 70],
    )
    pdf.note_box("URGENT CHANGE", [
        "AI Lab Practical on 2027-01-22 is shifted from 10:00 AM to 08:30 AM sharp.",
        "This revision supersedes the timing mentioned in Notice 01 for the lab practical only.",
    ], fill=(255, 245, 235))
    pdf.signoff()

    pdf.add_page()
    pdf.section("New Mandatory Submission Items")
    pdf.bullet_list([
        "Spiral-Bound Lab Record (signed by faculty).",
        "GitHub Commit Log Printout showing project progress.",
        "College ID card and Hall Ticket.",
    ])
    pdf.section("Superseding Rule")
    pdf.body(
        "This addendum supersedes Notice 01's practical exam rule on tools: students are permitted to use offline laptop IDEs without internet "
        "instead of paper-only exams for the AI Lab Practical. Internet access remains disabled unless explicitly allowed by the examiner."
    )
    pdf.note_box("IMPORTANT NOTE", [
        "Carry charged laptop; power outlets are limited.",
        "No internet, no messaging apps, no AI assistants during the practical.",
    ])
    pdf.signoff()
    pdf.output(str(out))


def make_notice_06(out: Path) -> None:
    pdf = NoticePDF(
        "PRE-PLACEMENT BOOTCAMP & PROFILE AUDIT NOTICE",
        "KITE/TNP/2027/06",
        "2027-01-11",
    )
    pdf.alias_nb_pages()
    pdf.add_page()
    pdf.body(
        "The Training & Placement Cell will conduct a Pre-Placement Bootcamp and Profile Audit for eligible students. "
        "The program focuses on coding practice, resume quality, and interview readiness."
    )
    pdf.section("Eligibility")
    pdf.bullet_list([
        "Targeted at 2nd & 3rd year students from AI&DS, CSE, and IT departments.",
        "Minimum CGPA >= 7.5.",
        "Students must have an active LeetCode profile and GitHub portfolio.",
    ])
    pdf.section("Registration & Schedule")
    pdf.key_value_table(
        ["Item", "Details"],
        [
            ["Submission deadline", "2027-01-25 06:00 PM"],
            ["Venue", "Placement Cell Seminar Hall"],
            ["Registration deposit", "Rs. 250 (refundable upon 90% attendance)"],
            ["Bootcamp dates", "2027-01-27 to 2027-01-29"],
        ],
        [60, 130],
    )
    pdf.signoff()

    pdf.add_page()
    pdf.section("Mandatory Submissions")
    pdf.bullet_list([
        "LeetCode profile URL (screenshot/printout accepted).",
        "GitHub portfolio link with pinned projects.",
        "Resume PDF (1 page, updated).",
        "College ID card copy.",
    ])
    pdf.note_box("IMPORTANT NOTE", [
        "Rs. 250 registration deposit is refundable upon 90% attendance across bootcamp sessions.",
        "Submit all required documents by 2027-01-25 06:00 PM at Placement Cell Seminar Hall.",
        "Late or incomplete submissions may not be considered for mock interviews.",
    ])
    pdf.signoff()
    pdf.output(str(out))


def generate_all(output_dir: Path | None = None) -> list[Path]:
    out_dir = output_dir or Path(__file__).resolve().parent
    out_dir.mkdir(parents=True, exist_ok=True)
    specs = [
        ("01_End_Semester_Exam_Circular.pdf", make_notice_01),
        ("02_Merit_Cum_Means_Scholarship.pdf", make_notice_02),
        ("03_National_AI_Hackathon_Symposium.pdf", make_notice_03),
        ("04_Hostel_Fee_And_Mess_Renewal.pdf", make_notice_04),
        ("05_Revised_Lab_Assessment_Addendum.pdf", make_notice_05),
        ("06_Pre_Placement_Bootcamp_Notice.pdf", make_notice_06),
    ]
    outputs: list[Path] = []
    for name, fn in specs:
        path = out_dir / name
        fn(path)
        outputs.append(path)
    return outputs


if __name__ == "__main__":
    paths = generate_all()
    for p in paths:
        print(f"Generated: {p}")
