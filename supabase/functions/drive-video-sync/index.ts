// GBO -- drive-video-sync Edge Function (Dec 2026).
//
// Looks through the pitcher video folder in Google Drive and adds any new
// video to GBO: matched to the pitcher and date in its name, attached to that
// day's bullpen session (created if there isn't one). Videos it can't place
// wait under Video Import > Needs review. Only links are saved; the video
// itself stays in Drive.
//
// Called every 10 minutes by the pg_cron job 'gbo-drive-video-sync'
// (migrations/migrate_drive_video.py) and by "Check Drive now" on Video
// Import. POST, header x-sync-key: <Vault secret drive_sync_key>.
// Deployed with verify_jwt = false; the sync key is the auth.
//
// Secret GOOGLE_DRIVE_API_KEY (Edge Functions > Secrets): a Google API key
// limited to the Drive API. It can only see folders shared as "Anyone with
// the link", which the folder has to be anyway for videos to play in GBO.

import { createClient, SupabaseClient } from "npm:@supabase/supabase-js@2.45.4";
import { matchVideo, PlayerRow, stem } from "../_shared/drive_match.ts";

const ROOT_FOLDER = Deno.env.get("DRIVE_VIDEO_FOLDER_ID") ?? "1YvFSLx0-0XslrDk__We6U-gczuBEKWpE";
const API = "https://www.googleapis.com/drive/v3/files";
const FOLDER = "application/vnd.google-apps.folder";
const MAX_DEPTH = 5;

interface DriveFile { id: string; name: string; mimeType: string; createdTime: string }
interface Found extends DriveFile { folders: string[] }

async function rpc(sb: SupabaseClient, fn: string, args: Record<string, unknown> = {}) {
  const { data, error } = await sb.rpc(fn, args);
  if (error) throw new Error(`${fn}: ${error.message}`);
  return data;
}

async function driveGet(url: URL, key: string) {
  for (let attempt = 0; ; attempt++) {
    const res = await fetch(url, { headers: { "X-Goog-Api-Key": key } });
    if (res.ok) return await res.json();
    const body = await res.json().catch(() => ({}));
    if ((res.status === 429 || res.status >= 500) && attempt < 2) {
      await new Promise((r) => setTimeout(r, 1500 * (attempt + 1)));
      continue;
    }
    if (res.status === 404) throw new Error("GBO can't see the Drive folder. Share it as \"Anyone with the link\" (Viewer).");
    throw new Error(`Google Drive said no (${res.status}): ${String(body?.error?.message ?? "").slice(0, 200)}`);
  }
}

async function children(folderId: string, key: string): Promise<DriveFile[]> {
  const out: DriveFile[] = [];
  let token = "";
  do {
    const url = new URL(API);
    url.searchParams.set("q", `'${folderId}' in parents and trashed = false and (mimeType = '${FOLDER}' or mimeType contains 'video/')`);
    url.searchParams.set("fields", "nextPageToken,files(id,name,mimeType,createdTime)");
    url.searchParams.set("pageSize", "1000");
    if (token) url.searchParams.set("pageToken", token);
    const body = await driveGet(url, key);
    out.push(...(body.files ?? []));
    token = body.nextPageToken ?? "";
  } while (token);
  return out;
}

async function allVideos(key: string): Promise<Found[]> {
  // Asked for by itself first: a private folder answers 404 here, but would
  // just look empty in a listing.
  const root = new URL(`${API}/${ROOT_FOLDER}`);
  root.searchParams.set("fields", "id");
  await driveGet(root, key);

  const videos: Found[] = [];
  let level: { id: string; folders: string[] }[] = [{ id: ROOT_FOLDER, folders: [] }];
  for (let depth = 0; depth <= MAX_DEPTH && level.length; depth++) {
    const next: typeof level = [];
    for (let i = 0; i < level.length; i += 8) {
      const batch = level.slice(i, i + 8);
      const lists = await Promise.all(batch.map((f) => children(f.id, key)));
      lists.forEach((files, j) => {
        for (const f of files) {
          if (f.mimeType === FOLDER) next.push({ id: f.id, folders: [...batch[j].folders, f.name] });
          else videos.push({ ...f, folders: batch[j].folders });
        }
      });
    }
    level = next;
  }
  return videos;
}

const centralDay = (isoTime: string) =>
  new Intl.DateTimeFormat("en-CA", { timeZone: "America/Chicago", year: "numeric", month: "2-digit", day: "2-digit" })
    .format(new Date(isoTime));

Deno.serve(async (req: Request) => {
  const sb = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, {
    auth: { persistSession: false },
  });
  let expected = "";
  try {
    expected = (await rpc(sb, "drive_sync_key")) ?? "";
  } catch (_) {
    return Response.json({ ok: false, message: "Run migrations.migrate_drive_video first." }, { status: 500 });
  }
  const given = req.headers.get("x-sync-key") ?? "";
  if (!given || given !== expected) return Response.json({ ok: false, message: "unauthorized" }, { status: 401 });

  let ok = true, message = "", imported = 0, review = 0;
  let seen: string[] | null = null;
  try {
    const key = Deno.env.get("GOOGLE_DRIVE_API_KEY");
    if (!key) throw new Error("The Google Drive key hasn't been added to Supabase yet.");
    const state = await rpc(sb, "drive_sync_state") as { players: PlayerRow[]; done: string[] };
    const done = new Set(state.done);
    const videos = await allVideos(key);
    seen = videos.map((v) => v.id);
    const errors: string[] = [];
    videos.sort((a, b) => a.name.localeCompare(b.name, "en", { numeric: true }));
    for (const v of videos) {
      if (done.has(v.id)) continue;
      const m = matchVideo(v.name, v.folders, centralDay(v.createdTime), state.players);
      const base = { p_file_id: v.id, p_file_name: v.name, p_folder_path: v.folders.join(" / ") };
      try {
        if (m.reason) {
          await rpc(sb, "drive_video_needs_review", { ...base, p_player_id: m.player_id, p_date: m.date, p_reason: m.reason });
          review++;
        } else {
          const res = await rpc(sb, "import_drive_video", {
            ...base, p_player_id: m.player_id, p_date: m.date, p_type_name: m.type,
            p_description: stem(v.name), p_user_id: null,
          });
          if (res?.status === "imported") imported++;
        }
      } catch (e) {
        errors.push(`${v.name}: ${e instanceof Error ? e.message : e}`);
      }
    }
    if (errors.length) throw new Error(`${errors.length} video(s) failed. First: ${errors[0]}`);
  } catch (e) {
    ok = false;
    message = (e instanceof Error ? e.message : String(e)).slice(0, 500);
  }
  try {
    await rpc(sb, "drive_sync_finish", { p_ok: ok, p_message: message || null, p_imported: imported, p_seen: seen });
  } catch (e) {
    ok = false;
    message = message || String(e);
  }
  return Response.json({ ok, message, imported, review });
});
