"""Bill and EOB layouts. Each one belongs to exactly one split."""

from dataclasses import dataclass, field
from datetime import date
from typing import NamedTuple

from reportlab.lib.pagesizes import landscape, letter

SPLITS = ("training", "validation", "test")

# By the hundreds digit of a fictional code.
DEPARTMENTS = {
    "1": "Emergency services",
    "2": "Laboratory",
    "3": "Imaging",
    "4": "Infusion",
    "5": "Procedures",
    "9": "Supplies",
}


class Column(NamedTuple):
    key: str
    heading: str
    x: float
    right: bool = False  # x is the right edge of the text
    dy: float = 0  # offset of a second printed line within one row


def money(cents: int) -> str:
    return f"${cents // 100:,}.{cents % 100:02d}"


@dataclass(frozen=True)
class Layout:
    name: str
    split: str
    title: str
    columns: tuple[Column, ...]
    # Header: account (or claim) and statement date. Totals: charges, adjustments, paid, due.
    account_label: str = "Account"
    date_label: str = "Statement date"
    total_labels: tuple[str, str, str, str] = (
        "Total charges",
        "Adjustments",
        "Insurance paid",
        "Amount you owe",
    )
    patient_label: str = "Patient"
    birth_label: str = "Date of birth"
    member_label: str = "Member ID"
    font: str = "Helvetica"
    date_format: str = "%Y-%m-%d"
    time_format: str = "%H:%M"
    money_format: str = "${}"
    credit_format: str = "{}"  # how amounts taken off the balance are written
    page_size: tuple[float, float] = field(default=letter)
    header: str = "stack"  # or "split" (references right), "patient_right"
    surname_first: bool = False
    group: str | None = None  # "department" or "date"
    subtotals: bool = False
    totals_top: bool = False
    totals_x: float = 340
    due_first: bool = False
    rules: bool = False

    def money(self, cents: int) -> str:
        return self.money_format.format(money(cents)[1:])

    def day(self, iso: str) -> str:
        return date.fromisoformat(iso).strftime(self.date_format)

    def clock(self, value: str) -> str:
        hour, minute = int(value[:2]), value[3:]
        if self.time_format == "12h":
            return f"{hour % 12 or 12}:{minute} {'AM' if hour < 12 else 'PM'}"
        return self.time_format.replace("%H", f"{hour:02d}").replace("%M", minute)

    def shows(self, key: str) -> bool:
        return any(column.key == key for column in self.columns)


C = Column

BILL_CLASSIC = Layout(
    "bill-classic",
    "training",
    "Itemized hospital bill",
    (
        C("date", "Date", 40),
        C("time", "Time", 100),
        C("code", "Code", 140),
        C("mod", "Mod", 205),
        C("desc", "Description", 240),
        C("units", "Units", 470, True),
        C("charge", "Charge", 572, True),
    ),
)

EOB_CLASSIC = Layout(
    "eob-classic",
    "training",
    "Explanation of benefits - this is not a bill",
    (
        C("date", "Date", 40),
        C("desc", "Service", 100),
        C("billed", "Billed", 340, True),
        C("allowed", "Allowed", 415, True),
        C("paid", "Plan paid", 490, True),
        C("owes", "You owe", 572, True),
    ),
    account_label="Claim",
    total_labels=("", "", "", "Total you owe"),
)

BILL_LAYOUTS: tuple[Layout, ...] = (
    BILL_CLASSIC,
    Layout(
        "bill-ledger",
        "training",
        "STATEMENT OF HOSPITAL SERVICES",
        (
            C("desc", "SERVICE", 40),
            C("codemod", "PROC CODE", 230),
            C("date", "SVC DATE", 330),
            C("units", "QTY", 440, True),
            C("charge", "AMOUNT", 572, True),
        ),
        account_label="ACCT NO",
        date_label="BILL DATE",
        total_labels=("TOTAL CHARGES", "LESS ADJUSTMENTS", "LESS INSURANCE", "BALANCE DUE"),
        patient_label="GUARANTOR",
        birth_label="DOB",
        member_label="SUBSCRIBER NO",
        font="Courier",
        date_format="%m/%d/%Y",
        money_format="{}",
        credit_format="({})",
        header="split",
        surname_first=True,
        rules=True,
    ),
    Layout(
        "bill-departments",
        "training",
        "Your visit, charge by charge",
        (
            C("date", "Date of care", 40),
            C("desc", "What you received", 130),
            C("code", "Ref", 330),
            C("mod", "Flag", 395),
            C("time", "At", 430),
            C("units", "How many", 520, True),
            C("charge", "Price", 572, True),
        ),
        account_label="Your account",
        date_label="Sent on",
        total_labels=("All services", "Discounts", "Paid by your plan", "Please pay"),
        font="Times",
        date_format="%b %d, %Y",
        time_format="12h",
        credit_format="-{}",
        header="patient_right",
        group="department",
        subtotals=True,
    ),
    Layout(
        "bill-summary-first",
        "training",
        "Patient billing detail",
        (
            C("code", "HCODE", 40),
            C("mod", "MD", 100),
            C("desc", "Item", 130),
            C("date", "DOS", 340),
            C("units", "Ct", 440, True),
            C("charge", "Fee", 572, True),
        ),
        account_label="Patient account #",
        date_label="Prepared",
        total_labels=("Gross fees", "Contract reduction", "Payer payments", "Your balance"),
        patient_label="Name",
        birth_label="Born",
        member_label="Policy ID",
        date_format="%m/%d/%y",
        money_format="USD {}",
        totals_top=True,
        totals_x=300,
        due_first=True,
    ),
    Layout(
        "bill-wide",
        "training",
        "Hospital charge register",
        (
            C("date", "Posted for", 40),
            C("time", "Clock", 130),
            C("desc", "Charge description", 200),
            C("units", "Volume", 470, True),
            C("code", "Charge code", 500),
            C("mod", "Modifier", 600),
            C("charge", "Extended amount", 752, True),
        ),
        account_label="Register account",
        date_label="Run date",
        total_labels=("Sum of charges", "Write-off", "Third-party receipts", "Net patient due"),
        font="Courier",
        date_format="%d %b %Y",
        time_format="%H%M",
        money_format="{}",
        credit_format="{}-",
        page_size=landscape(letter),
        totals_x=480,
        rules=True,
    ),
    Layout(
        "bill-stacked",
        "training",
        "Detailed statement",
        (
            C("desc", "Service / code", 40),
            C("code", "", 40, dy=12),
            C("mod", "", 110, dy=12),
            C("date", "When", 300),
            C("time", "", 300, dy=12),
            C("units", "Units", 450, True),
            C("charge", "Charges", 572, True),
        ),
        account_label="Reference",
        date_label="Issued",
        total_labels=("Charges billed", "Reductions", "Coverage paid", "You are responsible for"),
        font="Times",
        date_format="%m-%d-%Y",
        time_format="12h",
        header="split",
    ),
    Layout(
        "bill-daily",
        "validation",
        "Daily itemization of charges",
        (
            C("units", "Qty", 58, True),
            C("code", "Code", 75),
            C("mod", "Mod", 140),
            C("desc", "Description of service", 175),
            C("date", "Service date", 370),
            C("time", "Time", 450),
            C("charge", "Total", 572, True),
        ),
        account_label="Visit number",
        date_label="Date printed",
        total_labels=("Total billed", "Allowance", "Insurance payments", "Current balance"),
        patient_label="Patient name",
        date_format="%b %d %Y",
        credit_format="-{}",
        header="patient_right",
        group="date",
        subtotals=True,
    ),
    Layout(
        "bill-compact",
        "validation",
        "ACCOUNT ACTIVITY",
        (
            C("date", "DATE", 40),
            C("codemod", "CPX", 110),
            C("desc", "DETAIL", 200),
            C("charge", "CHG", 460, True),
            C("units", "UN", 500, True),
        ),
        account_label="A/C",
        date_label="AS OF",
        total_labels=("CHARGES", "ADJ", "INS PMT", "PAY THIS AMOUNT"),
        patient_label="PT",
        birth_label="BD",
        member_label="MBR",
        font="Courier",
        date_format="%Y/%m/%d",
        money_format="${}",
        credit_format="{} CR",
        surname_first=True,
        totals_x=40,
    ),
    Layout(
        "bill-letter",
        "validation",
        "A summary of your recent hospital care",
        (
            C("desc", "Care provided", 60),
            C("date", "Day", 270),
            C("units", "Times", 400, True),
            C("charge", "Cost", 480, True),
            C("code", "Internal code", 60, dy=12),
            C("mod", "", 130, dy=12),
        ),
        account_label="Please quote",
        date_label="Written",
        total_labels=("Cost of care", "Savings", "Your insurer paid", "What is left for you"),
        patient_label="Prepared for",
        birth_label="Birthday",
        member_label="Membership",
        font="Times",
        date_format="%B %d, %Y",
        totals_top=True,
        totals_x=60,
    ),
    Layout(
        "bill-remit",
        "test",
        "Remittance copy - hospital services",
        (
            C("charge", "Amount", 100, True),
            C("date", "Service", 120),
            C("desc", "Description", 200),
            C("code", "Item code", 390),
            C("mod", "M", 455),
            C("units", "Units", 572, True),
        ),
        account_label="Invoice",
        date_label="Invoice date",
        total_labels=("Invoice total", "Courtesy adjustment", "Received from insurer", "Remit"),
        patient_label="Responsible party",
        date_format="%d/%b/%Y",
        money_format="${}",
        credit_format="({})",
        header="split",
        totals_top=True,
    ),
    Layout(
        "bill-clinical",
        "test",
        "Clinical services billing report",
        (
            C("time", "Hour", 40),
            C("date", "Day of service", 95),
            C("codemod", "Service ID", 180),
            C("desc", "Procedure", 280),
            C("units", "No.", 660, True),
            C("charge", "Billed amount", 752, True),
        ),
        account_label="Encounter",
        date_label="Report date",
        total_labels=("Total billed amount", "Network savings", "Plan remittance", "Member owes"),
        patient_label="Member",
        member_label="Health plan number",
        date_format="%d.%m.%Y",
        money_format="{} USD",
        page_size=landscape(letter),
        group="department",
        surname_first=True,
        totals_x=500,
    ),
    Layout(
        "bill-plain",
        "test",
        "BILL FOR SERVICES RENDERED",
        (
            C("date", "Rendered", 60),
            C("desc", "Particulars", 140),
            C("units", "Number", 360, True),
            C("charge", "Sum", 440, True),
            C("code", "Tariff", 460),
            C("mod", "Note", 530),
        ),
        account_label="File",
        date_label="Dated",
        total_labels=("Sum of particulars", "Abatement", "Insurer remitted", "Owing"),
        birth_label="Birth date",
        member_label="Insured number",
        font="Courier",
        date_format="%d-%m-%y",
        money_format="{}",
        credit_format="less {}",
        header="patient_right",
        due_first=True,
    ),
)

EOB_LAYOUTS: tuple[Layout, ...] = (
    EOB_CLASSIC,
    Layout(
        "eob-claims",
        "training",
        "CLAIM SUMMARY - NOT A BILL",
        (
            C("desc", "SERVICE PROVIDED", 40),
            C("date", "DATE", 205),
            C("billed", "CHARGED", 345, True),
            C("discount", "DISCOUNT", 405, True),
            C("allowed", "ALLOWED", 460, True),
            C("paid", "WE PAID", 515, True),
            C("owes", "YOU PAY", 572, True),
        ),
        account_label="CLAIM NO",
        total_labels=("", "", "", "YOUR SHARE"),
        patient_label="MEMBER",
        member_label="ID",
        font="Courier",
        date_format="%m/%d/%y",
        money_format="{}",
        surname_first=True,
        rules=True,
    ),
    Layout(
        "eob-benefits",
        "validation",
        "How your benefits were applied",
        (
            C("date", "Care date", 40),
            C("desc", "Care", 130),
            C("owes", "Your part", 390, True),
            C("paid", "Plan's part", 460, True),
            C("billed", "Provider asked", 572, True),
            C("allowed", "Plan rate", 390, True, dy=12),
        ),
        account_label="Claim reference",
        total_labels=("", "", "", "Total of your part"),
        patient_label="Covered person",
        font="Times",
        date_format="%b %d, %Y",
        header="split",
        totals_top=True,
    ),
    Layout(
        "eob-wide",
        "test",
        "Benefit determination notice",
        (
            C("date", "Service date", 40),
            C("billed", "Submitted", 190, True),
            C("allowed", "Eligible", 270, True),
            C("discount", "Not eligible", 355, True),
            C("desc", "Benefit description", 380),
            C("paid", "Benefit paid", 660, True),
            C("owes", "Patient share", 752, True),
        ),
        account_label="Determination",
        total_labels=("", "", "", "Patient share total"),
        patient_label="Insured",
        member_label="Certificate",
        date_format="%d %B %Y",
        money_format="USD {}",
        page_size=landscape(letter),
        header="patient_right",
        totals_x=520,
    ),
)
