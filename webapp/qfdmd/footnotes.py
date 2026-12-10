import re
from collections import Counter

from django.utils.html import escape

CALL_RE = re.compile(r'<a href="#+[\w-]+">\s*\(?(\d{1,2})\)?\s*</a>')
NOTE_RE = re.compile(
    r"<p(?: [^>]*)?>\s*(?:\((\d{1,2})\)\s*(.*?)"
    r"|<a ([^>]*)>\s*\((\d{1,2})\)\s*((?:(?!</a>|</p>).)*)</a>\s*)</p>",
    re.DOTALL,
)
ITEM_NOTE_RE = re.compile(
    r"<li(?: [^>]*)?>\s*<a ([^>]*)>\s*\((\d{1,2})\)\s*"
    r"((?:(?!</a>|</li>).)*)</a>\s*</li>",
    re.DOTALL,
)
NOTES_LIST_RE = re.compile(
    r"<ul(?: [^>]*)?>\s*(?:" + ITEM_NOTE_RE.pattern + r"\s*)+</ul>", re.DOTALL
)
NOTES_RUN_RE = re.compile(r"(?:" + NOTE_RE.pattern + r"\s*)+", re.DOTALL)
NOTE_PARAGRAPH_RE = re.compile(r"(<p(?: [^>]*)?>)\s*\(\d{1,2}\).*?</p>", re.DOTALL)
NOTE_BREAK_RE = re.compile(r"<br\s*/?>\s*(?=\(\d{1,2}\))")
DIV_RE = re.compile(r"<div\b([^>]*)>|</div>")
COLLAPSE_RE = re.compile(r'class="[^"]*\bfr-collapse\b')


def note_parts(note: re.Match) -> tuple[str, str]:
    """Number and html content of a note found by NOTE_RE or ITEM_NOTE_RE."""
    if note.re is ITEM_NOTE_RE:
        return note.group(2), f"<a {note.group(1)}>{note.group(3)}</a>"
    if note.group(1):
        return note.group(1), note.group(2)
    return note.group(4), f"<a {note.group(3)}>{note.group(5)}</a>"


def split_notes_on_line_breaks(html: str) -> str:
    """Give each note written after a ``<br>`` in a note paragraph its own <p>."""

    def split(match: re.Match) -> str:
        return NOTE_BREAK_RE.sub(f"</p>{match.group(1)}", match.group(0))

    return NOTE_PARAGRAPH_RE.sub(split, html)


def collapsed_ranges(html: str) -> list[tuple[int, int]]:
    """Spans of the html inside a DSFR collapse, closed until the user opens it."""
    ranges: list[tuple[int, int]] = []
    stack: list[int | None] = []
    for tag in DIV_RE.finditer(html):
        if tag.group(0).startswith("</"):
            start = stack.pop() if stack else None
            if start is not None:
                ranges.append((start, tag.end()))
        else:
            is_collapse = COLLAPSE_RE.search(tag.group(1))
            stack.append(tag.start() if is_collapse else None)
    return ranges


def back_link_suffixes(html: str, shared: set[str]) -> dict[str, str]:
    """Id suffix of the call each note links back to: the first one that is not
    hidden in a collapse, else the first one."""
    hidden = collapsed_ranges(html)
    counts: Counter = Counter()
    suffixes: dict[str, str] = {}
    for call in CALL_RE.finditer(html):
        number = call.group(1)
        if number not in shared:
            continue
        counts[number] += 1
        if number not in suffixes and not any(a <= call.start() < b for a, b in hidden):
            suffixes[number] = call_suffix(counts[number])
    return suffixes


def call_suffix(occurrence: int) -> str:
    return "" if occurrence == 1 else f"-{occurrence}"


def make_footnotes_accessible(
    html: str, call_label: str, back_label: str, list_label: str
) -> str:
    """Rewrite legacy CMS footnotes to the accessible footnote pattern.

    CMS content writes a call as a link to a generic anchor whose text is the
    note number, and the notes as paragraphs starting with ``(n)``. A call and a
    note are only rewritten when both exist for the same number, note by note.
    """
    call_label, back_label, list_label = (
        escape(label) for label in (call_label, back_label, list_label)
    )
    if 'href="#' not in html:
        return html

    original = html
    html = split_notes_on_line_breaks(html)
    note_numbers = {note_parts(note)[0] for note in NOTE_RE.finditer(html)} | {
        note_parts(note)[0]
        for notes_list in NOTES_LIST_RE.finditer(html)
        for note in ITEM_NOTE_RE.finditer(notes_list.group(0))
    }
    shared = set(CALL_RE.findall(html)) & note_numbers
    if not shared:
        return original

    back_suffixes = back_link_suffixes(html, shared)
    seen: Counter = Counter()

    def rewrite_call(match: re.Match) -> str:
        number = match.group(1)
        if number not in shared:
            return match.group(0)
        seen[number] += 1
        suffix = call_suffix(seen[number])
        return (
            f'<sup><a href="#note-{number}" id="appel-note-{number}{suffix}" '
            f'aria-label="{call_label} {number}" '
            f'aria-describedby="note-{number}">{number}</a></sup>'
        )

    def to_list(items: list[str]) -> str:
        return (
            f'<ol class="fr-raw-list" aria-label="{list_label}">'
            + "".join(items)
            + "</ol>"
        )

    def to_item(number: str, content: str) -> str:
        return (
            f'<li id="note-{number}" tabindex="-1">'
            f'<a href="#appel-note-{number}{back_suffixes.get(number, "")}" '
            f'aria-label="[{number}] {back_label}">[{number}]</a> '
            f"{content}</li>"
        )

    def rewrite_run(run: re.Match) -> str:
        parts: list[str] = []
        items: list[str] = []
        for note in NOTE_RE.finditer(run.group(0)):
            number, content = note_parts(note)
            if number not in shared:
                if items:
                    parts.append(to_list(items))
                    items = []
                parts.append(note.group(0))
                continue
            items.append(to_item(number, content))
        if items:
            parts.append(to_list(items))
        return "".join(parts)

    def rewrite_list(notes_list: re.Match) -> str:
        items = []
        for note in ITEM_NOTE_RE.finditer(notes_list.group(0)):
            number, content = note_parts(note)
            items.append(
                to_item(number, content) if number in shared else note.group(0)
            )
        return to_list(items)

    html = CALL_RE.sub(rewrite_call, html)
    html = NOTES_RUN_RE.sub(rewrite_run, html)
    return NOTES_LIST_RE.sub(rewrite_list, html)
