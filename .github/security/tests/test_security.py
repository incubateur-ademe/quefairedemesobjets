"""Tests of the decisions of security.py. Standard library only:
python3 -m unittest discover -s .github/security/tests"""

import hashlib
import json
import sys
import unittest
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import security as s  # noqa: E402

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)

CONFIG = {
    "ecosystem": {
        "type": "uv",
        "lock": "apps/cms/uv.lock",
        "manifest": "apps/cms/pyproject.toml",
        "registry": "https://pypi.org/simple",
    },
    "trusted": {
        "django": {
            "advisories": {"type": "django-release-notes", "repository": "django/django"},
            "signatures": {
                "type": "django-checksums",
                "url": "https://media.djangoproject.com/pgp/Django-{version}.checksum.txt",
                "fingerprints": ["AAAA1111"],
            },
        },
        "wagtail": {"advisories": {"type": "github-repository", "repository": "wagtail/wagtail"}},
    },
    "companions": {"min_age_hours": 24},
    "gate": {"soak_minutes": {"wagtail": 60}},
    "fallback_after_hours": 48,
    "poll": {"before_minutes": 60, "after_minutes": 360, "interval_minutes": 5},
    "deployment": {
        "workflow": "cd.yml",
        "job": "📰 CMS / 🚀 Deploy",
        "paths": ["apps/cms/*", "packages/*"],
    },
}

WAGTAIL_REPO_ADVISORY = {
    "ghsa_id": "GHSA-mmv3-g3fm-h5p5",
    "state": "published",
    "severity": "high",
    "summary": "Stored XSS attack via TableBlock",
    "html_url": "https://github.com/wagtail/wagtail/security/advisories/GHSA-mmv3-g3fm-h5p5",
    "published_at": "2026-12-07T18:54:44Z",
    "vulnerabilities": [
        {
            "package": {"ecosystem": "pip", "name": "wagtail"},
            "vulnerable_version_range": "<=7.4.4, 8.0-8.0.1, 8.1",
            "patched_versions": "7.4.5, 8.0.2, 8.1.1",
        }
    ],
}

DJANGO_NOTES = """===========================
Django 6.0.11 release notes
===========================

*December 2, 2026*

CVE-2026-124827: Server-side file-write via ``RasterField`` assignment
======================================================================

Text.

This issue has severity "high" according to the Django security policy.

CVE-2026-1111: Something else
=============================

This issue has severity "low" according to the Django security policy.

Bugfixes
========
"""

OSV_RECORD = {
    "id": "GHSA-aaaa-bbbb-cccc",
    "summary": "Bad thing in requests",
    "published": "2026-11-01T00:00:00Z",
    "database_specific": {"severity": "MODERATE"},
    "affected": [
        {
            "package": {"ecosystem": "PyPI", "name": "Requests"},
            "ranges": [
                {"type": "ECOSYSTEM", "events": [{"introduced": "2.0"}, {"fixed": "2.32.4"}]}
            ],
        }
    ],
}


def lock(deps=None, **packages):
    """A uv.lock with these {name: version}; a tuple gives (version, source).
    DEPS: {name: [its dependencies]}. Each package has one wheel, whose hash
    PyPI lists (see EligibilityTest.check)."""
    deps = deps or {"wagtail": ["anyascii"], "django": ["asgiref"]}
    out = ["version = 1", "revision = 3", ""]
    for name, spec in packages.items():
        version, source = (
            spec if isinstance(spec, tuple) else (spec, 'registry = "https://pypi.org/simple"')
        )
        out += [
            "[[package]]",
            f'name = "{name.replace("_", "-")}"',
            f'version = "{version}"',
            f"source = {{ {source} }}",
            "dependencies = [" + ", ".join(f'{{ name = "{d}" }}' for d in deps.get(name, [])) + "]",
            f'wheels = [{{ url = "{_wheel(name, version)}", hash = "sha256:{_digest(name, version)}" }}]',
            "",
        ]
    return s.UvPyPI.read_lock("\n".join(out))


def _digest(name, version):
    return hashlib.sha256(f"{name}{version}".encode()).hexdigest()


def _wheel(name, version):
    return f"https://files.pythonhosted.org/{name}-{version}-py3-none-any.whl"


MANIFEST = """[project]
name = "cms"
dependencies = ["wagtail-block-dnd>=0.1.2", "django-storages[s3]>=1.14"]
[tool.uv]
override-dependencies = ["wagtail>=8.1,<8.2"]
"""

WAGTAIL_ADVISORIES = s.advisories_from_github_repository([WAGTAIL_REPO_ADVISORY], "wagtail")
DJANGO_ADVISORIES = s.advisories_from_django_notes({"6.0.11": DJANGO_NOTES})


def release(uploaded="2026-12-07T18:50:16Z", wheel=True, before=(), after=(), files=None):
    """PyPI's facts of a release; FILES None: those the lock pins."""
    return {
        "uploaded": uploaded,
        "has_wheel": wheel,
        "files": files,
        "migrations_from": list(before),
        "migrations_to": list(after),
    }


class VersionTest(unittest.TestCase):
    def test_parse_and_order(self):
        self.assertLess(s.Version.parse("8.1"), s.Version.parse("8.1.1"))
        self.assertEqual(s.Version.parse("8.1").series, (8, 1))
        self.assertFalse(s.Version.parse("8.2rc1").stable)
        self.assertTrue(s.Version.parse("6.0.11").stable)
        self.assertIsNone(s.Version.parse("not-a-version"))

    def test_same_series_upgrade(self):
        self.assertIsNone(s.same_series_upgrade("8.1", "8.1.1"))
        self.assertIn("leaves the series", s.same_series_upgrade("8.1.1", "8.2"))
        self.assertIn("not a stable", s.same_series_upgrade("8.1", "8.1.2rc1"))
        self.assertIn("not an upgrade", s.same_series_upgrade("8.1.1", "8.1"))


class AdvisorySourcesTest(unittest.TestCase):
    def test_github_repository_ranges(self):
        (adv,) = WAGTAIL_ADVISORIES
        self.assertEqual(adv.severity, "high")
        for v in ("7.3", "7.4.4", "8.0", "8.0.1", "8.1"):
            self.assertTrue(adv.affects(v), v)
        for v in ("7.4.5", "8.0.2", "8.1.1", "8.2"):
            self.assertFalse(adv.affects(v), v)
        self.assertEqual(adv.fix_for("8.1"), "8.1.1")
        self.assertIsNone(adv.fix_for("8.2"))

    def test_github_interval_notation(self):
        self.assertEqual(s.split_ranges(">= 8.0, < 8.0.2"), [">= 8.0&< 8.0.2"])
        adv = s.Advisory("X", "p", "", "", "", "", s.split_ranges(">= 8.0, < 8.0.2"), ["8.0.2"])
        self.assertTrue(adv.affects("8.0.1"))
        self.assertFalse(adv.affects("8.0.2"))
        self.assertFalse(adv.affects("7.9"))

    def test_unpublished_repository_advisories_are_ignored(self):
        draft = {**WAGTAIL_REPO_ADVISORY, "state": "draft"}
        self.assertEqual(s.advisories_from_github_repository([draft], "wagtail"), [])

    def test_django_release_notes(self):
        by_id = {a.id: a for a in DJANGO_ADVISORIES}
        self.assertEqual(set(by_id), {"CVE-2026-124827", "CVE-2026-1111"})
        adv = by_id["CVE-2026-124827"]
        self.assertEqual(adv.severity, "high")
        self.assertIn("RasterField", adv.title)
        self.assertTrue(adv.affects("6.0.10"))
        self.assertTrue(adv.affects("6.0"))
        self.assertFalse(adv.affects("6.0.11"))
        self.assertFalse(adv.affects("5.2.8"))  # its series is not in these notes
        self.assertEqual(adv.fix_for("6.0.10"), "6.0.11")

    def test_django_cve_fixed_in_two_series(self):
        notes = {"6.0.11": DJANGO_NOTES, "5.2.9": DJANGO_NOTES.replace("6.0.11", "5.2.9")}
        adv = {a.id: a for a in s.advisories_from_django_notes(notes)}["CVE-2026-1111"]
        self.assertEqual(sorted(adv.fixed), ["5.2.9", "6.0.11"])
        self.assertTrue(adv.affects("5.2.8"))
        self.assertEqual(adv.fix_for("5.2.1"), "5.2.9")

    def test_osv(self):
        (adv,) = s.advisories_from_osv([OSV_RECORD])
        self.assertEqual(
            (adv.package, adv.severity, adv.fixed), ("requests", "moderate", ["2.32.4"])
        )
        self.assertTrue(adv.affects("2.32.3"))
        self.assertFalse(adv.affects("2.32.4"))
        self.assertFalse(adv.affects("1.9"))


class WatchTest(unittest.TestCase):
    def run_watch(
        self, lock_, advisories, issues=(), prs=(), branches=(), releases=None, notices=()
    ):
        releases = (
            releases
            if releases is not None
            else {"wagtail": ["8.1", "8.1.1"], "django": ["6.0.11"]}
        )
        return s.watch(
            CONFIG,
            s.UvPyPI.versions(lock_),
            advisories,
            list(issues),
            list(prs),
            list(branches),
            releases,
            list(notices),
            NOW,
        )

    def test_new_trusted_advisory_opens_an_issue_and_a_fix_at_once(self):
        out = self.run_watch(lock(wagtail="8.1"), WAGTAIL_ADVISORIES)
        (new,) = out["new_advisories"]
        self.assertEqual(new["issue_title"], "[GHSA-mmv3-g3fm-h5p5] wagtail — high")
        self.assertEqual(new["fix"], "8.1.1")
        (fix,) = out["needs_fix"]
        self.assertEqual(
            (fix["to"], fix["branch"], fix["trusted"]), ("8.1.1", "security/wagtail-8.1.1", True)
        )

    def test_known_advisory_is_not_reported_twice(self):
        issue = {
            "number": 3,
            "title": "[GHSA-mmv3-g3fm-h5p5] wagtail — high",
            "state": "OPEN",
            "createdAt": "2026-12-08T00:00:00Z",
            "author": {"is_bot": True},
        }
        out = self.run_watch(lock(wagtail="8.1"), WAGTAIL_ADVISORIES, issues=[issue])
        self.assertEqual(out["new_advisories"], [])
        self.assertEqual(out["resolved"], [])

    def test_closed_issue_is_not_reopened(self):
        issue = {
            "number": 3,
            "title": "[GHSA-mmv3-g3fm-h5p5] wagtail — high",
            "state": "CLOSED",
            "createdAt": "2026-12-08T00:00:00Z",
            "author": {"is_bot": True},
        }
        self.assertEqual(
            self.run_watch(lock(wagtail="8.1"), WAGTAIL_ADVISORIES, issues=[issue])[
                "new_advisories"
            ],
            [],
        )

    def test_issue_is_resolved_once_main_is_fixed(self):
        issue = {
            "number": 3,
            "title": "[GHSA-mmv3-g3fm-h5p5] wagtail — high",
            "state": "OPEN",
            "createdAt": "2026-12-08T00:00:00Z",
            "author": {"is_bot": True},
        }
        out = self.run_watch(lock(wagtail="8.1.1"), WAGTAIL_ADVISORIES, issues=[issue])
        self.assertEqual(out["resolved"], [3])
        self.assertEqual(out["needs_fix"], [])

    def test_no_fix_while_the_fixed_release_is_not_on_pypi(self):
        out = self.run_watch(lock(wagtail="8.1"), WAGTAIL_ADVISORIES, releases={"wagtail": ["8.1"]})
        self.assertEqual(out["needs_fix"], [])

    def test_no_second_pull_request(self):
        pr = {
            "number": 9,
            "title": "chore(deps): update dependency wagtail to v8.1.1 [security]",
            "headRefName": "renovate/pypi-wagtail-vulnerability",
            "author": {"is_bot": True},
        }
        self.assertEqual(
            self.run_watch(lock(wagtail="8.1"), WAGTAIL_ADVISORIES, prs=[pr])["needs_fix"], []
        )
        # Another package's pull request does not count.
        other = {
            "number": 10,
            "title": "update wagtail-block-dnd",
            "headRefName": "renovate/wagtail-block-dnd",
            "author": {"is_bot": True},
        }
        self.assertEqual(
            len(self.run_watch(lock(wagtail="8.1"), WAGTAIL_ADVISORIES, prs=[other])["needs_fix"]),
            1,
        )

    def test_pull_requests_of_forks_and_people_do_not_hold_a_fix_back(self):
        fork = {
            "number": 11,
            "title": "docs: wagtail typo",
            "headRefName": "patch-1",
            "isCrossRepository": True,
            "author": {"is_bot": False},
        }
        person = {**fork, "isCrossRepository": False}
        out = self.run_watch(lock(wagtail="8.1"), WAGTAIL_ADVISORIES, prs=[fork, person])
        self.assertEqual(len(out["needs_fix"]), 1)

    def test_an_issue_written_by_a_person_is_not_closed(self):
        issue = {
            "number": 7,
            "title": "[NOTE] wagtail upgrade plan",
            "state": "OPEN",
            "createdAt": "2026-12-08T00:00:00Z",
            "author": {"is_bot": False},
        }
        self.assertEqual(self.run_watch(lock(wagtail="8.1.1"), [], issues=[issue])["resolved"], [])

    def test_a_branch_closed_by_a_human_is_not_opened_again(self):
        out = self.run_watch(
            lock(wagtail="8.1"), WAGTAIL_ADVISORIES, branches=["security/wagtail-8.1.1"]
        )
        self.assertEqual(out["needs_fix"], [])

    def test_other_packages_wait_for_renovate_first(self):
        osv = s.advisories_from_osv([OSV_RECORD])
        rel = {"requests": ["2.32.3", "2.32.4"]}
        issue = {
            "number": 4,
            "title": "[GHSA-aaaa-bbbb-cccc] requests — moderate",
            "state": "OPEN",
            "createdAt": "2026-12-09T12:00:00Z",
            "author": {"is_bot": True},
        }
        young = self.run_watch(lock(requests="2.32.3"), osv, issues=[issue], releases=rel)
        self.assertEqual(young["needs_fix"], [])
        old = self.run_watch(
            lock(requests="2.32.3"),
            osv,
            issues=[{**issue, "createdAt": "2026-12-01T00:00:00Z"}],
            releases=rel,
        )
        (fix,) = old["needs_fix"]
        self.assertFalse(fix["trusted"])

    def test_notice_opens_an_issue_and_polls_around_the_announced_time(self):
        notice = {
            "id": "WAGTAIL-NOTICE-1",
            "title": "Notice",
            "link": "x",
            "at": "2026-12-10T12:30:00+00:00",
        }
        out = self.run_watch(lock(wagtail="8.1"), [], notices=[notice])
        self.assertEqual([n["id"] for n in out["new_notices"]], ["WAGTAIL-NOTICE-1"])
        self.assertEqual(out["poll_until"], "2026-12-10T18:30:00+00:00")
        later = {**notice, "at": "2026-12-12T12:30:00+00:00"}
        self.assertIsNone(self.run_watch(lock(wagtail="8.1"), [], notices=[later])["poll_until"])
        over = {**notice, "at": "2026-12-01T12:30:00+00:00"}
        self.assertEqual(self.run_watch(lock(wagtail="8.1"), [], notices=[over])["new_notices"], [])

    def test_notice_issue_is_never_resolved(self):
        issue = {
            "number": 5,
            "title": "[WAGTAIL-NOTICE-1] Notice",
            "state": "OPEN",
            "createdAt": "2026-12-08T00:00:00Z",
            "author": {"is_bot": True},
        }
        self.assertEqual(self.run_watch(lock(wagtail="8.1.1"), [], issues=[issue])["resolved"], [])


class PendingTest(unittest.TestCase):
    def test_only_releases_that_appear_during_the_poll(self):
        locked = s.UvPyPI.versions(lock(django="6.0.10"))
        before = {"django": ["6.0.10", "6.0.11"]}
        self.assertEqual(s.pending_releases(CONFIG, locked, before, since=before), [])
        now = {"django": ["6.0.10", "6.0.11", "6.0.12"]}
        (p,) = s.pending_releases(CONFIG, locked, now, since=before)
        self.assertEqual(p["to"], "6.0.12")


class NoticesTest(unittest.TestCase):
    def test_announced_time(self):
        body = (
            "Wagtail versions 7.4.5, 8.0.2 and 8.1.1 will be released on Monday 7th December,"
            " around 1400 UTC, to fix"
        )
        d = {
            "number": 14848,
            "title": "Notice of upcoming security releases 8.1.1",
            "createdAt": "2026-11-30T09:58:12Z",
            "url": "u",
            "authorAssociation": "MEMBER",
            "body": body,
        }
        (n,) = s.preannouncements([d], datetime(2026, 12, 1, tzinfo=UTC))
        self.assertEqual(n["at"], "2026-12-07T14:00:00+00:00")
        self.assertEqual(n["id"], "WAGTAIL-NOTICE-14848")

    def test_year_rolls_over(self):
        body = "will be released on Tuesday 5th January, around 13:00 UTC"
        d = {
            "number": 1,
            "title": "Notice of upcoming security release",
            "createdAt": "2026-12-28T00:00:00Z",
            "url": "u",
            "authorAssociation": "MEMBER",
            "body": body,
        }
        (n,) = s.preannouncements([d], datetime(2026, 12, 29, tzinfo=UTC))
        self.assertEqual(n["at"], "2027-01-05T13:00:00+00:00")

    def test_unreadable_time_still_gives_a_notice(self):
        d = {
            "number": 2,
            "title": "Notice of upcoming security releases",
            "createdAt": "2026-12-01T00:00:00Z",
            "author": {"is_bot": True},
            "url": "u",
            "authorAssociation": "MEMBER",
            "body": "soon",
        }
        (n,) = s.preannouncements([d], datetime(2026, 12, 2, tzinfo=UTC))
        self.assertIsNone(n["at"])

    def test_notices_of_non_maintainers_are_ignored(self):
        d = {
            "number": 4,
            "title": "Notice of upcoming security releases",
            "createdAt": "2026-12-01T00:00:00Z",
            "url": "u",
            "authorAssociation": "NONE",
            "body": "will be released on Tuesday 5th January, around 13:00 UTC",
        }
        self.assertEqual(s.preannouncements([d], datetime(2026, 12, 2, tzinfo=UTC)), [])

    def test_release_posts_are_not_notices(self):
        d = {
            "number": 3,
            "title": "Security releases - 8.1.1",
            "createdAt": "2026-12-07T00:00:00Z",
            "url": "u",
            "authorAssociation": "MEMBER",
            "body": "",
        }
        self.assertEqual(s.preannouncements([d], datetime(2026, 12, 8, tzinfo=UTC)), [])


def checksum_file(entries):
    """The text gpgv writes out of a Django checksum file: ENTRIES (name, sha256)."""
    lines = ["This file contains MD5, SHA1, and SHA256 checksums.", "", "MD5 checksums", "============="]
    lines += [f"{'0' * 32}  {n}" for n, _ in entries]
    lines += ["", "SHA256 checksums", "================", ""]
    lines += [f"{h}  {n}" for n, h in entries]
    lines += ["", "Git tag", "=======", "", f"{'1' * 40}  6.0.11"]
    return "\n".join(lines)


def signed_for(head, name, fingerprint="AAAA1111"):
    """A valid signature over every file the head lock pins for NAME."""
    entries = []
    for v in head.get(name, {}).values():
        for h in s.UvPyPI.hashes(v["entry"]):
            digest, url = h.split(" ", 1)
            entries.append((url.rsplit("/", 1)[-1], digest.removeprefix("sha256:")))
    return {name: {"text": checksum_file(entries), "fingerprint": fingerprint}}


class EligibilityTest(unittest.TestCase):
    def check(
        self,
        base,
        head,
        files=("apps/cms/uv.lock",),
        base_manifest=MANIFEST,
        head_manifest=MANIFEST,
        advisories=None,
        releases=None,
        commits=({"sha": "c" * 40, "author": "renovate[bot]", "verified": True},),
        headers_equal=True,
        signed=None,
    ):
        trusted = set(CONFIG["trusted"])
        if signed is None:
            signed = signed_for(head, "django")
        advisories = WAGTAIL_ADVISORIES + DJANGO_ADVISORIES if advisories is None else advisories
        releases = {"wagtail": release()} if releases is None else releases
        for name, rel in releases.items():
            if rel.get("files") is None:
                rel["files"] = sorted(
                    h for v in head.get(name, {}).values() for h in s.UvPyPI.hashes(v["entry"])
                )
        return s.eligibility(
            CONFIG,
            list(files),
            base,
            head,
            s.UvPyPI.manifest_without(base_manifest, trusted),
            s.UvPyPI.manifest_without(head_manifest, trusted),
            advisories,
            releases,
            NOW,
            commits=commits,
            authors={"renovate[bot]", "pfat-securite[bot]"},
            headers_equal=headers_equal,
            signed=signed,
        )

    def assert_refused(self, out, *fragments):
        self.assertFalse(out["eligible"])
        for f in fragments:
            self.assertTrue(any(f in r for r in out["reasons"]), f"{f!r} not in {out['reasons']}")

    def test_trusted_security_patch_is_eligible(self):
        out = self.check(
            lock(wagtail="8.1", django="6.0.11"), lock(wagtail="8.1.1", django="6.0.11")
        )
        self.assertTrue(out["eligible"], out["reasons"])
        self.assertEqual(out["fixed"][0]["id"], "GHSA-mmv3-g3fm-h5p5")

    def test_django_security_patch_is_eligible(self):
        out = self.check(
            lock(django="6.0.10"), lock(django="6.0.11"), releases={"django": release()}
        )
        self.assertTrue(out["eligible"], out["reasons"])
        self.assertEqual({f["id"] for f in out["fixed"]}, {"CVE-2026-124827", "CVE-2026-1111"})

    def test_django_needs_its_signed_checksums(self):
        base, head = lock(django="6.0.10"), lock(django="6.0.11")
        releases = {"django": release()}
        self.assert_refused(
            self.check(base, head, releases=releases, signed={}), "no checksum file with a valid"
        )
        self.assert_refused(
            self.check(base, head, releases=releases, signed=signed_for(head, "django", "BBBB")),
            "signed by an unknown key BBBB",
        )
        other = signed_for(lock(django="6.0.12"), "django")
        self.assert_refused(
            self.check(base, head, releases=releases, signed=other),
            "files not in its signed checksums: django-6.0.11-py3-none-any.whl",
        )

    def test_wagtail_has_no_signatures_to_check(self):
        out = self.check(lock(wagtail="8.1"), lock(wagtail="8.1.1"), signed={})
        self.assertTrue(out["eligible"], out["reasons"])

    def test_yanked_release(self):
        out = self.check(
            lock(wagtail="8.1"), lock(wagtail="8.1.1"), releases={"wagtail": {**release(), "yanked": True}}
        )
        self.assert_refused(out, "wagtail 8.1.1: yanked on PyPI")

    def test_merge_after_the_soak_of_each_trusted_release(self):
        out = self.check(lock(wagtail="8.1"), lock(wagtail="8.1.1"))
        self.assertEqual(out["merge_after"], "2026-12-07T19:50:16Z")
        out = self.check(
            lock(django="6.0.10"), lock(django="6.0.11"), releases={"django": release()}
        )
        self.assertEqual(out["merge_after"], "2026-12-07T18:50:16Z")

    def test_the_soak_counts_from_the_latest_file(self):
        rel = {**release(), "last_uploaded": "2026-12-08T10:00:00Z"}
        out = self.check(lock(wagtail="8.1"), lock(wagtail="8.1.1"), releases={"wagtail": rel})
        self.assertEqual(out["merge_after"], "2026-12-08T11:00:00Z")

    def test_no_upload_time_means_no_soak(self):
        rel = {**release(), "uploaded": ""}
        out = self.check(lock(wagtail="8.1"), lock(wagtail="8.1.1"), releases={"wagtail": rel})
        self.assert_refused(out, "no upload time on PyPI")

    def test_patch_without_advisory_is_not_a_security_fix(self):
        out = self.check(lock(wagtail="8.1.1"), lock(wagtail="8.1.2"))
        self.assert_refused(out, "no advisory of its official source")

    def test_an_osv_advisory_is_not_the_official_source(self):
        osv = s.Advisory("GHSA-x", "wagtail", "", "high", "", "osv", ["<8.1.2"], ["8.1.2"])
        out = self.check(lock(wagtail="8.1.1"), lock(wagtail="8.1.2"), advisories=[osv])
        self.assert_refused(out, "no advisory of its official source")

    def test_other_files(self):
        out = self.check(
            lock(wagtail="8.1"),
            lock(wagtail="8.1.1"),
            files=["apps/cms/uv.lock", ".github/workflows/cd.yml"],
        )
        self.assert_refused(out, "files other than", "cd.yml")

    def test_manifest_may_only_move_trusted_requirements(self):
        bumped = MANIFEST.replace("wagtail>=8.1,<8.2", "wagtail>=8.1.1,<8.2")
        ok = self.check(
            lock(wagtail="8.1"),
            lock(wagtail="8.1.1"),
            files=["apps/cms/uv.lock", "apps/cms/pyproject.toml"],
            head_manifest=bumped,
        )
        self.assertTrue(ok["eligible"], ok["reasons"])
        other = MANIFEST.replace('"django-storages[s3]>=1.14"', '"django-storages[s3]>=1.15"')
        self.assert_refused(
            self.check(lock(wagtail="8.1"), lock(wagtail="8.1.1"), head_manifest=other),
            "changes more than",
        )
        sources = MANIFEST + '\n[tool.uv.sources]\nwagtail = { git = "https://evil" }\n'
        self.assert_refused(
            self.check(lock(wagtail="8.1"), lock(wagtail="8.1.1"), head_manifest=sources),
            "changes more than",
        )

    def test_added_or_removed_package(self):
        self.assert_refused(
            self.check(
                lock(wagtail="8.1"),
                lock(wagtail="8.1.1", evil="1.0"),
                releases={"wagtail": release()},
            ),
            "added: evil",
        )
        self.assert_refused(
            self.check(lock(wagtail="8.1", six="1.0"), lock(wagtail="8.1.1")), "removed: six"
        )

    def test_source_change(self):
        path = ("8.1.1", 'editable = "../../packages/wagtail"')
        self.assert_refused(
            self.check(lock(wagtail="8.1"), lock(wagtail=path)), "sources changed: wagtail"
        )

    def test_minor_major_and_prerelease(self):
        self.assert_refused(
            self.check(lock(wagtail="8.1"), lock(wagtail="8.2")), "leaves the series"
        )
        self.assert_refused(
            self.check(lock(wagtail="8.1"), lock(wagtail="9.0")), "leaves the series"
        )
        self.assert_refused(
            self.check(lock(wagtail="8.1"), lock(wagtail="8.1.1rc1")), "not a stable release"
        )

    def test_still_affected(self):
        later = s.Advisory(
            "GHSA-later", "wagtail", "", "high", "", "github-repository", ["<8.1.2"], ["8.1.2"]
        )
        out = self.check(
            lock(wagtail="8.1"), lock(wagtail="8.1.1"), advisories=WAGTAIL_ADVISORIES + [later]
        )
        self.assert_refused(out, "still affected", "GHSA-later")

    def test_new_advisory_anywhere(self):
        osv = s.advisories_from_osv([OSV_RECORD])
        out = self.check(
            lock(wagtail="8.1", requests="2.32.4"),
            lock(wagtail="8.1.1", requests="2.32.3"),
            advisories=WAGTAIL_ADVISORIES + osv,
            releases={"wagtail": release(), "requests": release("2026-11-01T00:00:00Z")},
        )
        self.assert_refused(out, "new advisories", "GHSA-aaaa-bbbb-cccc")

    def test_companions(self):
        rel = {"wagtail": release(), "anyascii": release("2026-12-01T00:00:00Z")}
        ok = self.check(
            lock(wagtail="8.1", anyascii="0.3.2"),
            lock(wagtail="8.1.1", anyascii="0.3.3"),
            releases=rel,
        )
        self.assertTrue(ok["eligible"], ok["reasons"])
        self.assertEqual(ok["companions"][0]["name"], "anyascii")
        fresh = {"wagtail": release(), "anyascii": release("2026-12-10T06:00:00Z")}
        self.assert_refused(
            self.check(
                lock(wagtail="8.1", anyascii="0.3.2"),
                lock(wagtail="8.1.1", anyascii="0.3.3"),
                releases=fresh,
            ),
            "less than 24 h",
        )
        self.assert_refused(
            self.check(
                lock(wagtail="8.1", anyascii="0.3.2"),
                lock(wagtail="8.1.1", anyascii="0.4.0"),
                releases=rel,
            ),
            "anyascii: 0.3.2 → 0.4.0 leaves",
        )

    def test_companions_alone_go_to_a_human(self):
        out = self.check(
            lock(anyascii="0.3.2"),
            lock(anyascii="0.3.3"),
            releases={"anyascii": release("2026-12-01T00:00:00Z")},
        )
        self.assert_refused(out, "no change to django or wagtail")

    def test_no_wheel(self):
        self.assert_refused(
            self.check(
                lock(wagtail="8.1"),
                lock(wagtail="8.1.1"),
                releases={"wagtail": release(wheel=False)},
            ),
            "no wheel",
        )

    def test_not_on_pypi(self):
        self.assert_refused(
            self.check(lock(wagtail="8.1"), lock(wagtail="8.1.1"), releases={}), "not found on PyPI"
        )

    def test_new_migration(self):
        rel = {
            "wagtail": release(
                before=["wagtail/migrations/0001_initial.py"],
                after=["wagtail/migrations/0001_initial.py", "wagtail/migrations/0002_fix.py"],
            )
        }
        self.assert_refused(
            self.check(lock(wagtail="8.1"), lock(wagtail="8.1.1"), releases=rel),
            "adds migrations",
            "0002_fix.py",
        )

    def test_an_unchanged_version_with_another_file(self):
        base = lock(wagtail="8.1", requests="2.32.4")
        head = lock(wagtail="8.1.1", requests="2.32.4")
        head["requests"]["2.32.4"]["entry"]["wheels"][0]["url"] = (
            "https://evil.example/requests.whl"
        )
        self.assert_refused(self.check(base, head), "without a new version: requests")

    def test_the_lock_must_pin_pypi_files(self):
        rel = {"wagtail": release(files=["sha256:other https://files.pythonhosted.org/x.whl"])}
        self.assert_refused(
            self.check(lock(wagtail="8.1"), lock(wagtail="8.1.1"), releases=rel),
            "PyPI does not list",
        )

    def test_another_registry(self):
        other = ("8.1.1", 'registry = "https://pypi.evil.example/simple"')
        self.assert_refused(
            self.check(lock(wagtail="8.1"), lock(wagtail=other)), "not from https://pypi.org/simple"
        )

    def test_every_commit_must_be_a_verified_one_of_renovate_or_the_app(self):
        theirs = {"sha": "d" * 40, "author": "someone", "verified": True}
        self.assert_refused(
            self.check(lock(wagtail="8.1"), lock(wagtail="8.1.1"), commits=[theirs]), "by someone"
        )
        unsigned = {"sha": "e" * 40, "author": "renovate[bot]", "verified": False}
        self.assert_refused(
            self.check(lock(wagtail="8.1"), lock(wagtail="8.1.1"), commits=[unsigned]),
            "not verified",
        )
        app = {"sha": "f" * 40, "author": "pfat-securite[bot]", "verified": True}
        self.assertTrue(
            self.check(lock(wagtail="8.1"), lock(wagtail="8.1.1"), commits=[app])["eligible"]
        )

    def test_lock_options(self):
        self.assert_refused(
            self.check(lock(wagtail="8.1"), lock(wagtail="8.1.1"), headers_equal=False),
            "outside its packages",
        )

    def test_a_companion_the_fix_does_not_need(self):
        rel = {"wagtail": release(), "pillow": release("2026-12-01T00:00:00Z")}
        out = self.check(
            lock(wagtail="8.1", pillow="11.0.0"),
            lock(wagtail="8.1.1", pillow="11.0.1"),
            releases=rel,
        )
        self.assert_refused(out, "not required by the fixed packages: pillow")

    def test_no_change(self):
        self.assert_refused(
            self.check(lock(wagtail="8.1"), lock(wagtail="8.1")), "no package version changes"
        )


class SignedChecksumsTest(unittest.TestCase):
    def test_only_the_sha256_section(self):
        text = checksum_file([("django-6.0.11.tar.gz", "a" * 64), ("django-6.0.11-py3-none-any.whl", "b" * 64)])
        self.assertEqual(
            s.signed_checksums(text),
            {("django-6.0.11.tar.gz", "a" * 64), ("django-6.0.11-py3-none-any.whl", "b" * 64)},
        )

    def test_the_real_file_of_django_6_0_11(self):
        """The text gpgv verified out of Django-6.0.11.checksum.txt."""
        text = (Path(__file__).parent / "fixtures" / "django-6.0.11.checksum.txt").read_text()
        self.assertEqual(
            s.signed_checksums(text),
            {
                ("django-6.0.11.tar.gz", "54959d52de552eca94266c7d1ca5eff780245457432b0e8c4b26d43637bbc04e"),
                (
                    "django-6.0.11-py3-none-any.whl",
                    "409d1ecf060c390f3538f782bfdd89c459152f477b530eb0285d1e73d17561ed",
                ),
            },
        )

    def test_hashes_of_other_sections_do_not_count(self):
        text = "SHA1 checksums\n==============\n\n" + "c" * 64 + "  evil.whl\n"
        self.assertEqual(s.signed_checksums(text), set())


class DeployedTest(unittest.TestCase):
    RUN = {"sha": "b" * 40, "status": "completed", "conclusion": "success"}

    def test_last_deployment_must_have_succeeded(self):
        out = s.deployed(CONFIG, {**self.RUN, "conclusion": "failure"}, [])
        self.assertFalse(out["ok"])
        self.assertIn("failure", out["reason"])

    def test_deployment_in_progress_is_waited_for(self):
        out = s.deployed(CONFIG, {**self.RUN, "status": "in_progress", "conclusion": None}, [])
        self.assertFalse(out["ok"])
        self.assertTrue(out["wait"])

    def test_changes_outside_the_product_do_not_count(self):
        out = s.deployed(CONFIG, self.RUN, ["apps/autodiag/src/x.ts", "README.md"])
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["sha"], "b" * 40)

    def test_undeployed_change_of_the_product(self):
        out = s.deployed(CONFIG, self.RUN, ["apps/cms/cms/urls.py"])
        self.assertFalse(out["ok"])
        self.assertIn("apps/cms/cms/urls.py", out["reason"])

    def test_no_deployment(self):
        self.assertFalse(s.deployed(CONFIG, None, [])["ok"])


class UvAdapterTest(unittest.TestCase):
    def test_manifest_without_trusted_requirements(self):
        a = s.UvPyPI.manifest_without(MANIFEST, {"wagtail"})
        b = s.UvPyPI.manifest_without(MANIFEST.replace("<8.2", "<8.1.99"), {"wagtail"})
        self.assertEqual(a, b)
        # A package whose name only starts like a trusted one is not blanked.
        self.assertIn("wagtail-block-dnd>=0.1.2", a["project"]["dependencies"])

    def test_wheel_fits(self):
        self.assertTrue(s._wheel_fits("wagtail-8.1.1-py3-none-any.whl"))
        self.assertTrue(
            s._wheel_fits(
                "psycopg_binary-3.2-cp312-cp312-manylinux_2_17_x86_64.manylinux2014_x86_64.whl"
            )
        )
        self.assertFalse(s._wheel_fits("psycopg_binary-3.2-cp312-cp312-macosx_11_0_arm64.whl"))

    def test_release_reads_pypi(self):
        payload = {
            "urls": [
                {
                    "filename": "wagtail-8.1.1.tar.gz",
                    "upload_time_iso_8601": "2026-12-07T18:50:20Z",
                    "digests": {"sha256": "aa"},
                    "url": "s",
                },
                {
                    "filename": "wagtail-8.1.1-py3-none-any.whl",
                    "upload_time_iso_8601": "2026-12-07T18:50:16Z",
                    "digests": {"sha256": "bb"},
                    "url": "w",
                },
            ]
        }
        eco = s.UvPyPI(fetch=lambda url, **_: json.dumps(payload))
        rel = eco.release("wagtail", "8.1.1")
        self.assertEqual(
            (rel.uploaded, rel.has_wheel, rel.wheel_url), ("2026-12-07T18:50:16Z", True, "w")
        )

    def test_update_command(self):
        self.assertEqual(
            s.UvPyPI.update_command("wagtail", "8.1.1"),
            ["uv", "lock", "--upgrade-package", "wagtail==8.1.1"],
        )

    def test_lock_with_unexpected_names_is_refused(self):
        for name, version in (("evil\\neligible=true", "1.0"), ("ok", "1.0\\nx=y"), ("a b", "1.0")):
            text = f'version = 1\n[[package]]\nname = "{name}"\nversion = "{version}"\n'
            with self.assertRaises(ValueError):
                s.UvPyPI.read_lock(text)

    def test_version_with_a_trailing_newline_is_not_a_version(self):
        self.assertIsNone(s.Version.parse("8.1.1\nx"))

    def test_lock_with_two_versions_of_one_package(self):
        text = "\n".join(
            [
                "version = 1",
                '[[package]]\nname = "numpy"\nversion = "1.26.4"\nsource = { registry = "x" }',
                '[[package]]\nname = "numpy"\nversion = "2.1.0"\nsource = { registry = "x" }',
            ]
        )
        self.assertEqual(
            sorted(s.UvPyPI.versions(s.UvPyPI.read_lock(text))["numpy"]), ["1.26.4", "2.1.0"]
        )


if __name__ == "__main__":
    unittest.main()
