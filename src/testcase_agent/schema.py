from __future__ import annotations

import json
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator


class APIModel(BaseModel):
    model_config = ConfigDict(extra="ignore")


class CaseType(str, Enum):
    functional = "functional"
    ui = "ui"
    boundary = "boundary"
    negative = "negative"
    exception = "exception"


class Priority(str, Enum):
    P0 = "P0"
    P1 = "P1"
    P2 = "P2"
    P3 = "P3"


class Step(APIModel):
    step: int = Field(ge=1)
    action: str = Field(min_length=1)
    expected: str = Field(min_length=1)


class TestCase(APIModel):
    __test__ = False

    id: str = Field(pattern=r"^TC-\d{3,}$")
    title: str = Field(min_length=1)
    module: str = Field(min_length=1)
    type: CaseType
    priority: Priority
    preconditions: list[str] = Field(default_factory=list)
    steps: list[Step] = Field(min_length=1)
    test_data: dict[str, Any] = Field(default_factory=dict)
    expected_result: str = Field(min_length=1)
    related_requirement: str = ""


class Sources(APIModel):
    documents: list[str] = Field(default_factory=list)
    screenshots: list[str] = Field(default_factory=list)


class TestCaseSuite(APIModel):
    __test__ = False

    title: str = Field(min_length=1)
    summary: str = ""
    sources: Sources = Field(default_factory=Sources)
    assumptions: list[str] = Field(default_factory=list)
    cases: list[TestCase] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_ids(self) -> TestCaseSuite:
        ids = [case.id for case in self.cases]
        if len(ids) != len(set(ids)):
            raise ValueError("case id must be unique")
        return self


def format_validation_error(exc: ValidationError) -> str:
    lines = ["校验失败，请修正 JSON 后重新调用 submit_testcases。"]
    for err in exc.errors():
        loc = ".".join(str(part) for part in err["loc"]) or "(root)"
        lines.append(f"- {loc}: {err['msg']}")
    return "\n".join(lines)


def dump_suite(suite: TestCaseSuite) -> str:
    payload = suite.model_dump(mode="json")
    return json.dumps(payload, ensure_ascii=False, indent=2)
