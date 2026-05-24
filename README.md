# gradescope-downloader

Archive every Gradescope course, assignment, submission PDF, code zip, rubric, and autograder result you have access to.

No password handling, no headless browser, no Gradescope API token. Pick courses from a TUI checklist, watch the async downloader fan out.

## Setup

```sh
uv sync
```

You authenticate by handing the script your browser session. Two options:

### Option A — Chrome auto-detect (macOS, default)
Be logged into Gradescope in Chrome (any profile — the script scans for whichever one has the cookies). First run pops a Keychain prompt so Python can read Chrome's cookie encryption key; allow it.

### Option B — Paste a curl command (any browser, any OS)
Set `GRADESCOPE_BROWSER=manual`, or just let Chrome fail and the script will tell you what to do. Then:

 1. Open `https://www.gradescope.com/` in any browser (logged in).
 2. DevTools → Network tab → reload the page.
 3. Right-click the first `gradescope.com` request → **Copy → Copy as cURL**.
 4. Paste the curl into `.cookies.txt` in this project directory (any text editor — TextEdit, VS Code, vim, Notepad).
 5. Save and run `uv run main.py`.

To refresh cookies later, just overwrite that file.

## Usage

```sh
uv run main.py
```

You'll see a checkbox prompt of every course you have access to, grouped by semester (including older/inactive ones). Use `space` to toggle, `enter` to confirm. Downloads land in `courses/`.

Re-running is safe: anything already on disk is skipped, so you can interrupt + resume.

## Output layout

```
courses/
  <course-shortname>/
    index.html                  # the course page — open in a browser to see grades
    <assignment-name>/
      submission.html           # full submission page (archival)
      submission.json           # extracted React props — score, rubric, per-question grades, autograder_results
      graded.pdf                # annotated copy from Gradescope
      original.pdf              # the raw student upload (PDF assignments only)
      submission.zip            # source files (code assignments only)
    ...
```

Per-assignment log line: `[G O Z] score/total  name`
 - `G` graded PDF, `O` original PDF, `Z` code zip; `-` means not applicable / not downloaded.

## How it works

1. `auth.py` finds the Chrome profile that has `gradescope.com` cookies (scans `~/Library/Application Support/Google/Chrome/*/Cookies`), then uses `browser_cookie3` to load them.
2. The dashboard at `/` is parsed for the course list (active + "older courses" block).
3. Each course page contains an `#assignments-student-table` listing every assignment + its submission URL.
4. Each submission page embeds an `AssignmentSubmissionViewer` React component whose `data-react-props` carries the full grading data — score, rubric items + which were applied, every question's score, autograder test output. We extract and save that as `submission.json`.
5. PDFs (`graded.pdf`, `original.pdf`) and code zips come from URLs in those same props.
6. Downloads run through `httpx.AsyncClient` with a global concurrency cap (`CONCURRENCY = 8`).

## Files

- `main.py` — TUI + async downloader (entry point)
- `auth.py` — Chrome cookie loading + sync/async HTTP client factories
- `parse_courses.py` — BeautifulSoup parsers for the dashboard and course pages

## Notes / limitations

- Chrome auto-detection is macOS-only. Other browsers / other OSes work via the manual curl-paste mode.
- Original PDF S3 URLs are presigned with a 3-hour expiry. If a run takes longer than that, re-running pulls fresh URLs from the JSON.
- Personal data (your downloaded submissions, exploration HTML) is gitignored.
