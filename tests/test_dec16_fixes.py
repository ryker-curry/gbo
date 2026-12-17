"""Dec 16 2026 bug fixes: CSW % on thrown pitches only, paged Auth lookup."""
from types import SimpleNamespace as N

from analytics.performance_score import csw_pct
from supabase_client import find_auth_user_by_email


def test_csw_ignores_non_pitch_rows():
    ps = [N(pitch_outcome=o, is_pitch=True) for o in ("Called Strike", "Ball", "Swing and Miss", "Ball")]
    assert csw_pct(ps) == 50.0
    extra = [N(pitch_outcome="Intentional Walk", is_pitch=False),
             N(pitch_outcome="Clock Violation - Pitcher", is_pitch=False)]
    assert csw_pct(ps + extra) == 50.0
    assert csw_pct(extra) is None


class _Admin:
    def __init__(self, emails):
        self.emails = emails
        self.calls = 0

    def list_users(self, page=None, per_page=None):
        self.calls += 1
        start = (page - 1) * per_page
        return [N(email=e, id=i) for i, e in enumerate(self.emails[start:start + per_page], start)]


def _client(emails):
    return N(auth=N(admin=_Admin(emails)))


def test_auth_lookup_walks_pages_and_ignores_case():
    emails = [f"user{i}@pittstate.edu" for i in range(250)] + ["Coach.Smith@PittState.edu"]
    c = _client(emails)
    assert find_auth_user_by_email(c, "coach.smith@pittstate.edu").id == 250
    assert c.auth.admin.calls == 3
    assert find_auth_user_by_email(_client(emails), "nobody@pittstate.edu") is None
    assert find_auth_user_by_email(_client(emails), "  ") is None
