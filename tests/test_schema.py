import json

import pytest
from pydantic import ValidationError

from testcase_agent.schema import TestCaseSuite, dump_suite
from testcase_agent.tools.validate_cases import submit_testcases


def sample_suite() -> dict:
    return {
        "title": "登录",
        "summary": "登录功能",
        "sources": {"documents": ["req.md"], "screenshots": ["login.png"]},
        "assumptions": ["验证码服务可用"],
        "cases": [
            {
                "id": "TC-001",
                "title": "正确账号登录",
                "module": "登录",
                "type": "functional",
                "priority": "P0",
                "preconditions": ["用户已注册"],
                "steps": [{"step": 1, "action": "输入账号密码并登录", "expected": "进入首页"}],
                "test_data": {"username": "a"},
                "expected_result": "登录成功",
                "related_requirement": "用户可以登录",
            }
        ],
    }


def test_valid_suite_roundtrip():
    suite = TestCaseSuite.model_validate(sample_suite())
    text = dump_suite(suite)
    again = TestCaseSuite.model_validate(json.loads(text))
    assert again.cases[0].id == "TC-001"
    assert again.cases[0].type == "functional"
    assert again.assumptions == ["验证码服务可用"]


def test_rejects_bad_type_and_duplicate_ids():
    payload = sample_suite()
    payload["cases"][0]["type"] = "smoke"
    suite, error = submit_testcases(payload)
    assert suite is None
    assert "校验失败" in error

    payload = sample_suite()
    payload["cases"].append(dict(payload["cases"][0]))
    with pytest.raises(ValidationError):
        TestCaseSuite.model_validate(payload)


def test_rejects_empty_cases():
    payload = sample_suite()
    payload["cases"] = []
    suite, error = submit_testcases(payload)
    assert suite is None
    assert "cases" in error
