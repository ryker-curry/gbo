"""One-time import: fall 2025 pitch logs into GBO (game_pitches + Rapsodo match list).

Games (ids 143-159) and the Fall 2025 season are already in the database.
This adds the 3,337 charted pitches and the 1,860-row Rapsodo match list
from fall2025_pitches.json. Run once from the gbo-shiny-migration folder:

    python3 migrations/import_fall2025_pitches.py

It stops without writing anything if fall 2025 pitches are already there.
"""
import json, os, sys, urllib.request, datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
env = {}
for line in open(os.path.join(ROOT, ".env")):
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip().strip('"').strip("'")
URL = env["SUPABASE_URL"].rstrip("/") + "/rest/v1/"
KEY = env["SUPABASE_SERVICE_ROLE_KEY"]
H = {"apikey": KEY, "Authorization": "Bearer " + KEY, "Content-Type": "application/json"}


def call(method, path, body=None, extra=None):
    req = urllib.request.Request(URL + path, method=method, headers={**H, **(extra or {})},
                                 data=None if body is None else json.dumps(body).encode())
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode()


data = json.load(open(os.path.join(HERE, "fall2025_pitches.json")))
existing = json.loads(call("GET", "game_pitches?select=game_pitch_id&game_id=gte.143&game_id=lte.159&limit=1"))
if existing:
    sys.exit("Fall 2025 pitches are already in GBO -- nothing written.")

rows = data["pitches"]
for i in range(0, len(rows), 500):
    call("POST", "game_pitches", rows[i:i + 500], {"Prefer": "return=minimal"})
    print(f"  pitches {min(i + 500, len(rows))}/{len(rows)}")
maps = data["rap_map"]
for i in range(0, len(maps), 500):
    call("POST", "fall25_rap_map", maps[i:i + 500], {"Prefer": "return=minimal"})
print(f"  Rapsodo matches {len(maps)}")
print("Done. Tell Claude it finished.")
