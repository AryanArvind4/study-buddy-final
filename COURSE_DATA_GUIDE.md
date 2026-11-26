# Course data

StudyBuddy keeps its course list in sync with NTHU's official open course data
**automatically**. There is no spreadsheet to update by hand.

- **Source:** https://www.ccxp.nthu.edu.tw/ccxp/INQUIRE/JH/OPENDATA/open_course_data.json
  (the current semester's courses: codes, Chinese/English names, credits,
  teachers, times and rooms).
- **When:** every day at 03:00 Taipei time, by the GitHub Action
  `.github/workflows/sync-courses.yml`.
- **Code:** `backend/course_sync.py`.

## How it works

1. Downloads the feed and checks it before changing anything: at least 1,000
   usable courses, the expected fields, and one semester. If the check fails,
   nothing in the database changes and the GitHub run is marked as failed.
2. Adds new courses and updates changed ones in one batch. **Courses are never
   deleted**, because student profiles refer to them by code.
3. Records the semester (for example `11510` = academic year 115, fall;
   `11520` = spring) as the *current semester*. It never rolls back to an
   older semester.
4. Logs every run in the `course_sync_runs` collection.

### What happens at a new semester

Course codes start with the semester, so last semester's codes never match the
new ones. When the feed moves to a new semester:

- Course search only shows the new semester's courses.
- Matching only counts the new semester's courses (plus any course a student
  typed in by hand).
- Students whose courses are all from an old semester see a "New semester"
  banner on Home asking them to update their courses.

## One-time setup

The GitHub Action needs the database address:

1. GitHub repo → **Settings** → **Secrets and variables** → **Actions**.
2. **New repository secret**. Name: `MONGO_URI`. Value: the same value as
   `MONGO_URI` on Render.

## Running it yourself

- **From GitHub:** Actions tab → **Sync NTHU courses** → **Run workflow**. Tick
  *dry run* to only download and check the feed.
- **From your computer** (uses `backend/.env`):

  ```bash
  cd backend
  python course_sync.py --dry-run               # check only
  python course_sync.py --db study_partner_dev  # sync your dev database
  ```

- **From the website:** an admin (an email listed in `ADMIN_EMAILS` on Render)
  can call `POST /update_courses_from_nthu` while logged in.

## Courses not in the list

Students can still type a course name and press Enter to add it by hand. Those
courses have no semester code and always count for matching.
