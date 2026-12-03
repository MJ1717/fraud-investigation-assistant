"""Add the Plan 9 fictional history fixtures to an initialized local workspace."""
from dataclasses import dataclass
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from dotenv import load_dotenv
from psycopg.types.json import Jsonb

from apps.api.db.setup import database_dsn
from apps.api.db.storage import InvestigationStore
from apps.api.review_tools import assessment_for
from src.data import extract_hostname


VERSION = "demo-history-v1"


@dataclass(frozen=True)
class Example:
    key: str
    message: str
    check_message: bool = False
    url: str = ""
    decision: str = ""


EXAMPLES = (
    Example("parcel-warning", "https://parcel-notice.example/track",
            url="https://parcel-notice.example/track", decision="warn"),
    Example("parcel-subdomain", "https://help.parcel-notice.example/status",
            url="https://help.parcel-notice.example/status", decision="warn"),
    Example("account-block", "https://account-check.example/verify",
            url="https://account-check.example/verify", decision="block"),
    Example("prize-message", "Claim your free prize", check_message=True),
    Example("gift-card-message", "You won the raffle. Send a gift card to collect your winnings.", check_message=True),
    Example("parcel-fee", "Pay a small delivery fee to release your parcel at https://parcel-notice.example/fee",
            check_message=True, url="https://parcel-notice.example/fee", decision="block"),
    Example("rental-deposit", "Send a deposit before you can tour the apartment.", check_message=True),
    Example("fake-job", "Buy a starter kit to secure your interview slot.", check_message=True),
    Example("refund-code", "Read me the verification code so I can issue your refund.", check_message=True),
    Example("payroll-notice", "https://payroll-update.example/notice",
            url="https://payroll-update.example/notice", decision="warn"),
    Example("payroll-signin", "https://payroll-update.example/sign-in",
            url="https://payroll-update.example/sign-in", decision="block"),
    Example("shared-document", "https://document-share.example/view",
            url="https://document-share.example/view", decision="warn"),
    Example("mailbox-unlock", "https://mailbox-reset.example/unlock",
            url="https://mailbox-reset.example/unlock", decision="block"),
    Example("toll-fee", "Pay your overdue toll today at https://toll-balance.example/pay",
            check_message=True, url="https://toll-balance.example/pay", decision="block"),
    Example("ticket-transfer", "Pay a transfer fee to receive your concert tickets at https://ticket-transfer.example/fee",
            check_message=True, url="https://ticket-transfer.example/fee", decision="warn"),
    Example("storage-renewal", "Your photos will be deleted today unless you renew at https://storage-renewal.example/billing",
            check_message=True, url="https://storage-renewal.example/billing", decision="block"),
)


def seed(store):
    """Insert the versioned set atomically. Existing cases and save times are immutable."""
    inserted = 0
    with store.connect() as conn:
        for example in EXAMPLES:
            prefix = f"urn:team5:{VERSION}:{example.key}"
            run_id = uuid5(NAMESPACE_URL, prefix + ":run")
            case_id = uuid5(NAMESPACE_URL, prefix + ":case")
            run = conn.execute("INSERT INTO runs (id) VALUES (%s) ON CONFLICT (id) DO NOTHING RETURNING id",
                               (run_id,)).fetchone()
            if run is None:
                existing = conn.execute("""
                    SELECT 1 FROM investigations i JOIN messages m ON m.id = i.source_message_id
                    WHERE i.id = %s AND m.run_id = %s AND i.source_type = 'demo' AND i.saved_at IS NOT NULL
                """, (case_id, run_id)).fetchone()
                if not existing:
                    raise ValueError(f"Demo identifier conflict for {example.key}")
                continue

            urls = [example.url] if example.url else []
            store._append(conn, run_id, "user", example.message, example.key, check_spam=example.check_message,
                          accepted_urls=urls, investigation_id=case_id)
            checks = []
            findings = ["Demo example. These findings were supplied for history lookup testing."]
            spam = None
            links = []
            if example.check_message:
                spam = {"status": "ok", "prediction": {"label": "scam"}}
                checks.append({"tool": "analyze_message", "arguments": {"text": example.message}, "result": spam})
                findings.append("Message — scam.")
            if example.url:
                host = extract_hostname(example.url)
                result = {"status": "ok", "prediction": {"host": host, "decision": example.decision}}
                links.append((example.url, result))
                checks.append({"tool": "analyze_url", "arguments": {"url": example.url}, "result": result})
                findings.append(f"{host} — {example.decision}.")
            assessment = assessment_for(spam, links)
            source = store.lock_investigation(conn, case_id)
            receipt = store.save_locked(conn, source, assessment, spam, links, source_type="demo")
            if receipt["status"] != "ok":
                raise RuntimeError(f"Failed to seed {example.key}: {receipt}")
            reply = store._append(conn, run_id, "assistant", "\n".join(findings), example.key, tool_results=checks)
            metadata = {"response": {"route": "analyze", "case_id": str(case_id),
                                     "assessment": assessment, "related_reports": []}}
            conn.execute("UPDATE messages SET metadata = %s WHERE id = %s", (Jsonb(metadata), reply["id"]))
            inserted += 1
    return inserted


if __name__ == "__main__":
    load_dotenv(Path(__file__).resolve().parents[3] / ".env")
    count = seed(InvestigationStore(database_dsn()))
    print(f"{VERSION}: added {count} demo cases, {len(EXAMPLES) - count} already present.")
