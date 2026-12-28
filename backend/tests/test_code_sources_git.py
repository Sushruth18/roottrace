"""Settings file and the read-only git access."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from codefix_support import (
    FILE,
    SERVICE,
    TEST_FILE,
    Repo,
    _git,
    three_commit_repo,
    write_sources,
)

from app.codefix import gitread
from app.codefix.gitread import (
    CloneMissing,
    CommitMissing,
    Git,
    GitError,
    PathNotReadable,
)
from app.codefix.sources import DEFAULT_SOURCES_FILE, load_sources


def test_the_shipped_settings_resolve_the_clone_from_the_repo_root():
    from app.config import REPO_ROOT

    sources = load_sources(DEFAULT_SOURCES_FILE)
    entry = sources.get("inventory")
    assert entry.clone == (REPO_ROOT / "../shoplite").resolve()
    assert [f.path for f in entry.files] == ["shoplite/services/inventory.py"]
    assert entry.files[0].runtime_suffix == "shoplite/services/inventory.py"
    assert entry.test_file == "tests/test_inventory.py"


def test_a_relative_clone_is_resolved_from_the_repo_root_not_the_working_directory(
    tmp_path, monkeypatch
):
    root = tmp_path / "root"
    root.mkdir()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    settings = write_sources(tmp_path, "../clone")
    entry = load_sources(settings, repo_root=root).get(SERVICE)
    assert entry.clone == (tmp_path / "clone").resolve()


def test_runtime_suffix_defaults_to_the_path(tmp_path):
    entry = load_sources(write_sources(tmp_path, "/x")).get(SERVICE)
    assert entry.files[0].runtime_suffix == FILE
    assert entry.readable == {FILE, TEST_FILE}


def test_an_unmapped_service_is_none(tmp_path):
    assert load_sources(write_sources(tmp_path, "/x")).get("nothing") is None


@pytest.mark.parametrize(
    "bad", ["/etc/passwd", "../up.py", "a/../../b.py", "", "a\\b.py"]
)
def test_paths_that_escape_are_refused_in_the_settings(tmp_path, bad):
    with pytest.raises(ValueError):
        load_sources(write_sources(tmp_path, "/x", files=((bad, None),)))


# --- git ---------------------------------------------------------------------


@pytest.fixture
def repo(tmp_path):
    repo, c1, c2, c3 = three_commit_repo(tmp_path / "clone")
    git = Git(repo.path, {FILE})
    return git, c1, c2, c3


def test_shows_a_file_at_a_commit(repo):
    git, c1, _, c3 = repo
    assert "base * rate" in git.show_file(c3, FILE)
    assert "base * rate" not in git.show_file(c1[:7], FILE)  # a short SHA is fine


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "abc123",
        "g" * 8,
        "a" * 41,
        "--output=x",
        "HEAD",
        "main",
        "abc123 4",
        "abc123;ls",
    ],
)
def test_only_7_to_40_hex_characters_are_a_sha(repo, bad):
    git = repo[0]
    with pytest.raises(ValueError):
        git.show_file(bad, FILE)
    with pytest.raises(ValueError):
        git.resolve(bad)


def test_a_bad_sha_never_starts_git(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("git was started")

    monkeypatch.setattr(subprocess, "run", boom)
    with pytest.raises(ValueError):
        Git(tmp_path, {FILE}).show_file("zzzzzzz", FILE)


@pytest.mark.parametrize(
    "path", [TEST_FILE, "other.py", "../x", "/etc/passwd", "pkg/../pkg/quote.py"]
)
def test_an_unmapped_path_is_never_read(repo, tmp_path, monkeypatch, path):
    git, _, _, c3 = repo
    git = Git(git.clone, {FILE})  # the test file is not readable here
    calls = []
    real = subprocess.run
    monkeypatch.setattr(
        subprocess, "run", lambda *a, **k: calls.append(a) or real(*a, **k)
    )
    with pytest.raises(PathNotReadable):
        git.show_file(c3, path)
    assert calls == []


def test_a_path_missing_at_that_commit_is_reported(repo):
    git = repo[0]
    git = Git(git.clone, {FILE, "pkg/other.py"})
    with pytest.raises(PathNotReadable):
        git.show_file(repo[3], "pkg/other.py")


def test_a_missing_clone(tmp_path):
    git = Git(tmp_path / "nope", {FILE})
    with pytest.raises(CloneMissing):
        git.resolve("abcdef1")
    assert git.problem() is not None


def test_a_commit_that_is_not_in_the_clone(repo):
    git = repo[0]
    with pytest.raises(CommitMissing):
        git.resolve("abcdef1234567")


def test_author_and_subjects_between_two_commits(repo):
    git, c1, _c2, c3 = repo
    assert git.author(c3) == "Grace Dev"
    assert git.subjects(c1, c3) == ["quote: apply rates", "quote: add a note"]
    assert git.subjects(c1, c3, limit=1) == ["quote: apply rates"]
    assert git.subjects(c3, c1) == []  # nothing between in this direction


def test_subjects_are_capped_at_20(tmp_path):
    repo = Repo(tmp_path / "many")
    first = repo.commit({FILE: "x\n"}, "c0")
    for i in range(1, 26):
        last = repo.commit({FILE: f"{i}\n"}, f"c{i}")
    got = Git(repo.path, {FILE}).subjects(first, last, limit=50)
    assert len(got) == 20 and got[0] == "c25"


def test_rollback_is_new_an_ancestor_of_old_and_different(repo):
    git, c1, _c2, c3 = repo
    assert git.is_rollback(c3, c1) is True  # back to an ancestor
    assert git.is_rollback(c1, c3) is False  # forward
    assert git.is_rollback(c3, c3) is False  # the same commit
    assert git.is_rollback(c3, c3[:7]) is False  # the same, short
    assert git.is_rollback(c1, "abcdef1234567") is None  # cannot tell
    assert Git(Path("/nope"), {FILE}).is_rollback(c1, c3) is None


def test_added_lines_are_those_in_the_new_files_hunks(repo):
    git, c1, c2, c3 = repo
    assert git.line_added(c1, c3, FILE, 6) is True
    assert git.line_added(c1, c3, FILE, 5) is False
    assert git.line_added(c1, c3, FILE, 7) is True  # the note, added by c2
    assert git.line_added(c2, c3, FILE, 7) is False


def test_git_is_given_an_argument_list_with_a_timeout(repo, monkeypatch):
    git, _, _, c3 = repo
    seen = []
    real = subprocess.run

    def spy(args, **kwargs):
        seen.append((args, kwargs))
        return real(args, **kwargs)

    monkeypatch.setattr(subprocess, "run", spy)
    git.show_file(c3, FILE)
    assert seen
    for args, kwargs in seen:
        assert isinstance(args, list) and args[0] == "git"
        assert kwargs.get("shell") in (None, False)
        assert kwargs["timeout"] > 0


def test_the_module_never_fetches():
    source = Path(gitread.__file__).read_text()
    assert '"fetch"' not in source and '"pull"' not in source


# --- the mapped clone and no other repository --------------------------------


def test_a_plain_folder_inside_another_repo_is_refused(repo):
    git, c1, _, c3 = repo
    inside = git.clone / "plain"
    inside.mkdir()
    wrong = Git(inside, {FILE})
    with pytest.raises(CloneMissing):
        wrong.show_file(c3, FILE)
    with pytest.raises(CloneMissing):
        wrong.resolve(c3)
    with pytest.raises(CloneMissing):
        wrong.line_added(c1, c3, FILE, 6)
    assert wrong.is_rollback(c3, c1) is None
    assert wrong.problem() is not None


def test_a_clone_reached_through_a_symlink_is_accepted(repo, tmp_path):
    link = tmp_path / "link"
    link.symlink_to(repo[0].clone, target_is_directory=True)
    assert "base * rate" in Git(link, {FILE}).show_file(repo[3], FILE)


def test_an_inherited_git_dir_has_no_effect(repo, tmp_path, monkeypatch):
    git, _, _, c3 = repo
    other = Repo(tmp_path / "other")
    theirs = other.commit({FILE: "other\n"}, "other repo")
    monkeypatch.setenv("GIT_DIR", str(other.path / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(git.clone))
    assert "base * rate" in git.show_file(c3, FILE)
    with pytest.raises(CommitMissing):
        git.resolve(theirs)


def test_no_inherited_git_variable_reaches_any_git_call(repo, monkeypatch):
    git, c1, _, c3 = repo
    monkeypatch.setenv("GIT_DIR", "/nowhere")
    monkeypatch.setenv("GIT_CONFIG_COUNT", "0")
    seen = []
    real = subprocess.run

    def spy(args, **kwargs):
        seen.append(kwargs["env"])
        return real(args, **kwargs)

    monkeypatch.setattr(subprocess, "run", spy)
    git.show_file(c3, FILE)
    git.line_added(c1, c3, FILE, 6)
    git.author(c3)
    git.subjects(c1, c3)
    assert seen
    for env in seen:
        assert {k: v for k, v in env.items() if k.startswith("GIT_")} == {
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_OPTIONAL_LOCKS": "0",
            "GIT_NO_LAZY_FETCH": "1",
        }


# --- commands and fetches the clone's config asks for ------------------------


@pytest.fixture
def textconv(repo, tmp_path):
    """A clone whose config runs a command on .py files; it writes `marker`."""
    clone, marker = repo[0].clone, tmp_path / "marker"
    script = tmp_path / "conv.sh"
    script.write_text(f'#!/bin/sh\ntouch "{marker}"\ncat "$1"\n')
    script.chmod(0o755)
    _git(clone, "config", "diff.x.textconv", str(script))
    (clone / ".git" / "info").mkdir(exist_ok=True)
    (clone / ".git" / "info" / "attributes").write_text("*.py diff=x\n")
    return marker


def test_the_textconv_command_is_live_without_the_flag(repo, textconv):
    git, c1, _, c3 = repo
    _git(git.clone, "diff", c1, c3, "--", FILE)
    assert textconv.exists()  # else the next two tests would prove nothing


def test_diff_never_runs_a_textconv_command(repo, textconv):
    git, c1, _, c3 = repo
    assert git.line_added(c1, c3, FILE, 6) is True
    assert not textconv.exists()


def test_show_never_runs_a_textconv_command(repo, textconv):
    git, _, _, c3 = repo
    assert "base * rate" in git.show_file(c3, FILE)
    assert git.author(c3) and git.subject(c3)
    assert not textconv.exists()


def test_every_show_and_diff_is_given_no_textconv(repo, monkeypatch):
    git, c1, _, c3 = repo
    seen = []
    real = subprocess.run
    monkeypatch.setattr(
        subprocess, "run", lambda args, **k: seen.append(args) or real(args, **k)
    )
    git.show_file(c3, FILE)
    git.author(c3)
    git.subject(c3)
    git.line_added(c1, c3, FILE, 6)
    calls = [a for a in seen if "show" in a or "diff" in a]
    assert len(calls) == 4 and all("--no-textconv" in a for a in calls)
    assert all("--no-ext-diff" in a for a in calls if "diff" in a)


def test_a_partial_clone_does_not_fetch_a_missing_file(repo, tmp_path):
    origin, c3 = repo[0].clone, repo[3]
    _git(origin, "config", "uploadpack.allowFilter", "true")
    partial = tmp_path / "partial"
    _git(
        tmp_path,
        *("clone", "-q", "--no-checkout", "--filter=blob:none"),
        *(f"file://{origin}", str(partial)),
    )
    with pytest.raises(GitError):
        Git(partial, {FILE}).show_file(c3, FILE)
