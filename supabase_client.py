"""
GBO — Supabase client helper (used for Auth, not for data queries).

Data queries still go through SQLAlchemy (database.py / models.py) against
the same Postgres instance. This client is only for Supabase's Auth API
(sign in, sign out, and -- for admins -- creating new user accounts).

Reads from a local .env file (via python-dotenv) when running on a
laptop, or from the deployment platform's own environment variables in
production -- same os.environ path either way. (Previously also fell
back to st.secrets for Streamlit Cloud; removed now that the UI layer
is Shiny, not Streamlit -- this module has no UI-framework dependency
at all anymore.)
"""

import os
from dotenv import load_dotenv
from supabase import create_client, Client

load_dotenv()


def _get_secret(key: str):
    return os.environ.get(key)


SUPABASE_URL = _get_secret("SUPABASE_URL")
SUPABASE_ANON_KEY = _get_secret("SUPABASE_ANON_KEY")
SUPABASE_SERVICE_ROLE_KEY = _get_secret("SUPABASE_SERVICE_ROLE_KEY")


def get_supabase_client() -> Client:
    """Client for regular auth actions (login/logout) -- safe to use anywhere."""
    if not SUPABASE_URL or not SUPABASE_ANON_KEY:
        raise RuntimeError(
            "SUPABASE_URL and SUPABASE_ANON_KEY must be set in .env "
            "(see .env.example)."
        )
    return create_client(SUPABASE_URL, SUPABASE_ANON_KEY)


def get_supabase_admin_client() -> Client:
    """Client with the service-role key -- can create/delete user accounts.

    Only use this in Administrator-only code paths (e.g. the future User
    Management page). Never expose the service role key to end users.
    """
    from database import in_guest_demo
    if in_guest_demo():
        raise RuntimeError("Turned off in the guest demo (nothing is saved outside this demo).")
    if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
        raise RuntimeError(
            "SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY must be set in .env "
            "to use admin account-creation features."
        )
    return create_client(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY)


def find_auth_user_by_email(admin_client: Client, email: str):
    """Supabase Auth user with this email, or None.

    Dec 16 2026: case-insensitive (Supabase Auth stores emails lowercase)
    and walks every page of users -- list_users() alone returns only the
    first page (~50), so accounts past it were reported as missing."""
    target = (email or "").strip().lower()
    if not target:
        return None
    per_page, page = 100, 1
    while True:
        users = admin_client.auth.admin.list_users(page=page, per_page=per_page)
        for u in users:
            if (u.email or "").lower() == target:
                return u
        if len(users) < per_page:
            return None
        page += 1
