"""Report approved vacations that never got a People deduction. READ-ONLY.

Run: python -m app.reconcile_people > report.json

These were approved before the outbox existed. Whether People already counted
them is unknown here, so this script never deducts or queues anything. Check
each request in People, then record the finding with
POST /ops/people-deductions/reconciliation/{vacation_request_id}.
"""

import json

from app.db import SessionLocal
from app.services.people_deductions import reconciliation_report


def main() -> None:
    with SessionLocal() as db:
        print(json.dumps(reconciliation_report(db), default=str, indent=2))


if __name__ == "__main__":
    main()
