---
name: runi-learning-desk
description: Sets up "My Moodle" (formerly "שולחן הלמידה") for a Reichman University (RUNI) student - a personal study site that collects Moodle announcements, deadlines, grades and course files twice a day, shows the course presentations, and summarizes a Panopto lecture recording when the student asks for it on the site. Works without a browser sign-in, through the Moodle app key. Use when the student asks to install, set up, update or rebuild their learning desk, or to renew their Moodle key.
---

**Which part to follow:** a new install - steps 1 to 9. "תעדכן את My Moodle" (or the old name, "תעדכן את שולחן הלמידה"), or the site says there is an update - the section "Updating". A new Moodle key - step 2.3 only. "חיברתי את היומן" (a calendar connected after the install) - the section "Connecting the calendar later". Summaries that do not arrive - "If something fails".

**If this skill is not installed yet** (the student pasted a GitHub link): run `mkdir -p ~/.runi-desk && T=$(mktemp -d) && curl -fsSL https://codeload.github.com/<owner>/<repo>/tar.gz/refs/heads/main | tar -xz -C "$T" --strip-components 1 && rm -rf ~/.claude/skills/runi-learning-desk && mkdir -p ~/.claude/skills && cp -R "$T" ~/.claude/skills/runi-learning-desk`, with owner/repo taken from the link, then read `~/.claude/skills/runi-learning-desk/SKILL.md` and follow it. Below, "this skill's folder" is `~/.claude/skills/runi-learning-desk`.

# My Moodle - setup for a Reichman student

This skill builds a personal study site for one Reichman student, plus one scheduled task that keeps it filled:

- **The site**: a published artifact with a database (courses, tasks, deadlines, announcements, summaries, flashcards, grades). Its files are in `site/` next to this SKILL.md: a Tel Aviv minimalist design with a full-width beach banner, illustrated summary tiles, painted course covers, a day timeline and a Google Calendar week.
- **The bot**: one scheduled task, twice a day (07:42, 19:42), running on the student's own computer. It reads Moodle through the Moodle app key (no browser, no sign-in), lists recent Panopto recordings and summarizes only the ones the student asked for on the site, and uploads the course files (as PDF) so they open from the site. Prompt template: `prompts/bot.md`.
- **Helpers** in `bin/`, installed to `~/.runi-desk/`: `moodle.sh` (read-only Moodle API), `moodle-file.sh` (file downloads), `panopto.py` (read-only Panopto: recordings and transcripts), `moodle-sync.py` and `pdftext.py` (the "Ask Moodle" library), `moodle-files.py` and `to-pdf.ps1` (course files and presentations), `moodle-grades.py` (the grade of every item), `desk-update.sh` (updates).

Every student gets their own site, their own key and their own data. Nothing is shared between students.

Talk to the student in Hebrew, short and plain. Do the work yourself; ask only what you cannot find.

## Hard rules

- Never type a username or password anywhere, and never ask for one.
- Never read, print, copy or send the files `~/.runi-desk/moodle-token` or `~/.runi-desk/panopto-cookies.txt`. Only the helper scripts use them.
- Never change anything in Moodle or Panopto (no submissions, no posts). Read only.
- Never write to the student's Google Calendar.
- Never copy another student's data. Every site starts empty.

## Step 1 - Explain and check requirements

Tell the student in 3-4 lines what they are getting. Then check:

0. **Mac or Windows.** Run `uname -s`. `Darwin` is a Mac: `PY` = `/usr/bin/python3`, the Python command used everywhere below. `MINGW...` or `MSYS...` is Windows: follow **W1** in the "Windows" section at the end, which sets `PY`. Windows support is new; if a step fails there, tell the student plainly and fix it with them.
1. **The Claude desktop app** is open on their computer (Bash and the scheduled-tasks tools must be available). Without it, tell them to open this chat in the desktop app and stop.
2. **Artifact** and **ArtifactData** tools exist (load ArtifactData with ToolSearch).
3. **Scheduled tasks**: `mcp__scheduled-tasks__create_scheduled_task` is available (load with ToolSearch). Without it the site can be built but nothing will update; say so and ask whether to continue.
4. **Google Calendar** connector: optional. If connected, the timetable comes from it automatically. If it is not connected, tell them how in one line (Claude app settings → Connectors → Google Calendar → Connect, with the Google account that has their Reichman timetable) and ask whether to wait for it or continue without it.
5. Tell them plainly: the bot runs only while the computer is on and the Claude app is open; summaries use part of their plan's usage, which is why they are made only on request and capped (5 a day). The course files are also saved on their computer, in `Documents/MyMoodle/`.

## Step 2 - Install the helpers and the Moodle key

1. Copy everything in `bin/` (`moodle.sh`, `moodle-file.sh`, `panopto.py`, `moodle-sync.py`, `moodle-files.py`, `moodle-grades.py`, `to-pdf.ps1`, `pdftext.py`, `desk-update.sh`) to `~/.runi-desk/` (create it with mode 700; scripts mode 700). Copy this skill's `REPO` file to `~/.runi-desk/repo` and its `VERSION` file to `~/.runi-desk/version`. On Windows, also **W2**.
2. Write the current Moodle address to `~/.runi-desk/moodle-base`, without a trailing slash: `https://moodle.runi.ac.il/<year>` (the academic year in Moodle's path, e.g. `2027`). If unsure, ask the student which year their Moodle shows in the address bar.
3. The Moodle app key. The student does this themselves; you never see the key. Tell them, in Hebrew:
   1. Open in Chrome or Edge (sign in to Moodle if asked; if Chrome asks to open an app, cancel):
      `<MOODLE_BASE>/admin/tool/mobile/launch.php?service=moodle_mobile_app&passport=58213907&urlscheme=moodlemobile&confirmed=1`
   2. Right-click the link "לחצו כאן לפתיחת היישומון" (on newer Moodle: "הקליקו כאן אם יישומון Moodle Mobile לא מופעל באופן אוטומטי") and choose "העתקת כתובת הקישור". A normal click does nothing; that is expected.
   3. On a Mac, give this as one `bash` block (it has a Run button) and ask them to run it. On Windows, do **W3** instead.
      ```
      pbpaste | sed -n 's|.*token=||p' | base64 -D | awk -F':::' '{print $2}' > ~/.runi-desk/moodle-token && chmod 600 ~/.runi-desk/moodle-token && wc -c < ~/.runi-desk/moodle-token
      ```
      It prints **33** when the key was saved. 0 or 1 means the copy in step 2 did not work; repeat steps 2-3.
4. Check: `~/.runi-desk/moodle.sh core_webservice_get_site_info`. Keep `userid` as `MOODLE_USER_ID` and the first name for greetings. An `errorcode` means the key is wrong; repeat step 3.

The same three steps renew the key later, when the site says "צריך מפתח חדש למודל".

## Step 3 - Courses

1. `~/.runi-desk/moodle.sh core_enrol_get_users_courses userid=<MOODLE_USER_ID>`. The 7-digit course number is usually in `idnumber`, `shortname` or `fullname`; keep it as `code`.
2. Show the student the current-semester courses and ask in one message:
   - which courses to include (default: all current ones);
   - which are not regular lecture courses (seminar, workshop, program) - those get kind `general`;
   - their first name, year and degree, as they want them written on the site (e.g. "שנה ב׳ · פסיכולוגיה ומנהל עסקים");
   - whether they have a fixed daily break they do not study in (e.g. "13:00-13:45"), or none.
3. Courses to skip entirely go into `SKIP_COURSES` as one sentence: ` דלג על קורס "<name>" (<code>).` (leading space), or ` אין.` if none.

## Step 4 - Panopto and study groups

1. `<PY> -I ~/.runi-desk/panopto.py find` - finds this year's Panopto activity in their courses and remembers it. Then `login`, then `sessions 100`.
2. Group the recordings by folder; match folders to courses by course number or catalog number in the folder name.
3. Where one course has several lecturers or tutorial groups (different folders, or different names/days in the recording titles), show the options and ask which lecture and which tutorial are theirs.
4. Write `GROUP_RULES` as bullet lines, three spaces of indent, one per course that needed a choice, e.g.:
   `   - סטטיסטיקה רב-משתנית (2701533): ההרצאות של ד"ר X (שלישי 08:00), והתרגול של Y (רביעי 08:00). התעלם מהקלטות של קבוצות אחרות.`
   If no course needed a choice: `   - (אין קורסים עם כמה קבוצות)`.
   If `find` fails, the student may simply have no recordings yet; continue - there is nothing to summarize until it works.

## Step 5 - Weekly timetable

Each course needs `lessons` (weekly meetings) for "My day", "next meeting" and review-task dates.

- If Google Calendar is connected: `list_calendars`, find the Reichman timetable (often imported, named like "יומן אישי מתחנת המידע"), read 14 days, build `lessons`, keep its id as `TIMETABLE_CALENDAR_ID`. If there are two calendars with the same name and the same events, use one and ignore the other.
- Otherwise ask them to paste their timetable or send a screenshot from תחנת המידע, build `lessons` from it, and delete every `[[IF_CALENDAR]]...[[/IF_CALENDAR]]` block from the bot prompt.

Each lesson: `{day: 0-6 (0 = Sunday), start: "HH:MM", end: "HH:MM", type: "הרצאה" | "תרגול · <name>", room: "<room or empty>"}`.

## Step 6 - Publish the site

1. Copy the `site/` folder from this skill into the working directory.
2. Publish with the Artifact tool: `file_path` = the copied `index.html`, `root` = the copied site folder, `files` = every other file in it mapped to the same relative path (`dist/...`, `img/...`; the sources are in `src/` and are not published). `icon`: `book`. `title`: `My Moodle`.
   `capabilities`: `{"db": {}, "sample": {}, "assets": {}, "downloads": true}`, and add `"mcp": {"servers": [{"server": "Google Calendar", "tools": ["list_events"]}]}` only if that connector is connected.
3. Keep the artifact URL as `ARTIFACT_URL`.

## Step 7 - Seed the database

One `ArtifactData` batch to `ARTIFACT_URL`:

- `courses/m<moodleId>` for each course:
  `{name, short, slug, code, moodleId, color, kind: "course" | "general", order, lessons, lecturers: [], topics: [], enrichment: false, links: {moodle: "<MOODLE_BASE>/course/view.php?id=<moodleId>"}}`
  - `short`: a short Hebrew name (2-3 words). `slug`: short Latin id (`stats`, `macro`, `socpsy`, `bio`, `orgmgmt`...). Course covers are picked by subject from the slug and name (statistics, biology/brain, psychology, economics, management); other courses get a line drawing.
  - `color`: a different one each, from `#2f5bd3 #0f8f9e #e0611a #c2417f #7d4fd6 #b07a12 #3f8a2a #d23c6e #1f8f5f #5a6acf`.
- `system/status`: `{ok: true, needsLogin: false, lastRun: <now minus 14 days, in ms>, message: "ההתקנה הושלמה. הבוט אוסף את השבועיים האחרונים."}`
- `system/quota`: `{date: "", count: 0}`
- `system/config`: `{semesterLabel: "<e.g. סמסטר א׳ תשפ״ז>", generalLabel: "כללי", moodleUrl: "<MOODLE_BASE>/my/", studentName: "<first name>", degreeLabel: "<year · degree, or empty>", lunchBreak: "<HH:MM-HH:MM or empty>", timetableCalendarId: "<id or empty>"}`

## Step 8 - Create the bot

Fill `prompts/bot.md` by replacing every `{{NAME}}`:
`PY` (from step 1), `STUDENT_NAME, STUDENT_DESC (e.g. "סטודנט/ית שנה ב׳ ברייכמן, פסיכולוגיה ומנהל עסקים"), ARTIFACT_URL, MOODLE_USER_ID, TIMETABLE_CALENDAR_ID, GROUP_RULES, SKIP_COURSES, DAILY_MAX (5)`.
Remove the `[[IF_CALENDAR]]` / `[[/IF_CALENDAR]]` marker lines (keeping or deleting the blocks as decided in step 5). Check that no `{{` or `[[` is left.

Save the values for later updates in `~/.runi-desk/settings.json` (mode 600): `{"STUDENT_NAME": ..., "STUDENT_DESC": ..., "ARTIFACT_URL": ..., "MOODLE_USER_ID": ..., "TIMETABLE_CALENDAR_ID": "<id or empty>", "GROUP_RULES": ..., "SKIP_COURSES": ..., "DAILY_MAX": "5", "PY": "<PY>", "CALENDAR": true|false, "TASK_ID": "runi-desk"}`. It holds no key or password.

Before creating it, tell the student in 2-3 lines what the bot does (twice a day it reads Moodle and the list of Panopto recordings, summarizes only recordings they asked for, uploads course files to their own site and keeps copies in `Documents/MyMoodle/`; it never submits or changes anything in Moodle) and ask for an explicit yes. Create it only after the yes; the app may refuse to create it without one. Create it with `mcp__scheduled-tasks__create_scheduled_task`: taskId `runi-desk`, title `My Moodle: בוט Moodle (בוקר וערב)`, cron `42 7,19 * * *` (local time), the filled prompt.

## Step 8b - Ask Moodle

"שאל את המודל" answers from a library of everything on Moodle. `moodle-sync.py` collects it, the bot stores it in the `library` collection (bot step 5ב), and the site searches it. The files are packed text: never read them, only run and store.

1. **Syllabi (optional, once per semester).** Official syllabi are on an open site, `https://syllabus.runi.ac.il/pdf/renderdocument?SectionIDC=<number>`, but the number appears only as a link on each Moodle course page. Ask the student whether to do this now. If yes: open `<MOODLE_BASE>/course/view.php?id=<moodleId>` in the built-in browser, make sure the pane is displayed, and ask them to sign in themselves. Never type credentials. Then, on the Moodle page, read the links whose address contains `SectionIDC` for each course (the course pages can be fetched from the page itself, same origin, read only). When a course has several numbers, the syllabi are for different groups: download each, and keep the one whose lecturer or tutor is the student's. Write `~/.runi-desk/syllabus-links.json` (mode 600): `{"<moodleId>": ["<SectionIDC>"], ...}`. Do not guess or try numbers that were not on the student's own course pages. Without this step everything else still works.
2. **Own files (optional).** Anything the student puts in `~/.runi-desk/syllabi/<moodleId>/` (PDF, Word, text) is included too. Offer a friendlier folder of their choice with one subfolder per course, linked from there.
3. **First collection.** Run `<PY> -I ~/.runi-desk/moodle-sync.py <all moodleIds>` (several minutes, timeout 10 minutes), then store every id in `changed` as in bot step 5ב: `set` `library/<id>` from `~/.runi-desk/library/shards/<id>.json`, up to 4 per batch, and when all succeeded run `<PY> -I ~/.runi-desk/moodle-sync.py --done`. A notice about base64 strings is expected; the text is compressed on purpose. On Windows see **W4**.
4. Tell the student that each question uses their own plan's usage, and that the first one asks them to allow the site to ask Claude.

## Step 8c - First full upload of the course files (optional)

The bot uploads up to 30 files a run, so a full semester takes about a week. To do it at once, ask the student first (it takes a while and uses their plan), then repeat in this session:

1. `<PY> -I ~/.runi-desk/moodle-files.py --stage "<scratchpad>/upload" --max-new 30 --time 600 <all moodleIds>` (timeout 10 minutes).
2. Store the result and run `--done` exactly as in bot step 5ג.
3. Repeat until `upload`, `metaOnly`, `update` and `removed` are empty and `remaining` is 0, or until two rounds in a row store nothing (tell the student what `errors` says). Then delete `<scratchpad>/upload`.

Do not run it while the scheduled bot is running.

## Step 9 - First run and handover

1. Run it once now (`mcp__scheduled-tasks__run_scheduled_task`), so the site fills today. If that call is refused, ask the student to open "Scheduled" in the Claude app's sidebar, pick "My Moodle", and press "Run now". On the first run Claude may ask to allow the helper scripts; tell the student to choose "אפשר תמיד" so later runs go on their own.
2. Tell the student, briefly:
   - the site link (the publish card already shows it);
   - to get a lecture summary, ask for it on the site next to the recording; the next bot run writes it;
   - when the site says "צריך מפתח חדש למודל", ask Claude to renew the key (step 2.3);
   - the bot runs only while the computer is on and the Claude app is open.

## Updating

When the student asks to update, or the site shows "יש גרסה חדשה":

1. `~/.runi-desk/desk-update.sh check`. If `update=no`, say the desk is up to date and stop. If `~/.runi-desk/settings.json` or `~/.runi-desk/repo` is missing (an install from before updates existed), rebuild them: the repo from this skill's `REPO` file; the settings from the scheduled task's current prompt (`list_scheduled_tasks`) and the artifact URL in it.
2. `~/.runi-desk/desk-update.sh fetch` prints the folder of the new version (`NEW`). Tell the student in 2-3 lines what changed, from the newest entries in `NEW/CHANGELOG.md`.
3. Copy `NEW/bin/*` to `~/.runi-desk/` (mode 700), and replace `~/.claude/skills/runi-learning-desk` with a copy of `NEW`.
4. The site: first read the live site's declaration (`read_declaration`) and call `declare_capabilities` once with the existing capabilities plus `assets: {}` and `downloads: true`, BEFORE publishing the new code. Then list the artifact's published files (`Artifact` action `list`, scope `files`, url = `ARTIFACT_URL`), then publish `NEW/site/index.html` to the same `url`, with `root` = `NEW/site` and `files` = every other file in `NEW/site`. Omit `icon` and `capabilities`, so the site keeps them; the student's data stays in its database. Files that exist on the site but not in `NEW/site` are mapped to `null`.
5. The bot: fill `NEW/prompts/bot.md` from `settings.json` as in step 8 (if `settings.json` has no `PY`, it is a Mac install from before 1.3.0: use `/usr/bin/python3` and add it; on Windows, if `PY` lacks `-X utf8`, add it, e.g. `python -X utf8`) (with the calendar blocks kept or removed by `CALENDAR`), check that no `{{` or `[[` is left, and update the task `TASK_ID` with `mcp__scheduled-tasks__update_scheduled_task` (prompt only; keep the schedule).
6. If `NEW/CHANGELOG.md` lists extra steps for this version under "בעדכון", do them.
7. Copy `NEW/VERSION` to `~/.runi-desk/version`, set `updateAvailable: null` in `system/status`, delete `~/.runi-desk/update`, and tell the student it is done.

## Connecting the calendar later

When the student connected Google Calendar after the install ("חיברתי את היומן"):

1. Check the connector works (`list_calendars`). If not, tell them again how to connect it and stop.
2. Find the timetable as in step 5 and keep its id as `TIMETABLE_CALENDAR_ID`. Rebuild `lessons` for each course from 14 days of events and `update` each `courses/m<moodleId>` with them. Set `timetableCalendarId` in `system/config`.
3. The site: list its published files and republish the installed skill's `site/` to `ARTIFACT_URL` as in Updating step 4, this time with `capabilities` `{"db": {}, "sample": {}, "assets": {}, "downloads": true, "mcp": {"servers": [{"server": "Google Calendar", "tools": ["list_events"]}]}}`.
4. The bot: in `~/.runi-desk/settings.json` set `CALENDAR` to true and `TIMETABLE_CALENDAR_ID`, refill `prompts/bot.md` as in step 8 (keeping the calendar blocks) and update the task with `mcp__scheduled-tasks__update_scheduled_task` (prompt only).
5. Tell the student the timetable now comes from their calendar.

## Windows

Only on Windows (`uname -s` gave `MINGW...` or `MSYS...`). The Bash tool is Git Bash.

- **W1. Bash and Python.** If Bash is missing, ask them to install Git for Windows (`winget install -e --id Git.Git`) and restart the Claude app. Then try `python --version`, then `py -3 --version`; use the first that prints Python 3.8 or newer and set `PY` = `python -X utf8` or `py -3 -X utf8` (Hebrew output needs UTF-8). If neither works, or a Microsoft Store window opens, ask them to run `winget install -e --id Python.Python.3.12`, restart the Claude app, and check again.
- **W2. Folder permissions.** `chmod` does nothing on Windows. After creating `~/.runi-desk`, run `MSYS_NO_PATHCONV=1 icacls "$USERPROFILE\.runi-desk" /inheritance:r /grant:r "$USERNAME:(OI)(CI)F"`, so only the student's own account can read it. If it fails, go on: the folder is inside their user profile, which other users of the computer cannot read by default.
- **W3. Saving the Moodle key.** The Run button opens PowerShell, not Git Bash, so do not give them a command. After they say the link is copied, run this yourself with the Bash tool. It reads the clipboard, saves the key and prints only its length; never print or read the key itself:
  ```
  cat /dev/clipboard | sed -n 's|.*token=||p' | tr -d '\r\n' | base64 -d | awk -F':::' '{print $2}' > ~/.runi-desk/moodle-token && wc -c < ~/.runi-desk/moodle-token
  ```
  **33** means saved. 0 or 1 means the copy did not work; ask them to copy the link again.
- **W4. Files for "Ask Moodle".** PDFs are read by `pdftext.py` only, and Word, OpenDocument and RTF files by built-in readers. Old binary Word files (`.doc`) are skipped. The first `moodle-sync.py` run on Windows is new; if it fails, tell the student and continue without the library.
- **W5. Presentations.** `moodle-files.py` makes the PDFs with the installed Microsoft PowerPoint and Word (through `to-pdf.ps1`). Without Office (and on a Mac), PDF files still open from the site, and presentations and Word files are listed with a link to Moodle only.

## If something fails

- **`moodle.sh` returns `invalidtoken`**: the key expired or was copied wrong; redo step 2.3.
- **Wrong year / `invalidrecord`**: `~/.runi-desk/moodle-base` points to last year's Moodle; fix the year.
- **`panopto.py find` finds nothing**: no Panopto activity yet in their courses. Keep everything else; summaries can be turned on later after `find` works.
- **A recording has no transcript**: the request stays open and the bot tries again on the next run.
- **A requested summary does not arrive**: check the request in the `requests` collection (its `status` and `note`), then run `<PY> -I ~/.runi-desk/panopto.py login` and `sessions 100`. If login fails, run `find` (step 4). If there are recordings, check the course's folder matches by course number and the student's group in `GROUP_RULES`, and that `system/quota` has not reached the daily cap. Fix what is wrong, then run the bot once.
- **Another university**: stop and say this version supports Reichman only.
