"""清晰度校验服务（设计 D6：单一校验函数，保存时与执行前两处复用）。

封装 M2 ``BehaviorTreeParser.parse``（契约 §4.4/§12.5）：校验失败抛
``CheckValidationError``（422 + 错误清单），成功返回 ``ParseResult``
（执行路径可直接取 ``tree`` / ``blocks``）。
"""

from __future__ import annotations

from autobranch.parser.errors import InvalidDocumentError
from autobranch.parser.models import CheckIssue, DocumentSource, ParseResult
from autobranch.parser.parser import BehaviorTreeParser
from autobranch.parser.refs import MappingResolver
from autobranch.server.errors import AppError, CheckValidationError
from autobranch.server.schemas.check import CheckIssueOut, CheckReportOut

_DEFAULT_DOC_ID = "文档"


def _resolver() -> MappingResolver:
    """跨文档引用解析器：DB-backed 文档库；不可用时明确失败，不能降级为空解析器。"""
    from autobranch.server.services.doclib import DbResolver

    try:
        return DbResolver.from_session()
    except Exception as exc:  # noqa: BLE001 - 基础设施故障不能伪装成 missing_doc
        raise AppError(503, f"文档库会话不可用: {exc}") from exc


def _parse(
    content: str,
    doc_id: str,
    resolver: MappingResolver | None = None,
    registry: object | None = None,
) -> ParseResult:
    parser = BehaviorTreeParser()
    try:
        return parser.parse(
            DocumentSource(id=doc_id, data=content),
            resolver if resolver is not None else _resolver(),
            function_registry=registry,
        )
    except InvalidDocumentError as exc:
        raise CheckValidationError(
            [
                {
                    "code": "structure.invalid_document",
                    "message": f"文档不是合法 yaml/dict 行为树: {exc}",
                    "rule": "结构合法性",
                    "loc": None,
                }
            ]
        ) from exc


def validate_document(
    content: str,
    doc_id: str = _DEFAULT_DOC_ID,
    resolver: MappingResolver | None = None,
    registry: object | None = None,
) -> ParseResult:
    """校验行为树文档，失败抛 ``CheckValidationError``（422 + 错误清单）。

    ``registry``（插件注册表）非空时校验 FunctionCall 函数存在性（按全名）。
    """
    result = _parse(content, doc_id, resolver, registry)
    if not result.checks.ok:
        raise CheckValidationError([_issue_dict(issue) for issue in result.checks.issues])
    return result


def _issue_dict(issue: CheckIssue) -> dict:
    return {
        "code": issue.code,
        "message": issue.message,
        "rule": issue.rule,
        "loc": str(issue.loc) if issue.loc else None,
    }


class CheckReportBuilder:
    """构建可读校验报告（``POST /check`` 用，不抛错）。

    与 ``validate_document`` 共用同一 M2 校验入口（设计 D6 防语义漂移）。
    """

    @staticmethod
    def build(
        content: str,
        doc_id: str = _DEFAULT_DOC_ID,
        resolver: MappingResolver | None = None,
        registry: object | None = None,
    ) -> CheckReportOut:
        result = _parse(content, doc_id, resolver, registry)
        issues = [
            CheckIssueOut.model_validate(_issue_dict(issue)) for issue in result.checks.issues
        ]
        return CheckReportOut(ok=result.checks.ok, issues=issues)


__all__ = ["validate_document", "CheckReportBuilder"]
