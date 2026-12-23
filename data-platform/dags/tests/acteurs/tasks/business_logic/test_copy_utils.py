import pytest
from acteurs.tasks.business_logic.copy_utils import dump_and_restore_db

SOURCE_DSN = (
    "postgres://src:p%zz$b!@src.example:5433/warehouse"  # pragma: allowlist secret
    "?sslmode=require"
)
DEST_DSN = "postgres://dst:c%40d@dst.example/sample"  # pragma: allowlist secret


@pytest.fixture
def fake_binaries(tmp_path, monkeypatch):
    """Put a fake pg_dump and pg_restore on PATH, which record how they are called."""

    def _create(dump_exit=0, restore_exit=0):
        record = (
            'echo "$PGUSER|$PGPASSWORD|$PGHOST|$PGPORT|$PGDATABASE|$PGSSLMODE"'
            ' > "$0.env"; echo "$@" > "$0.args"; '
        )
        scripts = {
            "pg_dump": f"{record}echo data; echo boom >&2; exit {dump_exit}",
            "pg_restore": f'{record}cat > "$0.stdin"; exit {restore_exit}',
        }
        for name, body in scripts.items():
            path = tmp_path / name
            path.write_text(f"#!/bin/sh\n{body}\n")
            path.chmod(0o755)
        monkeypatch.setenv("PATH", str(tmp_path), prepend=":")
        for name in ("PGPORT", "PGSSLMODE"):
            monkeypatch.delenv(name, raising=False)
        return tmp_path

    return _create


def test_connections_go_through_the_environment(fake_binaries):
    calls = fake_binaries()

    dump_and_restore_db(SOURCE_DSN, DEST_DSN, tables=["my_table"])

    assert (calls / "pg_dump.env").read_text().strip() == (
        "src|p%zz$b!|src.example|5433|warehouse|require"
    )
    assert (calls / "pg_restore.env").read_text().strip() == (
        "dst|c@d|dst.example||sample|"
    )
    assert (calls / "pg_restore.stdin").read_text() == "data\n"
    dump_args = (calls / "pg_dump.args").read_text()
    assert "--table public.my_table" in dump_args
    assert "p%zz" not in dump_args
    restore_args = (calls / "pg_restore.args").read_text()
    assert restore_args.startswith("-d sample ")


def test_failed_dump_raises(fake_binaries):
    fake_binaries(dump_exit=1, restore_exit=1)

    with pytest.raises(RuntimeError, match="pg_dump exited with code 1:\nboom"):
        dump_and_restore_db(SOURCE_DSN, DEST_DSN)


def test_errors_ignored_by_pg_restore_do_not_raise(fake_binaries):
    fake_binaries(restore_exit=1)

    dump_and_restore_db(SOURCE_DSN, DEST_DSN)
