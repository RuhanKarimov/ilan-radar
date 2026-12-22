"""End-to-end check of the mail tracking with sample mails and the real local Qwen. Uses a temporary database, never Gmail.

Run:  .venv\\Scripts\\python scripts\\mail_smoke.py [folder for the temporary database]
"""
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")
from app import applications as A  # noqa: E402
from app import config, db  # noqa: E402

TMP = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="ilanradar-smoke-"))
db.DB_PATH = TMP / "smoke.db"
config.MAIL_SECRET_PATH = TMP / "mail_secret.json"

from app.mail import reader, runner  # noqa: E402

db.init_db()
config.save_mail_secret("jane@example.com", "not-a-real-password")
with db.db() as c:
    for company, title in (("Acme", "Backend Developer"), ("Bosch", "Image Processing Engineer"), ("Bosch", "Embedded Engineer")):
        A.create_manual(c, company, title, "", applied_at="2026-12-10T09:00:00+00:00")

files = sorted((ROOT / "tests" / "fixtures" / "mail").glob("*.eml"))
mails = [reader.parse_message(f.read_bytes(), i) for i, f in enumerate(files, 1)]
counts = runner.check_mail(config.load_settings(), fetch=lambda *a: (mails, {"folder": "x", "uidvalidity": 1, "last_uid": len(mails)}),
                           notify_fn=lambda title, body: print(f"BİLDİRİM: {title} | {body}"))
print("Sayılar:", counts, "| hata:", runner.MAIL_STATE["error"])
with db.db() as c:
    for r in c.execute("SELECT * FROM mail_seen ORDER BY uid"):
        print(f"  {r['mail_subject'][:45]:<45} {r['result']:<10} app={r['application_id']} {r['stage']} tur={r['round']} güven={r['confidence']} {r['summary_tr'] or ''}")
    for r in c.execute("SELECT * FROM applications"):
        print(f"  [{r['id']}] {r['company']} – {r['title']}: {A.LABELS_TR[r['stage']]} {r['interview_round'] or ''}")
