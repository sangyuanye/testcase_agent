from pathlib import Path

import pytest
from docx import Document
from pypdf import PdfWriter

from testcase_agent.tools import InputError, InputFiles, ToolError
from testcase_agent.tools.analyze_screenshot import analyze_screenshot
from testcase_agent.tools.read_document import read_document


class FakeVision:
    def __init__(self) -> None:
        self.path: Path | None = None
        self.focus: str | None = None

    def complete(self, messages):
        raise AssertionError("complete should not be called")

    def describe_image(self, path, focus=None):
        self.path = path
        self.focus = focus
        return '{"page_title":"登录"}'


def test_read_markdown_and_gbk(tmp_path: Path):
    markdown = tmp_path / "req.md"
    markdown.write_text("# 登录\n用户可以登录", encoding="utf-8")
    gbk = tmp_path / "extra.txt"
    gbk.write_bytes("密码不能为空".encode("gbk"))
    files = InputFiles.from_paths([str(markdown), str(gbk)], [])

    first = read_document({"path": str(markdown)}, files)
    second = read_document({"path": gbk.name}, files)
    assert "用户可以登录" in first
    assert "密码不能为空" in second


def test_read_docx_table(tmp_path: Path):
    path = tmp_path / "req.docx"
    document = Document()
    document.add_paragraph("支持记住登录")
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "字段"
    table.rows[0].cells[1].text = "用户名"
    document.save(path)
    files = InputFiles.from_paths([str(path)], [])
    text = read_document({"path": str(path)}, files)
    assert "支持记住登录" in text
    assert "用户名" in text


def test_read_empty_pdf(tmp_path: Path):
    path = tmp_path / "req.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    with path.open("wb") as handle:
        writer.write(handle)
    files = InputFiles.from_paths([str(path)], [])
    text = read_document({"path": str(path)}, files)
    assert "没有可提取的文本" in text


def test_rejects_path_outside_allowlist(tmp_path: Path):
    allowed = tmp_path / "req.md"
    secret = tmp_path / "secret.md"
    allowed.write_text("可见", encoding="utf-8")
    secret.write_text("秘密", encoding="utf-8")
    files = InputFiles.from_paths([str(allowed)], [])
    with pytest.raises(ToolError, match="不允许读取"):
        read_document({"path": str(secret)}, files)


def test_ambiguous_filename(tmp_path: Path):
    left = tmp_path / "a"
    right = tmp_path / "b"
    left.mkdir()
    right.mkdir()
    (left / "req.md").write_text("左", encoding="utf-8")
    (right / "req.md").write_text("右", encoding="utf-8")
    files = InputFiles.from_paths([str(left / "req.md"), str(right / "req.md")], [])
    with pytest.raises(ToolError, match="不明确"):
        read_document({"path": "req.md"}, files)


def test_rejects_bad_suffix(tmp_path: Path):
    path = tmp_path / "notes.exe"
    path.write_text("x", encoding="utf-8")
    with pytest.raises(InputError, match="不支持"):
        InputFiles.from_paths([str(path)], [])


def test_analyze_screenshot_passes_focus(tmp_path: Path):
    image = tmp_path / "login.png"
    image.write_bytes(b"png")
    files = InputFiles.from_paths([], [str(image)])
    vision = FakeVision()
    text = analyze_screenshot({"path": str(image), "focus": "登录按钮"}, files, vision)
    assert vision.focus == "登录按钮"
    assert vision.path == image.resolve()
    assert "登录" in text
