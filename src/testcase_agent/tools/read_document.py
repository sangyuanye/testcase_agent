from __future__ import annotations

from pathlib import Path

from testcase_agent.tools import InputFiles, ToolError, require_path

MAX_DOC_CHARS = 20_000


def read_document(payload: object, files: InputFiles) -> str:
    path_value = require_path(payload)
    path = files.match_document(path_value)
    try:
        text = _read(path)
    except ToolError:
        raise
    except Exception as exc:
        raise ToolError(f"读取文档失败：{exc}") from exc
    text = text.strip()
    if not text:
        body = "文档没有可提取的文本。"
    elif len(text) > MAX_DOC_CHARS:
        body = text[:MAX_DOC_CHARS] + "\n...[truncated]"
    else:
        body = text
    return f"路径：{path_value}\n{body}"


def _read(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return _read_pdf(path)
    if suffix == ".docx":
        return _read_docx(path)
    if suffix in {".md", ".txt"}:
        return _read_text(path)
    raise ToolError(f"不支持的文档类型：{suffix}")


def _read_text(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "gbk"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _read_docx(path: Path) -> str:
    from docx import Document

    document = Document(str(path))
    parts = [paragraph.text.strip() for paragraph in document.paragraphs if paragraph.text.strip()]
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            line = " | ".join(cell for cell in cells if cell)
            if line:
                parts.append(line)
    return "\n".join(parts)


def _read_pdf(path: Path) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    return "\n".join((page.extract_text() or "") for page in reader.pages)
