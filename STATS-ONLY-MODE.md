# Stats-Only Mode

**Started:** Dec 6, 2026
**Why:** Players and coaches see only stats until the Player Development Model is complete. Development content (testing, scores, IDP, plans) stays out of their view until it's ready.
**Switch:** `stats_only.py` at the repo root. On by default. Set `GBO_STATS_ONLY=off` in Posit Connect's environment variables to bring everything back exactly as it was (no code change needed).

## Who it applies to

| Role | Stats-only? |
|---|---|
| Administrator | No, sees everything |
| Head Coach, Coach | Yes |
| Strength Coach, Athletic Trainer | Yes |
| Sports Scientist, Data Analyst | Yes |
| Video Coordinator | Yes (every role except Administrator) |
| Player | Yes |
| Guest demo, Scout login | No, they keep their own page rules |

## What changes while it's on

### Pages (nav.py, through `stats_only.STAFF_PAGES` / `PLAYER_PAGES`)
A page missing from the nav is never rendered, so this is the access gate too.

**Staff keep:** Season Stats, Pitching/Hitting Leaderboards, Roster, Player Profile, Pitcher Deep Dive, Hitter Profile, Arsenal Comparison, Team Game Report, Pitcher/Hitter Game Breakdown, Pitcher/Hitter Report, Weekly Reports, Bullpen Dashboard, Advance Scouting, Pitch Calling Cards, Scoring Chances, Running Game, Research Project, How to Read. They only keep pages their role already had, so Strength Coach / AT end up with Roster, Player Profile, How to Read.

**Players keep:** Dashboard (their Home, Dec 20 2026), My Stats, My Pitcher Deep Dive / My Hitter Profile, My Profile, My Game Breakdown, Pitcher/Hitter Report, My Weekly Report, My Bullpens, My Video, Scouting Reports (hitters), their leaderboard, How to Read.

**Hidden from everyone but Administrator:**
- Dashboard, except Head Coach and Coach (see below)
- Development: Assessments, Import Assessments, Import VALD, Athlete vs Performance, IDP, My Development, My Assessments, Exit Reports, Player Types, Staff Compensation
- Schedule / training: Team Schedule, Player Assignments, Training Routines, My Schedule
- Sports science: Arm Care & Availability, Throwing Workload, Recovery Board
- Data entry / imports: Player setup, Import Rapsodo, Bullpen Tracking, Game Tracking, Import SmartPark, Data Health, Charter Training, Video Import, Video Timing Review, Opponent Teams
- Admin: Staff Assignments (Head Coach)

### Sidebar and landing page
- Sidebars are short (Dec 29 2026, Ryker); every other page a role can open is in the collapsed More tools group. Other staff (`stats_only.STAFF_SIDEBAR` / `DEFAULT_STAFF_SIDEBAR`) land on Season Stats; Strength Coach and Athletic Trainer land on Roster.
- Head Coach and Coach: Home (Coach Dashboard) first, and they land on it. Pitching and hitting coaches get their own lists (`PITCHING_COACH_SIDEBAR`, `HITTING_COACH_SIDEBAR`); Head Coach uses `HEAD_COACH_SIDEBAR`. The Coach Dashboard is stats only: next game + opponent's 2026 D2 line, team snapshot with D2 plus stats, who's hot / cold (Dec 17, 2026).
- Player sidebar: Home / My Stats / Games / Scouting / Leaderboards (`stats_only.PLAYER_SIDEBAR`). Lands on Home, the player dashboard (Dec 20 2026): last outing or last game, season line with D2 percentiles and last-5 trend, next game with scouting report status, recent bullpens or BP, video and weekly report. Two-way players get a Pitching / Hitting toggle.

### Inside pages
| Page | Change |
|---|---|
| Player Profile | Tabs kept: Overview (recent games only), Pitching, Hitting, Video, College Career, Career Development. Removed: hero card + Status / Last assessed / Movement flag tiles, Development priorities, Assessments, Mobility, VALD Testing, Development, Recovery, Compensation tabs, Add goal / Log assessment buttons. "Go to" buttons only show pages the role can open (already worked that way). |
| Roster | Only #, Player, Pos, B/T, Class, Status. Removed: Flag, Body/Power/Str/Speed/Arm dots, Last test, Flag + Sort filters, flag hover reason, "priority flags" count, "Add or edit player" button. Sorted by name. |
| Research Project | Study overview + data-collection counts only. Removed: Data checklist, Analysis, Inflection points, dataset CSV download, Reload button (no testing numbers). |
| Weekly Report | Goals section removed (in the app only). |
| How to Read | Only guide sections for pages the role can open. |

### Not changed (known gaps)
- Monday weekly report emails (`scripts/send_weekly_reports.py`) still include the goals section.
- Strength Coach / AT were not given stats pages they never had.

## Eventually (when the Player Development Model is complete)

1. **Turn it off:** set `GBO_STATS_ONLY=off` on Posit Connect and redeploy. Every page, tab, column and section above comes back, with two changes locked in Dec 29 2026: sidebars stay short and tailored by coach type (lists in `nav.py`: the stats-only lists plus development pages, the rest in More tools), and Player setup is Administrator only.
2. **Dashboard redesign:** the coach Dashboard is done (Dec 17, 2026: `analytics/coach_dashboard.py`, `shiny_app/coach_dashboard_display.py`). Administrator has its own Admin dashboard (Dec 20, 2026: deployed version, data freshness, data quality queue; it isn't affected by stats-only mode). The Sports Scientist dashboard is built (Dec 20, 2026: testing coverage, decline watch, readiness and workload, research data status; `analytics/sports_science_dashboard.py`, `shiny_app/sports_science_dashboard_display.py`). Sports Scientists see it once the mode is off, and Admin can preview it now from the View picker. The player Dashboard is built (Dec 20, 2026: `analytics/player_dashboard.py`, `shiny_app/player_dashboard_display.py`). With the mode off, the old development sections (Today box, testing rings, Movement Flag, today's schedule) show under the stats. Still to decide: the other staff roles' dashboards.
3. **Bring back development content as the model lands:** Player Profile goes back to development first (hero card, Assessments / Mobility / VALD / Development tabs), and Roster gets its flag and test columns back. Overall scores (Power Score, Rotational score, etc.) are planned to return once they're tuned outside GBO first.
4. **Decide before turning off:** whether Strength Coach / AT should get stats pages; whether weekly report emails should match the app.
5. **When it's no longer needed:** delete `stats_only.py` and the `stats_only` checks in `nav.py`, `modules/player_profile.py`, `modules/roster.py`, `modules/research_project.py`, `modules/weekly_report.py` and `modules/how_to_read.py` (search the repo for `stats_only`).

## Change log
- **Dec 6, 2026:** Stats-only mode added (this file).
- **Dec 17, 2026:** Head Coach and Coach get the new Coach Dashboard and land on it.
- **Dec 29, 2026:** Short, tailored sidebars in both modes. Player data editing and Player setup are Administrator only.
- **Dec 20, 2026:** Admin dashboard and Sports Scientist dashboard (preview-only for Admin until the mode is off). Player dashboard; players land on it in both modes.
