"""Integration test for the 'Connect to GitHub' dashboard view: full
click-through of the scan step, with the real GitHub API call replaced
by a fake so the test runs offline."""
from pathlib import Path
from streamlit.testing.v1 import AppTest
from src import code_scan, github_connect
from tests.test_dashboard import dashboard_root  # reuse the shared fixture

APP = Path(__file__).resolve().parents[1] / "app.py"


def _connect_and_pick_repo(at, repo="balu/demo-site"):
    at.session_state["view"] = "Connect to GitHub"
    at.run()
    at.session_state["gh_token"] = "fake-token"
    at.session_state["gh_user"] = {"login": "balu", "avatar_url": ""}
    at.session_state["gh_repos"] = [repo]
    at.run()
    return at


def test_scan_finds_and_lists_issues(monkeypatch, dashboard_root):
    def fake_fetch(token, repo, ref=None, max_files=40):
        assert token == "fake-token"
        return {
            "ref": "main",
            "files": {
                "index.html": "<html><body><div><p>Hi</p></body></html>",
                "app.js": "function f() {\n  console.log('x');  \n  return 1;\n}\n",
                "clean.css": "body { color: red; }\n",
            },
            "skipped": ["logo.png"],
        }

    monkeypatch.setattr(github_connect, "fetch_repo_files", fake_fetch)

    at = AppTest.from_file(str(APP), default_timeout=30).run()
    assert not at.exception
    _connect_and_pick_repo(at)
    assert not at.exception
    assert any("Connected as balu" in m.value for m in at.markdown)

    at.button(key="gh_check_repo_btn").click().run()
    assert not at.exception

    scan = at.session_state["gh_scan"]
    assert scan["repo"] == "balu/demo-site"
    assert scan["checked"] == 3
    assert scan["skipped"] == ["logo.png"]
    assert "index.html" in scan["results"]
    assert "app.js" in scan["results"]
    assert "clean.css" not in scan["results"]  # no issues in that file

    body = " ".join(w.value for w in at.warning) + " ".join(m.value for m in at.markdown)
    assert "small issue" in body


def test_scan_clean_repo_shows_success(monkeypatch, dashboard_root):
    def fake_fetch(token, repo, ref=None, max_files=40):
        return {"ref": "main", "files": {"ok.css": "body { color: red; }\n"}, "skipped": []}

    monkeypatch.setattr(github_connect, "fetch_repo_files", fake_fetch)

    at = AppTest.from_file(str(APP), default_timeout=30).run()
    _connect_and_pick_repo(at)
    at.button(key="gh_check_repo_btn").click().run()
    assert not at.exception
    assert at.session_state["gh_scan"]["results"] == {}
    assert any("No small mistakes found" in s.value for s in at.success)


def test_scan_error_is_shown_in_plain_english(monkeypatch, dashboard_root):
    def fake_fetch(token, repo, ref=None, max_files=40):
        raise github_connect.GitHubConnectError("Could not reach GitHub. Check the internet connection and try again.")

    monkeypatch.setattr(github_connect, "fetch_repo_files", fake_fetch)

    at = AppTest.from_file(str(APP), default_timeout=30).run()
    _connect_and_pick_repo(at)
    at.button(key="gh_check_repo_btn").click().run()
    assert not at.exception
    assert any("Could not reach GitHub" in e.value for e in at.error)


def test_apply_fixes_with_all_approved_by_default(monkeypatch, dashboard_root):
    def fake_fetch(token, repo, ref=None, max_files=40):
        return {
            "ref": "main",
            "files": {"app.js": "x = 1  \nconsole.log('debug');\ny = 2\n"},
            "skipped": [],
        }

    monkeypatch.setattr(github_connect, "fetch_repo_files", fake_fetch)

    at = AppTest.from_file(str(APP), default_timeout=30).run()
    _connect_and_pick_repo(at)
    at.button(key="gh_check_repo_btn").click().run()
    assert not at.exception

    # Both fixable issues should default to checked (approved).
    checks = [c for c in at.checkbox if c.key.startswith("gh_fix_app.js_")]
    assert len(checks) == 2
    assert all(c.value is True for c in checks)

    at.button(key="gh_apply_fixes_btn").click().run()
    assert not at.exception
    scan = at.session_state["gh_scan"]
    assert scan["applied_count"] == 2
    assert scan["fixed_files"]["app.js"] == "x = 1\ny = 2\n"
    assert any("Applied 2 fix" in s.value for s in at.success)


def test_apply_fixes_respects_unchecked_issue(monkeypatch, dashboard_root):
    def fake_fetch(token, repo, ref=None, max_files=40):
        return {
            "ref": "main",
            "files": {"app.js": "x = 1  \nconsole.log('debug');\ny = 2\n"},
            "skipped": [],
        }

    monkeypatch.setattr(github_connect, "fetch_repo_files", fake_fetch)

    at = AppTest.from_file(str(APP), default_timeout=30).run()
    _connect_and_pick_repo(at)
    at.button(key="gh_check_repo_btn").click().run()

    # Un-approve the trailing-whitespace fix (line 1), keep the console.log removal (line 2).
    at.checkbox(key="gh_fix_app.js_0").uncheck().run()
    at.button(key="gh_apply_fixes_btn").click().run()
    assert not at.exception
    scan = at.session_state["gh_scan"]
    assert scan["applied_count"] == 1
    assert scan["fixed_files"]["app.js"] == "x = 1  \ny = 2\n"


def test_non_fixable_issues_have_no_checkbox(monkeypatch, dashboard_root):
    def fake_fetch(token, repo, ref=None, max_files=40):
        return {
            "ref": "main",
            "files": {"broken.js": "function f() {\n  return 1;\n"},  # missing closing brace
            "skipped": [],
        }

    monkeypatch.setattr(github_connect, "fetch_repo_files", fake_fetch)

    at = AppTest.from_file(str(APP), default_timeout=30).run()
    _connect_and_pick_repo(at)
    at.button(key="gh_check_repo_btn").click().run()
    assert not at.exception
    assert not any(c.key.startswith("gh_fix_broken.js_") for c in at.checkbox)
    assert any("needs a manual look" in m.value for m in at.markdown)
    assert any("can't be safely auto-fixed" in c.value or "None of the issues" in c.value for c in at.caption)


def test_rescanning_resets_previous_fix_selections(monkeypatch, dashboard_root):
    def fake_fetch_one(token, repo, ref=None, max_files=40):
        return {"ref": "main", "files": {"app.js": "console.log('x');\n"}, "skipped": []}

    monkeypatch.setattr(github_connect, "fetch_repo_files", fake_fetch_one)
    at = AppTest.from_file(str(APP), default_timeout=30).run()
    _connect_and_pick_repo(at)
    at.button(key="gh_check_repo_btn").click().run()
    at.checkbox(key="gh_fix_app.js_0").uncheck().run()
    assert at.session_state["gh_fix_app.js_0"] is False

    # Re-scanning should reset the old (unchecked) selection back to approved.
    at.button(key="gh_check_repo_btn").click().run()
    checks = [c for c in at.checkbox if c.key == "gh_fix_app.js_0"]
    assert checks[0].value is True


def test_send_pull_request_shows_link_on_success(monkeypatch, dashboard_root):
    def fake_fetch(token, repo, ref=None, max_files=40):
        return {"ref": "main", "files": {"app.js": "console.log('x');\n"}, "skipped": []}

    def fake_open_pr(token, repo, base_branch, fixed_files, issue_count, branch_name=None):
        assert repo == "balu/demo-site"
        assert base_branch == "main"
        assert fixed_files == {"app.js": ""}
        assert issue_count == 1
        return {"url": "https://github.com/balu/demo-site/pull/42", "number": 42, "branch": "failure-aware-ci/fixes-1"}

    monkeypatch.setattr(github_connect, "fetch_repo_files", fake_fetch)
    monkeypatch.setattr(github_connect, "open_fix_pull_request", fake_open_pr)

    at = AppTest.from_file(str(APP), default_timeout=30).run()
    _connect_and_pick_repo(at)
    at.button(key="gh_check_repo_btn").click().run()
    at.button(key="gh_apply_fixes_btn").click().run()
    assert not at.exception

    at.button(key="gh_send_pr_btn").click().run()
    assert not at.exception
    pr = at.session_state["gh_scan"]["pr"]
    assert pr["number"] == 42
    assert any("Pull request #42 opened" in s.value for s in at.success)
    assert pr["url"] == "https://github.com/balu/demo-site/pull/42"


def test_send_pull_request_error_is_shown_in_plain_english(monkeypatch, dashboard_root):
    def fake_fetch(token, repo, ref=None, max_files=40):
        return {"ref": "main", "files": {"app.js": "console.log('x');\n"}, "skipped": []}

    def fake_open_pr(token, repo, base_branch, fixed_files, issue_count, branch_name=None):
        raise github_connect.GitHubConnectError("GitHub refused that request. This is usually a rate limit, or the key is missing a needed permission.")

    monkeypatch.setattr(github_connect, "fetch_repo_files", fake_fetch)
    monkeypatch.setattr(github_connect, "open_fix_pull_request", fake_open_pr)

    at = AppTest.from_file(str(APP), default_timeout=30).run()
    _connect_and_pick_repo(at)
    at.button(key="gh_check_repo_btn").click().run()
    at.button(key="gh_apply_fixes_btn").click().run()
    at.button(key="gh_send_pr_btn").click().run()
    assert not at.exception
    assert any("rate limit" in e.value for e in at.error)
    assert at.session_state["gh_scan"]["pr"] is None


def test_rescanning_clears_old_pull_request_state(monkeypatch, dashboard_root):
    def fake_fetch(token, repo, ref=None, max_files=40):
        return {"ref": "main", "files": {"app.js": "console.log('x');\n"}, "skipped": []}

    def fake_open_pr(token, repo, base_branch, fixed_files, issue_count, branch_name=None):
        return {"url": "https://github.com/balu/demo-site/pull/1", "number": 1, "branch": "b"}

    monkeypatch.setattr(github_connect, "fetch_repo_files", fake_fetch)
    monkeypatch.setattr(github_connect, "open_fix_pull_request", fake_open_pr)

    at = AppTest.from_file(str(APP), default_timeout=30).run()
    _connect_and_pick_repo(at)
    at.button(key="gh_check_repo_btn").click().run()
    at.button(key="gh_apply_fixes_btn").click().run()
    at.button(key="gh_send_pr_btn").click().run()
    assert at.session_state["gh_scan"]["pr"] is not None

    at.button(key="gh_check_repo_btn").click().run()
    assert at.session_state["gh_scan"]["pr"] is None


def test_disconnect_clears_session_state(dashboard_root):
    at = AppTest.from_file(str(APP), default_timeout=30).run()
    _connect_and_pick_repo(at)
    assert at.session_state["gh_token"] == "fake-token"
    at.button(key="gh_disconnect_btn").click().run()
    assert not at.exception
    assert "gh_token" not in at.session_state
    assert "gh_repos" not in at.session_state
