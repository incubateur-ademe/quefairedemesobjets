#!/usr/bin/env python3
"""Decisions of the security-update circuit (docs/security-updates.md).

Standard library only, Python 3.11+ (tomllib): the workflows run it with the
runner's python3, never after installing anything, and the gate runs it on a
public repository's pull requests. Workflows call a subcommand and act on its
JSON output; every decision lives here, under tests (tests/test_security.py).

Two layers:
- the circuit (watch, eligibility, deployed): knows advisories, versions and
  packages, but neither uv, PyPI nor Django;
- the ecosystem adapter (`UvPyPI`) and the advisory sources: read the lock,
  the manifest, release dates, wheels, audits and the update command.
Another ecosystem (Composer for a Drupal site) is another adapter.

Values come from .github/security.json, never from constants here.
"""

from __future__ import annotations

import argparse
import fnmatch
import io
import json
import os
import re
import sys
import tomllib
import urllib.error
import urllib.request
import zipfile
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta

# ── versions ────────────────────────────────────────────────────────────────

_VERSION = re.compile(r"v?(\d+(?:\.\d+)*)((?:a|b|rc|\.?dev|\.?post)\d*)*", re.IGNORECASE)


@dataclass(frozen=True, order=True)
class Version:
    """A PEP 440 version, reduced to what the circuit compares: the release
    numbers and whether it is stable (no pre-release, no dev)."""

    release: tuple[int, ...]
    stable: bool = True
    text: str = field(default="", compare=False)

    @classmethod
    def parse(cls, text: str) -> Version | None:
        text = text.strip()
        # fullmatch, not match: "$" would accept a trailing newline, and these
        # strings reach branch names and workflow outputs.
        m = _VERSION.fullmatch(text)
        if not m:
            return None
        release = tuple(int(p) for p in m.group(1).split("."))
        while len(release) < 3:
            release += (0,)
        suffix = text[len(m.group(1)) :].lower()
        stable = not re.search(r"(a|b|rc|dev)\d*", suffix.replace("post", ""))
        return cls(release, stable, text)

    @property
    def series(self) -> tuple[int, int]:
        return self.release[:2]

    def __str__(self) -> str:
        return self.text or ".".join(map(str, self.release))


def same_series_upgrade(old: str, new: str) -> str | None:
    """Why NEW is not a stable patch upgrade of OLD in the same series, or None."""
    a, b = Version.parse(old), Version.parse(new)
    if not a or not b:
        return f"unreadable version {old} → {new}"
    if not b.stable:
        return f"{new} is not a stable release"
    if a.series != b.series:
        return f"{old} → {new} leaves the series {a.series[0]}.{a.series[1]}"
    if b <= a:
        return f"{old} → {new} is not an upgrade"
    return None


# ── advisories ──────────────────────────────────────────────────────────────


@dataclass
class Advisory:
    id: str
    package: str
    title: str
    severity: str
    link: str
    source: str
    # Version ranges, each "<X", "<=X", ">=X", ">X", "A-B" (inclusive) or "X".
    affected: list[str]
    # The first fixed release of each series.
    fixed: list[str]
    published: str = ""
    # Other ids of the same vulnerability (OSV's aliases: CVE, GHSA, PYSEC).
    aliases: list[str] = field(default_factory=list)

    def affects(self, version: str) -> bool:
        v = Version.parse(version)
        if v is None:
            return True  # unreadable: assume the worst
        if self.affected:
            return any(_in_range(v, r) for r in self.affected)
        # Only fixed versions known: below the fix of its own series. A series
        # with no fix listed is not known to be affected.
        return any((f := Version.parse(x)) and f.series == v.series and v < f for x in self.fixed)

    def fix_for(self, version: str) -> str | None:
        """The first fixed release of VERSION's series, if there is one."""
        v = Version.parse(version)
        fixes = sorted(
            f
            for x in self.fixed
            if (f := Version.parse(x)) and v and f.series == v.series and f > v
        )
        return str(fixes[0]) if fixes else None


def _in_range(v: Version, spec: str) -> bool:
    """Ranges joined by "&" are intervals: every bound holds."""
    return all(_in_one_range(v, s) for s in spec.split("&"))


def _in_one_range(v: Version, spec: str) -> bool:
    spec = spec.strip().replace(" ", "")
    for op in ("<=", ">=", "<", ">", "=="):
        if spec.startswith(op):
            bound = Version.parse(spec[len(op) :])
            if bound is None:
                return True
            return {
                "<=": v <= bound,
                ">=": v >= bound,
                "<": v < bound,
                ">": v > bound,
                "==": v == bound,
            }[op]
    if "-" in spec:
        lo, hi = (Version.parse(x) for x in spec.split("-", 1))
        return lo is None or hi is None or lo <= v <= hi
    exact = Version.parse(spec)
    return exact is None or exact == v


def split_ranges(text: str) -> list[str]:
    """'<=7.4.4, 8.0-8.0.1, 8.1' → ['<=7.4.4', '8.0-8.0.1', '8.1']; also
    accepts the '>= 8.0, < 8.0.2' form, as one range."""
    parts = [p.strip() for p in text.split(",") if p.strip()]
    # ">= A, < B" is one interval, GitHub's other notation.
    if len(parts) == 2 and parts[0].startswith(">") and parts[1].startswith("<"):
        return [f"{parts[0]}&{parts[1]}"]
    return parts


def advisories_from_github_repository(items: list[dict], package: str) -> list[Advisory]:
    """Repository security advisories (GET /repos/{owner}/{repo}/security-advisories),
    published by the maintainers with the release: minutes after it, where the
    global database takes days or months (docs/security-updates.md)."""
    out = []
    for a in items:
        if a.get("state") != "published":
            continue
        for vuln in a.get("vulnerabilities") or []:
            if (vuln.get("package") or {}).get("name", "").lower() != package:
                continue
            out.append(
                Advisory(
                    id=a["ghsa_id"],
                    package=package,
                    title=a.get("summary", ""),
                    severity=(a.get("severity") or "unknown").lower(),
                    link=a.get("html_url", ""),
                    source="github-repository",
                    affected=split_ranges(vuln.get("vulnerable_version_range") or ""),
                    fixed=[
                        x.strip()
                        for x in (vuln.get("patched_versions") or "").split(",")
                        if x.strip()
                    ],
                    published=a.get("published_at", ""),
                )
            )
    return out


_NOTES_CVE = re.compile(r"^(CVE-\d{4}-\d+): (.+)\n=+\n", re.MULTILINE)
_NOTES_SEVERITY = re.compile(r'severity\s+"(\w+)"', re.IGNORECASE)


def advisories_from_django_notes(notes: dict[str, str], package: str = "django") -> list[Advisory]:
    """Django's release notes ({"6.0.11": text}): each security fix is a
    `CVE-…: title` section of the notes of the release that fixes it, written
    by the security team and published with it. The CVE affects every earlier
    release of that series."""
    out: dict[str, Advisory] = {}
    for version, text in notes.items():
        v = Version.parse(version)
        if v is None:
            continue
        matches = list(_NOTES_CVE.finditer(text))
        for i, m in enumerate(matches):
            body = text[m.end() : matches[i + 1].start() if i + 1 < len(matches) else len(text)]
            sev = _NOTES_SEVERITY.search(body)
            cve = m.group(1)
            adv = out.setdefault(
                cve,
                Advisory(
                    id=cve,
                    package=package,
                    title=m.group(2).strip().replace("``", "`"),
                    severity=(sev.group(1).lower() if sev else "unknown"),
                    link=f"https://docs.djangoproject.com/en/dev/releases/{version}/",
                    source="django-release-notes",
                    affected=[],
                    fixed=[],
                ),
            )
            adv.fixed.append(version)
            # A fix in X.Y.0 leaves only pre-releases of X.Y affected.
            if v.release[2] > 0:
                adv.affected.append(
                    f"{v.series[0]}.{v.series[1]}-{v.release[0]}.{v.release[1]}.{v.release[2] - 1}"
                )
    return list(out.values())


def advisories_from_osv(vulns: list[dict]) -> list[Advisory]:
    """Full OSV records (GET /v1/vulns/{id}): the safety net for every other
    package, and for the trusted ones once the global databases catch up."""
    out = []
    for vuln in vulns:
        severity = (vuln.get("database_specific") or {}).get("severity") or "unknown"
        for aff in vuln.get("affected") or []:
            pkg = aff.get("package") or {}
            if pkg.get("ecosystem") != "PyPI":
                continue
            affected, fixed = [], []
            for rng in aff.get("ranges") or []:
                if rng.get("type") != "ECOSYSTEM":
                    continue
                start = None
                for ev in rng.get("events") or []:
                    if "introduced" in ev:
                        start = ev["introduced"]
                    elif "fixed" in ev:
                        fixed.append(ev["fixed"])
                        affected.append(_bounded(start, f"<{ev['fixed']}"))
                        start = None
                    elif "last_affected" in ev:
                        affected.append(_bounded(start, f"<={ev['last_affected']}"))
                        start = None
                if start is not None:
                    affected.append(_bounded(start, None))
            affected += [f"=={x}" for x in aff.get("versions") or [] if not affected]
            out.append(
                Advisory(
                    id=vuln["id"],
                    package=_norm(pkg.get("name", "")),
                    title=vuln.get("summary") or vuln.get("details", "")[:120],
                    severity=str(severity).lower(),
                    link=f"https://osv.dev/vulnerability/{vuln['id']}",
                    source="osv",
                    affected=affected,
                    fixed=fixed,
                    published=vuln.get("published", ""),
                    aliases=list(vuln.get("aliases") or []),
                )
            )
    return out


def _bounded(start: str | None, upper: str | None) -> str:
    lower = None if start in (None, "0") else f">={start}"
    if lower and upper:
        return f"{lower}&{upper}"
    return lower or upper or ">=0"


def affecting(advisories: list[Advisory], lock: dict[str, list[str]]) -> list[tuple[Advisory, str]]:
    """(advisory, locked version) for every advisory that affects the lock."""
    hits = []
    for adv in advisories:
        for version in lock.get(adv.package, []):
            if adv.affects(version):
                hits.append((adv, version))
    return hits


# ── ecosystem adapter: uv + PyPI ────────────────────────────────────────────


_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,100}")
_SAFE = re.compile(r"[A-Za-z0-9.+!_-]{1,64}")


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


@dataclass
class Release:
    uploaded: str  # ISO 8601, earliest file
    has_wheel: bool
    wheel_url: str | None
    files: list[str] = field(default_factory=list)  # "sha256:<digest> <url>" of every file
    yanked: bool = False  # any of its files yanked on PyPI
    last_uploaded: str = ""  # ISO 8601, latest file: a file added later gets its own soak


class UvPyPI:
    """uv.lock and pyproject.toml of a uv project, releases from PyPI."""

    name = "uv"

    def __init__(self, fetch=None):
        self.fetch = fetch or http_get

    # The lock, as {package: [versions]} (one package may be locked at several
    # versions, under different markers), with the source of each.
    @staticmethod
    def read_lock(text: str) -> dict[str, dict[str, dict]]:
        data = tomllib.loads(text)
        out: dict[str, dict[str, dict]] = {}
        for p in data.get("package", []):
            # The lock of a pull request is untrusted: its names and versions
            # end up in comments, outputs and branch names.
            if not _NAME.fullmatch(p.get("name", "")) or not _SAFE.fullmatch(p.get("version", "0")):
                raise ValueError(
                    f"unexpected package entry in the lock: {p.get('name')!r} {p.get('version')!r}"
                )
            out.setdefault(_norm(p["name"]), {})[p.get("version", "")] = {
                "source": p.get("source", {}),
                "wheels": bool(p.get("wheels")),
                "entry": p,
            }
        return out

    @staticmethod
    def header(text: str) -> dict:
        """Everything of the lock but its packages: options, manifest, markers."""
        return {k: v for k, v in tomllib.loads(text).items() if k != "package"}

    @staticmethod
    def hashes(entry: dict) -> set[str]:
        """The sha256 of the files a lock entry pins, and where they come from."""
        files = [entry.get("sdist") or {}] + list(entry.get("wheels") or [])
        return {f"{f.get('hash', '')} {f.get('url', '')}" for f in files if f}

    @staticmethod
    def dependencies(entry: dict) -> set[str]:
        deps = list(entry.get("dependencies") or [])
        for group in (entry.get("optional-dependencies") or {}).values():
            deps += group
        return {_norm(d["name"]) for d in deps if "name" in d}

    @staticmethod
    def versions(lock: dict[str, dict[str, dict]]) -> dict[str, list[str]]:
        return {name: list(vs) for name, vs in lock.items()}

    @staticmethod
    def manifest_without(text: str, packages: set[str]) -> dict:
        """The manifest with every requirement on PACKAGES blanked: two
        manifests that differ only in those requirements compare equal."""

        def walk(node):
            if isinstance(node, dict):
                return {k: walk(v) for k, v in node.items()}
            if isinstance(node, list):
                return [walk(v) for v in node]
            if isinstance(node, str):
                m = re.match(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)", node)
                if m and _norm(m.group(1)) in packages and node.strip() != m.group(1):
                    return f"<requirement on {_norm(m.group(1))}>"
            return node

        return walk(tomllib.loads(text))

    def release(self, package: str, version: str) -> Release | None:
        try:
            data = json.loads(self.fetch(f"https://pypi.org/pypi/{package}/{version}/json"))
        except LookupError:
            return None
        files = data.get("urls") or []
        wheels = [f for f in files if f["filename"].endswith(".whl") and _wheel_fits(f["filename"])]
        times = sorted(f["upload_time_iso_8601"] for f in files)
        return Release(
            times[0] if times else "",
            bool(wheels),
            wheels[0]["url"] if wheels else None,
            [f"sha256:{f['digests']['sha256']} {f['url']}" for f in files],
            any(f.get("yanked") for f in files),
            times[-1] if times else "",
        )

    def series_releases(self, package: str) -> list[str]:
        data = json.loads(self.fetch(f"https://pypi.org/pypi/{package}/json"))
        return [
            v
            for v, files in data.get("releases", {}).items()
            if files and not all(f.get("yanked") for f in files)
        ]

    def migrations(self, wheel_url: str) -> set[str]:
        """Migration files in a wheel, read as a zip: nothing is installed or run."""
        with zipfile.ZipFile(io.BytesIO(self.fetch(wheel_url, binary=True))) as z:
            return {n for n in z.namelist() if re.search(r"/migrations/\d{4}_[^/]+\.py$", n)}

    def audit(self, lock_versions: dict[str, list[str]]) -> list[Advisory]:
        """OSV, by package and version, then the full record of each hit."""
        queries = [
            {"package": {"name": n, "ecosystem": "PyPI"}, "version": v}
            for n, vs in sorted(lock_versions.items())
            for v in vs
            if Version.parse(v)
        ]
        ids: set[str] = set()
        for i in range(0, len(queries), 500):
            res = json.loads(
                self.fetch(
                    "https://api.osv.dev/v1/querybatch", data={"queries": queries[i : i + 500]}
                )
            )
            for r in res.get("results", []):
                ids |= {v["id"] for v in r.get("vulns") or []}
        return advisories_from_osv(
            [json.loads(self.fetch(f"https://api.osv.dev/v1/vulns/{i}")) for i in sorted(ids)]
        )

    @staticmethod
    def update_command(package: str, version: str) -> list[str]:
        return ["uv", "lock", "--upgrade-package", f"{package}=={version}"]


def _wheel_fits(filename: str) -> bool:
    """A wheel the CMS image can install: pure Python, or CPython on Linux x86-64."""
    tags = filename[:-4].split("-")[-3:]
    return tags[2] == "any" or ("linux" in tags[2] and "x86_64" in tags[2])


ECOSYSTEMS = {"uv": UvPyPI}


# ── advisory sources of the trusted packages ────────────────────────────────


def trusted_advisories(config: dict, fetch=None) -> list[Advisory]:
    fetch = fetch or http_get
    out = []
    for package, spec in config["trusted"].items():
        src = spec["advisories"]
        if src["type"] == "github-repository":
            items = json.loads(
                fetch(
                    f"https://api.github.com/repos/{src['repository']}/security-advisories?per_page=100"
                )
            )
            out += advisories_from_github_repository(items, package)
        elif src["type"] == "django-release-notes":
            listing = json.loads(
                fetch(f"https://api.github.com/repos/{src['repository']}/contents/docs/releases")
            )
            names = [
                f["name"][:-4] for f in listing if re.fullmatch(r"\d+\.\d+\.\d+\.txt", f["name"])
            ]
            # The three newest series: those still supported, and one more.
            versions = [v for n in names if (v := Version.parse(n))]
            keep = sorted({v.series for v in versions}, reverse=True)[: src.get("series", 3)]
            notes = {
                str(v): fetch(
                    f"https://raw.githubusercontent.com/{src['repository']}/main/docs/releases/{v}.txt"
                )
                for v in versions
                if v.series in keep
            }
            out += advisories_from_django_notes(notes, package)
        else:
            raise ValueError(f"unknown advisory source {src['type']}")
    return out


def preannouncements(discussions: list[dict], now: datetime) -> list[dict]:
    """Wagtail's "Notice of upcoming security releases" discussions: the
    release date and hour, so someone is around. Nothing automatic follows."""
    out = []
    for d in discussions:
        if not d["title"].lower().startswith("notice of upcoming security release"):
            continue
        # Only the maintainers': anyone may open a discussion elsewhere.
        if d.get("authorAssociation") not in {"OWNER", "MEMBER", "COLLABORATOR"}:
            continue
        created = _dt(d["createdAt"])
        if now - created > timedelta(days=21):
            continue
        when = _announced_time(d.get("body", ""), created)
        out.append(
            {
                "id": f"WAGTAIL-NOTICE-{d['number']}",
                "title": d["title"],
                "link": d["url"],
                "at": when.isoformat() if when else None,
            }
        )
    return out


_MONTHS = {
    m: i
    for i, m in enumerate(
        [
            "january",
            "february",
            "march",
            "april",
            "may",
            "june",
            "july",
            "august",
            "september",
            "october",
            "november",
            "december",
        ],
        1,
    )
}
_ANNOUNCED = re.compile(
    r"released on \w+,? (\d{1,2})(?:st|nd|rd|th)? (\w+),?(?: (\d{4}))?,?"
    r" (?:around|at) (\d{1,2}):?(\d{2}) ?UTC",
    re.IGNORECASE,
)


def _announced_time(body: str, created: datetime) -> datetime | None:
    m = _ANNOUNCED.search(body)
    if not m or m.group(2).lower() not in _MONTHS:
        return None
    month = _MONTHS[m.group(2).lower()]
    year = int(m.group(3)) if m.group(3) else created.year + (1 if month < created.month else 0)
    return datetime(year, month, int(m.group(1)), int(m.group(4)), int(m.group(5)), tzinfo=UTC)


# ── the watch ───────────────────────────────────────────────────────────────

ISSUE_ID = re.compile(r"^\[([^\]]+)\]")


def watch(
    config: dict,
    lock: dict[str, list[str]],
    advisories: list[Advisory],
    issues: list[dict],
    prs: list[dict],
    branches: list[str],
    releases: dict[str, list[str]],
    notices: list[dict],
    now: datetime,
) -> dict:
    """What the watch must do, from the whole current state: run after run it
    converges, so a skipped or late cron loses nothing."""
    trusted = set(config["trusted"])
    hits = affecting(advisories, lock)
    known = {m.group(1): i for i in issues if (m := ISSUE_ID.match(i["title"]))}
    # Only pull requests of bots from this repository count: a fork's pull
    # request naming django must not hold a fix back.
    prs = [
        p for p in prs if not p.get("isCrossRepository") and (p.get("author") or {}).get("is_bot")
    ]
    current = {adv.id for adv, _ in hits}

    new = []
    for adv, version in hits:
        if adv.id in known or any(n["id"] == adv.id for n in new):
            continue
        new.append(
            {
                "id": adv.id,
                "package": adv.package,
                "version": version,
                "fix": adv.fix_for(version),
                "severity": adv.severity,
                "title": adv.title,
                "link": adv.link,
                "trusted": adv.package in trusted,
                "issue_title": f"[{adv.id}] {adv.package} — {adv.severity}",
            }
        )

    resolved = [
        i["number"]
        for i in issues
        if i["state"].lower() == "open"
        # Only the watch's own issues: one written by a person stays open.
        and (i.get("author") or {}).get("is_bot")
        and (m := ISSUE_ID.match(i["title"]))
        and not m.group(1).startswith("WAGTAIL-NOTICE-")
        and m.group(1) not in current
    ]

    # The fix of each affected package: the highest of the fixes it needs, in
    # its series. A trusted package's fix must already be on PyPI (its
    # advisory may come minutes before); another's comes from OSV, which only
    # lists released versions.
    targets: dict[str, dict] = {}
    for adv, version in hits:
        fix = adv.fix_for(version)
        if not fix or (adv.package in trusted and fix not in releases.get(adv.package, [])):
            continue
        t = targets.setdefault(
            adv.package, {"package": adv.package, "from": version, "to": fix, "ids": []}
        )
        if Version.parse(fix) > Version.parse(t["to"]):
            t["to"] = fix
        t["ids"].append(adv.id)

    fallback = timedelta(hours=config["fallback_after_hours"])
    needs_fix = []
    for t in targets.values():
        pkg = t["package"]
        branch = f"security/{pkg}-{t['to']}"
        if branch in branches:
            continue  # opened before: a human closed it, or it is open
        if any(_mentions(pr, pkg) for pr in prs):
            continue  # Renovate's, or ours
        if pkg not in trusted:
            # Renovate first; ours only once every issue is old enough.
            ages = [
                now - _dt(i["createdAt"])
                for i in issues
                if (m := ISSUE_ID.match(i["title"])) and m.group(1) in t["ids"]
            ]
            if len(ages) < len(set(t["ids"])) or min(ages) < fallback:
                continue
        needs_fix.append({**t, "branch": branch, "trusted": pkg in trusted})

    poll = config["poll"]
    # A notice whose release is long over is history, not something to plan.
    over = timedelta(minutes=poll["after_minutes"])
    new_notices = [
        n for n in notices if n["id"] not in known and (not n["at"] or _dt(n["at"]) + over > now)
    ]
    poll_until = None
    for n in notices:
        if not n["at"]:
            continue
        at = _dt(n["at"])
        if (
            at - timedelta(minutes=poll["before_minutes"])
            <= now
            <= at + timedelta(minutes=poll["after_minutes"])
        ):
            end = at + timedelta(minutes=poll["after_minutes"])
            poll_until = max(poll_until or end, end)

    return {
        "new_advisories": new,
        "resolved": resolved,
        "needs_fix": needs_fix,
        "new_notices": new_notices,
        "poll_until": poll_until.isoformat() if poll_until else None,
    }


def _mentions(pr: dict, package: str) -> bool:
    """Whether a pull request updates PACKAGE: its title names it as a word
    (Renovate's "update dependency wagtail to v8.1.1"), or its branch is one of
    Renovate's or ours for it. wagtail-block-dnd is not wagtail."""
    p = re.escape(package)
    if re.search(rf"(?<![\w-]){p}(?![\w-])", pr.get("title", "").lower()):
        return True
    return (
        re.search(rf"(^|/)(pypi-)?{p}(-vulnerability|-\d|$)", pr.get("headRefName", "").lower())
        is not None
    )


def _dt(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def pending_releases(
    config: dict,
    lock: dict[str, list[str]],
    releases: dict[str, list[str]],
    since: dict[str, list[str]] | None = None,
) -> list[dict]:
    """Trusted packages with a newer stable release in their locked series,
    not among SINCE (the releases when the poll started): what the poll loop
    waits for. main is often behind on patches anyway (Renovate's minimum
    age), so only a release that appears during the loop counts."""
    since = since or {}
    out = []
    for pkg in config["trusted"]:
        for version in lock.get(pkg, []):
            v = Version.parse(version)
            newer = [
                r
                for r in releases.get(pkg, [])
                if (x := Version.parse(r))
                and x.stable
                and x.series == v.series
                and x > v
                and r not in since.get(pkg, [])
            ]
            if newer:
                out.append({"package": pkg, "from": version, "to": max(newer, key=Version.parse)})
    return out


# ── the gate ────────────────────────────────────────────────────────────────


def lock_diff(base: dict[str, dict[str, dict]], head: dict[str, dict[str, dict]]) -> dict:
    added = sorted(set(head) - set(base))
    removed = sorted(set(base) - set(head))
    changed, sources, entries = [], [], []
    for name in sorted(set(base) & set(head)):
        b, h = base[name], head[name]
        if set(b) != set(h):
            if len(b) == 1 and len(h) == 1:
                changed.append({"name": name, "from": next(iter(b)), "to": next(iter(h))})
            else:
                changed.append(
                    {"name": name, "from": ",".join(sorted(b)), "to": ",".join(sorted(h))}
                )
        # Same version, other entry: another file, hash or dependency behind
        # an unchanged version number.
        if any(
            json.dumps(b[v].get("entry"), sort_keys=True)
            != json.dumps(h[v].get("entry"), sort_keys=True)
            for v in set(b) & set(h)
        ):
            entries.append(name)
        b_src = sorted(json.dumps(x["source"], sort_keys=True) for x in b.values())
        h_src = sorted(json.dumps(x["source"], sort_keys=True) for x in h.values())
        if b_src != h_src and not all('"registry"' in s for s in b_src + h_src):
            sources.append(name)
    return {
        "added": added,
        "removed": removed,
        "changed": changed,
        "sources": sources,
        "entries": entries,
    }


def signed_checksums(text: str) -> set[tuple[str, str]]:
    """(file name, sha256) of the SHA256 section of a Django checksum file:
    the text gpgv verified and wrote out, never the downloaded file itself
    (anything outside the signed part would be read too)."""
    out: set[tuple[str, str]] = set()
    section = False
    for line in text.splitlines():
        m = re.fullmatch(r"([0-9a-f]{64})\s+(\S+)\s*", line)
        if m:
            if section:
                out.add((m.group(2), m.group(1)))
        elif line.strip() and not re.fullmatch(r"=+", line.strip()):
            # Any other text ends a section: a heading, or a paragraph.
            section = line.strip() == "SHA256 checksums"
    return out


def signature_reasons(config: dict, name: str, new: str, entry: dict, signed: dict | None) -> list[str]:
    """For a trusted package whose maintainers sign their checksums: every file
    the lock pins must be listed, with the same sha256, in the checksum file of
    that version, signed by one of the pinned keys. PyPI alone is one account
    to take over; the signing key is a second, separate one."""
    sig = config["trusted"].get(name, {}).get("signatures")
    if not sig:
        return []
    got = (signed or {}).get(name) or {}
    allowed = {f.upper() for f in sig["fingerprints"]}
    if not got.get("text"):
        return [f"{name} {new}: no checksum file with a valid signature ({sig['type']})"]
    if (got.get("fingerprint") or "").upper() not in allowed:
        return [f"{name} {new}: checksum file signed by an unknown key {got.get('fingerprint')}"]
    listed = signed_checksums(got["text"])
    pinned = {
        (h.split(" ", 1)[1].rsplit("/", 1)[-1], h.split(" ", 1)[0].removeprefix("sha256:"))
        for h in UvPyPI.hashes(entry)
    }
    missing = sorted(f for f, _ in pinned - listed)
    if not pinned or missing:
        return [f"{name} {new}: files not in its signed checksums: {', '.join(missing) or 'none pinned'}"]
    return []


def merge_after(config: dict, changed: list[dict], releases: dict[str, dict]) -> str | None:
    """When an eligible fix may merge: the upload of each trusted release plus
    its gate.soak_minutes. A hijacked release is usually pulled from PyPI
    within hours; the soak gives that time, and a person time to look."""
    soak = config.get("gate", {}).get("soak_minutes", {})
    times = []
    for c in changed:
        rel = releases.get(c["name"]) or {}
        uploaded = rel.get("last_uploaded") or rel.get("uploaded")
        if c["name"] in config["trusted"] and uploaded:
            times.append(_dt(uploaded) + timedelta(minutes=int(soak.get(c["name"], 0))))
    return max(times).strftime("%Y-%m-%dT%H:%M:%SZ") if times else None


def eligibility(
    config: dict,
    files: list[str],
    base_lock: dict,
    head_lock: dict,
    base_manifest: dict,
    head_manifest: dict,
    advisories: list[Advisory],
    releases: dict[str, dict],
    now: datetime,
    commits: list[dict] | None = None,
    authors: set[str] | None = None,
    headers_equal: bool = True,
    signed: dict | None = None,
) -> dict:
    """Whether a pull request can ship by itself. Every input is data read by
    the workflow from the pull request or from upstream: nothing of the pull
    request is installed or run. `releases`: per changed package,
    {"uploaded", "has_wheel", "files", "migrations_from", "migrations_to"} of
    PyPI. `commits`: [{"sha", "author", "verified"}] of the pull request."""
    eco = config["ecosystem"]
    trusted = set(config["trusted"])
    reasons: list[str] = []

    # The author of the pull request is not enough: anyone who can push to its
    # branch could add a commit, which the squash merge would sign as GitHub.
    for c in commits if commits is not None else []:
        if c.get("author") not in (authors or set()) or not c.get("verified"):
            signed = "verified" if c.get("verified") else "not verified"
            reasons.append(
                f"commit {c.get('sha', '')[:12]} by {c.get('author')} ({signed}): "
                "only verified commits of Renovate or the App may ship by themselves"
            )
    if not headers_equal:
        reasons.append(f"{eco['lock']} changes outside its packages (options, manifest)")

    allowed = {eco["lock"], eco["manifest"]}
    extra = sorted(set(files) - allowed)
    if extra:
        reasons.append(f"files other than the lock and the manifest change: {', '.join(extra)}")
    if base_manifest != head_manifest:
        reasons.append(
            f"{eco['manifest']} changes more than the requirements on {', '.join(sorted(trusted))}"
        )

    diff = lock_diff(base_lock, head_lock)
    if diff["added"]:
        reasons.append(f"packages added: {', '.join(diff['added'])}")
    if diff["removed"]:
        reasons.append(f"packages removed: {', '.join(diff['removed'])}")
    if diff["sources"]:
        reasons.append(f"sources changed: {', '.join(diff['sources'])}")
    unchanged = [n for n in diff["entries"] if n not in {c["name"] for c in diff["changed"]}]
    # The project's own entry lists its requirements: those on trusted
    # packages may move with the manifest.
    unchanged = [
        n for n in unchanged if not _only_trusted_requirements(base_lock[n], head_lock[n], trusted)
    ]
    if unchanged:
        reasons.append(f"lock entries changed without a new version: {', '.join(unchanged)}")
    if not diff["changed"]:
        reasons.append("no package version changes")

    base_v = UvPyPI.versions(base_lock)
    head_v = UvPyPI.versions(head_lock)
    base_hits = affecting(advisories, base_v)
    head_hits = affecting(advisories, head_v)

    fixed, companions = [], []
    min_age = timedelta(hours=config["companions"]["min_age_hours"])
    for c in diff["changed"]:
        name, old, new = c["name"], c["from"], c["to"]
        why = same_series_upgrade(old, new)
        if why:
            reasons.append(f"{name}: {why}")
        rel = releases.get(name) or {}
        entry = (head_lock.get(name, {}).get(new) or {}).get("entry") or {}
        if entry.get("source") != {"registry": eco["registry"]}:
            reasons.append(f"{name} {new}: not from {eco['registry']}")
        if not rel:
            reasons.append(f"{name} {new}: not found on PyPI")
        else:
            unknown = UvPyPI.hashes(entry) - set(rel.get("files", []))
            if unknown:
                reasons.append(f"{name} {new}: the lock pins files PyPI does not list for it")
            if rel.get("yanked"):
                reasons.append(f"{name} {new}: yanked on PyPI")
            if not rel.get("has_wheel"):
                reasons.append(f"{name} {new}: no wheel, it would be built from its sources")
            new_migrations = sorted(
                set(rel.get("migrations_to", [])) - set(rel.get("migrations_from", []))
            )
            if new_migrations:
                reasons.append(f"{name} {new} adds migrations: {', '.join(new_migrations)}")
        if name in trusted:
            reasons += signature_reasons(config, name, new, entry, signed)
            soak = config.get("gate", {}).get("soak_minutes", {}).get(name, 0)
            if int(soak) > 0 and not (rel.get("last_uploaded") or rel.get("uploaded")):
                reasons.append(f"{name} {new}: no upload time on PyPI, so no soak")
            was = [
                a
                for a, v in base_hits
                if a.package == name
                and v == old
                and a.source == config["trusted"][name]["advisories"]["type"]
            ]
            if not was:
                reasons.append(
                    f"{name} {old}: no advisory of its official source, so not a security fix"
                )
            fixed += [
                {
                    "package": name,
                    "from": old,
                    "to": new,
                    "id": a.id,
                    "severity": a.severity,
                    "title": a.title,
                    "link": a.link,
                }
                for a in was
            ]
        else:
            companions.append(c)
            uploaded = rel.get("uploaded")
            if uploaded and now - _dt(uploaded) < min_age:
                hours = config["companions"]["min_age_hours"]
                reasons.append(f"{name} {new}: published {uploaded}, less than {hours} h ago")

    if not any(c["name"] in trusted for c in diff["changed"]):
        reasons.append(f"no change to {' or '.join(sorted(trusted))}")
    # A companion must be something the fixed packages need: a grouped
    # update cannot ride along with a security fix.
    needed = _closure({c["name"] for c in diff["changed"] if c["name"] in trusted}, head_lock)
    extra = sorted(c["name"] for c in companions if c["name"] not in needed)
    if extra:
        reasons.append(f"not required by the fixed packages: {', '.join(extra)}")

    still = sorted(
        {
            f"{a.id} ({a.package} {v})"
            for a, v in head_hits
            if a.package in {c["name"] for c in diff["changed"]}
        }
    )
    if still:
        reasons.append(f"still affected after the update: {', '.join(still)}")
    base_ids = {a.id for a, _ in base_hits}
    appeared = sorted({f"{a.id} ({a.package} {v})" for a, v in head_hits if a.id not in base_ids})
    if appeared:
        reasons.append(f"new advisories: {', '.join(appeared)}")

    return {
        "eligible": not reasons,
        "reasons": reasons,
        "merge_after": merge_after(config, diff["changed"], releases),
        "changed": diff["changed"],
        "fixed": fixed,
        "companions": companions,
    }


def deployed(config: dict, run: dict | None, changed_since: list[str] | None) -> dict:
    """Whether production runs main. RUN: the deploy job of the latest run of
    the deployment workflow on main that reached it, {"sha", "status",
    "conclusion"}. Its job, not the environment's deployments: other jobs
    (the image build, the nightly e2e dump) deploy to the same environment.
    CHANGED_SINCE: the files changed between its commit and main."""
    if not run:
        return {"ok": False, "reason": "no deployment found"}
    sha = run["sha"]
    if run.get("status") != "completed":
        return {
            "ok": False,
            "wait": True,
            "sha": sha,
            "reason": f"deployment of {sha[:12]} in progress",
        }
    if run.get("conclusion") != "success":
        return {
            "ok": False,
            "sha": sha,
            "reason": f"last deployment ({sha[:12]}) is {run.get('conclusion')}",
        }
    pending = [
        f
        for f in changed_since or []
        if any(fnmatch.fnmatch(f, p) for p in config["deployment"]["paths"])
    ]
    if pending:
        return {
            "ok": False,
            "sha": sha,
            "reason": f"main changed since {sha[:12]}: {', '.join(pending[:5])}",
        }
    return {"ok": True, "sha": sha, "reason": ""}


def _closure(roots: set[str], lock: dict[str, dict[str, dict]]) -> set[str]:
    seen, todo = set(), list(roots)
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        for v in lock.get(name, {}).values():
            todo += UvPyPI.dependencies(v.get("entry") or {})
    return seen


def _only_trusted_requirements(base: dict, head: dict, trusted: set[str]) -> bool:
    """Whether two entries of one package differ only in requirements on
    TRUSTED packages (the project's own entry, after a manifest change)."""

    def blank(node):
        if isinstance(node, dict):
            out = {k: blank(v) for k, v in node.items()}
            if _norm(str(out.get("name", ""))) in trusted:
                out.pop("specifier", None)
            return out
        if isinstance(node, list):
            return [blank(v) for v in node]
        return node

    def entries(x):
        return json.dumps(blank([v.get("entry") for _, v in sorted(x.items())]), sort_keys=True)

    return entries(base) == entries(head)


# ── I/O ─────────────────────────────────────────────────────────────────────


def http_get(url: str, data: dict | None = None, binary: bool = False):
    headers = {"User-Agent": "security-updates"}
    if url.startswith("https://api.github.com/") and os.environ.get("GH_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['GH_TOKEN']}"
        headers["Accept"] = "application/vnd.github+json"
    body = None
    if data is not None:
        body = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise LookupError(url) from e
        raise
    return raw if binary else raw.decode()


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        return f.read()


def _json(path: str):
    return json.loads(_read(path))


def _now(arg: str | None) -> datetime:
    return _dt(arg) if arg else datetime.now(UTC)


def load_config(path: str) -> dict:
    """The configuration without its "$comment" keys."""

    def strip(node):
        if isinstance(node, dict):
            return {k: strip(v) for k, v in node.items() if not k.startswith("$")}
        return node

    return strip(_json(path))


def _signed(directory: str, packages: set[str]) -> dict:
    out = {}
    for name in packages:
        text, fpr = (os.path.join(directory, f"{name}.{ext}") for ext in ("txt", "fpr"))
        if os.path.exists(text) and os.path.exists(fpr):
            out[name] = {"text": _read(text), "fingerprint": _read(fpr).strip()}
    return out


def _adv_load(path: str) -> list[Advisory]:
    return [Advisory(**a) for a in _json(path)]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--config", default=".github/security.json")
    p.add_argument("--now", help="ISO time, for tests and replays")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("advisories", help="trusted sources + OSV audit of the locks → JSON list")
    s.add_argument("--lock", action="append", required=True)

    s = sub.add_parser(
        "releases", help="PyPI releases of the trusted packages → {package: [versions]}"
    )

    s = sub.add_parser(
        "notices", help="pre-announcements, from the discussions JSON of the GraphQL query"
    )
    s.add_argument("--discussions", required=True)

    s = sub.add_parser("watch")
    for a in ("lock", "advisories", "issues", "prs", "branches", "releases", "notices"):
        s.add_argument(f"--{a}", required=True)

    s = sub.add_parser("pending", help="newer releases of the trusted packages in their series")
    s.add_argument("--lock", required=True)
    s.add_argument("--releases", required=True)
    s.add_argument("--since", help="the releases when the poll started")

    s = sub.add_parser("release-info", help="PyPI facts of the packages a pull request changes")
    s.add_argument("--base-lock", required=True)
    s.add_argument("--head-lock", required=True)

    s = sub.add_parser("eligibility")
    for a in (
        "files",
        "base-lock",
        "head-lock",
        "base-manifest",
        "head-manifest",
        "advisories",
        "releases",
        "commits",
    ):
        s.add_argument(f"--{a}", required=True)
    s.add_argument("--author", action="append", default=[], help="allowed commit author")
    s.add_argument(
        "--signed-dir",
        help="<package>.txt (the text gpgv verified) and <package>.fpr (its VALIDSIG key)",
    )

    s = sub.add_parser(
        "signatures", help="signed checksum files to verify for a pull request → JSON list"
    )
    s.add_argument("--base-lock", required=True)
    s.add_argument("--head-lock", required=True)

    s = sub.add_parser("deployed")
    s.add_argument("--run", required=True, help='{"sha", "status", "conclusion"}, or null')
    s.add_argument("--changed-since")

    s = sub.add_parser("update-command")
    s.add_argument("package")
    s.add_argument("version")

    s = sub.add_parser("lock-diff")
    s.add_argument("base")
    s.add_argument("head")

    args = p.parse_args(argv)
    config = load_config(args.config)
    eco = ECOSYSTEMS[config["ecosystem"]["type"]]()
    now = _now(args.now)
    out: object

    if args.cmd == "advisories":
        found: dict[tuple[str, str], Advisory] = {}
        for a in trusted_advisories(config):
            found[(a.id, a.package)] = a
        versions: dict[str, list[str]] = {}
        for path in args.lock:
            for n, vs in eco.versions(eco.read_lock(_read(path))).items():
                versions.setdefault(n, [])
                versions[n] += [v for v in vs if v not in versions[n]]
        # An OSV record of a vulnerability already known from its maintainers
        # (a GHSA aliasing a Django CVE) would open a second issue.
        for a in eco.audit(versions):
            known = {x.id for x in found.values() if x.package == a.package}
            if a.id not in known and not known & set(a.aliases):
                found[(a.id, a.package)] = a
        out = [asdict(a) for a in found.values()]
    elif args.cmd == "releases":
        out = {pkg: eco.series_releases(pkg) for pkg in config["trusted"]}
    elif args.cmd == "notices":
        out = preannouncements(_json(args.discussions), now)
    elif args.cmd == "watch":
        out = watch(
            config,
            eco.versions(eco.read_lock(_read(args.lock))),
            _adv_load(args.advisories),
            _json(args.issues),
            _json(args.prs),
            [b.strip() for b in _read(args.branches).split() if b.strip()],
            _json(args.releases),
            _json(args.notices),
            now,
        )
    elif args.cmd == "pending":
        out = pending_releases(
            config,
            eco.versions(eco.read_lock(_read(args.lock))),
            _json(args.releases),
            _json(args.since) if args.since else None,
        )
    elif args.cmd == "release-info":
        diff = lock_diff(eco.read_lock(_read(args.base_lock)), eco.read_lock(_read(args.head_lock)))
        out = {}
        for c in diff["changed"]:
            new, old = eco.release(c["name"], c["to"]), eco.release(c["name"], c["from"])
            if new is None:
                continue
            out[c["name"]] = {
                "uploaded": new.uploaded,
                "has_wheel": new.has_wheel,
                "yanked": new.yanked,
                "last_uploaded": new.last_uploaded,
                "files": new.files,
                "migrations_to": sorted(eco.migrations(new.wheel_url)) if new.wheel_url else [],
                "migrations_from": sorted(eco.migrations(old.wheel_url))
                if old and old.wheel_url
                else [],
            }
    elif args.cmd == "eligibility":
        trusted = set(config["trusted"])
        base_text, head_text = _read(args.base_lock), _read(args.head_lock)
        out = eligibility(
            config,
            [f.strip() for f in _read(args.files).split("\n") if f.strip()],
            eco.read_lock(base_text),
            eco.read_lock(head_text),
            eco.manifest_without(_read(args.base_manifest), trusted),
            eco.manifest_without(_read(args.head_manifest), trusted),
            _adv_load(args.advisories),
            _json(args.releases),
            now,
            commits=_json(args.commits),
            authors=set(args.author),
            headers_equal=eco.header(base_text) == eco.header(head_text),
            signed=_signed(args.signed_dir, trusted) if args.signed_dir else None,
        )
    elif args.cmd == "signatures":
        diff = lock_diff(eco.read_lock(_read(args.base_lock)), eco.read_lock(_read(args.head_lock)))
        out = [
            {"package": c["name"], "version": c["to"], "url": sig["url"].format(version=c["to"])}
            for c in diff["changed"]
            if (sig := config["trusted"].get(c["name"], {}).get("signatures"))
            and Version.parse(c["to"])
        ]
    elif args.cmd == "deployed":
        changed = (
            [f.strip() for f in _read(args.changed_since).split("\n") if f.strip()]
            if args.changed_since
            else None
        )
        out = deployed(config, json.loads(args.run), changed)
    elif args.cmd == "update-command":
        out = eco.update_command(args.package, args.version)
    elif args.cmd == "lock-diff":
        out = lock_diff(eco.read_lock(_read(args.base)), eco.read_lock(_read(args.head)))
    else:  # pragma: no cover
        p.error(args.cmd)

    json.dump(out, sys.stdout, indent=2, ensure_ascii=False)
    print()
    return 1 if args.cmd == "eligibility" and not out["eligible"] else 0


if __name__ == "__main__":
    sys.exit(main())
