"""Parse Gradescope dashboard + course pages."""

from bs4 import BeautifulSoup


def parse_dashboard(html: str) -> dict[str, list[dict]]:
    """Return {semester: [{id, short, name, assignments}, ...]} from the dashboard."""
    soup = BeautifulSoup(html, "html.parser")

    courses_by_term: dict[str, list[dict]] = {}
    current_term: str | None = None

    for el in soup.select(".courseList--term, .courseList--coursesForTerm"):
        classes = el.get("class", [])
        if "courseList--term" in classes:
            current_term = el.get_text(strip=True)
            courses_by_term.setdefault(current_term, [])
        else:
            assert current_term is not None
            for box in el.select("a.courseBox"):
                if "courseBox-new" in box.get("class", []):
                    continue
                shortname_el = box.select_one(".courseBox--shortname")
                name_el = box.select_one(".courseBox--name")
                assignments_el = box.select_one(".courseBox--assignments .left")
                href = box.get("href", "")
                courses_by_term[current_term].append(
                    {
                        "id": href.rsplit("/", 1)[-1],
                        "short": shortname_el.get_text(strip=True) if shortname_el else "",
                        "name": name_el.get_text(strip=True) if name_el else "",
                        "assignments": assignments_el.get_text(strip=True) if assignments_el else "",
                        "term": current_term,
                    }
                )

    return courses_by_term


def parse_assignments(html: str) -> list[dict]:
    """Return [{name, assignment_id, submission_id, status, submission_path}, ...]."""
    soup = BeautifulSoup(html, "html.parser")
    table = soup.select_one("#assignments-student-table")
    if not table:
        return []

    out = []
    for tr in table.select("tbody tr"):
        primary = tr.select_one("th.table--primaryLink")
        link = primary.select_one("a") if primary else None
        name = (link or primary).get_text(strip=True) if (link or primary) else ""

        status_el = tr.select_one(".submissionStatus--score, .submissionStatus--text")
        status = status_el.get_text(strip=True) if status_el else ""

        if not link:
            out.append(
                {"name": name, "submission_path": None, "assignment_id": None,
                 "submission_id": None, "status": status}
            )
            continue

        href = link.get("href", "")
        parts = href.strip("/").split("/")
        # Expected: courses/{cid}/assignments/{aid}/submissions/{sid}
        out.append(
            {
                "name": name,
                "submission_path": href,
                "assignment_id": parts[3] if len(parts) > 3 else None,
                "submission_id": parts[5] if len(parts) > 5 else None,
                "status": status,
            }
        )
    return out
