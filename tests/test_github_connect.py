"""Unit tests for src/github_connect.py. No real network calls are made:
urllib.request.urlopen is patched so these run offline and fast."""
import base64
import json
from urllib.error import HTTPError, URLError
import pytest
from src import github_connect as gc


class FakeResponse:
    def __init__(self, payload):
        self._payload = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_whoami_returns_login_and_avatar(monkeypatch):
    def fake_urlopen(req, timeout=None):
        assert req.full_url == "https://api.github.com/user"
        assert req.headers["Authorization"] == "Bearer secret-token"
        return FakeResponse({"login": "balu", "avatar_url": "https://example.com/a.png"})

    monkeypatch.setattr(gc, "urlopen", fake_urlopen)
    result = gc.whoami("secret-token")
    assert result == {"login": "balu", "avatar_url": "https://example.com/a.png"}


def test_list_repos_returns_full_names(monkeypatch):
    def fake_urlopen(req, timeout=None):
        assert "/user/repos" in req.full_url
        return FakeResponse([
            {"full_name": "balu/failure-aware-ci"},
            {"full_name": "balu/other-repo"},
        ])

    monkeypatch.setattr(gc, "urlopen", fake_urlopen)
    result = gc.list_repos("secret-token")
    assert result == ["balu/failure-aware-ci", "balu/other-repo"]


def test_no_token_raises_plain_english_error():
    with pytest.raises(gc.GitHubConnectError, match="No GitHub key"):
        gc.whoami(None)


def test_bad_token_raises_plain_english_401(monkeypatch):
    def fake_urlopen(req, timeout=None):
        raise HTTPError(req.full_url, 401, "Unauthorized", {}, None)

    monkeypatch.setattr(gc, "urlopen", fake_urlopen)
    with pytest.raises(gc.GitHubConnectError, match="not accepted"):
        gc.whoami("bad-token")


def test_rate_limit_raises_plain_english_403(monkeypatch):
    def fake_urlopen(req, timeout=None):
        raise HTTPError(req.full_url, 403, "Forbidden", {}, None)

    monkeypatch.setattr(gc, "urlopen", fake_urlopen)
    with pytest.raises(gc.GitHubConnectError, match="rate limit"):
        gc.list_repos("some-token")


def test_network_down_raises_plain_english_error(monkeypatch):
    def fake_urlopen(req, timeout=None):
        raise URLError("no network")

    monkeypatch.setattr(gc, "urlopen", fake_urlopen)
    with pytest.raises(gc.GitHubConnectError, match="Could not reach GitHub"):
        gc.whoami("some-token")


def test_error_messages_never_contain_the_token(monkeypatch):
    def fake_urlopen(req, timeout=None):
        raise HTTPError(req.full_url, 401, "Unauthorized", {}, None)

    monkeypatch.setattr(gc, "urlopen", fake_urlopen)
    try:
        gc.whoami("super-secret-value-12345")
    except gc.GitHubConnectError as exc:
        assert "super-secret-value-12345" not in str(exc)


def test_default_branch_reads_repo_info(monkeypatch):
    def fake_urlopen(req, timeout=None):
        assert req.full_url == "https://api.github.com/repos/balu/site"
        return FakeResponse({"default_branch": "main"})

    monkeypatch.setattr(gc, "urlopen", fake_urlopen)
    assert gc.default_branch("tok", "balu/site") == "main"


def _tree_response(entries, truncated=False):
    return FakeResponse({"tree": entries, "truncated": truncated})


def test_list_source_files_filters_by_extension_and_size(monkeypatch):
    def fake_urlopen(req, timeout=None):
        return _tree_response([
            {"path": "index.html", "type": "blob", "size": 500},
            {"path": "style.css", "type": "blob", "size": 500},
            {"path": "logo.png", "type": "blob", "size": 500},
            {"path": "huge.js", "type": "blob", "size": gc.MAX_FILE_BYTES + 1},
            {"path": "README.md", "type": "blob", "size": 100},
            {"path": "src", "type": "tree", "size": 0},
        ])

    monkeypatch.setattr(gc, "urlopen", fake_urlopen)
    entries = gc.list_source_files("tok", "balu/site", "main")
    paths = [e["path"] for e in entries]
    assert paths == ["index.html", "style.css"]


def test_list_source_files_skips_excluded_directories(monkeypatch):
    def fake_urlopen(req, timeout=None):
        return _tree_response([
            {"path": "node_modules/lib/index.js", "type": "blob", "size": 100},
            {"path": "app.js", "type": "blob", "size": 100},
        ])

    monkeypatch.setattr(gc, "urlopen", fake_urlopen)
    entries = gc.list_source_files("tok", "balu/site", "main")
    assert [e["path"] for e in entries] == ["app.js"]


def test_list_source_files_respects_max_files(monkeypatch):
    def fake_urlopen(req, timeout=None):
        return _tree_response([{"path": f"f{i}.js", "type": "blob", "size": 10} for i in range(10)])

    monkeypatch.setattr(gc, "urlopen", fake_urlopen)
    entries = gc.list_source_files("tok", "balu/site", "main", max_files=3)
    assert len(entries) == 3


def test_get_file_text_decodes_base64(monkeypatch):
    encoded = base64.b64encode(b"console.log('hi')\n").decode("ascii")

    def fake_urlopen(req, timeout=None):
        return FakeResponse({"encoding": "base64", "content": encoded})

    monkeypatch.setattr(gc, "urlopen", fake_urlopen)
    text = gc.get_file_text("tok", "balu/site", "app.js", "main")
    assert text == "console.log('hi')\n"


def test_get_file_text_returns_none_for_undecodable_binary(monkeypatch):
    def fake_urlopen(req, timeout=None):
        return FakeResponse({"encoding": "none"})

    monkeypatch.setattr(gc, "urlopen", fake_urlopen)
    assert gc.get_file_text("tok", "balu/site", "image.png", "main") is None


def test_fetch_repo_files_end_to_end(monkeypatch):
    calls = {"n": 0}

    def fake_urlopen(req, timeout=None):
        calls["n"] += 1
        url = req.full_url
        if url.endswith("/repos/balu/site"):
            return FakeResponse({"default_branch": "main"})
        if "/git/trees/" in url:
            return _tree_response([
                {"path": "index.html", "type": "blob", "size": 50},
                {"path": "broken.css", "type": "blob", "size": 50},
            ])
        if "index.html" in url:
            encoded = base64.b64encode(b"<html></html>\n").decode("ascii")
            return FakeResponse({"encoding": "base64", "content": encoded})
        if "broken.css" in url:
            return FakeResponse({"encoding": "none"})  # simulate undecodable
        raise AssertionError(f"unexpected url {url}")

    monkeypatch.setattr(gc, "urlopen", fake_urlopen)
    result = gc.fetch_repo_files("tok", "balu/site")
    assert result["ref"] == "main"
    assert result["files"] == {"index.html": "<html></html>\n"}
    assert result["skipped"] == ["broken.css"]


# ---------------------------------------------------------------- write-side (Step 5)

def test_create_branch_reads_base_sha_then_creates_ref(monkeypatch):
    calls = []

    def fake_urlopen(req, timeout=None):
        calls.append((req.get_method(), req.full_url, req.data))
        if req.full_url.endswith("/git/ref/heads/main"):
            return FakeResponse({"object": {"sha": "base-sha-123"}})
        if req.full_url.endswith("/git/refs") and req.get_method() == "POST":
            body = json.loads(req.data)
            assert body == {"ref": "refs/heads/fix-branch", "sha": "base-sha-123"}
            return FakeResponse({"ref": "refs/heads/fix-branch"})
        raise AssertionError(f"unexpected call {req.get_method()} {req.full_url}")

    monkeypatch.setattr(gc, "urlopen", fake_urlopen)
    gc.create_branch("tok", "balu/site", "main", "fix-branch")
    assert ("GET", "https://api.github.com/repos/balu/site/git/ref/heads/main", None) in calls


def test_update_file_updates_existing_file_with_its_sha(monkeypatch):
    def fake_urlopen(req, timeout=None):
        if req.get_method() == "GET":
            return FakeResponse({"sha": "existing-sha-1"})
        assert req.get_method() == "PUT"
        body = json.loads(req.data)
        assert body["sha"] == "existing-sha-1"
        assert body["branch"] == "fix-branch"
        assert base64.b64decode(body["content"]).decode("utf-8") == "fixed content\n"
        return FakeResponse({"content": {"sha": "new-sha"}})

    monkeypatch.setattr(gc, "urlopen", fake_urlopen)
    gc.update_file("tok", "balu/site", "app.js", "fixed content\n", "Fix stuff", "fix-branch")


def test_update_file_creates_new_file_when_not_found(monkeypatch):
    def fake_urlopen(req, timeout=None):
        if req.get_method() == "GET":
            raise HTTPError(req.full_url, 404, "Not Found", {}, None)
        body = json.loads(req.data)
        assert "sha" not in body
        return FakeResponse({"content": {"sha": "brand-new"}})

    monkeypatch.setattr(gc, "urlopen", fake_urlopen)
    gc.update_file("tok", "balu/site", "new.js", "hello\n", "Add file", "fix-branch")


def test_update_file_reraises_non_404_errors_from_the_lookup(monkeypatch):
    def fake_urlopen(req, timeout=None):
        if req.get_method() == "GET":
            raise HTTPError(req.full_url, 403, "Forbidden", {}, None)
        raise AssertionError("should not attempt PUT when the lookup fails with a non-404 error")

    monkeypatch.setattr(gc, "urlopen", fake_urlopen)
    with pytest.raises(gc.GitHubConnectError, match="rate limit"):
        gc.update_file("tok", "balu/site", "app.js", "x\n", "Fix", "fix-branch")


def test_create_pull_request_returns_url_and_number(monkeypatch):
    def fake_urlopen(req, timeout=None):
        assert req.get_method() == "POST"
        body = json.loads(req.data)
        assert body == {"title": "t", "body": "b", "head": "fix-branch", "base": "main"}
        return FakeResponse({"html_url": "https://github.com/balu/site/pull/7", "number": 7})

    monkeypatch.setattr(gc, "urlopen", fake_urlopen)
    result = gc.create_pull_request("tok", "balu/site", "t", "b", "fix-branch", "main")
    assert result == {"url": "https://github.com/balu/site/pull/7", "number": 7}


def test_open_fix_pull_request_full_flow(monkeypatch):
    calls = []

    def fake_urlopen(req, timeout=None):
        calls.append((req.get_method(), req.full_url))
        url, method = req.full_url, req.get_method()
        if url.endswith("/git/ref/heads/main"):
            return FakeResponse({"object": {"sha": "base-sha"}})
        if url.endswith("/git/refs") and method == "POST":
            return FakeResponse({"ref": "refs/heads/failure-aware-ci/fixes-1"})
        if "/contents/" in url and method == "GET":
            return FakeResponse({"sha": "old-sha"})
        if "/contents/" in url and method == "PUT":
            return FakeResponse({"content": {"sha": "new-sha"}})
        if url.endswith("/pulls") and method == "POST":
            return FakeResponse({"html_url": "https://github.com/balu/site/pull/9", "number": 9})
        raise AssertionError(f"unexpected call {method} {url}")

    monkeypatch.setattr(gc, "urlopen", fake_urlopen)
    result = gc.open_fix_pull_request(
        "tok", "balu/site", "main",
        fixed_files={"app.js": "fixed\n", "index.html": "<html></html>\n"},
        issue_count=3,
        branch_name="failure-aware-ci/fixes-1",
    )
    assert result == {"url": "https://github.com/balu/site/pull/9", "number": 9, "branch": "failure-aware-ci/fixes-1"}
    methods_and_urls = [c for c in calls]
    assert any(m == "POST" and u.endswith("/pulls") for m, u in methods_and_urls)
    assert sum(1 for m, u in methods_and_urls if m == "PUT" and "/contents/" in u) == 2


def test_open_fix_pull_request_rejects_empty_fixes():
    with pytest.raises(gc.GitHubConnectError, match="no approved fixes"):
        gc.open_fix_pull_request("tok", "balu/site", "main", fixed_files={}, issue_count=0)
