"""
GBO -- short-lived links to the video behind a Drive clip (Dec 2026), for the
tunnel overlay. The drive-clip Edge Function checks the signature and streams
the video. Only sign clips the signed-in user may already see.
"""

import hashlib
import hmac
import time
from urllib.parse import urlencode

from sqlalchemy import text

CLIP_URL = "https://zjqwirsxofosungqoyau.supabase.co/functions/v1/drive-clip"
DAY = 86400


def signing_key(db):
    """None where there's no Vault (demo, tests) -- the overlay then offers
    videos on the device only."""
    try:
        return db.execute(text("SELECT decrypted_secret FROM vault.decrypted_secrets WHERE name = 'drive_sync_key'")).scalar()
    except Exception:
        db.rollback()
        return None


def clip_link(key, file_id, now=None):
    # Good for 1-2 days. The end time moves once a day, so the same clip keeps
    # the same link and the browser can reuse its copy.
    exp = (int(now if now is not None else time.time()) // DAY + 2) * DAY
    return f"{CLIP_URL}?{urlencode({'id': file_id, 'exp': exp, 'sig': sign(key, file_id, exp)})}"


def sign(key, file_id, exp):
    return hmac.new(key.encode(), f"drive-clip:{file_id}:{exp}".encode(), hashlib.sha256).hexdigest()
