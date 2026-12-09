"""Live GitHub connection for the in-dashboard "check my repo" feature.

This is deliberately separate from src/github_features.py, which is a
read-only, GET-only collector used by the offline training pipeline and
is kept exactly as audited. This module instead speaks to the real
GitHub API on behalf of the person using the dashboard, using their own
personal access token:

- the token lives only in memory for the browser session
  (st.session_state), never written to disk or logged
- every function raises GitHubConnectError with a plain-English message
  on failure, safe to show directly in the UI (never includes the token)
"""
import base64
import json
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from src.code_scan import SUPPORTED_EXTENSIONS

API = "https://api.github.com"
TIMEOUT_SECONDS = 20

# Keep a repo check fast and small — this is a mini-project tool, not a
# bulk code-scanning service.
MAX_FILES = 40
MAX_FILE_BYTES = 200_000
_SKIP_DIR_PARTS = {"node_modules", ".git", "dist", "build", "vendor", "venv", ".venv", "__pycache__"}


class GitHubConnectError(Exception):
    """A GitHub problem with a message that is already safe to show the user."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def _headers(token):
    return {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "failure-aware-ci-dashboard",
        "Authorization": f"Bearer {token}",
    }


def _request(method, path, token, body=None):
    if not token:
        raise GitHubConnectError("No GitHub key is connected yet.")
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = Request(API + path, data=data, headers=_headers(token), method=method)
    try:
        with urlopen(req, timeout=TIMEOUT_SECONDS) as response:
            payload = response.read()
            return json.loads(payload) if payload else None
    except HTTPError as exc:
        if exc.code == 401:
            raise GitHubConnectError(
                "That key was not accepted. Check you copied the whole key and that it has not expired.", status=401
            ) from None
        if exc.code == 403:
            raise GitHubConnectError(
                "GitHub refused that request. This is usually a rate limit, or the key is missing a needed permission.", status=403
            ) from None
        if exc.code == 404:
            raise GitHubConnectError("GitHub could not find that repository or item.", status=404) from None
        if exc.code == 422:
            raise GitHubConnectError("GitHub rejected that request as invalid (nothing was changed).", status=422) from None
        raise GitHubConnectError(f"GitHub returned an error (HTTP {exc.code}).", status=exc.code) from None
    except URLError:
        raise GitHubConnectError("Could not reach GitHub. Check the internet connection and try again.") from None


def whoami(token):
    """Return {'login', 'avatar_url'} for the token's owner, or raise GitHubConnectError."""
    user = _request("GET", "/user", token)
    return {"login": user["login"], "avatar_url": user.get("avatar_url", "")}


def list_repos(token, limit=100):
    """Return full_names of repos this token's owner can access, most-recently-used first."""
    per_page = max(1, min(limit, 100))
    repos = _request(
        "GET",
        f"/user/repos?per_page={per_page}&sort=updated&affiliation=owner,collaborator",
        token,
    )
    return [r["full_name"] for r in repos]


def default_branch(token, repo):
    """Return the repository's default branch name, e.g. 'main'."""
    info = _request("GET", f"/repos/{repo}", token)
    return info["default_branch"]


def _is_checkable_path(path):
    parts = path.split("/")
    if any(part in _SKIP_DIR_PARTS for part in parts):
        return False
    return path.lower().endswith(SUPPORTED_EXTENSIONS)


def list_source_files(token, repo, ref, max_files=MAX_FILES):
    """Return [{'path','size'}] for small, checkable source files on `ref`, sorted by path."""
    tree = _request("GET", f"/repos/{repo}/git/trees/{ref}?recursive=1", token)
    if tree.get("truncated"):
        pass  # very large repo: we still only take the first matching files below, by design
    entries = [
        {"path": item["path"], "size": item.get("size", 0)}
        for item in tree.get("tree", [])
        if item.get("type") == "blob"
        and _is_checkable_path(item["path"])
        and item.get("size", 0) <= MAX_FILE_BYTES
    ]
    entries.sort(key=lambda e: e["path"])
    return entries[:max_files]


def get_file_text(token, repo, path, ref):
    """Return a file's text content, or None if it isn't decodable as UTF-8 text."""
    data = _request("GET", f"/repos/{repo}/contents/{path}?ref={ref}", token)
    if data.get("encoding") != "base64" or "content" not in data:
        return None
    try:
        raw = base64.b64decode(data["content"])
        return raw.decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return None


def fetch_repo_files(token, repo, ref=None, max_files=MAX_FILES):
    """Pull a bounded set of a repo's checkable source files.

    Returns {'ref': str, 'files': {path: content}, 'skipped': [path, ...]}.
    'skipped' covers files the listing found but that turned out to be
    binary, undecodable, or unreachable — never includes a reason that
    could leak anything about the token.
    """
    ref = ref or default_branch(token, repo)
    entries = list_source_files(token, repo, ref, max_files=max_files)
    files, skipped = {}, []
    for entry in entries:
        text = get_file_text(token, repo, entry["path"], ref)
        if text is None:
            skipped.append(entry["path"])
        else:
            files[entry["path"]] = text
    return {"ref": ref, "files": files, "skipped": skipped}


# ----------------------------------------------------------------------
# Writing back: everything below only runs once the person has approved
# specific fixes in the dashboard. It never touches the base branch
# directly — it always creates a new branch and opens a pull request,
# so nothing changes on GitHub until the person reviews and merges it
# themselves.
# ----------------------------------------------------------------------

def _branch_head_sha(token, repo, branch):
    ref = _request("GET", f"/repos/{repo}/git/ref/heads/{branch}", token)
    return ref["object"]["sha"]


def create_branch(token, repo, base_branch, new_branch):
    """Create `new_branch` pointing at the current tip of `base_branch`."""
    sha = _branch_head_sha(token, repo, base_branch)
    _request("POST", f"/repos/{repo}/git/refs", token, body={"ref": f"refs/heads/{new_branch}", "sha": sha})


def update_file(token, repo, path, content, message, branch):
    """Create or update one file on `branch` with new text content."""
    try:
        existing = _request("GET", f"/repos/{repo}/contents/{path}?ref={branch}", token)
        sha = existing.get("sha")
    except GitHubConnectError as exc:
        if exc.status != 404:
            raise
        sha = None  # file does not exist yet on this branch; GitHub will create it
    body = {"message": message, "content": base64.b64encode(content.encode("utf-8")).decode("ascii"), "branch": branch}
    if sha:
        body["sha"] = sha
    _request("PUT", f"/repos/{repo}/contents/{path}", token, body=body)


def create_pull_request(token, repo, title, body, head, base):
    """Open a pull request from `head` into `base`. Returns {'url','number'}."""
    pr = _request("POST", f"/repos/{repo}/pulls", token, body={"title": title, "body": body, "head": head, "base": base})
    return {"url": pr["html_url"], "number": pr["number"]}


def open_fix_pull_request(token, repo, base_branch, fixed_files, issue_count, branch_name=None):
    """Create a branch with the approved fixes and open a pull request for them.

    fixed_files: {path: new_content}. Returns {'url', 'number', 'branch'}.
    Nothing here touches base_branch directly.
    """
    if not fixed_files:
        raise GitHubConnectError("There are no approved fixes to send.")
    branch_name = branch_name or f"failure-aware-ci/fixes-{int(time.time())}"
    create_branch(token, repo, base_branch, branch_name)
    for path, content in fixed_files.items():
        update_file(token, repo, path, content, "Fix small issues found by Failure-aware CI", branch_name)
    files_word = "file" if len(fixed_files) == 1 else "files"
    body = (
        f"Automated pull request from the Failure-aware CI dashboard.\n\n"
        f"Applied {issue_count} approved fix(es) across {len(fixed_files)} {files_word}:\n\n"
        + "\n".join(f"- `{path}`" for path in sorted(fixed_files)) +
        "\n\nEvery fix here was explicitly approved before this PR was opened. "
        "All of your normal required checks still run on this PR as usual."
    )
    pr = create_pull_request(
        token, repo,
        title=f"Fix {issue_count} small issue(s) found by Failure-aware CI",
        body=body, head=branch_name, base=base_branch,
    )
    return {"url": pr["url"], "number": pr["number"], "branch": branch_name}
