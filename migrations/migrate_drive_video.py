"""
GBO -- Migration: bullpen video from Google Drive (Dec 2026).

Run once, after pulling this update and BEFORE redeploying the app:
    python3 -m migrations.migrate_drive_video

Adds (nothing existing changes):
  - videos.bullpen_id     -- the bullpen session a clip belongs to
  - videos.drive_file_id  -- the Drive file it came from (one clip per file)
  - drive_video_files     -- every Drive video GBO has dealt with: imported,
                             needs_review, held (sent back by staff), ignored, or
                             duplicate (same video as one already in GBO). A clip deleted in GBO
                             stays listed here, so it isn't imported again.
  - drive_video_sync      -- one row: when Drive was last checked and how it went
  - Row Level Security on both new tables, no policies (app + functions only)
  - Database functions used by the drive-video-sync Edge Function
  - Vault key drive_sync_key, and a pg_cron job every 10 minutes

Safe to re-run.
"""

from database import engine

SYNC_URL = "https://zjqwirsxofosungqoyau.supabase.co/functions/v1/drive-video-sync"
CRON_SCHEDULE = "*/10 * * * *"

TABLES_SQL = [
    "ALTER TABLE videos ADD COLUMN IF NOT EXISTS bullpen_id INTEGER REFERENCES bullpen_sessions(bullpen_id) ON DELETE SET NULL",
    "ALTER TABLE videos ADD COLUMN IF NOT EXISTS drive_file_id VARCHAR(100)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_videos_drive_file_id ON videos (drive_file_id)",
    "CREATE INDEX IF NOT EXISTS ix_videos_bullpen_id ON videos (bullpen_id)",
    """
    CREATE TABLE IF NOT EXISTS drive_video_files (
        drive_file_id VARCHAR(100) PRIMARY KEY,
        file_name TEXT NOT NULL,
        folder_path TEXT,
        status VARCHAR(20) NOT NULL,
        reason TEXT,
        player_id INTEGER REFERENCES players(player_id) ON DELETE SET NULL,
        recorded_date DATE,
        video_id INTEGER REFERENCES videos(video_id) ON DELETE SET NULL,
        created_at TIMESTAMP NOT NULL DEFAULT now(),
        updated_at TIMESTAMP NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS drive_video_sync (
        sync_id INTEGER PRIMARY KEY,
        last_checked_at TIMESTAMP,
        ok BOOLEAN,
        message TEXT,
        last_imported_at TIMESTAMP
    )
    """,
    "INSERT INTO drive_video_sync (sync_id) VALUES (1) ON CONFLICT DO NOTHING",
    # Dec 29 2026: Ryker's folder names -- TF = touch and feel, SB = short box.
    """
    INSERT INTO bullpen_types (type_name, display_order)
    SELECT t.name, (SELECT max(display_order) FROM bullpen_types) + t.n
    FROM (VALUES ('Touch & Feel', 1), ('Short Box', 2)) AS t(name, n)
    WHERE NOT EXISTS (SELECT 1 FROM bullpen_types b WHERE b.type_name = t.name)
    """,
    "ALTER TABLE drive_video_files ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE drive_video_sync ENABLE ROW LEVEL SECURITY",
]

FUNCTIONS_SQL = [
    """
    CREATE OR REPLACE FUNCTION public.drive_sync_key() RETURNS TEXT
    LANGUAGE sql SECURITY DEFINER SET search_path = '' AS $fn$
        SELECT decrypted_secret FROM vault.decrypted_secrets WHERE name = 'drive_sync_key'
    $fn$
    """,
    """
    CREATE OR REPLACE FUNCTION public.drive_sync_state() RETURNS JSONB
    LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $fn$
        SELECT jsonb_build_object(
            'players', COALESCE((SELECT jsonb_agg(jsonb_build_object(
                'player_id', player_id, 'first_name', first_name, 'last_name', last_name,
                'eligible', active AND is_pitcher)) FROM players), '[]'::jsonb),
            'done', COALESCE((SELECT jsonb_agg(drive_file_id) FROM drive_video_files
                WHERE status <> 'needs_review'), '[]'::jsonb))
    $fn$
    """,
    # The one place a Drive video becomes a GBO clip -- used by the timer and
    # by Video Import's review list. The lock keeps two clips from the same
    # bullpen from creating two sessions when both run at once.
    """
    CREATE OR REPLACE FUNCTION public.import_drive_video(
        p_file_id TEXT, p_file_name TEXT, p_folder_path TEXT, p_player_id INTEGER, p_date DATE,
        p_type_name TEXT, p_description TEXT, p_user_id INTEGER) RETURNS JSONB
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $fn$
    DECLARE
        v_bullpen INTEGER;
        v_video INTEGER;
        v_type INTEGER;
        v_user INTEGER;
        v_created BOOLEAN := FALSE;
    BEGIN
        PERFORM pg_advisory_xact_lock(hashtext('gbo-drive-video'));
        IF EXISTS (SELECT 1 FROM drive_video_files WHERE drive_file_id = p_file_id AND status NOT IN ('needs_review', 'held')) THEN
            RETURN jsonb_build_object('status', 'already_done');
        END IF;

        -- Folder or file marked TF (touch and feel) or SB (short box).
        SELECT bullpen_type_id INTO v_type FROM bullpen_types WHERE type_name = CASE
            WHEN lower(concat_ws(' / ', p_folder_path, p_file_name)) ~ '(^|[^a-z])(tf|touch (and|&) feel)([^a-z]|$)' THEN 'Touch & Feel'
            WHEN lower(concat_ws(' / ', p_folder_path, p_file_name)) ~ '(^|[^a-z])(sb|short ?box)([^a-z]|$)' THEN 'Short Box'
            ELSE p_type_name END;
        IF v_type IS NULL THEN
            SELECT bullpen_type_id INTO v_type FROM bullpen_types ORDER BY (type_name = 'Standard Bullpen') DESC, bullpen_type_id LIMIT 1;
        END IF;

        SELECT bullpen_id INTO v_bullpen FROM bullpen_sessions
        WHERE player_id = p_player_id AND session_date = p_date
        ORDER BY (bullpen_type_id = v_type) DESC, bullpen_id LIMIT 1;

        IF v_bullpen IS NULL THEN
            v_user := COALESCE(p_user_id, (SELECT u.user_id FROM users u JOIN roles r ON r.role_id = u.role_id
                WHERE r.role_name = 'Administrator' AND u.active ORDER BY u.user_id LIMIT 1));
            INSERT INTO bullpen_sessions (player_id, bullpen_type_id, session_date, overall_notes, created_by_user_id, created_at)
            VALUES (p_player_id, v_type, p_date, 'Created from Google Drive video.', v_user, (now() AT TIME ZONE 'utc'))
            RETURNING bullpen_id INTO v_bullpen;
            v_created := TRUE;
        END IF;

        -- Already pasted in by hand? Use that clip instead of adding a second.
        SELECT video_id INTO v_video FROM videos
        WHERE player_id = p_player_id AND (drive_file_id = p_file_id OR strpos(video_url, p_file_id) > 0)
        ORDER BY video_id LIMIT 1;
        IF v_video IS NULL THEN
            INSERT INTO videos (player_id, video_url, description, recorded_date, created_at, bullpen_id, drive_file_id)
            VALUES (p_player_id, 'https://drive.google.com/file/d/' || p_file_id || '/view',
                    p_description, p_date, (now() AT TIME ZONE 'utc'), v_bullpen, p_file_id)
            RETURNING video_id INTO v_video;
        ELSE
            UPDATE videos SET bullpen_id = v_bullpen, drive_file_id = p_file_id,
                recorded_date = COALESCE(recorded_date, p_date) WHERE video_id = v_video;
        END IF;

        INSERT INTO drive_video_files (drive_file_id, file_name, folder_path, status, reason, player_id, recorded_date, video_id)
        VALUES (p_file_id, p_file_name, p_folder_path, 'imported', NULL, p_player_id, p_date, v_video)
        ON CONFLICT (drive_file_id) DO UPDATE SET file_name = EXCLUDED.file_name, folder_path = EXCLUDED.folder_path,
            status = 'imported', reason = NULL, player_id = EXCLUDED.player_id,
            recorded_date = EXCLUDED.recorded_date, video_id = EXCLUDED.video_id, updated_at = (now() AT TIME ZONE 'utc');
        RETURN jsonb_build_object('status', 'imported', 'bullpen_id', v_bullpen, 'video_id', v_video, 'created_session', v_created);
    END
    $fn$
    """,
    """
    CREATE OR REPLACE FUNCTION public.drive_video_needs_review(
        p_file_id TEXT, p_file_name TEXT, p_folder_path TEXT, p_player_id INTEGER, p_date DATE, p_reason TEXT) RETURNS VOID
    LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $fn$
        INSERT INTO drive_video_files (drive_file_id, file_name, folder_path, status, reason, player_id, recorded_date)
        VALUES (p_file_id, p_file_name, p_folder_path, 'needs_review', p_reason, p_player_id, p_date)
        ON CONFLICT (drive_file_id) DO UPDATE SET file_name = EXCLUDED.file_name, folder_path = EXCLUDED.folder_path,
            reason = EXCLUDED.reason, player_id = EXCLUDED.player_id, recorded_date = EXCLUDED.recorded_date, updated_at = (now() AT TIME ZONE 'utc')
        WHERE drive_video_files.status = 'needs_review'
    $fn$
    """,
    # A second copy of a video GBO already has: remembered, not imported.
    """
    CREATE OR REPLACE FUNCTION public.drive_video_duplicate(
        p_file_id TEXT, p_file_name TEXT, p_folder_path TEXT) RETURNS VOID
    LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $fn$
        INSERT INTO drive_video_files (drive_file_id, file_name, folder_path, status, reason)
        VALUES (p_file_id, p_file_name, p_folder_path, 'duplicate', 'Same video as one already in GBO.')
        ON CONFLICT (drive_file_id) DO UPDATE SET status = 'duplicate', reason = EXCLUDED.reason, updated_at = (now() AT TIME ZONE 'utc')
        WHERE drive_video_files.status = 'needs_review'
    $fn$
    """,
    # p_seen: every video id in the folder, or NULL if Drive couldn't be read.
    """
    CREATE OR REPLACE FUNCTION public.drive_sync_finish(
        p_ok BOOLEAN, p_message TEXT, p_imported INTEGER, p_seen TEXT[]) RETURNS VOID
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $fn$
    BEGIN
        IF p_seen IS NOT NULL THEN
            DELETE FROM drive_video_files WHERE status = 'needs_review' AND NOT (drive_file_id = ANY (p_seen));
        END IF;
        UPDATE drive_video_sync SET last_checked_at = (now() AT TIME ZONE 'utc'), ok = p_ok, message = p_message,
            last_imported_at = CASE WHEN p_imported > 0 THEN (now() AT TIME ZONE 'utc') ELSE last_imported_at END
        WHERE sync_id = 1;
    END
    $fn$
    """,
]

FUNCTION_SIGNATURES = [
    "drive_sync_key()",
    "drive_sync_state()",
    "import_drive_video(TEXT, TEXT, TEXT, INTEGER, DATE, TEXT, TEXT, INTEGER)",
    "drive_video_needs_review(TEXT, TEXT, TEXT, INTEGER, DATE, TEXT)",
    "drive_video_duplicate(TEXT, TEXT, TEXT)",
    "drive_sync_finish(BOOLEAN, TEXT, INTEGER, TEXT[])",
]
for _sig in FUNCTION_SIGNATURES:
    FUNCTIONS_SQL += [
        f"REVOKE ALL ON FUNCTION public.{_sig} FROM PUBLIC, anon, authenticated",
        f"GRANT EXECUTE ON FUNCTION public.{_sig} TO service_role",
    ]

SECRET_SQL = """
    DO $$
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM vault.secrets WHERE name = 'drive_sync_key') THEN
            PERFORM vault.create_secret(encode(extensions.gen_random_bytes(32), 'hex'), 'drive_sync_key',
                                        'GBO: shared key the pg_cron job sends to the drive-video-sync Edge Function');
        END IF;
    END $$
"""

CRON_SQL = [
    "CREATE EXTENSION IF NOT EXISTS pg_net",
    "CREATE EXTENSION IF NOT EXISTS pg_cron",
    f"""
    SELECT cron.schedule('gbo-drive-video-sync', '{CRON_SCHEDULE}', $job$
        SELECT net.http_post(
            url := '{SYNC_URL}',
            headers := jsonb_build_object(
                'Content-Type', 'application/json',
                'x-sync-key', (SELECT decrypted_secret FROM vault.decrypted_secrets WHERE name = 'drive_sync_key')
            ),
            body := '{{}}'::jsonb,
            timeout_milliseconds := 120000
        )
    $job$)
    """,
]


def run(conn, statements):
    for sql in statements:
        # exec_driver_sql: the function bodies contain ":=" and "::", which
        # text() would try to read as bind parameters.
        conn.exec_driver_sql(sql)


def main():
    print("Adding video columns and Drive tables...")
    with engine.begin() as conn:
        run(conn, TABLES_SQL)
    print("Creating database functions and the sync key...")
    with engine.begin() as conn:
        run(conn, FUNCTIONS_SQL + [SECRET_SQL])
    print("Scheduling the Drive check (every 10 minutes)...")
    with engine.begin() as conn:
        run(conn, CRON_SQL)
    print("Done. Next: deploy the drive-video-sync Edge Function and add GOOGLE_DRIVE_API_KEY "
          "under Edge Functions > Secrets.")


if __name__ == "__main__":
    main()
