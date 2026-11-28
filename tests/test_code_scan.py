from src import code_scan as cs


def test_trailing_whitespace_detected_and_fixable():
    content = "x = 1  \ny = 2\n"
    issues = cs.scan_text("a.py", content)
    ws = [i for i in issues if "extra spaces" in i.message]
    assert len(ws) == 1
    assert ws[0].line == 1
    assert ws[0].fixable is True


def test_python_syntax_error_reported_not_fixable():
    content = "def broken(:\n    pass\n"
    issues = cs.scan_text("a.py", content)
    syntax_issues = [i for i in issues if "syntax mistake" in i.message]
    assert len(syntax_issues) == 1
    assert syntax_issues[0].fixable is False


def test_python_unused_import_detected():
    content = "import os\nimport sys\n\nprint(sys.argv)\n"
    issues = cs.scan_text("a.py", content)
    unused = [i for i in issues if "imported but never used" in i.message]
    assert len(unused) == 1
    assert "'os'" in unused[0].message


def test_python_used_import_not_flagged():
    content = "import os\nprint(os.getcwd())\n"
    issues = cs.scan_text("a.py", content)
    unused = [i for i in issues if "imported but never used" in i.message]
    assert unused == []


def test_python_star_import_not_flagged():
    content = "from os import *\nprint('hi')\n"
    issues = cs.scan_text("a.py", content)
    assert issues == [] or all("imported but never used" not in i.message for i in issues)


def test_js_console_log_detected_and_fixable():
    content = "function f() {\n  console.log('debug');\n  return 1;\n}\n"
    issues = cs.scan_text("a.js", content)
    found = [i for i in issues if "console.log" in i.message]
    assert len(found) == 1
    assert found[0].line == 2
    assert found[0].fixable is True


def test_js_bracket_mismatch_detected():
    content = "function f() {\n  return 1;\n"  # missing closing brace
    issues = cs.scan_text("a.js", content)
    found = [i for i in issues if "curly braces" in i.message]
    assert len(found) == 1
    assert found[0].fixable is False


def test_js_balanced_brackets_not_flagged():
    content = "function f() {\n  return (1 + 2);\n}\n"
    issues = cs.scan_text("a.js", content)
    assert all("don't match up" not in i.message for i in issues)


def test_html_unclosed_tag_detected():
    content = "<html><body><div><p>Hello</p></body></html>"  # div never closed
    issues = cs.scan_text("a.html", content)
    found = [i for i in issues if "opened but never closed" in i.message or "doesn't line up" in i.message]
    assert len(found) >= 1


def test_html_well_formed_not_flagged():
    content = "<html><body><div><p>Hello</p></div></body></html>"
    issues = cs.scan_text("a.html", content)
    assert all("tag" not in i.message for i in issues)


def test_html_void_tags_ignored():
    content = "<html><body><img src='x.png'><br><hr></body></html>"
    issues = cs.scan_text("a.html", content)
    assert issues == []


def test_css_brace_mismatch_detected():
    content = "body {\n  color: red;\n"  # missing closing brace
    issues = cs.scan_text("a.css", content)
    found = [i for i in issues if "curly braces" in i.message]
    assert len(found) == 1


def test_unsupported_extension_returns_empty():
    assert cs.scan_text("a.md", "# hello  \n") == []
    assert cs.scan_text("a.png", "binarydata") == []


def test_scan_files_only_includes_files_with_issues():
    files = {
        "clean.py": "x = 1\n",
        "messy.py": "import os\nx = 1  \n",
    }
    results = cs.scan_files(files)
    assert "clean.py" not in results
    assert "messy.py" in results


def test_issues_capped_per_file():
    content = "".join(f"x{i} = 1  \n" for i in range(50))  # 50 trailing-whitespace lines
    issues = cs.scan_text("a.py", content)
    assert len(issues) == cs.MAX_ISSUES_PER_FILE + 1  # +1 summary line
    assert "more issue(s)" in issues[-1].message


def test_apply_fixes_strips_trailing_whitespace_only_on_selected_lines():
    content = "a = 1  \nb = 2  \nc = 3\n"
    issues = cs.scan_text("a.py", content)
    ws_issues = [i for i in issues if i.kind == "strip_trailing_ws"]
    assert len(ws_issues) == 2
    # Only approve the fix for line 1, not line 2.
    fixed = cs.apply_fixes(content, [i for i in ws_issues if i.line == 1])
    assert fixed == "a = 1\nb = 2  \nc = 3\n"


def test_apply_fixes_removes_console_log_line():
    content = "function f() {\n  console.log('x');\n  return 1;\n}\n"
    issues = cs.scan_text("a.js", content)
    remove_issues = [i for i in issues if i.kind == "remove_line"]
    assert len(remove_issues) == 1
    fixed = cs.apply_fixes(content, remove_issues)
    assert fixed == "function f() {\n  return 1;\n}\n"


def test_apply_fixes_combines_strip_and_remove():
    content = "x = 1  \nconsole.log('debug');\ny = 2\n"
    issues = cs.scan_text("a.js", content)
    fixed = cs.apply_fixes(content, issues)
    assert fixed == "x = 1\ny = 2\n"


def test_apply_fixes_with_no_approved_issues_is_a_no_op():
    content = "x = 1  \ny = 2\n"
    assert cs.apply_fixes(content, []) == content


def test_apply_fixes_handles_trailing_whitespace_on_last_line_without_newline():
    content = "a = 1\nb = 2  "  # no trailing newline on last line
    issues = cs.scan_text("a.py", content)
    ws_issues = [i for i in issues if i.kind == "strip_trailing_ws"]
    fixed = cs.apply_fixes(content, ws_issues)
    assert fixed == "a = 1\nb = 2"
