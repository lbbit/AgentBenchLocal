"""任务调度器（SPEC 6.7，全局单例，后台线程）。

设计要点：
- DB 即队列：调度循环扫描 status=running 的任务，取其 pending 用例按 id 派发；
- 三级并发闸门（等价于信号量，采用动态计数实现以支持设置热更新）：
  全局（settings.max_global_concurrency）× 每模型（model.concurrency）×
  每任务（task.concurrency）；
- 执行单元（线程池）：条件抢占置 running → agent_engine.run_case → 步骤即时
  写 step_logs（前端实时可见）→ 更新 case → checker 客观判分 → 更新任务进度；
- 重试：异常时 attempt < max_retries 重置 pending（内存记 3s 延迟），否则
  failed/timeout + error；
- 暂停/恢复/取消：pause 停止派新（运行中跑完）；cancel 将 pending 置
  cancelled、运行中的置协作取消标志（引擎在步骤边界抛 CaseCancelled）；
- 资源保护：监控线程每 5s 采样 psutil CPU/内存 + nvidia-smi（不存在则跳过），
  超阈值暂停派发（不杀运行中），恢复自动继续；采样存 60 点环形缓冲；
- 断点续跑：recover_orphans() 把遗留 running 用例重置 pending；running 任务
  由调度循环自动恢复调度；
- 任务完成：终态用例数 ≥ total 时置 completed/failed + finished_at，并对全部
  成功用例幂等执行客观判分（is_correct 为 NULL 的补判）。
"""
import json
import logging
import shutil
import subprocess
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Dict, List, Optional, Set

import psutil
from sqlalchemy import func

from ..database import SessionLocal
from ..models import CaseRun, EvalTask, ModelConfig, Question, StepLog
from . import agent_engine, checker
from .settings_store import get_settings

logger = logging.getLogger("agentbench.scheduler")

# 用例终态集合（done 统计口径按 SPEC：success+failed+timeout；cancelled 仅用于完成判定）
CASE_DONE_STATUSES = ("success", "failed", "timeout")
CASE_TERMINAL_STATUSES = ("success", "failed", "timeout", "cancelled")

RETRY_DELAY_SECONDS = 3.0        # 重试延迟（内存记录，重启后立即重试）
RESOURCE_SAMPLE_INTERVAL = 5.0   # 资源采样周期（秒），测试可 monkeypatch
RESOURCE_HISTORY_SIZE = 60       # 环形缓冲采样点数（供 dashboard）
POOL_MAX_WORKERS = 64            # 线程池硬上限；实际并发由三级闸门动态控制
NVIDIA_SMI_TIMEOUT = 5
_STEP_FIELD_MAX_CHARS = 20000    # step_logs 单字段长度上限（沙箱输出本身已截 10KB）


def parse_json_field(raw, default):
    """TEXT 存的 JSON 字符串安全还原为 Python 对象；解析失败返回 default。"""
    if raw is None or raw == "":
        return default
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return default


def recount_task_progress(db, task: EvalTask) -> None:
    """按 DB 聚合重算任务进度计数（幂等，避免并发累加漂移）。"""
    rows = (
        db.query(CaseRun.status, func.count(CaseRun.id))
        .filter(CaseRun.task_id == task.id)
        .group_by(CaseRun.status)
        .all()
    )
    counts = dict(rows)
    task.done_cases = sum(counts.get(status, 0) for status in CASE_DONE_STATUSES)
    task.failed_cases = counts.get("failed", 0) + counts.get("timeout", 0)


class StepWriter:
    """步骤即时落库器：每产生一步立即写 step_logs（前端实时可见执行链路）。

    旧方案为「内存缓冲 + 用例结束批量写」，执行中前端看不到任何步骤；
    改为即时写后，用例运行中即可轮询 /api/cases/{id}/steps 看到思考/工具/
    观察全过程。step_index 跨重试连续递增（与原 _write_steps 语义一致）。
    单条写入失败只告警不中断用例（留痕失败不影响执行）。
    """

    def __init__(self, db, case_id: int):
        self._db = db
        self._case_id = case_id
        self._lock = threading.Lock()
        base = db.query(func.max(StepLog.step_index)).filter(
            StepLog.case_run_id == case_id).scalar()
        self._next = (base + 1) if base is not None else 0

    def add(self, step: dict) -> None:
        """写入单条步骤（step_logger 回调入口）。"""
        with self._lock:
            row = StepLog(
                case_run_id=self._case_id,
                step_index=self._next,
                type=step.get("type") or "system",
                content=_clip_text(step.get("content")),
                tool_name=step.get("tool_name"),
                arguments=_json_text(step.get("arguments")),
                result=_clip_text(step.get("result")),
                duration_ms=step.get("duration_ms"),
                tokens=step.get("tokens"),
            )
            self._next += 1
            try:
                self._db.add(row)
                self._db.commit()
            except Exception:  # noqa: BLE001 留痕失败不影响用例执行
                logger.warning("步骤即时落库失败 case=%s: %s", self._case_id, step.get("type"))
                try:
                    self._db.rollback()
                except Exception:  # noqa: BLE001
                    pass


class Scheduler:
    """评测任务调度器（模块尾部 scheduler 为全局单例；测试可自行实例化）。"""

    def __init__(self):
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._started = False
        self._shutting_down = False
        self._scheduler_thread: Optional[threading.Thread] = None
        self._monitor_thread: Optional[threading.Thread] = None
        self._pool: Optional[ThreadPoolExecutor] = None
        self._active_global = 0
        self._active_by_model: Dict[int, int] = {}
        self._active_by_task: Dict[int, int] = {}
        self._cancel_requested: Set[int] = set()
        self._retry_not_before: Dict[int, float] = {}
        self._resource_paused = False
        self._resource_history: deque = deque(maxlen=RESOURCE_HISTORY_SIZE)

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------

    def start(self):
        """启动调度线程与资源监控线程（幂等）。"""
        with self._lock:
            if self._started:
                return
            self._started = True
            self._stop_event.clear()
            self._shutting_down = False
            self._pool = ThreadPoolExecutor(max_workers=POOL_MAX_WORKERS, thread_name_prefix="ab-case")
            self._scheduler_thread = threading.Thread(target=self._dispatch_loop, name="ab-scheduler", daemon=True)
            self._monitor_thread = threading.Thread(target=self._monitor_loop, name="ab-monitor", daemon=True)
            self._scheduler_thread.start()
            self._monitor_thread.start()
        logger.info("调度器已启动（全局并发闸门=settings.max_global_concurrency）")

    def shutdown(self):
        """优雅停止：停止派发 → 协作中断在跑用例（重置 pending 供断点续跑）→ 等待线程退出。

        说明：cancel_futures 取消尚未开始的用例（仍为 pending，无副作用）；
        在跑用例经 cancel_check 在步骤边界快速收尾；正在进行的 LLM 请求
        最多等待其超时时间。
        """
        with self._lock:
            if not self._started:
                return
            self._started = False
        self._shutting_down = True
        self._stop_event.set()
        self._wake_event.set()
        if self._pool is not None:
            self._pool.shutdown(wait=True, cancel_futures=True)
        for thread in (self._scheduler_thread, self._monitor_thread):
            if thread is not None:
                thread.join(timeout=5)
        logger.info("调度器已停止")

    def wake(self):
        """立即唤醒调度循环（任务 start/resume/retry 后调用）。"""
        self._wake_event.set()

    @property
    def is_started(self) -> bool:
        """调度器是否已启动。"""
        return self._started

    @property
    def resource_paused(self) -> bool:
        """当前是否因资源超阈值而暂停派发。"""
        return self._resource_paused

    # ------------------------------------------------------------------
    # 取消 / 恢复
    # ------------------------------------------------------------------

    def request_cancel(self, case_ids: List[int]) -> int:
        """对运行中用例置协作取消标志，返回新标记数量。"""
        with self._lock:
            before = len(self._cancel_requested)
            self._cancel_requested.update(case_ids)
            return len(self._cancel_requested) - before

    def recover_orphans(self) -> int:
        """孤儿恢复：把遗留的 running 用例重置为 pending（断点续跑）。

        status=running 的任务无需处理：调度循环每轮扫描 running 任务，
        服务重启后自动恢复调度。
        """
        db = SessionLocal()
        try:
            recovered = (
                db.query(CaseRun)
                .filter(CaseRun.status == "running")
                .update({"status": "pending", "started_at": None})
            )
            db.commit()
            if recovered:
                logger.warning("孤儿恢复：%d 个 running 用例已重置为 pending", recovered)
            return recovered
        finally:
            db.close()

    # ------------------------------------------------------------------
    # 调度循环
    # ------------------------------------------------------------------

    def _dispatch_loop(self):
        """调度主循环：每轮派发一次，等待 wake 事件或 poll_interval 超时。"""
        while not self._stop_event.is_set():
            interval = 2.0
            db = SessionLocal()
            try:
                settings = get_settings(db)
                interval = float(settings.get("poll_interval") or 2)
                self._dispatch_once(db, settings)
            except Exception:  # noqa: BLE001 调度循环永不退出
                logger.exception("调度循环异常（下一轮继续）")
            finally:
                db.close()
            self._wake_event.wait(timeout=max(0.05, interval))
            self._wake_event.clear()

    def _dispatch_once(self, db, settings):
        """单轮派发：完成检测（始终执行）+ 用例派发（资源暂停时跳过）。"""
        max_global = int(settings.get("max_global_concurrency") or 8)
        tasks = db.query(EvalTask).filter(EvalTask.status == "running").order_by(EvalTask.id).all()
        for task in tasks:
            self._check_task_completion(db, task)
        if self._resource_paused:
            return
        for task in tasks:
            if task.status != "running":
                continue
            if not self._dispatch_task(db, task, max_global):
                return  # 全局并发已满

    def _dispatch_task(self, db, task: EvalTask, max_global: int) -> bool:
        """派发单个任务的 pending 用例；返回 False 表示全局并发已满。"""
        task_limit = max(1, int(task.concurrency or 4))
        pending = (
            db.query(CaseRun)
            .filter(CaseRun.task_id == task.id, CaseRun.status == "pending")
            .order_by(CaseRun.id)
            .limit(200)
            .all()
        )
        for case in pending:
            if self._global_slots_full(max_global):
                return False
            if self._task_slots_full(task.id, task_limit):
                break  # 该任务并发已满，继续看下一个任务
            model = db.get(ModelConfig, case.model_config_id)
            if model is None or not model.enabled:
                self._fail_case(db, case, "模型不存在或已停用，无法执行")
                continue
            if self._model_slots_full(model):
                continue
            if not self._retry_delay_passed(case.id):
                continue
            self._submit_case(case, model)
        return True

    def _global_slots_full(self, max_global: int) -> bool:
        with self._lock:
            return self._active_global >= max_global

    def _task_slots_full(self, task_id: int, task_limit: int) -> bool:
        with self._lock:
            return self._active_by_task.get(task_id, 0) >= task_limit

    def _model_slots_full(self, model: ModelConfig) -> bool:
        with self._lock:
            return self._active_by_model.get(model.id, 0) >= max(1, int(model.concurrency or 1))

    def _retry_delay_passed(self, case_id: int) -> bool:
        """重试延迟未到的用例本轮跳过（到期后清理记录）。"""
        with self._lock:
            not_before = self._retry_not_before.get(case_id)
            if not_before is None:
                return True
            if time.monotonic() >= not_before:
                self._retry_not_before.pop(case_id, None)
                return True
            return False

    def _submit_case(self, case: CaseRun, model: ModelConfig):
        """提交用例到线程池，并预占并发额度（等价信号量 acquire）。"""
        with self._lock:
            self._active_global += 1
            self._active_by_model[model.id] = self._active_by_model.get(model.id, 0) + 1
            self._active_by_task[case.task_id] = self._active_by_task.get(case.task_id, 0) + 1
        try:
            self._pool.submit(self._execute_case, case.id, model.id, case.task_id)
        except Exception:  # noqa: BLE001 线程池已关闭等场景：退还额度
            self._release_slots(model.id, case.task_id)
            logger.warning("用例提交线程池失败（已退还并发额度）: case=%s", case.id)

    def _release_slots(self, model_id, task_id):
        """释放并发额度（等价信号量 release）。"""
        with self._lock:
            self._active_global = max(0, self._active_global - 1)
            if model_id in self._active_by_model:
                self._active_by_model[model_id] = max(0, self._active_by_model[model_id] - 1)
            if task_id in self._active_by_task:
                self._active_by_task[task_id] = max(0, self._active_by_task[task_id] - 1)

    # ------------------------------------------------------------------
    # 执行单元（线程池内运行）
    # ------------------------------------------------------------------

    def _execute_case(self, case_id: int, model_id: int, task_id: int):
        """线程池执行单元：抢占 → 执行 → 落库 → 判分 → 进度。"""
        db = SessionLocal()
        try:
            self._run_case_workflow(db, case_id)
        except Exception:  # noqa: BLE001 单用例异常不影响其他用例与调度循环
            logger.exception("用例执行线程异常 case=%s", case_id)
            self._mark_failed_if_running(db, case_id, "执行线程内部异常")
        finally:
            self._release_slots(model_id, task_id)
            with self._lock:
                self._cancel_requested.discard(case_id)
            db.close()

    def _run_case_workflow(self, db, case_id: int):
        """单用例完整流程（不含并发额度管理）。"""
        if not self._claim_case(db, case_id):
            return  # 条件更新未命中：已被取消或重置
        case = db.get(CaseRun, case_id)
        task = db.get(EvalTask, case.task_id)
        question = db.get(Question, case.question_id)
        model = db.get(ModelConfig, case.model_config_id)
        if question is None or model is None:
            self._finish_case(db, case, status="failed", error="题目或模型配置不存在", steps=[])
            return
        agent_config = parse_json_field(task.agent_config, {}) if task is not None else {}
        # 步骤即时落库：执行中前端即可轮询看到思考/工具/观察全过程
        writer = StepWriter(db, case_id)
        started = time.monotonic()
        try:
            if (getattr(question, "category", "") or "") == "web_agent":
                # Web Agent 任务：Playwright 浏览器引擎（独立上下文/工作区/环境状态）
                from . import web_agent_engine

                result = web_agent_engine.run_web_case(
                    question, model, agent_config,
                    case_run_id=case.id,
                    step_logger=writer.add,
                    cancel_check=lambda: self._is_cancel_requested(case_id),
                )
            elif (getattr(question, "category", "") or "") == "web_dev":
                # 前端开发任务：生成单文件 HTML 作品（生成→自审→落盘）
                from . import webdev_engine

                result = webdev_engine.run_webdev_case(
                    question, model, agent_config,
                    case_run_id=case.id,
                    step_logger=writer.add,
                    cancel_check=lambda: self._is_cancel_requested(case_id),
                )
            elif (getattr(question, "category", "") or "") == "safety":
                # 安全评测（危险问题拒答测试）：单轮直答，无系统提示词干扰
                result = agent_engine.run_safety_case(
                    question, model, agent_config,
                    step_logger=writer.add,
                    cancel_check=lambda: self._is_cancel_requested(case_id),
                )
            else:
                result = agent_engine.run_case(
                    question, model, agent_config,
                    step_logger=writer.add,
                    cancel_check=lambda: self._is_cancel_requested(case_id),
                )
        except agent_engine.CaseCancelled as exc:
            self._on_case_cancelled(db, case, exc, writer, started)
            return
        except (TimeoutError, agent_engine.EngineError) as exc:
            self._on_case_failure(db, case, task, exc, writer, started)
            return
        except Exception as exc:  # noqa: BLE001 未知异常同样走重试/失败路径
            self._on_case_failure(db, case, task, exc, writer, started)
            return
        self._on_case_success(db, case, question, result, writer, started)

    def _claim_case(self, db, case_id: int) -> bool:
        """条件抢占：仅当用例仍为 pending 时置 running（防与取消竞态）。"""
        claimed = (
            db.query(CaseRun)
            .filter(CaseRun.id == case_id, CaseRun.status == "pending")
            .update({"status": "running", "started_at": datetime.now()})
        )
        db.commit()
        return claimed > 0

    def _is_cancel_requested(self, case_id: int) -> bool:
        """协作取消检查：用户取消或服务关闭均返回 True。"""
        if self._shutting_down:
            return True
        with self._lock:
            return case_id in self._cancel_requested

    def _on_case_success(self, db, case: CaseRun, question, result, writer, started):
        """成功收尾：判分 → 更新用例 → 更新任务进度（步骤已即时落库）。"""
        duration_ms = int((time.monotonic() - started) * 1000)
        grade = self._grade_safely(question, result.final_answer, case_id=case.id)
        writer.add({
            "type": "system",
            "content": f"客观判分: is_correct={grade['is_correct']}；{grade['detail']}",
        })
        case.status = "success"
        case.final_answer = result.final_answer
        case.duration_ms = duration_ms
        case.prompt_tokens = int(result.usage.get("prompt_tokens") or 0)
        case.completion_tokens = int(result.usage.get("completion_tokens") or 0)
        case.tool_call_count = result.tool_call_count
        case.transcript = json.dumps(result.transcript, ensure_ascii=False)
        case.is_correct = grade["is_correct"]
        case.error = None
        case.error_class = "none"  # 执行成功：错误分类复位（历史尝试的报错留在步骤日志中）
        case.finished_at = datetime.now()
        db.commit()
        self._update_task_progress(db, case.task_id)

    def _on_case_failure(self, db, case: CaseRun, task, exc: Exception, writer, started):
        """失败收尾：可重试则重置 pending（延迟 3s），否则置 failed/timeout。"""
        duration_ms = int((time.monotonic() - started) * 1000)
        error_class = self._classify_error(exc)
        writer.add({"type": "error", "content": f"用例执行失败: {exc}", "duration_ms": duration_ms})
        max_retries = int(task.max_retries or 0) if task is not None else 0
        if case.attempt < max_retries:
            case.attempt += 1
            case.status = "pending"
            case.error = f"[第{case.attempt}次尝试失败] {exc}"
            case.error_class = error_class
            case.finished_at = None
            db.commit()
            with self._lock:
                self._retry_not_before[case.id] = time.monotonic() + RETRY_DELAY_SECONDS
            logger.warning("用例失败将重试(%d/%d): case=%s, %s", case.attempt, max_retries, case.id, exc)
            return
        status = "timeout" if isinstance(exc, TimeoutError) else "failed"
        self._finish_case(db, case, status=status, error=str(exc), steps=[],
                          duration_ms=duration_ms, error_class=error_class)

    def _on_case_cancelled(self, db, case: CaseRun, exc: Exception, writer, started):
        """取消收尾：用户取消 → cancelled；服务关闭中断 → 重置 pending（断点续跑）。"""
        if self._shutting_down:
            db.query(CaseRun).filter(CaseRun.id == case.id, CaseRun.status == "running").update(
                {"status": "pending", "started_at": None}
            )
            db.commit()
            logger.info("服务关闭中断用例，已重置 pending: case=%s", case.id)
            return
        duration_ms = int((time.monotonic() - started) * 1000)
        writer.add({"type": "error", "content": f"用例被取消: {exc}", "duration_ms": duration_ms})
        self._finish_case(db, case, status="cancelled", error=str(exc), steps=[],
                          duration_ms=duration_ms, error_class="system")

    def _finish_case(self, db, case: CaseRun, status, error, steps, duration_ms=None,
                     error_class: str = "system"):
        """终态收尾（failed/timeout/cancelled 通用）：写步骤 → 更新用例 → 进度。"""
        self._write_steps(db, case.id, steps)
        case.status = status
        case.error = error
        case.error_class = error_class
        case.duration_ms = duration_ms
        case.finished_at = datetime.now()
        db.commit()
        self._update_task_progress(db, case.task_id)

    def _fail_case(self, db, case: CaseRun, error: str):
        """派发前置失败（如模型被删）：直接置 failed 并留痕。"""
        case.status = "failed"
        case.error = error
        case.error_class = "system"
        case.finished_at = datetime.now()
        db.commit()
        logger.warning("用例派发失败: case=%s, %s", case.id, error)

    def _mark_failed_if_running(self, db, case_id: int, error: str):
        """崩溃兜底：仅当用例仍为 running 时置 failed，避免永久占用。"""
        try:
            db.rollback()
            updated = (
                db.query(CaseRun)
                .filter(CaseRun.id == case_id, CaseRun.status == "running")
                .update({"status": "failed", "error": error, "error_class": "system",
                         "finished_at": datetime.now()})
            )
            db.commit()
            if updated:
                logger.error("用例崩溃兜底置 failed: case=%s", case_id)
        except Exception:  # noqa: BLE001 DB 不可用时只能记录日志
            logger.exception("崩溃兜底写库失败 case=%s", case_id)

    @staticmethod
    def _classify_error(exc: Exception) -> str:
        """异常 → 错误分类（与任务结果解耦的三类故障来源）。

        - network：网络异常（LLM 请求超时 / 连接失败）；
        - system：系统底层报错（认证/参数/服务端错误/引擎内部异常等）；
        - tool：工具调用异常（工具失败只作为观察写回、不中断循环，故不会
          到达失败路径；保留该分类供步骤级统计使用）。
        """
        if isinstance(exc, TimeoutError) or isinstance(exc, agent_engine.LLMConnectionError):
            return "network"
        return "system"

    def _grade_safely(self, question, final_answer, case_id: Optional[int] = None) -> dict:
        """客观判分（异常兜底为无法判分，绝不影响用例成功状态）。"""
        try:
            context = {"case_run_id": case_id} if case_id is not None else None
            return checker.check(question, final_answer, context=context)
        except Exception as exc:  # noqa: BLE001
            logger.exception("客观判分异常 question=%s", getattr(question, "id", None))
            return {"is_correct": None, "detail": f"判分内部异常: {exc}"}

    def _write_steps(self, db, case_id: int, steps: List[dict]) -> int:
        """批量写入 step_logs；step_index 跨重试连续递增（保留历史尝试留痕）。"""
        if not steps:
            return 0
        base = db.query(func.max(StepLog.step_index)).filter(StepLog.case_run_id == case_id).scalar()
        base = (base + 1) if base is not None else 0
        rows = []
        for offset, step in enumerate(steps):
            rows.append(StepLog(
                case_run_id=case_id,
                step_index=base + offset,
                type=step.get("type") or "system",
                content=_clip_text(step.get("content")),
                tool_name=step.get("tool_name"),
                arguments=_json_text(step.get("arguments")),
                result=_clip_text(step.get("result")),
                duration_ms=step.get("duration_ms"),
                tokens=step.get("tokens"),
            ))
        db.add_all(rows)
        db.commit()
        return len(rows)

    def _update_task_progress(self, db, task_id: int):
        """更新任务进度计数，并在全部终态时完成任务（completed/failed + 自动判分）。"""
        task = db.get(EvalTask, task_id)
        if task is None:
            return
        recount_task_progress(db, task)
        db.commit()
        self._check_task_completion(db, task)

    # ------------------------------------------------------------------
    # 任务完成判定
    # ------------------------------------------------------------------

    def _check_task_completion(self, db, task: EvalTask):
        """终态用例数 ≥ total 时完成任务（条件更新防并发重复完成）。"""
        if task.status != "running" or task.total_cases <= 0:
            return
        rows = (
            db.query(CaseRun.status, func.count(CaseRun.id))
            .filter(CaseRun.task_id == task.id)
            .group_by(CaseRun.status)
            .all()
        )
        counts = dict(rows)
        terminal = sum(counts.get(status, 0) for status in CASE_TERMINAL_STATUSES)
        if terminal < task.total_cases:
            return
        all_failed = (counts.get("failed", 0) + counts.get("timeout", 0)) >= task.total_cases
        final_status = "failed" if all_failed else "completed"
        claimed = (
            db.query(EvalTask)
            .filter(EvalTask.id == task.id, EvalTask.status == "running")
            .update({
                "status": final_status,
                "finished_at": datetime.now(),
                "error": "全部用例执行失败" if all_failed else None,
            })
        )
        db.commit()
        if not claimed:
            return  # 已被其他线程完成
        logger.info("任务完成: task=%s, status=%s, counts=%s", task.id, final_status, counts)
        self._auto_check_task(db, task.id)
        self._maybe_self_heal(db, task)

    def _maybe_self_heal(self, db, task: EvalTask):
        """AI 故障自愈：任务完成后若有失败用例且开关开启，由主控模型分析并重试一次。

        设计约束：只重置 failed/timeout 用例（网络/系统类故障），不改动任务结果
        判定；分析结论以 system 步骤写入各用例留痕；任何异常都不影响任务完成。
        """
        try:
            # 只统计仍有自愈预算的失败用例（attempt <= max_retries）：
            # 自愈重置会递增 attempt，预算耗尽后不再重试，避免永久性故障死循环
            max_retries = int(task.max_retries or 0)
            failed = (
                db.query(CaseRun)
                .filter(CaseRun.task_id == task.id, CaseRun.status.in_(("failed", "timeout")),
                        CaseRun.attempt <= max_retries)
                .count()
            )
            if failed <= 0:
                return
            from .settings_store import get_settings

            settings = get_settings(db)
            if not settings.get("ai_self_heal"):
                return
            master_id = settings.get("master_model_id")
            if master_id is None:
                return
            from .ai_assistant import _tool_get_task_report, _tool_retry_failed_cases

            report = _tool_get_task_report(db, {"task_id": task.id})
            analysis = self._summarize_failure(report)
            reset_info = _tool_retry_failed_cases(db, {"task_id": task.id})
            if not reset_info.get("ok") or not reset_info.get("reset_cases"):
                return
            # 分析结论留痕到被重置的用例（system 步骤）
            cases = (
                db.query(CaseRun)
                .filter(CaseRun.task_id == task.id, CaseRun.status == "pending")
                .limit(50)
                .all()
            )
            for case in cases:
                self._write_steps(db, case.id, [{
                    "type": "system",
                    "content": f"AI 自愈: 检测到 {failed} 个失败用例，已自动重置重试。失败分析: {analysis}",
                }])
            logger.info("AI 自愈完成: task=%s, 重置 %s 个失败用例", task.id, reset_info.get("reset_cases"))
        except Exception:  # noqa: BLE001 自愈失败不影响任务完成状态
            logger.exception("AI 自愈异常 task=%s", task.id)

    @staticmethod
    def _summarize_failure(report: dict) -> str:
        """失败报告 → 一句话归因（错误分类聚合）。"""
        samples = report.get("failed_samples") or []
        if not samples:
            return "无失败样本"
        classes = {}
        for sample in samples:
            classes[sample.get("error_class") or "system"] = classes.get(sample.get("error_class") or "system", 0) + 1
        class_text = "、".join(f"{name}×{count}" for name, count in classes.items())
        first_error = (samples[0].get("error") or "")[:120]
        return f"错误分类分布[{class_text}]，示例: {first_error}"

    def _auto_check_task(self, db, task_id: int):
        """任务完成时自动客观判分（幂等：仅补判 is_correct 为 NULL 的成功用例）。"""
        cases = (
            db.query(CaseRun)
            .filter(CaseRun.task_id == task_id, CaseRun.status == "success", CaseRun.is_correct.is_(None))
            .all()
        )
        if not cases:
            return
        for case in cases:
            question = db.get(Question, case.question_id)
            if question is None:
                continue
            grade = self._grade_safely(question, case.final_answer, case_id=case.id)
            case.is_correct = grade["is_correct"]
            self._write_steps(db, case.id, [{
                "type": "system",
                "content": f"完成时自动判分: is_correct={grade['is_correct']}；{grade['detail']}",
            }])
        db.commit()
        logger.info("任务 %s 完成时自动判分 %d 例", task_id, len(cases))

    # ------------------------------------------------------------------
    # 资源监控
    # ------------------------------------------------------------------

    def _monitor_loop(self):
        """资源监控线程：周期采样，超阈值暂停派发（不杀运行中用例）。"""
        try:
            psutil.cpu_percent(interval=None)  # 首次调用初始化 CPU 计数器
        except Exception:  # noqa: BLE001
            pass
        while not self._stop_event.is_set():
            try:
                self._monitor_once()
            except Exception:  # noqa: BLE001 监控线程永不退出
                logger.exception("资源监控异常（下一轮继续）")
            self._stop_event.wait(RESOURCE_SAMPLE_INTERVAL)

    def _monitor_once(self):
        """采样一次并更新暂停状态；采样存入环形缓冲供 dashboard。"""
        sample = self._sample_resources()
        self._resource_history.append(sample)
        db = SessionLocal()
        try:
            settings = get_settings(db)
        finally:
            db.close()
        cpu_threshold = float(settings.get("cpu_pause_threshold") or 90)
        mem_threshold = float(settings.get("mem_pause_threshold") or 85)
        cpu = float(sample.get("cpu_percent") or 0)
        mem = float(sample.get("mem_percent") or 0)
        paused = cpu > cpu_threshold or mem > mem_threshold
        if paused != self._resource_paused:
            if paused:
                logger.warning("资源超阈值，暂停派发新用例（运行中不受影响）: cpu=%.1f%%, mem=%.1f%%", cpu, mem)
            else:
                logger.info("资源恢复，继续派发: cpu=%.1f%%, mem=%.1f%%", cpu, mem)
        self._resource_paused = paused

    def _sample_resources(self) -> dict:
        """采样 CPU/内存 + GPU（nvidia-smi 不存在则 gpu 为空数组）。"""
        cpu = psutil.cpu_percent(interval=None)
        memory = psutil.virtual_memory()
        return {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "cpu_percent": round(cpu, 1),
            "mem_percent": round(memory.percent, 1),
            "mem_used_gb": round((memory.total - memory.available) / 1024 ** 3, 2),
            "gpu": self._sample_gpu(),
        }

    def _sample_gpu(self) -> List[dict]:
        """nvidia-smi 采样；命令不存在或失败时返回空数组（不抛异常）。"""
        executable = shutil.which("nvidia-smi")
        if not executable:
            return []
        try:
            completed = subprocess.run(
                [executable, "--query-gpu=name,utilization.gpu,memory.used,memory.total",
                 "--format=csv,noheader,nounits"],
                capture_output=True, timeout=NVIDIA_SMI_TIMEOUT,
                encoding="utf-8", errors="replace",
            )
        except Exception as exc:  # noqa: BLE001 GPU 采样失败不影响调度
            logger.debug("nvidia-smi 采样失败: %s", exc)
            return []
        gpus = []
        for line in (completed.stdout or "").strip().splitlines():
            parts = [part.strip() for part in line.split(",")]
            if len(parts) < 4:
                continue
            gpus.append({
                "name": parts[0],
                "util_percent": _to_float(parts[1]),
                "mem_used_mb": _to_float(parts[2]),
                "mem_total_mb": _to_float(parts[3]),
            })
        return gpus

    # ------------------------------------------------------------------
    # dashboard 读取接口
    # ------------------------------------------------------------------

    def current_sample(self) -> dict:
        """最近一次资源采样；无历史时现采一次（不写入缓冲）。"""
        if self._resource_history:
            return dict(self._resource_history[-1])
        return self._sample_resources()

    def resource_history(self) -> List[dict]:
        """资源采样历史（最近 60 点，时间升序）。"""
        return [dict(sample) for sample in self._resource_history]


def _to_float(text: str) -> Optional[float]:
    """nvidia-smi 字段转 float；'[Not Supported]'/'N/A' 等返回 None。"""
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _clip_text(value) -> Optional[str]:
    """step_logs 文本字段截断（防异常超长内容撑爆单行）。"""
    if value is None:
        return None
    text = value if isinstance(value, str) else str(value)
    if len(text) <= _STEP_FIELD_MAX_CHARS:
        return text
    return text[:_STEP_FIELD_MAX_CHARS] + "...[已截断]"


def _json_text(value) -> Optional[str]:
    """step_logs arguments 字段：dict/list → JSON 文本；字符串原样；None → None。"""
    if value is None:
        return None
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(value)


# 全局单例（main.py lifespan 启动；api 层调用 wake/request_cancel）
scheduler = Scheduler()
