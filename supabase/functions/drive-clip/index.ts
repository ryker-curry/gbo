// GBO -- drive-clip Edge Function (Dec 2026).
//
// Hands one Drive video to the browser for the tunnel overlay on the bullpen
// pages. Google's embedded player can't be stacked or stepped, so the overlay
// needs the video itself. Streams straight through: nothing is stored.
//
// GET ?id=<Drive file id>&exp=<unix seconds>&sig=<hex HMAC-SHA256>
// GBO signs links (services/drive_clip_links.py) with the Vault secret
// drive_sync_key, only for clips the signed-in user can already see.
// Deployed with verify_jwt = false; the signature is the auth.
// Uses the same GOOGLE_DRIVE_API_KEY secret as drive-video-sync.

import { createClient } from "npm:@supabase/supabase-js@2.45.4";
import { validLink } from "../_shared/clip_link.ts";

const MAX_BYTES = 150 * 1024 * 1024;
const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Expose-Headers": "Content-Length",
};
const no = (status: number, message: string) => Response.json({ message }, { status, headers: CORS });

let secret = "";
async function signingKey(): Promise<string> {
  if (!secret) {
    const sb = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, { auth: { persistSession: false } });
    const { data, error } = await sb.rpc("drive_sync_key");
    if (error) throw new Error(error.message);
    secret = data ?? "";
  }
  return secret;
}

Deno.serve(async (req: Request) => {
  if (req.method === "OPTIONS") return new Response(null, { headers: CORS });
  if (req.method !== "GET") return no(405, "GET only");
  const q = new URL(req.url).searchParams;
  const id = q.get("id") ?? "";
  try {
    if (!await validLink(await signingKey(), id, q.get("exp") ?? "", q.get("sig") ?? "", Date.now() / 1000)) {
      return no(403, "This link has expired. Reload the page.");
    }
    const key = Deno.env.get("GOOGLE_DRIVE_API_KEY");
    if (!key) return no(500, "The Google Drive key hasn't been added to Supabase yet.");
    const res = await fetch(`https://www.googleapis.com/drive/v3/files/${id}?alt=media&supportsAllDrives=true`, { headers: { "X-Goog-Api-Key": key }, signal: req.signal });
    const type = res.headers.get("content-type") ?? "";
    if (!res.ok || !type.startsWith("video/")) {
      await res.body?.cancel();
      if (res.ok) return no(502, "That file isn't a video.");
      return no(502, res.status === 404 ? "This video isn't shared as \"Anyone with the link\" in Drive. Ask a coach to fix it." : `Google Drive said no (${res.status}).`);
    }
    const size = res.headers.get("content-length");
    if (Number(size) > MAX_BYTES) {
      await res.body?.cancel();
      return no(413, "This video is too long for the overlay. Use a clip of one pitch.");
    }
    return new Response(res.body, {
      headers: { ...CORS, "Content-Type": type, "Cache-Control": "private, max-age=86400", ...(size ? { "Content-Length": size } : {}) },
    });
  } catch (e) {
    console.error(e);
    return no(500, "Couldn't get that video. Try again.");
  }
});
