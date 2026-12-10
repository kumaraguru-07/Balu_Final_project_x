"""Finds small, safe-to-explain mistakes in source files.

This is deliberately narrow in scope: it looks for the kind of small,
unambiguous slip-ups a person would want pointed out before their code
runs in CI — not deep logic bugs, which need real judgement and are out
of scope for this project. Every issue has a short, plain-English
message and is marked `fixable=True` only when applying the fix is
completely safe and unambiguous (for example: stripping trailing
whitespace). Anything that needs a judgement call is reported but never
marked fixable.
"""
import ast
import re
from dataclasses import dataclass
from typing import Optional

MAX_ISSUES_PER_FILE = 8


@dataclass
class Issue:
    path: str
    line: Optional[int]
    message: str
    fixable: bool = False
    kind: Optional[str] = None  # how to fix it, used only by apply_fixes; None when not fixable


def _cap(path, issues):
    if len(issues) <= MAX_ISSUES_PER_FILE:
        return issues
    extra = len(issues) - MAX_ISSUES_PER_FILE
    kept = issues[:MAX_ISSUES_PER_FILE]
    kept.append(Issue(path, None, f"... and {extra} more issue(s) like the above in this file.", False))
    return kept


def _trailing_whitespace(path, content):
    issues = []
    for lineno, line in enumerate(content.splitlines(), start=1):
        stripped = line.rstrip(" \t")
        if stripped != line:
            issues.append(Issue(path, lineno, "This line has extra spaces or tabs at the end.", True, kind="strip_trailing_ws"))
    return issues


def _bracket_balance(path, content, pairs=(("(", ")"), ("{", "}"), ("[", "]"))):
    issues = []
    for open_ch, close_ch in pairs:
        opens = content.count(open_ch)
        closes = content.count(close_ch)
        if opens != closes:
            which = {"(": "round brackets ( )", "{": "curly braces { }", "[": "square brackets [ ]"}[open_ch]
            issues.append(Issue(path, None,
                f"The {which} don't match up ({opens} opening vs {closes} closing) — likely one is missing.", False))
    return issues


def _scan_python(path, content):
    issues = _trailing_whitespace(path, content)
    try:
        tree = ast.parse(content, filename=path)
    except SyntaxError as exc:
        issues.append(Issue(path, exc.lineno, "Python could not understand this file — there is a syntax mistake near this line.", False))
        return _cap(path, issues)

    imported = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                name = (alias.asname or alias.name).split(".")[0]
                imported[name] = node.lineno
        elif isinstance(node, ast.ImportFrom):
            if node.module is None or any(a.name == "*" for a in node.names):
                continue
            for alias in node.names:
                name = alias.asname or alias.name
                imported[name] = node.lineno

    used = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            used.add(node.id)
        elif isinstance(node, ast.Attribute):
            base = node
            while isinstance(base, ast.Attribute):
                base = base.value
            if isinstance(base, ast.Name):
                used.add(base.id)

    for name, lineno in sorted(imported.items(), key=lambda kv: kv[1]):
        if name not in used and name != "_":
            issues.append(Issue(path, lineno, f"'{name}' is imported but never used in this file.", True, kind="remove_line"))

    return _cap(path, issues)


def _scan_js(path, content):
    issues = _trailing_whitespace(path, content)
    for lineno, line in enumerate(content.splitlines(), start=1):
        if re.search(r"\bconsole\.log\s*\(", line):
            issues.append(Issue(path, lineno, "Looks like a leftover debug print (console.log) — remove before shipping?", True, kind="remove_line"))
        if re.search(r"\bdebugger\s*;", line):
            issues.append(Issue(path, lineno, "Looks like a leftover 'debugger;' statement — remove before shipping?", True, kind="remove_line"))
    issues.extend(_bracket_balance(path, content))
    return _cap(path, issues)


_VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
_TAG_RE = re.compile(r"<(/?)([a-zA-Z][a-zA-Z0-9-]*)\b[^>]*?(/?)>")


def _scan_html(path, content):
    issues = _trailing_whitespace(path, content)
    stack = []
    mismatch_reported = False
    for match in _TAG_RE.finditer(content):
        closing, tag, self_closed = match.group(1), match.group(2).lower(), match.group(3)
        if tag in _VOID_TAGS or self_closed:
            continue
        if not closing:
            stack.append(tag)
        else:
            if stack and stack[-1] == tag:
                stack.pop()
            elif tag in stack:
                stack.remove(tag)
                if not mismatch_reported:
                    issues.append(Issue(path, None, f"A closing </{tag}> tag doesn't line up with the tag that was last opened — check your tag order.", False))
                    mismatch_reported = True
            else:
                if not mismatch_reported:
                    issues.append(Issue(path, None, f"Found a closing </{tag}> tag with no matching opening tag.", False))
                    mismatch_reported = True
    if stack and not mismatch_reported:
        issues.append(Issue(path, None, f"Found {len(stack)} tag(s) that are opened but never closed (e.g. <{stack[-1]}>).", False))
    return _cap(path, issues)


def _scan_css(path, content):
    issues = _trailing_whitespace(path, content)
    issues.extend(i for i in _bracket_balance(path, content, pairs=(("{", "}"),)))
    return _cap(path, issues)


_SCANNERS = {
    ".py": _scan_python,
    ".js": _scan_js,
    ".jsx": _scan_js,
    ".html": _scan_html,
    ".htm": _scan_html,
    ".css": _scan_css,
}

SUPPORTED_EXTENSIONS = tuple(_SCANNERS.keys())


def scan_text(path, content):
    """Return a list of Issue for one file's content. Unsupported file types return []."""
    import os
    ext = os.path.splitext(path)[1].lower()
    scanner = _SCANNERS.get(ext)
    if scanner is None:
        return []
    return scanner(path, content)


def scan_files(files):
    """files: {path: content}. Returns {path: [Issue, ...]} for files that have issues."""
    results = {}
    for path, content in files.items():
        issues = scan_text(path, content)
        if issues:
            results[path] = issues
    return results


_WS_RE = re.compile(r"[ \t]+(\r?\n)$")


def apply_fixes(content, issues):
    """Apply only the given issues' fixes to `content` and return the new text.

    Every issue passed in must have fixable=True and a 'kind' set by the
    scanner (never guessed here) — callers should only pass issues the
    person actually approved. Line numbers refer to the *original*
    content; this never needs to be called twice on the same text.
    """
    lines = content.splitlines(keepends=True)
    strip_lines = {i.line for i in issues if i.kind == "strip_trailing_ws" and i.line}
    remove_lines = {i.line for i in issues if i.kind == "remove_line" and i.line}

    for lineno in strip_lines:
        idx = lineno - 1
        if 0 <= idx < len(lines):
            line = lines[idx]
            stripped = _WS_RE.sub(r"\1", line)
            if stripped == line:  # last line, no trailing newline
                stripped = line.rstrip(" \t")
            lines[idx] = stripped

    return "".join(line for i, line in enumerate(lines, start=1) if i not in remove_lines)
