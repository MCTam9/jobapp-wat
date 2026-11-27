# SETUP — getting your job-search assistant running

This project is a **personal job-search assistant**. You talk to it in plain
English ("find me marketing jobs in Manchester", "apply to the second one"), and
it does the heavy lifting: searching job boards, keeping a tidy spreadsheet of
every job, rewriting your CV to fit each role, and even filling in the application
forms for you. **It never submits anything on its own — you always read it over and
click Submit yourself.**

This page gets you from a blank computer to your first application. It looks long
because it explains *everything*; the actual work is mostly copy-pasting a few
commands and pasting in a couple of keys. **If you ever get stuck, just paste the
error into the chat and ask the assistant to help — that's what it's for.**

---

## The big picture: who does what

| You do this (a few times) | The assistant does this (every day) |
|---|---|
| Install it once (Part 1) | Searches job boards for your roles |
| Give it 3 things: a spreadsheet, an internet "proxy", and your CV (Part 2) | Puts every job in your tracker spreadsheet |
| Tell it what jobs you want (in plain English) | Rewrites your CV + cover letter per job |
| **Read the final CV and click Submit** | Fills the application form in front of you |

So your real job is: **set it up once, then chat with it and press Submit.** You
do **not** need to be technical. The three setup steps in Part 2 are the only
fiddly bits, and the assistant can walk you through each one.

> **The one command to remember:** `python tools/doctor.py`
> Run it any time. It checks every setup step and prints, in plain English, exactly
> what (if anything) still needs doing. When it says **READY**, you're good to go.

---

## Part 1 — Install it (about 10 minutes, one time)

Open the **Terminal** app (on a Mac: press Cmd-Space, type "Terminal", hit Enter),
then copy-paste these lines **one at a time**, pressing Enter after each.

```bash
# 1. Go into the project folder (drag the folder onto the Terminal to get its path)
cd /path/to/JobApp

# 2. Create a private workspace and install everything the assistant needs
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
patchright install chromium
```

If a line prints an error, paste it into the chat and ask for help. Otherwise,
you're done with Part 1.

> **Every time you come back later**, first run `source .venv/bin/activate` in the
> project folder — that "wakes up" the workspace. (You'll know it worked when the
> line starts with `(.venv)`.)

---

## Part 2 — The 3 things only you can provide

The assistant can do almost everything, but three things need **your** accounts and
so only you can set them up. Do them once and you're finished forever.

First, make your own private settings files. Each one has a committed `.sample`
you copy and edit; the copy you edit is gitignored, so your keys, your targets and
anyone's contact details never reach the repository:

```bash
cp .env.example .env
cp config/search.sample.yaml      config/search.yaml       # what to search for
cp config/ats_boards.sample.yaml  config/ats_boards.yaml   # company boards to watch
cp config/outreach.sample.yaml    config/outreach.yaml     # cold-outreach targets
cp config/firm_size.sample.yaml   config/firm_size.yaml    # employer size, for calibrate_fit
```

This creates a file called `.env` (it stays private on your computer). Open it in
any text editor. It has blanks to fill in — the three sections below tell you what
each one is. **You can also just say "help me fill in my .env" in the chat** and
the assistant will go through it with you line by line.

### 2a. A Google Sheet to track your jobs

The assistant writes every job into a Google Sheet so you can see them all in one
place, with colours for "applied", "closed", etc. It signs in as a **robot Google
account** (called a "service account") so it never needs your personal password.

Do this once (about 10 minutes — the assistant can screen-share you through it):

1. **Make the robot account.** Go to <https://console.cloud.google.com> and sign in
   with any Google account.
   - At the top, create a new project (name it anything, e.g. "JobSearch").
   - In the search bar type **"Google Sheets API"**, open it, and click **Enable**.
   - In the search bar type **"Service Accounts"**, open it, click **Create Service
     Account**, give it any name, and click **Done** (skip the optional steps).
   - Click your new service account → **Keys** tab → **Add Key → Create new key →
     JSON**. A file downloads. **Rename it to `credentials.json` and move it into
     the project folder** (next to this SETUP file).
2. **Make the spreadsheet.** Create a new blank Google Sheet. Double-click the tab
   name at the bottom and rename it exactly **`Tracker v2`**.
3. **Let the robot in.** Open `credentials.json` in a text editor and find the line
   `"client_email": "...something...@...gserviceaccount.com"`. Copy that email
   address. Back in your Google Sheet, click **Share** and share it with that email
   as an **Editor**. *(Tip: `python tools/doctor.py` prints this exact email for you
   so you don't have to hunt for it.)*
4. **Tell the assistant which sheet.** Look at your sheet's web address:
   `.../spreadsheets/d/`**`THIS-LONG-CODE`**`/edit`. Copy that long code and paste it
   into `.env` after `JOB_TRACKER_SHEET_ID=`.

That's it — the assistant sets up the columns and colours automatically the first
time it writes a job.

### 2b. A "proxy" so job sites don't block the browser

Job boards block robot browsers when you're **searching** them anonymously. A
**residential proxy** makes the assistant's browser look like a normal home internet
connection, so sites load normally. You buy one from a proxy provider (search
"residential proxy"; they cost a few pounds a month). They give you one line that
looks like `host:port:username:password` — paste it into `.env` after `JOBAPP_PROXY=`.
Leave the other browser lines as they are.

**Applying is different — it uses your OWN internet, not the proxy.** When you fill
in and submit a real application, the assistant opens *real Chrome on your own home
connection* (the `JOBAPP_APPLY_DRIVER=own` line, already the default — leave it). This
is deliberate: application forms run anti-spam checks (reCAPTCHA) that flag *"VPN or
proxy"* as the top reason to block a submission, so applying through the proxy would
get your applications flagged. Using your own connection — exactly like a real person
applying from home — is what gets them through. You still click Submit yourself.

*(There's an alternative called AdsPower, but its free version no longer works for
this, so the setup above is the recommended path. Ignore the AdsPower lines in
`.env` unless you have a paid AdsPower account.)*

### 2c. Your CV, so it can write as you

Everything the assistant writes comes from **your real experience** — it never
makes things up. Give it your CV(s):

1. Put your CV files (`.pdf` or `.docx`) into the `data/profile/` folder.
2. In the chat, say: **"build my profile"**. The assistant reads your CVs and
   builds a tidy summary of your experience (`profile/master_profile.json`) that
   every later step uses. Review what it produced and correct anything.

*(Both `data/profile/` and the finished profile stay private on your computer.)*

---

## Part 3 — Check everything is ready

Run the doctor:

```bash
python tools/doctor.py
```

It prints a checklist. **✅** = done, **❌** = must fix (it tells you how), **⚠️** =
optional. When it says **READY**, your setup is complete.

For the parts that go online (searching + applying), also run the live check:

```bash
python tools/scraping/preflight_check.py --live
```

A healthy result shows your proxy's internet location and confirms the job boards
load. If anything fails, paste the message into the chat.

---

## Part 4 — How a normal day works (finding jobs → applying)

From here on you mostly just **talk to the assistant**. Everything below is a plain
sentence you type into the chat — the assistant runs the right tools for you.

1. **Tell it what you want.** Either edit `config/search.yaml` (a simple list of
   `{job title, location}` pairs) or just say: *"search for data analyst jobs in
   London."* → It searches the boards and adds every new job to your tracker sheet.
2. **Ask which ones fit.** Say: *"score these against my profile."* → It ranks them
   by how well they match you, honestly (it flags gaps, never hides them).
3. **Prepare an application.** Say: *"tailor my CV for the Acme Data Analyst role."*
   → It writes a CV and cover letter aimed at that job into an `output/` folder, and
   logs it in your tracker.
4. **Read it over.** Open the CV and cover letter it made. Change anything you like.
5. **Apply.** Open the job's application page and either fill it in yourself, or ask
   the assistant to help fill it (see the next section). **You always press Submit.**
6. **It keeps the tracker updated** — when you tell it "I applied to Acme", it marks
   that row yellow with today's date.

You never have to remember tool names or commands for day-to-day use — plain
English is the interface. (The exact tools live in `workflows/`, if you're curious.)

---

## Part 5 — Letting it fill in application forms (optional)

The assistant can type your details into an employer's online form and attach your
CV, so you just check it and submit. This is optional and needs one extra file:

```bash
cp profile/application_answers.sample.json profile/application_answers.json
```

Open that file and fill in your real recurring answers (address, LinkedIn, notice
period, salary expectation, and so on). Blank answers are simply skipped — the
assistant never invents an answer.

**How an assisted application goes:**

1. Say: *"open an apply session for this job"* (paste the link). A real Chrome
   window opens on your screen, **on your own home internet** (no proxy — this is
   what keeps applications from being flagged as spam). The first time you apply on a
   given site, log in once so it's remembered.
2. **You** log in to the employer's site if it asks, and click through to the
   application form. (Logins and any "prove you're human" boxes are always yours —
   the assistant never touches your passwords.)
3. Say: *"fill this form."* The assistant types your details in, human-style, and
   attaches your CV — filling in front of you, in the same window.
4. **You** review every field, answer anything personal it left blank, and click
   **Submit** yourself. Done.

If a site rejects an assisted fill as "spam" (some do), just fill those few fields
by hand and submit — everything else is already in place.

---

## What must never change (the safety rules)

These are built in and protect you — don't turn them off:

- **It never submits an application.** It only prepares and fills; you always do the
  final Submit. *(Prepare-never-submit.)*
- **It never invents facts.** No made-up skills, dates, employers, or numbers. If it
  doesn't have an answer, it leaves it blank and tells you. *(No fabrication.)*
- **Your keys stay private.** `.env`, `credentials.json`, and your profile files are
  never shared or committed to the project's history.

---

## Troubleshooting (paste any error into the chat if unsure)

| What you see | What it means → what to do |
|---|---|
| `doctor.py`: **Python deps importable ❌** | The workspace isn't active or things didn't install → run `source .venv/bin/activate` then `pip install -r requirements.txt && playwright install chromium && patchright install chromium` |
| `doctor.py`: **service-account key ❌ "not a service-account key"** | You downloaded the wrong Google file → redo Part 2a step 1 (Service account → Keys → JSON), not an "OAuth client" |
| Sheet check **403 / permission denied** | The robot can't open your sheet → Share the sheet (as Editor) with the `client_email` the doctor prints |
| Sheet check **404** | Wrong sheet code → `JOB_TRACKER_SHEET_ID` must be only the long code from `/d/<CODE>/edit`, not the whole address |
| `doctor.py`: **Browser ❌ "JOBAPP_PROXY is empty"** | No proxy set → paste your residential proxy line into `.env` as `JOBAPP_PROXY=host:port:user:pass` |
| `preflight --live`: **hard-walled / blocked** | The proxy IP is flagged, or the site wants a real window → try again, or add `JOBAPP_HEADFUL=1` in `.env` |
| `doctor.py`: **profile is the sample ⚠️** | You haven't built your profile yet → put CVs in `data/profile/` and say "build my profile" |
| `doctor.py`: **config/search.yaml missing** | You skipped a copy step → `cp config/search.sample.yaml config/search.yaml` (same for `ats_boards` and `outreach`). The real files are gitignored on purpose |
| `doctor.py`: **application_answers is yours ⚠️** | Only needed for form-filling → `cp profile/application_answers.sample.json profile/application_answers.json` and fill in your real values |
| An application says **"flagged as spam"** | The site blocks assisted fills → fill those few fields by hand and submit; the rest is already done |
| **Anything else** | Paste the exact message into the chat and ask — the assistant can almost always diagnose and fix it |

**When in doubt, run `python tools/doctor.py`** — it re-checks everything and names
the next thing to do.

---

*More detail, if you want it: the running order of the pipeline and the safety
invariants are in [`workflows/README.md`](workflows/README.md); the project's design
is in [`CLAUDE.md`](CLAUDE.md); the system changelog is in
[`HANDOFF.md`](HANDOFF.md).*
