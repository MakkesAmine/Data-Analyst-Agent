"""Tests for the pre-commit guard (scripts/check_commit.py).

Sample e-mails and phone numbers are assembled at runtime so that this file
does not trip the guard itself.
"""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_commit.py"
spec = importlib.util.spec_from_file_location("check_commit", SCRIPT)
check_commit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_commit)

PERSONAL_EMAIL = "a.b" + "@" + "example.org"
NOREPLY_EMAIL = "175765951+MakkesAmine" + "@" + "users.noreply.github.com"
PHONE = "+" + "216 98 765 432"


def write(tmp_path: Path, name: str, content: str | bytes = "hello\n") -> Path:
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")
    return path


def rules(violations) -> set[str]:
    return {v.rule for v in violations}


def test_refuses_markdown_except_readme(tmp_path):
    assert rules(check_commit.check_file(write(tmp_path, "docs/plan.md"), [])) == {"markdown"}
    assert check_commit.check_file(write(tmp_path, "README.md"), []) == []


def test_refuses_data_extensions(tmp_path):
    assert rules(check_commit.check_file(write(tmp_path, "x.csv"), [])) == {"data-file"}
    assert rules(check_commit.check_file(write(tmp_path, "y.zip", b"PK\x03\x04"), [])) == {
        "data-file"
    }


def test_refuses_env_file_but_allows_example(tmp_path):
    assert rules(check_commit.check_file(write(tmp_path, ".env"), [])) == {"env-file"}
    assert check_commit.check_file(write(tmp_path, ".env.example"), []) == []


def test_refuses_large_file(tmp_path):
    big = write(tmp_path, "big.txt", "a" * 1_000_001)
    assert rules(check_commit.check_file(big, [])) == {"too-large"}


def test_detects_email_but_allows_noreply(tmp_path):
    assert rules(check_commit.check_file(write(tmp_path, "a.py", PERSONAL_EMAIL), [])) == {"email"}
    assert check_commit.check_file(write(tmp_path, "b.py", NOREPLY_EMAIL), []) == []


def test_detects_phone(tmp_path):
    assert rules(check_commit.check_file(write(tmp_path, "a.py", f"call {PHONE}"), [])) == {"phone"}
    assert check_commit.check_file(write(tmp_path, "b.py", "LIMIT = 1000000"), []) == []


def test_detects_forbidden_name_case_insensitive(tmp_path):
    found = check_commit.check_file(write(tmp_path, "a.py", "# chez ACME"), ["Acme"])
    assert rules(found) == {"forbidden-name"}
    assert check_commit.check_file(write(tmp_path, "b.py", "acmetric = 1"), ["Acme"]) == []


def test_generated_lock_files_skip_the_name_check_only(tmp_path):
    """Their base64 hashes hold any short word ("sha512-...+acme/..."): a false alarm."""
    lock = '"integrity": "sha512-Qx9+acme/Zt=="'
    for name in ("package-lock.json", "uv.lock"):
        assert check_commit.check_file(write(tmp_path, name, lock), ["Acme"]) == []
    found = check_commit.check_file(write(tmp_path, "web/package-lock.json", PERSONAL_EMAIL), [])
    assert rules(found) == {"email"}  # the other checks still apply
    found = check_commit.check_file(write(tmp_path, "lock.py", lock), ["Acme"])
    assert rules(found) == {"forbidden-name"}


def test_skips_binary_and_missing_files(tmp_path):
    png = write(tmp_path, "logo.png", b"\x89PNG\r\n\x1a\n\x00\x00" + PERSONAL_EMAIL.encode())
    assert check_commit.check_file(png, ["Acme"]) == []
    assert check_commit.check_file(tmp_path / "deleted.py", ["Acme"]) == []


def test_load_forbidden_ignores_comments_and_blank_lines(tmp_path):
    names = write(tmp_path, "names.txt", "# employers\nAcme\n\n  Globex  \n")
    assert check_commit.load_forbidden(names) == ["Acme", "Globex"]


def test_main_exit_codes(tmp_path, monkeypatch):
    monkeypatch.setenv("FORBIDDEN_NAMES_FILE", str(write(tmp_path, "names.txt", "Acme\n")))
    assert check_commit.main([str(write(tmp_path, "clean.py", "x = 1\n"))]) == 0
    assert check_commit.main([str(write(tmp_path, "notes.md"))]) == 1


@pytest.mark.parametrize("text", ["version 1.0.0+20130313144700", "C++ code", "sha256:abc+1"])
def test_no_phone_false_positives(tmp_path, text):
    assert check_commit.check_file(write(tmp_path, "a.py", text), []) == []
