"""Mock borrower data. Due dates are stored as offsets from the call date, so the data stays
'upcoming' or 'overdue' the way it was written no matter which day the demo runs."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, timedelta

from agent.config import DATA_DIR


@dataclass(frozen=True)
class Borrower:
    borrower_id: str
    name: str
    gender: str
    dob: date
    phone_last4: str
    loan_type: str
    loan_account_last4: str
    emi_amount: int
    due_date: date
    overdue_amount: int
    late_fee: int
    preferred_language: str

    @property
    def first_name(self) -> str:
        return self.name.split()[0]

    def days_overdue(self, today: date) -> int:
        return max(0, (today - self.due_date).days) if self.overdue_amount else 0

    def status(self, today: date) -> str:
        if self.overdue_amount:
            return "overdue"
        if self.due_date == today:
            return "due_today"
        return "upcoming"


def load_borrowers(today: date) -> dict[str, Borrower]:
    raw = json.loads((DATA_DIR / "borrowers.json").read_text())
    out = {}
    for r in raw:
        out[r["borrower_id"]] = Borrower(
            borrower_id=r["borrower_id"],
            name=r["name"],
            gender=r["gender"],
            dob=date.fromisoformat(r["dob"]),
            phone_last4=r["phone_last4"],
            loan_type=r["loan_type"],
            loan_account_last4=r["loan_account_last4"],
            emi_amount=r["emi_amount"],
            due_date=today + timedelta(days=r["due_offset_days"]),
            overdue_amount=r["overdue_amount"],
            late_fee=r["late_fee"],
            preferred_language=r["preferred_language"],
        )
    return out
