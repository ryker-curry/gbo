import { dateIn, matchVideo } from "./drive_match.ts";

const P = [
  { player_id: 1, first_name: "Ryker", last_name: "Curry", eligible: true },
  { player_id: 2, first_name: "Landon", last_name: "Haines", eligible: true },
  { player_id: 3, first_name: "Joe", last_name: "Smith", eligible: true },
  { player_id: 4, first_name: "Sam", last_name: "Smith", eligible: true },
  { player_id: 5, first_name: "Pat", last_name: "O'Neill", eligible: true },
  { player_id: 6, first_name: "Al", last_name: "Hitter", eligible: false },
];
function eq(a: unknown, b: unknown) {
  if (JSON.stringify(a) !== JSON.stringify(b)) throw new Error(`got ${JSON.stringify(a)}, wanted ${JSON.stringify(b)}`);
}
const m = (n: string, f: string[], up = "2026-09-03") => {
  const r = matchVideo(n, f, up, P);
  return [r.player_id, r.date, r.reason === null];
};

Deno.test("dates", () => {
  eq(dateIn("Curry_9/2_3.MOV", "2026-09-03").date, "2026-09-02");
  eq(dateIn("Curry_9:2_3.MOV", "2026-09-03").date, "2026-09-02");
  eq(dateIn("Curry_9_2_3.MOV", "2026-09-03").date, "2026-09-02");
  eq(dateIn("Haines 8-14.MOV", "2026-08-16").date, "2026-08-14");
  eq(dateIn("Vanlanduit 8.21.MP4", "2026-09-10").date, "2026-08-21");
  eq(dateIn("Seitz_2-15-2026_Pitch55.mov", "2026-02-23").date, "2026-02-15");
  eq(dateIn("Curry 9-2-26.mov", "2026-09-03").date, "2026-09-02");
  eq(dateIn("Curry 9-2-10.mov", "2026-09-03").date, "2026-09-02");
  eq(dateIn("Curry 2026-09-02.mov", "2026-09-03").date, "2026-09-02");
  eq(dateIn("Curry 12/30.mov", "2027-01-02").date, "2026-12-30");
  eq(dateIn("Curry 9/2/2027.mov", "2026-09-03").date, null);
  eq(dateIn("Curry 13/40.mov", "2026-09-03").date, null);
  eq(dateIn("IMG_1234.MOV", "2026-09-03").date, null);
});
Deno.test("unclear dates go to a person", () => {
  for (const n of ["Curry 9/5_1.MOV", "Curry 9-2-25.MOV", "Curry 2-1 count 9-2.MOV", "Curry 9/2/2027.MOV", "Curry 12/30.MOV"]) {
    eq(dateIn(n, "2026-09-03"), { date: null, bad: true });
  }
  eq(m("Curry 9/2/2027.MOV", ["Curry 8-1"]), [1, null, false]);
  eq(m("Curry 9-1.MOV", ["Curry 9/2/2026 Bullpen"]), [1, null, false]);
});
Deno.test("team Drive folders", () => {
  const T = [["Cross", "Dowd"], ["Destyn", "Dowd"], ["Kolt", "Ungeheuer"], ["Ryker", "Curry"], ["Hunter", "Jones"], ["Mitchell", "Johnson"]]
    .map(([f, l], i) => ({ player_id: i + 1, first_name: f, last_name: l, eligible: true }));
  const r = (f: string[], n = "IMG_6705.MOV", up = "2026-12-29") => { const x = matchVideo(n, f, up, T); return [x.player_id, x.date, x.reason === null]; };
  eq(r(["Curry", "Bullpen_12/26/2026"]), [4, "2026-12-26", true]);
  eq(r(["Curry", "SB_12/29/26"]), [4, "2026-12-29", true]);
  eq(r(["Curry", "SB_12/29/26"], "IMG_1.MOV", "2027-04-01"), [4, "2026-12-29", true]);
  eq(r(["Dowd, C", "Bullpen 12/1/2026"]), [1, "2026-12-01", true]);
  eq(r(["Dowd, D", "Bullpen 12/1/2026"]), [2, "2026-12-01", true]);
  eq(r(["Dowd, X", "Bullpen 12/1/2026"]), [null, "2026-12-01", false]);
  eq(r(["Dowd, C"], "Dowd 12-1.MOV"), [1, "2026-12-01", true]);
  eq(r(["Ungeheur", "Bullpen 12/1/2026"]), [3, "2026-12-01", true]);
  eq(r(["Curry"]), [4, null, false]);
  eq(r(["Curry", "Intersquad 12/1/2026"])[2], false);
});
Deno.test("not our pitcher", () => {
  eq(m("Curry 9-1.MOV", ["John Curry"]), [null, "2026-09-01", false]);
  eq(m("Hitter 9-1.MOV", ["Al Hitter"]), [null, "2026-09-01", false]);
  eq(m("R Curry 9-1.MOV", []), [1, "2026-09-01", true]);
  eq(m("Bullpen Curry 9-1.MOV", []), [1, "2026-09-01", true]);
});
Deno.test("pitcher and date", () => {
  eq(m("Curry_9/2_3.MOV", ["Ryker Curry"]), [1, "2026-09-02", true]);
  eq(m("Haines 8-14.MOV", ["Landon Haines"]), [2, "2026-08-14", true]);
  eq(m("IMG_1.MOV", ["Curry 9/1/2026 Bullpen"]), [1, "2026-09-01", true]);
  eq(m("Smith 9-1.MOV", ["Sam Smith"]), [4, "2026-09-01", true]);
  eq(m("Smith 9-1.MOV", []), [null, "2026-09-01", false]);
  eq(m("Curry 9-1.MOV", ["Landon Haines"]), [null, "2026-09-01", false]);
  eq(m("ONeill 9-1.MOV", []), [5, "2026-09-01", true]);
  eq(m("IMG_1.MOV", ["Ryker Curry"]), [1, null, false]);
  eq(m("Curry 9-1 game.MOV", []), [1, "2026-09-01", false]);
  eq(matchVideo("Curry live AB 9-1.mov", [], "2026-09-03", P).type, "Live AB");
});
