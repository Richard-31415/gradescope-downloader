"""TUI for selecting Gradescope courses and downloading all submission PDFs."""

import asyncio
import html
import json
import re
from pathlib import Path

import httpx
import questionary
from bs4 import BeautifulSoup

from auth import get_async_client, get_session
from parse_courses import parse_assignments, parse_dashboard

COURSES_DIR = Path(__file__).parent / "courses"
BASE_URL = "https://www.gradescope.com"
CONCURRENCY = 8


def sanitize(name: str) -> str:
    """Filesystem-safe name."""
    name = re.sub(r'[/\\:*?"<>|]', "_", name)
    return name.strip().rstrip(".") or "_"


def pick_courses(courses_by_term: dict[str, list[dict]]) -> list[dict]:
    """TUI checkbox prompt; returns selected course dicts."""
    choices = []
    for term, courses in courses_by_term.items():
        for c in courses:
            label = f"[{term}] {c['short']:20s}  {c['name']:50s}  ({c['assignments']})"
            choices.append(questionary.Choice(title=label, value=c))
    return (
        questionary.checkbox(
            "Select courses to download:",
            choices=choices,
            instruction="(↑↓ to move, SPACE to toggle, ENTER to confirm)",
        ).ask()
        or []
    )


async def download_to(client: httpx.AsyncClient, url: str, dest: Path, **kwargs) -> bool:
    """GET url → dest. Skip if dest exists. Returns True on success."""
    if dest.exists():
        return True
    try:
        r = await client.get(url, **kwargs)
    except httpx.HTTPError as e:
        print(f"  ! {dest.name}: {e}")
        return False
    if r.status_code != 200:
        print(f"  ! {dest.name}: HTTP {r.status_code}")
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(r.content)
    return True


def extract_viewer_props(html_text: str) -> dict | None:
    """Pull the AssignmentSubmissionViewer React props (rubric, score, etc.) out of the HTML."""
    soup = BeautifulSoup(html_text, "html.parser")
    el = soup.select_one('[data-react-class="AssignmentSubmissionViewer"]')
    if not el or not el.get("data-react-props"):
        return None
    return json.loads(html.unescape(el["data-react-props"]))


async def download_assignment(
    client: httpx.AsyncClient,
    course_dir: Path,
    assignment: dict,
    sem: asyncio.Semaphore,
) -> None:
    if not assignment.get("submission_path"):
        return
    name = sanitize(assignment["name"])
    a_dir = course_dir / name

    async with sem:
        a_dir.mkdir(parents=True, exist_ok=True)
        html_dest = a_dir / "submission.html"
        json_dest = a_dir / "submission.json"

        # 1) Fetch the submission HTML (rich React props live inside).
        if html_dest.exists() and json_dest.exists():
            props = json.loads(json_dest.read_text())
        else:
            r = await client.get(assignment["submission_path"])
            if r.status_code != 200:
                print(f"  ! {name}: page HTTP {r.status_code}")
                return
            html_dest.write_bytes(r.content)
            props = extract_viewer_props(r.text)
            if props is None:
                print(f"  ! {name}: no viewer props found")
                return
            json_dest.write_text(json.dumps(props, indent=2))

        # 2) Downloads — what's available depends on submission_format (pdf vs code).
        graded_ok = await download_to(
            client,
            f"{BASE_URL}{assignment['submission_path']}.pdf",
            a_dir / "graded.pdf",
        )
        original_url = (props.get("pdf_attachment") or {}).get("url")
        original_ok = (
            await download_to(client, original_url, a_dir / "original.pdf")
            if original_url
            else False
        )
        zip_path = (props.get("paths") or {}).get("submission_zip_path")
        zip_ok = (
            await download_to(client, f"{BASE_URL}{zip_path}", a_dir / "submission.zip")
            if zip_path
            else False
        )

        score = (props.get("assignment_submission") or {}).get("score", "?")
        total = (props.get("assignment") or {}).get("total_points", "?")
        flags = (
            ("G" if graded_ok else "-")
            + ("O" if original_ok else "-")
            + ("Z" if zip_ok else "-")
        )
        print(f"  [{flags}] {score}/{total}  {assignment['name']}")


async def download_course(
    client: httpx.AsyncClient,
    course: dict,
    sem: asyncio.Semaphore,
) -> None:
    course_dir = COURSES_DIR / sanitize(course["short"])
    course_dir.mkdir(parents=True, exist_ok=True)

    print(f"\n=== {course['short']} — {course['name']} ===")

    # Course page HTML (for grade browsing later) + parse assignments from it
    r = await client.get(f"{BASE_URL}/courses/{course['id']}")
    if r.status_code != 200:
        print(f"  ! course page HTTP {r.status_code}")
        return
    (course_dir / "index.html").write_bytes(r.content)

    assignments = parse_assignments(r.text)
    if not assignments:
        print("  (no assignments found)")
        return

    submitted = [a for a in assignments if a.get("submission_path")]
    skipped = [a for a in assignments if not a.get("submission_path")]
    print(f"  {len(submitted)} submitted, {len(skipped)} not submitted")

    await asyncio.gather(*(download_assignment(client, course_dir, a, sem) for a in submitted))


async def run(selected: list[dict]) -> None:
    sem = asyncio.Semaphore(CONCURRENCY)
    async with get_async_client() as client:
        await asyncio.gather(*(download_course(client, c, sem) for c in selected))


def main() -> None:
    # Sync step: fetch dashboard + show TUI before kicking off async downloads.
    session = get_session()
    r = session.get(f"{BASE_URL}/")
    if r.status_code != 200:
        raise SystemExit(f"Dashboard fetch failed: HTTP {r.status_code} (final URL {r.url})")
    courses_by_term = parse_dashboard(r.text)
    total = sum(len(v) for v in courses_by_term.values())
    if total == 0:
        debug = Path(__file__).parent / "dashboard_debug.html"
        debug.write_bytes(r.content)
        raise SystemExit(
            f"No courses found on dashboard (final URL {r.url}). "
            f"Saved response to {debug.name} — likely a login/redirect page. "
            f"Make sure you're logged into Gradescope in the browser you're using."
        )
    print(f"found {total} courses across {len(courses_by_term)} term(s)")

    selected = pick_courses(courses_by_term)
    if not selected:
        print("nothing selected.")
        return

    print(f"\ndownloading {len(selected)} course(s) into {COURSES_DIR}/")
    asyncio.run(run(selected))
    print("\ndone.")


if __name__ == "__main__":
    main()
