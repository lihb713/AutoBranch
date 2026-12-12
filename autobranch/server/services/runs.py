"""执行服务：触发、快照执行、FIFO 队列调度、状态轮询与报告获取（Change A）。

执行流程：
  ① ``POST /run``：执行前校验（M2）→ 冻结快照（内容/树名/执行结构指纹/入参）
     → 建 ``Run``（pending=排队中）→ 触发 ``_drain()``；
  ② ``_drain()`` 队列调度：并发未满取最早 pending，先置 running 占位再提交到
     ``ThreadPoolExecutor``；``execute_async`` 从**快照**执行（不读实时树），
     落终态（status/failure_reason/outputs/report_path）；异常统一写 failure；
     执行结束再触发 ``_drain()`` 调度下一个；
  ③ 轮询 ``GET /state``：进行中读引擎 ``get_exec_state()`` 内存快照，结束读
     引擎终态快照（内存）或 ``runs`` 表持久化终态（进程重启后）。
  ④ 报告 ``GET /report``、``/trace``：结束后读 M8 落盘报告。

并发控制：全局并发上限（``max_concurrent_runs``，默认 3）+ FIFO 队列；
同树/异树均可并发，超上限进排队（不再有同树 409 去重）。
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from autobranch.config import AutoBranchConfig
from autobranch.parser.snapshot import compute_tree_content_hash
from autobranch.reporting.models import ActionCall, ExecState, LeafTrace, NodeInfo, NodeReport
from autobranch.schema.models import PageRef
from autobranch.server.db import session_factory
from autobranch.server.errors import AppError, CheckValidationError
from autobranch.server.models import Experience, Run, Tree
from autobranch.server.schemas.run import (
    ActionCallOut,
    ExecStateOut,
    NodeInfoOut,
    NodeReportOut,
)
from autobranch.server.services.engine import EngineService
from autobranch.server.services.reports import ReportService
from autobranch.server.services.validation import validate_document
from autobranch.timeutil import now_local_naive

logger = logging.getLogger(__name__)

#: 进行中状态（报告不可用判定用）。
_ACTIVE_STATUSES = ("pending", "running")

#: 黑板/辅助展示的 str 化上限（不用于最终出参）。
_OUTPUT_STR_LIMIT = 2000


def _json_safe_type(value: object) -> object:
    """出参 JSON 安全转换：保留原生结构，不截断。

    标量/str 原样；PageRef→{page_id,url}；dict/list 递归；其他对象→str。
    用于行为树最终出参，完整入库并完整返回。
    """
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, PageRef):
        return {"page_id": value.page_id, "url": value.url}
    if isinstance(value, dict):
        return {str(key): _json_safe_type(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe_type(item) for item in value]
    return str(value)


def _json_safe_output(value: object) -> object:
    """黑板/辅助展示 JSON 安全序列化：标量原样（长文本截断）；PageRef 折叠；对象→str。"""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value if len(value) <= _OUTPUT_STR_LIMIT else value[:_OUTPUT_STR_LIMIT] + "…"
    if isinstance(value, PageRef):
        return {"page_id": value.page_id, "url": value.url}
    text = str(value)
    if len(text) > _OUTPUT_STR_LIMIT:
        text = text[:_OUTPUT_STR_LIMIT] + "…"
    return text


def serialize_outputs(outputs: dict[str, object]) -> dict[str, object]:
    """把引擎出参转为完整、JSON 安全的表示；不截断用户最终结果。"""
    return {name: _json_safe_type(value) for name, value in outputs.items()}


def _json_safe_variable(value: object) -> tuple[object, bool, int | None]:
    """变量序列化并返回截断元信息 ``(value, truncated, full_length)``。

    仅字符串和对象 Str 化后可能超限；标量/PageRef 标记为未截断。
    """
    safe = _json_safe_output(value)
    if isinstance(value, str):
        full_length = len(value)
    elif value is None or isinstance(value, (bool, int, float)):
        return safe, False, None
    elif isinstance(value, PageRef):
        return safe, False, None
    else:
        full_length = len(str(value))
    return safe, full_length > _OUTPUT_STR_LIMIT, full_length


def _variable_out(item: dict) -> dict:
    """状态 API 变量条目：安全值 + 截断标记。"""
    safe, truncated, full_length = _json_safe_variable(item.get("value"))
    return {
        "path": item.get("path", ""),
        "type": item.get("type", ""),
        "value": safe,
        "truncated": truncated,
        "full_length": full_length,
    }


def _json_safe_nested(value: object) -> object:
    if isinstance(value, dict):
        return {str(key): _json_safe_nested(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe_nested(item) for item in value]
    return _json_safe_output(value)


#: 蒸馏时剔除的运行时标识参数（ref 编号、语义图坐标等，页面一变即失效）。
_RUNTIME_REF_KEYS = frozenset({"ref"})
_COORD_KEYS = frozenset({"scope", "dom_path"})


def normalize_inputs(inputs: dict | None) -> str:
    """归一化入参为稳定比较串（sort_keys），经验匹配的"入参直比"依据。"""
    return json.dumps(inputs or {}, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _keep_arg(key: str, value: object) -> bool:
    """蒸馏过滤：丢弃纯运行时标识参数（ref 编号、坐标 dict），保留语义参数。"""
    if key in _RUNTIME_REF_KEYS and (
        isinstance(value, int) or (isinstance(value, str) and value.isdigit())
    ):
        return False
    if key in _COORD_KEYS and isinstance(value, dict):
        return False
    return True


def _truncate(text: str, limit: int = 120) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + "…"


def distill_tool_calls(trace: LeafTrace) -> list[dict]:
    """蒸馏成功路径的骨架：只保留成功调用的 function + 关键参数 + 结果摘要（去 ref 化）。

    剔除失败尝试（``success is False``）与推理噪声；运行时标识（ref 编号/坐标）不进入经验。
    """
    calls: list[dict] = []
    for record in trace.calls:
        if record.success is False:
            continue
        args = record.arguments or {}
        kept = {k: v for k, v in args.items() if _keep_arg(k, v)}
        calls.append(
            {
                "function": record.name,
                "arguments": kept,
                "result": _truncate(record.result or ""),
            }
        )
    return calls


def render_reference(tool_calls: list[dict], decision: str | None) -> str:
    """渲染参考段（注入叶子 prompt）：成功调用序列 + 最终决策，附权威声明。"""
    lines = ["本次执行的参考经验（同行为树同入参的历史成功做法）:"]
    lines.append("（仅供参考，以当前语义图为准；与当前页面状态不符时忽略经验）")
    for i, call in enumerate(tool_calls, 1):
        args = call.get("arguments") or {}
        arg_text = ", ".join(f"{k}={v}" for k, v in args.items()) if args else ""
        lines.append(f"{i}. {call.get('function')}({arg_text}) → 成功")
    if decision:
        lines.append(f"最终决策: {decision}")
    return "\n".join(lines)


def _issues_summary(detail: list) -> str:
    if not detail:
        return "校验失败"
    first = detail[0]
    return f"{first.get('code', '')}: {first.get('message', '')}"


def validate_run_inputs(content: str, inputs: dict | None) -> None:
    """校验执行入参（Change A 任务 4.1）。

    - 声明含不可由文本构造的类型（``TypeSpec.cast is None``，目前仅 page_ref）
      → 422（仅支持 ref 调用）。
    - 提供的入参必须是声明内的，且可按声明类型 ``coerce``。
    - 声明内的必填入参缺失 → 422。
    """
    from autobranch.parser.yamlio import normalize_document
    from autobranch.schema import TYPE_REGISTRY, coerce
    from autobranch.schema.errors import SchemaTypeError

    declared_raw = (normalize_document(content) or {}).get("inputs") or {}
    if isinstance(declared_raw, dict):
        declared = {str(k): str(v) for k, v in declared_raw.items()}
    else:
        declared = {}
    for name, type_name in declared.items():
        spec = TYPE_REGISTRY.get(type_name)
        if spec is None or spec.cast is None:
            raise AppError(422, f"入参 {name} 类型 {type_name} 不可由文本构造，该树仅支持 ref 调用")
    provided = inputs or {}
    for name, value in provided.items():
        type_name = declared.get(name)
        if type_name is None:
            raise AppError(422, f"未声明的入参: {name}（声明: {', '.join(declared) or '无'}）")
        spec = TYPE_REGISTRY.get(type_name)
        if spec is not None and spec.cast is not None:
            try:
                coerce(type_name, value)
            except SchemaTypeError as exc:
                raise AppError(422, f"入参 {name} 类型校验失败: {exc}") from None
    missing = [name for name in declared if name not in provided]
    if missing:
        raise AppError(422, f"缺少必填入参: {', '.join(missing)}")


class RunService:
    """执行服务（引擎经构造注入，测试可替换 mock；含 FIFO 队列调度）。"""

    def __init__(
        self,
        engine_service: EngineService,
        report_root: Path,
        config: AutoBranchConfig,
        registry: object | None = None,
    ) -> None:
        self._engine = engine_service
        self._report_root = report_root
        self._registry = registry
        self._config = config
        self._reports = ReportService(report_root)
        self._max_concurrent = max(1, config.max_concurrent_runs)
        self._max_run_seconds = max(1.0, float(config.run.max_run_seconds))
        self._executor: ThreadPoolExecutor | None = None
        self._sched_lock = threading.Lock()
        self._on_run_complete: Callable[[int, str], None] | None = None
        self._watchdog_stop = threading.Event()
        self._watchdog_thread: threading.Thread | None = None

    @property
    def max_concurrent_runs(self) -> int:
        """当前并发上限（执行列表页展示用）。"""
        return self._max_concurrent

    def set_on_run_complete(self, callback: Callable[[int, str], None] | None) -> None:
        """注册执行完成回调（M10 调度引擎用；回调异常不影响执行线程）。"""
        self._on_run_complete = callback

    def shutdown(self) -> None:
        """停止 watchdog 并释放线程池（应用关闭时调用；不等待在跑任务）。"""
        self._watchdog_stop.set()
        thread = self._watchdog_thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2)
        self._watchdog_thread = None
        with self._sched_lock:
            if self._executor is not None:
                self._executor.shutdown(wait=False, cancel_futures=True)
                self._executor = None

    def start_watchdog(self) -> None:
        """启动 run 级 stale watchdog（幂等）。"""
        if self._watchdog_thread is not None and self._watchdog_thread.is_alive():
            return
        self._watchdog_stop.clear()
        self._watchdog_thread = threading.Thread(
            target=self._watchdog_loop,
            name="run-watchdog",
            daemon=True,
        )
        self._watchdog_thread.start()

    def _watchdog_loop(self) -> None:
        while not self._watchdog_stop.wait(30.0):
            try:
                self.reap_stale_runs()
            except Exception:
                logger.exception("run watchdog 回收失败")

    def reap_stale_runs(self) -> int:
        """回收超过 max_run_seconds 仍 running 的实例（进程内 watchdog/启动时）。"""
        db = session_factory()()
        try:
            cutoff = now_local_naive() - timedelta(seconds=self._max_run_seconds)
            runs = db.scalars(
                select(Run).where(
                    Run.status == "running",
                    Run.updated_at < cutoff,
                )
            ).all()
            ids: list[int] = []
            for run in runs:
                run.status = "failure"
                run.failure_reason = (
                    f"执行超时被回收（超过 {self._max_run_seconds:g} 秒）"
                )
                ids.append(run.id)
            if ids:
                db.commit()
                for run_id in ids:
                    self._notify_complete(run_id, "failure")
            return len(ids)
        finally:
            db.close()

    # ------------------------------------------------------------- 触发

    def start(
        self,
        db: Session,
        tree_id: int,
        *,
        inputs: dict | None = None,
        source: str = "manual",
        schedule_id: int | None = None,
    ) -> Run:
        """冻结快照（内容/树名/指纹/入参）→ 建 pending Run → 触发队列调度。

        执行前校验由 ``start_tree``/调度层完成（422 拒绝）；此处读实时树内容冻结为快照，
        执行与重试一律基于快照，不读实时树内容。``source``/``schedule_id``
        用于标注执行来源（manual / schedule / dependency）。
        """
        tree = db.get(Tree, tree_id)
        if tree is None:
            raise AppError(404, f"行为树不存在 (id={tree_id})")
        content = tree.content
        run = Run(
            tree_id=tree_id,
            status="pending",
            content_snapshot=content,
            tree_name_snapshot=tree.name,
            tree_content_hash=compute_tree_content_hash(content),
            inputs=dict(inputs or {}),
            source=source,
            schedule_id=schedule_id,
        )
        db.add(run)
        db.commit()
        db.refresh(run)
        self._drain()
        return run

    def start_tree(
        self,
        db: Session,
        tree_id: int,
        *,
        inputs: dict | None = None,
        source: str = "manual",
        schedule_id: int | None = None,
    ) -> Run:
        """校验并触发指定树：归一化 → 校验文档/入参 → 冻结快照建 Run。"""
        from autobranch.server.services.doclib import DbResolver
        from autobranch.server.services.normalize import normalize_tree_content
        from autobranch.server.services.validation import validate_document
        tree = db.get(Tree, tree_id)
        if tree is None:
            raise AppError(404, f"行为树不存在 (id={tree_id})")
        if tree.status != "published":
            raise AppError(409, "行为树处于草稿状态，请先保存为正式版后再执行")
        normalized = normalize_tree_content(
            tree.content, registry=self._registry, resolver=DbResolver(db)
        )
        if normalized != tree.content:
            tree.content = normalized
            db.commit()
        validate_document(
            tree.content,
            tree.name,
            resolver=DbResolver(db),
            registry=self._registry,
        )
        validate_run_inputs(tree.content, inputs)
        return self.start(
            db,
            tree_id,
            inputs=inputs,
            source=source,
            schedule_id=schedule_id,
        )

    def retry(self, db: Session, run_id: int) -> Run:
        """按快照重试：复制原实例的快照 + 入参新建 Run（跑当时的内容，非最新树）。"""
        original = self._get_run(db, run_id)
        run = Run(
            tree_id=original.tree_id,
            status="pending",
            content_snapshot=original.content_snapshot,
            tree_name_snapshot=original.tree_name_snapshot,
            tree_content_hash=original.tree_content_hash,
            inputs=dict(original.inputs or {}),
            source=original.source or "manual",
            schedule_id=original.schedule_id,
        )
        db.add(run)
        db.commit()
        db.refresh(run)
        self._drain()
        return run

    def delete(self, db: Session, run_id: int) -> None:
        """删除执行实例：删记录并清理其报告目录。"""
        run = self._get_run(db, run_id)
        db.delete(run)
        db.commit()
        self._reports.cleanup_run(run_id)

    # ------------------------------------------------------------- 队列调度

    def _ensure_executor(self) -> ThreadPoolExecutor:
        # 调用方须持有 self._sched_lock（_drain / shutdown），此处不再重复加锁。
        if self._executor is None:
            self._executor = ThreadPoolExecutor(
                max_workers=self._max_concurrent, thread_name_prefix="run"
            )
        return self._executor

    def _drain(self) -> None:
        """调度队列：并发未满时取最早 pending，置 running 占位后提交执行。

        在 ``start`` / 每次执行结束路径调用；进程内锁防并发双调度。
        """
        with self._sched_lock:
            executor = self._ensure_executor()
            db = session_factory()()
            try:
                while True:
                    running = db.scalar(
                        select(func.count()).select_from(Run).where(Run.status == "running")
                    )
                    if running >= self._max_concurrent:
                        break
                    pending = db.scalar(
                        select(Run)
                        .where(Run.status == "pending")
                        .order_by(Run.created_at, Run.id)
                        .limit(1)
                    )
                    if pending is None:
                        break
                    pending.status = "running"
                    db.commit()
                    run_id = pending.id
                    executor.submit(self._run_task, run_id)
            finally:
                db.close()

    def _run_task(self, run_id: int) -> None:
        """执行任务（executor 线程）：跑引擎 → 落终态 → 再调度下一个。"""
        try:
            self.execute_async(run_id)
        except Exception:
            logger.exception("执行任务未预期异常 (run_id=%s)", run_id)
        finally:
            self._drain()

    # ------------------------------------------------------------- 后台执行

    def execute_async(self, run_id: int) -> None:
        """从实例**快照**执行（不读实时树），落终态（独立新会话，异常捕获不中断）。

        状态已由 ``_drain`` 置 running；树被删除时仍可基于快照执行（自包含）。
        """
        db = session_factory()()
        try:
            run = db.get(Run, run_id)
            if run is None:
                return
            tree_id = run.tree_id
            content = run.content_snapshot
            tree_name = run.tree_name_snapshot
            try:
                from autobranch.server.services.doclib import DbResolver

                parsed = validate_document(
                    content, tree_name, resolver=DbResolver(db), registry=self._registry
                )
            except CheckValidationError as exc:
                self._set_failed(db, run_id, f"执行前校验失败: {_issues_summary(exc.detail)}")
                return
            result = self._engine.run(
                tree_id,
                content,
                run_id,
                doc_id=parsed.tree.name,
                run_inputs=dict(run.inputs or {}),
                experience_lookup=self._make_experience_lookup(run),
            )
            self._finalize(db, run_id, result)
        except Exception as exc:
            logger.exception("后台执行未预期异常 (run_id=%s)", run_id)
            self._set_failed(db, run_id, f"执行异常: {exc}")
        finally:
            db.close()

    def _finalize(self, db: Session, run_id: int, result) -> None:
        status = "success" if result.status == "success" else "failure"
        report_path = None
        if getattr(result, "exec_report", None) is not None and result.exec_report.path:
            report_path = self._reports.rel_path(result.exec_report.path)
        run = db.get(Run, run_id)
        if run is None:
            return
        # watchdog 已回收的实例不能再被迟到线程覆盖为 success。
        if run.status == "failure":
            return
        run.status = status
        run.failure_reason = result.failure_reason if status == "failure" else None
        run.outputs = (
            serialize_outputs(result.outputs) if getattr(result, "outputs", None) else None
        )
        run.report_path = report_path
        db.commit()
        if status == "success" and self._config.experience_feedback:
            try:
                self._collect_experiences(db, run)
            except Exception:
                logger.exception("经验采集异常 (run_id=%s)", run_id)
        self._notify_complete(run_id, status)

    # ------------------------------------------------------------- 经验回灌

    def _make_experience_lookup(
        self, run: Run
    ) -> Callable[[str], str | None] | None:
        """构建节点级经验查询闭包（三钥匙：hash + 归一化入参 + 替换后 description）。

        命中返回参考段文本；未命中返回 None（该叶子行为与无经验一致）。
        """
        if not self._config.experience_feedback:
            return None
        tree_content_hash = run.tree_content_hash
        inputs_norm = normalize_inputs(run.inputs)

        def _lookup(node_desc: str) -> str | None:
            db = session_factory()()
            try:
                row = db.scalar(
                    select(Experience)
                    .where(
                        Experience.tree_content_hash == tree_content_hash,
                        Experience.inputs_norm == inputs_norm,
                        Experience.node_desc == node_desc,
                    )
                    .order_by(Experience.created_at.desc(), Experience.id.desc())
                    .limit(1)
                )
            finally:
                db.close()
            if row is None:
                return None
            return render_reference(row.tool_calls or [], row.decision)

        return _lookup

    def _collect_experiences(self, db: Session, run: Run) -> None:
        """整树成功时采集节点级经验：从引擎终态取含 llm_trace 的节点报告，蒸馏入库。"""
        state = self._engine.get_exec_state(run.id)
        if state is None or not state.completed:
            return
        inputs_norm = normalize_inputs(run.inputs)
        inserted = 0
        for report in state.completed:
            if report.node_type not in ("Action", "Condition"):
                continue
            if report.result != "success":
                continue
            trace = getattr(report, "llm_trace", None)
            if trace is None:
                continue
            desc = (trace.llm_input or {}).get("description") or report.node_desc
            calls = distill_tool_calls(trace)
            if not calls and not trace.decision:
                continue
            db.add(
                Experience(
                    run_id=run.id,
                    tree_content_hash=run.tree_content_hash,
                    inputs_norm=inputs_norm,
                    node_desc=desc,
                    node_type=report.node_type,
                    tool_calls=calls,
                    decision=trace.decision or "",
                )
            )
            inserted += 1
        db.commit()
        if inserted:
            self._prune_experiences(db)

    def _prune_experiences(self, db: Session) -> None:
        """老化：按匹配组（hash + inputs_norm + node_desc）只保留最近 N 条。"""
        keep = max(1, self._config.experience_retention)
        rows = db.scalars(
            select(Experience).order_by(
                Experience.created_at.desc(), Experience.id.desc()
            )
        ).all()
        counts: dict[tuple[str, str, str], int] = {}
        to_delete: list[int] = []
        for row in rows:
            key = (row.tree_content_hash, row.inputs_norm, row.node_desc)
            counts[key] = counts.get(key, 0) + 1
            if counts[key] > keep:
                to_delete.append(row.id)
        if to_delete:
            db.execute(delete(Experience).where(Experience.id.in_(to_delete)))
            db.commit()

    def _set_failed(self, db: Session, run_id: int, reason: str) -> None:
        try:
            run = db.get(Run, run_id)
            if run is None:
                return
            run.status = "failure"
            run.failure_reason = reason
            db.commit()
            self._notify_complete(run_id, "failure")
        except Exception:
            logger.exception("写入失败状态异常 (run_id=%s)", run_id)

    def _notify_complete(self, run_id: int, status: str) -> None:
        """通知调度引擎执行完成（无回调/回调异常均不影响执行线程）。"""
        callback = self._on_run_complete
        if callback is None:
            return
        try:
            callback(run_id, status)
        except Exception:
            logger.exception("调度完成回调异常 (run_id=%s)", run_id)

    # ------------------------------------------------------------- 列表

    def _run_item(self, run: Run) -> dict:
        duration = None
        if run.status in ("success", "failure") and run.created_at and run.updated_at:
            duration = round((run.updated_at - run.created_at).total_seconds(), 3)
        progress = None
        if run.status in _ACTIVE_STATUSES:
            state = self._engine.get_exec_state(run.id)
            if state is not None:
                progress = round(state.progress, 6)
        return {
            "id": run.id,
            "tree_id": run.tree_id,
            "tree_name": run.tree_name_snapshot,
            "status": run.status,
            "inputs": run.inputs or {},
            "outputs": run.outputs,
            "tree_content_hash": run.tree_content_hash,
            "failure_reason": run.failure_reason,
            "created_at": run.created_at,
            "updated_at": run.updated_at,
            "duration": duration,
            "progress": progress,
            "source": run.source or "manual",
            "schedule_id": run.schedule_id,
        }

    def list_runs(
        self,
        db: Session,
        schedule_id: int | None = None,
        source: str | None = None,
    ) -> list[dict]:
        """执行实例列表（created_at 倒序）：可按调度规则 ID/来源过滤。"""
        stmt = select(Run)
        if schedule_id is not None:
            stmt = stmt.where(Run.schedule_id == schedule_id)
        if source is not None:
            stmt = stmt.where(Run.source == source)
        runs = db.scalars(stmt.order_by(Run.created_at.desc(), Run.id.desc())).all()
        return [self._run_item(run) for run in runs]

    def list_runs_by_schedule(
        self, db: Session, schedule_id: int, source: str | None = None
    ) -> list[dict]:
        """按调度规则 ID 查询关联执行实例（可选来源过滤）。"""
        return self.list_runs(db, schedule_id=schedule_id, source=source)

    def get_detail(self, db: Session, run_id: int) -> dict:
        """执行实例详情（含快照内容，供"查看快照"）。"""
        run = self._get_run(db, run_id)
        item = self._run_item(run)
        item["content_snapshot"] = run.content_snapshot
        item["schedule"] = self._schedule_brief(db, run.schedule_id)
        return item

    @staticmethod
    def _schedule_brief(db: Session, schedule_id: int | None) -> dict | None:
        if schedule_id is None:
            return None
        from autobranch.scheduler.models import ScheduleRule

        rule = db.get(ScheduleRule, schedule_id)
        if rule is None:
            return None
        return {
            "id": rule.id,
            "name": rule.name,
            "schedule_mode": rule.schedule_mode,
            "interval": rule.interval,
            "interval_unit": rule.interval_unit,
            "cron_period": rule.cron_period,
            "cron_time": rule.cron_time,
            "cron_weekday": rule.cron_weekday,
        }

    # ------------------------------------------------------------- 状态轮询

    def get_state(self, db: Session, run_id: int) -> ExecStateOut:
        """轮询执行状态（设计 D4）：引擎内存快照优先，缺省回落持久化终态。"""
        run = self._get_run(db, run_id)
        state = self._engine.get_exec_state(run_id)
        if state is not None:
            failure_reason = run.failure_reason if run.status == "failure" else None
            return self._state_out(state, failure_reason, run.status)
        if run.status in _ACTIVE_STATUSES:
            return ExecStateOut(
                run_id=str(run_id),
                status=run.status,
                progress=0.0,
                finished=False,
            )
        return ExecStateOut(
            run_id=str(run_id),
            status=run.status,
            progress=1.0,
            finished=True,
            failure_reason=run.failure_reason,
        )

    @staticmethod
    def _state_out(
        state: ExecState, failure_reason: str | None, status: str
    ) -> ExecStateOut:
        return ExecStateOut(
            run_id=state.run_id or "run",
            status=status,
            progress=round(state.progress, 6),
            current_node=_node_info_out(state.current_node),
            completed=[_node_report_out(nr) for nr in state.completed],
            finished=state.finished,
            failure_reason=failure_reason,
            variables=[_variable_out(v) for v in state.variables],
        )

    # ------------------------------------------------------------- 报告获取

    def get_report(self, db: Session, run_id: int) -> dict | str:
        """执行报告：进行中返回状态标识，结束返回 M8 落盘报告文本。"""
        run = self._get_run(db, run_id)
        if run.status in _ACTIVE_STATUSES:
            return {"run_id": run_id, "status": "running", "message": "执行尚未完成"}
        return self._reports.read_text(run_id, "exec_report.md")

    def get_trace(self, db: Session, run_id: int) -> dict | str:
        """回溯报告：进行中返回状态标识，结束返回 M8 落盘回溯报告文本。"""
        run = self._get_run(db, run_id)
        if run.status in _ACTIVE_STATUSES:
            return {"run_id": run_id, "status": "running", "message": "执行尚未完成"}
        return self._reports.read_text(run_id, "trace_report.md")

    # ------------------------------------------------------------- 内部

    def _get_run(self, db: Session, run_id: int) -> Run:
        run = db.get(Run, run_id)
        if run is None:
            raise AppError(404, f"执行记录不存在 (run_id={run_id})")
        return run

    @staticmethod
    def mark_interrupted() -> int:
        """启动恢复（设计 Risk/任务 6.2）：进行中记录置 failure（interrupted）。"""
        db = session_factory()()
        try:
            rows = (
                db.query(Run)
                .filter(Run.status.in_(_ACTIVE_STATUSES))
                .update({Run.status: "failure", Run.failure_reason: "interrupted"})
            )
            db.commit()
            return int(rows or 0)
        finally:
            db.close()


def _node_info_out(info: NodeInfo | None) -> NodeInfoOut | None:
    if info is None:
        return None
    return NodeInfoOut(
        node_type=info.node_type,
        node_desc=info.node_desc,
        parallel=info.parallel,
        node_id=info.node_id,
    )


def _node_report_out(report: NodeReport) -> NodeReportOut:
    return NodeReportOut(
        node_type=report.node_type,
        node_desc=report.node_desc,
        result=report.result,
        timestamp=report.timestamp,
        action_call=_action_call_out(report.action_call),
        condition_result=report.condition_result,
        page_url=report.page_url,
        screenshot_path=report.screenshot_path,
        duration=report.duration,
        failure_reason=report.failure_reason,
        function=report.function,
        arguments=_json_safe_nested(report.arguments) if report.arguments else report.arguments,
        kwargs=_json_safe_nested(report.kwargs) if report.kwargs else report.kwargs,
        returns=_json_safe_nested(report.returns) if report.returns else report.returns,
        details=_json_safe_nested(report.details) if report.details else report.details,
        parallel=report.parallel,
        node_id=report.node_id,
    )


def _action_call_out(call: ActionCall | None) -> ActionCallOut | None:
    if call is None:
        return None
    return ActionCallOut(
        function=call.function,
        success=call.success,
        arguments=call.arguments,
        error=call.error,
    )


__all__ = ["RunService"]
