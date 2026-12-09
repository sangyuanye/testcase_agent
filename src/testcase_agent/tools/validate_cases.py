from __future__ import annotations

import json
from typing import Any

from pydantic import ValidationError

from testcase_agent.schema import TestCaseSuite, format_validation_error


def submit_testcases(payload: Any) -> tuple[TestCaseSuite | None, str]:
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError:
            return None, "submit_testcases 的 Action Input 必须是 JSON 对象。"
    if not isinstance(payload, dict):
        return None, "submit_testcases 的 Action Input 必须是 JSON 对象。"
    try:
        suite = TestCaseSuite.model_validate(payload)
    except ValidationError as exc:
        return None, format_validation_error(exc)
    return suite, ""
