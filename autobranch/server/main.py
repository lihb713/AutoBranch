"""FastAPI 应用入口与装配（设计 D1/D2/D3、任务 6.2 重启恢复）。

- ``create_app(settings, engine_service)``：工厂函数——测试可注入临时数据库
  settings 与 mock 引擎服务；生产默认内嵌真实 M7 引擎（``EmbeddedEngineService``）。
- 模块级 ``app = create_app()`` 供 ``uvicorn autobranch.server.main:app``。
- 启动即扫描 running/pending 记录置 failure（interrupted），保证重启后终态可查。
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from autobranch.plugin_system import PluginRegistry
from autobranch.plugin_system.defs import PluginBase
from autobranch.scheduler.engine import SchedulerEngine
from autobranch.scheduler.models import ScheduleRule  # noqa: F401 - 建表前注册模型
from autobranch.scheduler.router import router as schedules_router
from autobranch.server.config import ServerConfig
from autobranch.server.db import Base, configure_database, create_all_tables, session_factory
from autobranch.server.errors import register_error_handlers
from autobranch.server.routers import (
    functions_router,
    plugins_router,
    reports_router,
    runs_router,
    tree_groups_router,
    trees_router,
    types_router,
)
from autobranch.server.services.engine import EmbeddedEngineService, EngineService
from autobranch.server.services.plugins import PluginService
from autobranch.server.services.reports import ReportService
from autobranch.server.services.runs import RunService
from autobranch.timeutil import configure_timezone

APP_TITLE = "AutoBranch 行为树管理系统"

#: 预置插件目录（包内 ``autobranch/plugins/``）。
PLUGINS_DIR = "autobranch/plugins"


def _make_lifespan(run_service: RunService, schedule_engine: SchedulerEngine):
    """应用生命周期：启动调度线程；关闭时停止调度并释放执行线程池。"""

    @asynccontextmanager
    async def _lifespan(_app: FastAPI):
        schedule_engine.start()
        try:
            yield
        finally:
            schedule_engine.stop()
            run_service.shutdown()

    return _lifespan


def create_app(
    settings: ServerConfig | None = None,
    *,
    engine_service: EngineService | None = None,
) -> FastAPI:
    """构建 FastAPI 应用（测试注入临时 settings / mock 引擎，生产走真实内嵌引擎）。"""
    settings = settings or ServerConfig.load()
    config = settings.autobranch_config()
    try:
        configure_timezone(config.timezone)
    except ValueError as exc:
        raise RuntimeError(f"时区配置错误: {exc}") from exc
    configure_database(settings.db_path)
    settings.report_root.mkdir(parents=True, exist_ok=True)

    registry = PluginRegistry()
    if engine_service is None:
        engine_service = EmbeddedEngineService(
            config,
            settings.report_root,
            registry=registry,
            plugins_dir=PLUGINS_DIR,
        )
    report_service = ReportService(settings.report_root)
    run_service = RunService(
        engine_service, settings.report_root, config, registry=registry
    )
    schedule_engine = SchedulerEngine(
        run_service, tick_seconds=config.scheduler_tick_seconds
    )
    run_service.set_on_run_complete(schedule_engine.on_run_complete)

    app = FastAPI(
        title=APP_TITLE,
        version="0.1.0",
        lifespan=_make_lifespan(run_service, schedule_engine),
    )
    app.state.settings = settings
    app.state.engine_service = engine_service
    app.state.report_service = report_service
    app.state.run_service = run_service
    app.state.schedule_engine = schedule_engine
    app.state.plugin_registry = registry
    app.state.plugins_dir = PLUGINS_DIR

    register_error_handlers(app)

    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok"}

    app.include_router(trees_router)
    app.include_router(tree_groups_router)
    app.include_router(runs_router)
    app.include_router(schedules_router)
    app.include_router(reports_router)
    app.include_router(plugins_router)
    app.include_router(functions_router)
    app.include_router(types_router)

    # 插件初始化：扫描预置/自定义插件 → 写/刷新 builtin 记录并加载配置
    with session_factory()() as db:
        PluginService(db=db, registry=registry, plugins_dir=PLUGINS_DIR).init_builtins()

    # 插件数据库模型：在 create_all 前 import，创建插件表
    for plugin in registry.plugins():
        try:
            plugin.register_models(Base)
        except Exception as exc:  # noqa: BLE001 - 单插件失败不阻断启动
            import sys

            sys.stderr.write(f"[plugin] {plugin.name} 模型注册失败: {exc}\n")
    create_all_tables()

    # 插件 REST 路由：仅对重写 register_routes 的插件 ensure_loaded 并注册
    for plugin in registry.plugins():
        if type(plugin).register_routes is PluginBase.register_routes:
            continue
        try:
            registry.ensure_loaded(plugin.name)
            plugin.register_routes(app)
        except Exception as exc:  # noqa: BLE001
            import sys

            sys.stderr.write(f"[plugin] {plugin.name} 路由注册失败: {exc}\n")

    run_service.mark_interrupted()
    run_service.reap_stale_runs()
    run_service.start_watchdog()

    return app


app = create_app()


__all__ = ["create_app", "app"]
