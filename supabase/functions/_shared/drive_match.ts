// GBO -- works out which pitcher and date a Google Drive video belongs to
// (Dec 2026). Pure functions, no network or database, so they can be tested:
//   deno test supabase/functions/_shared/drive_match_test.ts
//
// Names seen in the pitcher video folder: "Curry_9/2_3.MOV",
// "Haines 8-14.MOV", "Vanlanduit 8.21.MP4", "Seitz_2-15-2026_Pitch55.mov",
// inside a folder named for the pitcher ("Ryker Curry") or for the session
// ("Curry 9/23/2025 Bullpen").

export interface PlayerRow { player_id: number; first_name: string; last_name: string; eligible: boolean }
export interface Match { player_id: number | null; date: string | null; type: string; reason: string | null }

const VIDEO_EXT = /\.(mp4|mov|m4v|avi|mkv|webm|mts|3gp)$/i;

export function stem(name: string): string {
  return name.replace(VIDEO_EXT, "").trim();
}

function words(s: string): string {
  const t = s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/['’]/g, "").toLowerCase();
  return " " + t.replace(/[^a-z]+/g, " ").trim() + " ";
}

// Words that sit in front of a last name without being a first name.
const NOT_A_NAME = new Set(["bullpen", "pen", "video", "vid", "clip", "img", "mov", "side", "front", "back", "rear",
  "open", "view", "angle", "live", "ab", "bp", "pitcher", "pitching", "pitch", "rhp", "lhp", "slow", "slowmo", "mo",
  "jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec"]);

/** True if a and b differ by one letter (added, dropped or changed). */
function oneOff(a: string, b: string): boolean {
  if (a === b || Math.abs(a.length - b.length) > 1) return false;
  let i = 0;
  while (i < a.length && i < b.length && a[i] === b[i]) i++;
  const [x, y] = [a.slice(i), b.slice(i)];
  return x.slice(1) === y.slice(1) || x.slice(1) === y || x === y.slice(1);
}

/** A folder named only for a pitcher: "Dowd, C", or a long last name with one
 * letter off ("Ungeheur" for Ungeheuer). null if it isn't one. */
function pitcherFolder(folder: string, players: PlayerRow[]): PlayerRow[] | null {
  const comma = folder.match(/^\s*([^,\d]+),\s*([A-Za-z]+)\.?\s*$/);
  if (comma) {
    const last = words(comma[1]), first = words(comma[2]).trim();
    const hit = players.filter((p) => words(p.last_name) === last && words(p.first_name).trim().startsWith(first));
    return hit.length ? hit : null;
  }
  const w = words(folder).trim();
  if (w.length < 7 || w.includes(" ") || /\d/.test(folder) || players.some((p) => words(p.last_name).trim() === w)) return null;
  const near = players.filter((p) => oneOff(words(p.last_name).trim(), w));
  return near.length === 1 ? near : null;
}

/** Everyone this text could mean. Full-name matches win. "other" is true when
 * a last name follows a first name that isn't that player's ("John Smith"
 * when the roster only has Sam Smith). */
export function playersIn(text: string, players: PlayerRow[]): { hits: PlayerRow[]; other: boolean } {
  const t = words(text);
  const full = players.filter((p) =>
    t.includes(words(`${p.first_name} ${p.last_name}`)) || t.includes(words(`${p.last_name} ${p.first_name}`)));
  if (full.length) return { hits: full, other: false };
  let other = false;
  const hits = players.filter((p) => {
    const last = words(p.last_name);
    const at = last.trim() ? t.indexOf(last) : -1;
    if (at < 0) return false;
    const before = t.slice(0, at).trim().split(" ").pop() ?? "";
    const first = words(p.first_name).trim();
    if (before && !NOT_A_NAME.has(before) && !first.startsWith(before)) { other = true; return false; }
    return true;
  });
  return { hits, other: other && !hits.length };
}

function iso(y: number, m: number, d: number): string | null {
  const dt = new Date(Date.UTC(y, m - 1, d));
  if (dt.getUTCFullYear() !== y || dt.getUTCMonth() !== m - 1 || dt.getUTCDate() !== d) return null;
  return dt.toISOString().slice(0, 10);
}

function addDays(day: string, n: number): string {
  return new Date(Date.parse(day + "T00:00:00Z") + n * 86400000).toISOString().slice(0, 10);
}

/** The one date in a name. none: nothing that looks like a date. bad: a date
 * that can't be right, or more than one possible date -- a person decides. */
export function dateIn(text: string, uploaded: string, folder = false): { date: string | null; bad: boolean } {
  const s = stem(text);
  const limit = addDays(uploaded, 1);
  const recent = addDays(uploaded, -60);
  const upYear = Number(uploaded.slice(0, 4));
  const found = new Set<string>();
  let bad = false;
  const add = (d: string | null) => { if (d && d <= limit) found.add(d); else bad = true; };
  // No year written: this year, or last year only for an upload just after New Year.
  const noYear = (m: number, d: number) => {
    const now = iso(upYear, m, d), last = iso(upYear - 1, m, d);
    if (now && now <= limit) add(now);
    else if (last && last >= recent) add(last);
    else bad = true;
  };

  const rest = s.replace(/(?<!\d)(20\d\d)[-_.\/:](\d{1,2})[-_.\/:](\d{1,2})(?!\d)/g, (_x, y, m, d) => { add(iso(+y, +m, +d)); return " "; });
  const pairs = [...rest.matchAll(/(?<!\d)(\d{1,2})([\/:.\-])(\d{1,2})(?:\2(\d{4}|\d{2})(?!\d))?(?!\d)/g)];
  if (!pairs.length && !found.size) {
    const u = rest.match(/^[^\d]*_(\d{1,2})(_)(\d{1,2})(?:_(20\d\d))?(?:_\D*\d{0,3})?$/);
    if (u) pairs.push(u as RegExpExecArray);
  }
  for (const x of pairs) {
    const m = +x[1], d = +x[3];
    if (x[4]?.length === 4) { add(iso(+x[4], m, d)); continue; }
    if (x[4]) {
      const y = 2000 + +x[4];
      if (folder) { add(iso(y, m, d)); continue; }   // folders have no clip numbers: "12/29/26" is a year
      const dated = iso(y, m, d);
      if (y === upYear || (y === upYear - 1 && dated && dated >= recent)) { add(dated); continue; }
      // "9-2-25": clip 25, or 2025? Can't tell. "9-2-10" can only be clip 10.
      if (y >= 2020 && y < upYear) { bad = true; continue; }
    }
    noYear(m, d);
  }
  if (bad || found.size > 1) return { date: null, bad: true };
  return { date: [...found][0] ?? null, bad: false };
}

/** folders: outermost first, not counting the watched folder itself. */
export function matchVideo(name: string, folders: string[], uploaded: string, players: PlayerRow[]): Match {
  const all = [...folders, stem(name)];
  const joined = all.map(words).join(" ");
  const type = /\blive\b/.test(joined) ? "Live AB" : "Standard Bullpen";
  const out: Match = { player_id: null, date: null, type, reason: null };

  // Date: the file's own name first, then the closest folder with one. They have to agree.
  const reads = [dateIn(name, uploaded), ...[...folders].reverse().map((t) => dateIn(t, uploaded, true))];
  const dates = new Set(reads.filter((r) => r.date).map((r) => r.date));
  const badDate = reads.some((r) => r.bad) || dates.size > 1;
  if (!badDate) out.date = [...dates][0] ?? null;

  // Pitcher: every name that identifies someone has to agree.
  let left: PlayerRow[] | null = null;
  let clash = false, other = false;
  for (const [i, t] of all.entries()) {
    const own = i < folders.length ? pitcherFolder(t, players) : null;
    const r = own ? { hits: own, other: false } : playersIn(t, players);
    if (r.other) other = true;
    if (!r.hits.length) continue;
    if (!left) { left = r.hits; continue; }
    const both: PlayerRow[] = left.filter((p) => r.hits.some((h) => h.player_id === p.player_id));
    if (!both.length) { clash = true; break; }
    left = both;
  }
  const one = !clash && !other && left?.length === 1 ? left[0] : null;
  if (one?.eligible) out.player_id = one.player_id;

  if (/\b(game|games|intrasquad|intersquad|scrimmage)\b/.test(joined)) out.reason = "The name says this is from a game, not a bullpen.";
  else if (clash) out.reason = "The folder and the file name point to different players.";
  else if (other) out.reason = "The first name doesn't match a player in GBO with that last name.";
  else if (!left) out.reason = "No player's name in the file or folder name.";
  else if (left.length > 1) out.reason = "More than one player has that last name.";
  else if (!one?.eligible) out.reason = "That player isn't an active pitcher in GBO.";
  else if (badDate) out.reason = "The date in the name isn't clear, or it's in the future.";
  else if (!out.date) out.reason = "No date in the file or folder name.";
  return out;
}
