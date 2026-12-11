import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from data import DATA

BRANCHES = {
    "cse": "Computer Science",
    "ece": "Electronics and Communication",
    "eee": "Electrical and Electronics",
    "ice": "Instrumentation and Control",
    "me": "Mechanical",
    "civil": "Civil",
}
SCHEMES = ["2024", "2019"]
CATEGORIES = {"1": "notes", "2": "pyq", "3": "model", "4": "video"}


def subject_rows(branch: str, semester: str) -> list[str]:
    return DATA.get(branch.lower(), {}).get(semester.lower(), [])


def parse_subject(raw: str) -> tuple[str, str]:
    parts = raw.split("|", 1)
    if len(parts) > 1:
        code = parts[0].strip()
        title = parts[1].strip()
        return code, title
    title = raw.strip()
    code = title.lower().replace(" ", "-")
    return code, title


def search_subject(query: str, limit: int = 12) -> list[tuple[str, str, str, str]]:
    """Search subjects across all branches and semesters deterministically."""
    q = (query or "").lower().strip()
    if not q:
        return []
    tokens = [t for t in q.split() if t]
    exact_code: list[tuple[str, str, str, str]] = []
    prefix_code: list[tuple[str, str, str, str]] = []
    substring_match: list[tuple[str, str, str, str]] = []
    token_match: list[tuple[str, str, str, str]] = []

    for branch, sems in DATA.items():
        for sem, subjects in sems.items():
            for raw in subjects:
                code, title = parse_subject(raw)
                cl = code.lower()
                tl = title.lower()
                entry = (branch, sem, code, title)
                if q == cl:
                    exact_code.append(entry)
                elif cl.startswith(q):
                    prefix_code.append(entry)
                elif q in cl or q in tl:
                    substring_match.append(entry)
                elif len(tokens) > 1 and all(t in f"{cl} {tl}" for t in tokens):
                    token_match.append(entry)

    combined = exact_code + prefix_code + substring_match + token_match
    return combined[:limit]


def match_subject_in_list(query: str, subjects: list[str]) -> tuple[str, str] | None:
    """Match a student's reply against a branch/semester subject list by number, code, or title."""
    q = (query or "").strip()
    if not q:
        return None

    if q.isdigit():
        idx = int(q)
        if 1 <= idx <= len(subjects):
            return parse_subject(subjects[idx - 1])

    ql = q.lower()
    parsed = [parse_subject(item) for item in subjects]

    for code, title in parsed:
        if ql == code.lower() or ql == title.lower():
            return code, title

    for code, title in parsed:
        if ql in code.lower() or ql in title.lower():
            return code, title

    tokens = [t for t in ql.split() if t]
    if len(tokens) > 1:
        for code, title in parsed:
            haystack = f"{code.lower()} {title.lower()}"
            if all(t in haystack for t in tokens):
                return code, title

    return None
