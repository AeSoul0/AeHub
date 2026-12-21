"""
@file tests/security/test_files_toctou.py
@description Z5 (ADR-064): between the path check and the open, the files
tools cannot be redirected outside the allowed folders.

Each test swaps something right after validate_path() (as a process racing
the agent would): a folder becomes a link to the outside, the file becomes a
link, or a file appears where write_file is about to create one.
"""

from __future__ import annotations

import os
import sys

import pytest

from app.core.guardrails import GuardrailException, validate_path
from app.skills import files_skill

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")


@pytest.fixture
def place(tmp_path, monkeypatch):
    work = tmp_path / "work"
    (work / "notes").mkdir(parents=True)
    (work / "notes" / "todo.txt").write_text("inside", encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "todo.txt").write_text("SECRET outside", encoding="utf-8")
    monkeypatch.setenv("AEHUB_ALLOWED_DIRS", str(work))
    return work, outside


def _swap_after_check(monkeypatch, swap):
    def checked(path):
        resolved = validate_path(path)
        swap()
        return resolved

    monkeypatch.setattr(files_skill, "_checked", checked)


def test_a_folder_swapped_for_a_link_is_not_read(place, monkeypatch):
    work, outside = place

    def swap():
        os.rename(work / "notes", work / "notes-old")
        os.symlink(outside, work / "notes")

    _swap_after_check(monkeypatch, swap)
    with pytest.raises(GuardrailException, match="changed while it was being opened"):
        files_skill._read("notes/todo.txt")


def test_a_file_swapped_for_a_link_is_not_read(place, monkeypatch):
    work, outside = place

    def swap():
        os.remove(work / "notes" / "todo.txt")
        os.symlink(outside / "todo.txt", work / "notes" / "todo.txt")

    _swap_after_check(monkeypatch, swap)
    with pytest.raises(GuardrailException, match="changed while it was being opened"):
        files_skill._read("notes/todo.txt")


def test_replace_file_through_a_swapped_folder_leaves_the_outside_untouched(place, monkeypatch):
    work, outside = place

    def swap():
        os.rename(work / "notes", work / "notes-old")
        os.symlink(outside, work / "notes")

    _swap_after_check(monkeypatch, swap)
    with pytest.raises(GuardrailException):
        files_skill._write("notes/todo.txt", "overwritten", replace=True)
    assert (outside / "todo.txt").read_text(encoding="utf-8") == "SECRET outside"


def test_write_file_never_replaces_a_file_that_appeared_after_the_check(place, monkeypatch):
    work, _ = place

    def swap():
        (work / "notes" / "new.txt").write_text("someone else's", encoding="utf-8")

    _swap_after_check(monkeypatch, swap)
    answer = files_skill._write("notes/new.txt", "mine", replace=False)
    assert "already exists" in answer
    assert (work / "notes" / "new.txt").read_text(encoding="utf-8") == "someone else's"


def test_without_a_race_everything_works(place):
    work, _ = place
    assert files_skill._read("notes/todo.txt") == "inside"
    assert files_skill._write("notes/new.txt", "ciao", replace=False).startswith("Wrote")
    assert files_skill._write("notes/new.txt", "ok", replace=True).startswith("Replaced")
    assert (work / "notes" / "new.txt").read_text(encoding="utf-8") == "ok"
