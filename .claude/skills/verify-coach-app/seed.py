"""Fills the throwaway server's database with a made-up owner, every feature on. Run by app.py, from server/.

    python3 seed.py <run dir> <port>

Pairs a phone and writes its settings to <run dir>/coach.xml, so the app opens on Home.
"""
import json
import sqlite3
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, ".")
from coach import schema
from coach.consent import VERSIONS
from coach.server import Coach

run, port = Path(sys.argv[1]), sys.argv[2]
db_path = run / "coach.db"
coach = Coach(db_path)


def call(method, path, body, token=None):
    headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})}
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", json.dumps(body).encode(), headers, method=method)
    with urllib.request.urlopen(request, timeout=20) as answer:
        return json.load(answer)


with sqlite3.connect(db_path, timeout=20) as db:
    circle, owner = db.execute("SELECT id, owner_id FROM circle").fetchone()
    db.executemany("INSERT OR REPLACE INTO circle_module (circle_id, module, is_on) VALUES (?, ?, 1)",
                   [(circle, module) for module in schema.MODULES])
    db.execute("UPDATE person SET home = 'full' WHERE id = ?", (owner,))

token = call("POST", "/pair", {"code": coach.new_pairing_code()})["token"]
coach.circle(circle).answer_consent({
    "answers": [{"about": about, "agreed": True, "version": version} for about, version in VERSIONS.items()],
    "present": "Amara", "people": coach.circle(circle).data.people()})
call("PUT", "/profile", {"sex": "male", "age": 35, "height_cm": 180, "weight_kg": 90}, token)
call("PUT", "/settings/meal-windows", {"windows": [{"name": "breakfast", "start": "08:00", "end": "10:00"},
                                                   {"name": "dinner", "start": "18:00", "end": "20:00"}]}, token)
call("PUT", "/settings/sleep", {"bedtime": "23:00", "wake": "07:00", "zone": "UTC"}, token)
now = datetime.now(timezone.utc).replace(microsecond=0)
ago = (now - timedelta(minutes=30)).isoformat()
call("POST", "/samples", {"zone": "UTC", "samples": [
    {"id": "verify-steps", "type": "steps", "source": "com.google.android.apps.fitness", "start": ago, "end": now.isoformat(),
     "start_offset": 0, "end_offset": 0, "count": 120},
    {"id": "verify-glucose", "type": "blood_glucose", "source": "com.abbott.lingo.wellness", "start": ago, "end": None,
     "start_offset": 0, "end_offset": None, "mg_dl": 110}]}, token)

(run / "token").write_text(token)
(run / "coach.xml").write_text(f"""<?xml version='1.0' encoding='utf-8' standalone='yes' ?>
<map>
<string name="server_url">http://localhost:{port}</string>
<string name="app_token">{token}</string>
<boolean name="agreed" value="true" />
<boolean name="simple_home" value="false" />
</map>""")
