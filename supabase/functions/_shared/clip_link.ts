// Checks a link made by services/drive_clip_links.py.
export async function validLink(secret: string, id: string, exp: string, sig: string, now: number): Promise<boolean> {
  if (!secret || !/^[\w-]{10,100}$/.test(id) || !/^\d{1,12}$/.test(exp) || !/^[0-9a-f]{64}$/.test(sig) || Number(exp) < now) return false;
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["verify"]);
  const bytes = Uint8Array.from(sig.match(/../g)!, (h) => parseInt(h, 16));
  return await crypto.subtle.verify("HMAC", key, bytes, enc.encode(`drive-clip:${id}:${exp}`));
}
