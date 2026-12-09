import json
from pathlib import Path

from testcase_agent.cli import main
from testcase_agent.llm import Settings
from testcase_agent.schema import TestCaseSuite
from test_schema import sample_suite


def test_generate_requires_input():
    assert main(["generate"]) == 2


def test_missing_file_and_bad_suffix(tmp_path: Path):
    missing = tmp_path / "missing.md"
    assert main(["generate", "--doc", str(missing)]) == 2
    bad = tmp_path / "notes.exe"
    bad.write_text("x", encoding="utf-8")
    assert main(["generate", "--doc", str(bad)]) == 2


def test_missing_api_key(tmp_path: Path, monkeypatch):
    doc = tmp_path / "req.md"
    doc.write_text("用户可以登录", encoding="utf-8")
    monkeypatch.setattr("testcase_agent.llm.load_dotenv", lambda *args, **kwargs: False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert main(["generate", "--doc", str(doc)]) == 2


def test_cli_writes_stdout_and_file(tmp_path: Path, monkeypatch, capsys):
    doc = tmp_path / "req.md"
    doc.write_text("用户可以登录", encoding="utf-8")
    out = tmp_path / "cases.json"
    suite = TestCaseSuite.model_validate(sample_suite())
    monkeypatch.setattr(
        "testcase_agent.cli.load_settings",
        lambda: Settings(api_key="test", base_url=None, model="fake"),
    )
    monkeypatch.setattr("testcase_agent.cli.LLMClient", lambda *args, **kwargs: object())
    monkeypatch.setattr("testcase_agent.cli.run_agent", lambda *args, **kwargs: suite)

    code = main(["generate", "--doc", str(doc), "--out", str(out)])
    assert code == 0
    printed = json.loads(capsys.readouterr().out)
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert printed["title"] == "登录"
    assert saved["cases"][0]["id"] == "TC-001"
