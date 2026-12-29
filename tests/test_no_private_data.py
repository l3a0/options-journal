"""No private trade data in the repository, and proof that the check would see some."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from options_journal import leaks

ROOT = Path(__file__).resolve().parents[1]
REAL = "ZZ" + "ZZ"  # stands for a real symbol, split so this file passes its own check


def tracked_files():
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        capture_output=True,
        check=True,
    )
    return [name for name in listed.stdout.decode().split("\0") if (ROOT / name).is_file()]


def test_no_file_holds_private_data():
    names = tracked_files()
    assert "src/options_journal/web/template.html" in names
    assert [x for name in names for x in leaks.check_file(name, (ROOT / name).read_bytes())] == []


@pytest.mark.parametrize(
    "text",
    [
        f"{REAL}  260417C00220000",
        f"{REAL}260417C220",
        f"{REAL} 220/230C 04-17",
        f"{REAL} 220P",
        f"{REAL}\n220P",
        f"{REAL} 222.5p",
        f"{REAL} 220 C",
        f"{REAL} $220 put",
        f"{REAL} 4/17 220C",
        f"{REAL} Apr 17 220 call",
        f"{REAL} 2026-04-17 C 220",
        f"{REAL} 04-17 P (2 legs)",
        f'"underlying": "{REAL}"',
        "1234abcd-" + "12ab-34cd-56ef-1234567890ab",
        "1234ABCD-" + "12AB-34CD-56EF-1234567890AB",
        "/Users" + "/someone/trades",
        "/home" + "/someone/trades",
        "AKIA" + "ABCDEFGHIJKLMNOP",
        "ASIA" + "ABCDEFGHIJKLMNOP",
        "arn:aws:iam::" + "123456789012:role/x",
        "/System/Volumes/Data/Users" + "/someone/trades",
        "file:///Users" + "/someone/trades",
        "computer:///sessions" + "/some-name/page",
        "file:///System/Volumes/Data/Users" + "/someone/trades",
        "sqlite:////Users" + "/someone/trades",
        "$ROOT//home" + "/someone/trades",
        "vscode://file/Users" + "/someone/trades",
        "file://localhost/Users" + "/someone/trades",
        f"{REAL}1 270115C00200000",
        f"SOLD -2 {REAL} 100 15 JAN 27 250 CALL @3.10",
        f"{REAL} 100 (Weeklys) 15 JAN 27 250 PUT",
        f"{REAL} Jan 15 2027 250 Call",
        f"{REAL} Jan 15, 2027 $250 Call",
        f"{REAL} APR 17 '26 $220 Put",
        f"{REAL} 17APR26 220 P",
        f"{{ underlying: '{REAL}', strike: 220 }}",
        f"leg(symbol='{REAL}', strike=220)",
        f"market: '{REAL} 90/95'",
        "sold in My Broker today",
        "my_broker_total = 1",
        "the my-broker side",
        "MyBroker",
        "saved as QX-7_activities",
        "sold in my\nbroker today",
        "account QX-7",
    ],
)
def test_private_shapes_are_seen_and_not_repeated(text):
    (found,) = leaks.leaks_in(f"first line\n{text}", ["My Broker", "QX-7"])
    assert found.startswith("line 2: ")
    assert REAL not in found
    assert "Broker" not in found


@pytest.mark.parametrize(
    "text",
    [
        "HTTP 404 and RFC 3339",
        "Bump actions/checkout from 7 to 8",
        "https://example.com/home/forms.html",
        "OPTIONEXPIRATION",  # holds the account name IRA
        "PR 12 closes it",
    ],
)
def test_ordinary_text_passes(text):
    assert leaks.leaks_in(text, ["IRA"]) == []


def settings(folder):
    accounts = [{"id": "QX-7", "label": "My Broker"}]
    path = folder / "settings.json"
    storage = {"bucket": "my-bucket", "profile": "p"}
    path.write_text(json.dumps({"accounts": accounts, "storage": storage}), "utf-8")
    return path


def test_the_settings_give_the_private_names(tmp_path):
    assert leaks.private_words(settings(tmp_path)) == {"My Broker", "QX-7", "my-bucket"}


@pytest.mark.parametrize(
    "name",
    ["seed.json", "docs/page.png", "docs/x.html", "notes.txt", "trades.csv", "journal.sqlite"],
)
def test_a_file_that_can_hold_trades_is_refused(name):
    assert leaks.check_file(name, b"")


def test_a_file_that_cannot_be_read_as_text_is_refused():
    assert leaks.check_file("notes.md", f"{REAL} 220P".encode("utf-16"))


class Repo:
    """A repository with a published first commit and a bare one to push to."""

    def __init__(self, folder):
        self.folder = folder / "work"
        self.config = settings(folder)
        self.public = folder / "public"
        subprocess.run(["git", "init", "-q", "--bare", folder / "public"], check=True)
        subprocess.run(["git", "init", "-q", "-b", "main", self.folder], check=True)
        self.git("remote", "add", "public", str(folder / "public"))
        self.commit("start")
        self.git("push", "-q", "public", "main")

    def git(self, *args, check=True, env=None):
        who = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
        command = ["git", *who, *args]
        return subprocess.run(
            command, cwd=self.folder, capture_output=True, text=True, check=check, env=env
        )

    def commit(self, message, name="notes.md", text="fine"):
        path = self.folder / name
        path.parent.mkdir(exist_ok=True)
        self.count = getattr(self, "count", 0) + 1
        path.write_text(f"{text}\n{self.count}", "utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def check(self, *refs, remote="public"):
        """Run the check the way the hook does. Returns what it refused.

        A ref is pushed under its own name, or `local:remote` as git writes it. An empty local
        part deletes the remote one.
        """
        lines = []
        for ref in refs or ["refs/heads/main"]:
            local, _, target = ref.partition(":")
            commit = self.git("rev-parse", local).stdout.strip() if local else "0" * 40
            lines.append(f"{local or '(delete)'} {commit} {target or local} {'0' * 40}")
        ran = subprocess.run(
            [
                *(sys.executable, "-m", "options_journal.leaks"),
                *("name", self.folder.parent / remote, "--config", self.config),
            ],
            cwd=self.folder,
            input="\n".join(lines),
            capture_output=True,
            text=True,
        )
        assert ran.returncode == (1 if ran.stderr else 0), ran.stderr
        return ran.stderr


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)  # so a signing key or a hook stays out
    return Repo(tmp_path)


def test_a_clean_push_passes(repo):
    repo.commit("more")
    assert repo.check() == ""


@pytest.mark.parametrize("leak", [f"{REAL} 220P", f"{REAL}-220P", "My Broker", "test_my_broker"])
@pytest.mark.parametrize("where", ["message", "text", "name"])
def test_a_leak_anywhere_in_a_commit_stops_the_push(repo, leak, where):
    if leak == f"{REAL}-220P" and where != "name":
        return  # a dash between the parts is how a file is named, not how a trade is written
    place = {"message": f"add {leak}"} if where == "message" else {"message": "add"}
    if where == "text":
        place |= {"name": "new.md", "text": leak}
    if where == "name":
        place |= {"name": f"{leak}.md"}
    repo.commit(**place)
    assert "Stopped" in repo.check()


def test_a_private_name_as_a_commit_author_stops_the_push(repo):
    author = "--author=My Broker <t@example.com>"
    repo.git("commit", "-q", "--allow-empty", "-m", "add", author)
    assert "message line" in repo.check()


def test_a_private_name_as_a_committer_stops_the_push(repo):
    author = "--author=t <t@example.com>"
    who = os.environ | {"GIT_COMMITTER_NAME": "My Broker"}
    repo.git("commit", "-q", "--allow-empty", "-m", "add", author, env=who)
    assert "message line" in repo.check()


def test_without_the_settings_the_shapes_are_still_checked_and_it_says_so(repo):
    repo.config.unlink()
    repo.commit("add", text=f"{REAL} 220P")
    said = repo.check()
    assert "real account names go unchecked" in said
    assert "Stopped" in said


def test_a_leak_cleaned_off_the_remote_is_not_let_back(repo):
    repo.commit("add", text=f"{REAL} 220P")
    repo.git("push", "-q", "public", "main")
    assert repo.check() == ""
    # Someone else puts the branch back, and this clone still remembers the leak as public.
    subprocess.run(["git", "update-ref", "refs/heads/main", "main~1"], cwd=repo.public, check=True)
    assert "Stopped" in repo.check()


def test_a_clone_behind_the_remote_is_told_to_fetch(repo, tmp_path):
    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-q", repo.public, other], check=True)
    who = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    make = ["commit", "-q", "--allow-empty", "-m", "x"]
    subprocess.run(["git", *who, *make], cwd=other, check=True)
    subprocess.run(["git", "push", "-q"], cwd=other, check=True)
    repo.commit("fine")
    assert repo.check() == ""
    repo.commit("add", text=f"{REAL} 220P")
    assert "run git fetch" in repo.check()
    # Up to date again, but for the merge commit GitHub makes for a pull request.
    repo.git("fetch", "-q", "public")
    theirs = ["git", "-C", other]
    subprocess.run([*theirs, *who, *make], check=True)
    subprocess.run([*theirs, "push", "-q", "origin", "HEAD:refs/pull/1/merge"], check=True)
    assert "an option on a symbol" in repo.check()
    assert "git fetch" not in repo.check()


def test_a_remote_that_does_not_answer_stops_the_push(repo):
    assert "could not say what is public" in repo.check(remote="gone")


def test_a_leak_a_later_commit_removes_still_stops_the_push(repo):
    repo.commit("add", text=f"{REAL} 220P")
    repo.commit("take it out")
    assert "notes.md line 1" in repo.check()


def test_a_leak_typed_into_a_merge_stops_the_push(repo):
    repo.git("switch", "-q", "-c", "side")
    repo.commit("side", name="side.md")
    repo.git("switch", "-q", "main")
    repo.commit("ahead", name="ahead.md")
    repo.git("merge", "-q", "--no-ff", "--no-commit", "side")
    (repo.folder / "side.md").write_text(f"{REAL} 220P", "utf-8")
    repo.git("add", "-A")
    repo.git("commit", "-q", "-m", "merge")
    assert "side.md line 1" in repo.check()


def test_every_ref_in_a_push_is_read(repo):
    repo.git("tag", "-a", "v1", "-m", f"closed {REAL} 220P")
    assert "tag message" in repo.check("refs/heads/main", "refs/tags/v1")
    # A tag can point at another tag, and each has its own message.
    repo.git("tag", "-a", "v2", "-m", "fine", "v1")
    assert "tag message" in repo.check("refs/tags/v2")


@pytest.mark.parametrize("name", ["fix-QX-7", "fix/my-broker", f"fix/{REAL}-220P"])
def test_the_public_name_of_a_branch_is_read(repo, name):
    assert "name of a branch" in repo.check(f"refs/heads/main:refs/heads/{name}")
    assert "name of a branch" in repo.check(":refs/heads/old", f"refs/heads/main:refs/heads/{name}")


def test_a_tag_on_a_file_is_refused_because_no_commit_holds_it(repo):
    blob = repo.git("rev-parse", "main:notes.md").stdout.strip()
    repo.git("tag", "file", blob)
    assert "is not a commit" in repo.check("refs/tags/file")


def test_a_commit_on_another_remote_is_not_yet_public(repo, tmp_path):
    subprocess.run(["git", "init", "-q", "--bare", tmp_path / "backup"], check=True)
    repo.git("remote", "add", "backup", str(tmp_path / "backup"))
    repo.commit("add", text=f"{REAL} 220P")
    repo.git("push", "-q", "backup", "main")
    assert "Stopped" in repo.check()
    assert repo.check(remote="backup") == ""


def test_the_hook_itself_stops_git_push(repo):
    repo.git("config", "core.hooksPath", str(ROOT / ".githooks"))
    repo.commit("add", text=f"{REAL} 220P")
    # The hook runs in the repository being pushed, so uv is told where the project is.
    pushed = repo.git(
        "push", "public", "main", check=False, env=os.environ | {"UV_PROJECT": str(ROOT)}
    )
    assert pushed.returncode != 0
    assert "Stopped, because this would publish" in pushed.stderr
    repo.git("reset", "-q", "--hard", "HEAD~1")
    repo.commit("fine")
    repo.git("push", "public", "main", env=os.environ | {"UV_PROJECT": str(ROOT)})


def test_text_for_an_issue_can_be_checked(tmp_path):
    def check(text):
        command = [sys.executable, "-m", "options_journal.leaks", "--text"]
        config = ["--config", settings(tmp_path)]
        return subprocess.run([*command, *config], input=text, text=True, capture_output=True)

    assert check("The trades matched.").returncode == 0
    assert check("My Broker matched.").returncode == 1
