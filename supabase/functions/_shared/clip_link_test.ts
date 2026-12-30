import { validLink } from "./clip_link.ts";
// Same example as tests/test_drive_clip_links.py, so the two sides can't drift apart.
const ID = "1asLXod3vIC9anHl5spc3Tt801eQR71AL", EXP = "1800000000";
const SIG = "7dd1c24849acf43f6b673e234674d76c7d759001ecedb14e04f1afeb86ae151f";
Deno.test("signed link", async () => {
  const ok = (id = ID, exp = EXP, sig = SIG, now = 1799999999, key = "test-key") => validLink(key, id, exp, sig, now);
  if (!await ok()) throw new Error("good link refused");
  for (const bad of [ok("1otherfileid00000"), ok(ID, "1800000001"), ok(ID, EXP, "0".repeat(64)), ok(ID, EXP, SIG, 1800000001), ok(ID, EXP, SIG, 1799999999, ""), ok(ID, EXP, "")]) {
    if (await bad) throw new Error("bad link accepted");
  }
});
