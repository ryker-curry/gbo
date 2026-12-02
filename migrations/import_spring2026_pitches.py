"""One-time import: spring 2026 pitch logs into GBO (game_pitches + pitching_changes).

Games (ids 87-142), the Spring 2026 season, Brady Stuewe and the opposing
batters are already in the database. This adds the 6,711 pitches and 155
pitching changes from spring2026_pitches.json (built from the hand-charting
sheets + AWRE). Run once from the gbo-shiny-migration folder:

    python3 migrations/import_spring2026_pitches.py

It stops without writing anything if spring 2026 pitches are already there.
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


data = json.load(open(os.path.join(HERE, "spring2026_pitches.json")))
existing = json.loads(call("GET", "game_pitches?select=game_pitch_id&game_id=gte.87&game_id=lte.142&limit=1"))
if existing:
    sys.exit("Spring 2026 pitches are already in GBO -- nothing written.")

rows = data["pitches"]
for i in range(0, len(rows), 500):
    call("POST", "game_pitches", rows[i:i + 500], {"Prefer": "return=minimal"})
    print(f"  pitches {min(i + 500, len(rows))}/{len(rows)}")
now = datetime.datetime.utcnow().isoformat()
pcs = [{**p, "created_at": now} for p in data["pitching_changes"]]
call("POST", "pitching_changes", pcs, {"Prefer": "return=minimal"})
print(f"  pitching changes {len(pcs)}")
print("Done. Tell Claude it finished.")
