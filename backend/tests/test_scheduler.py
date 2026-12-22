"""scheduler 单元测试：mock engine（并发上限/重试/pause/resume/cancel/断点续跑/完成回调/资源保护）。

全部使用临时 DB（conftest 已处理）与 mock 引擎，不依赖网络。
"""
import json
import threading
import time

import pytest

from app.database import SessionLocal
from app.models import CaseRun, EvalTask, ModelConfig, Question, Setting, StepLog
from app.services import scheduler as scheduler_module
from app.services.agent_engine import CaseCancelled, CaseResult
from app.services.dataset_hub import content_hash
from app.services.scheduler import Scheduler, recount_task_progress


# ---------------------------------------------------------------------
# 夹具与工具
# ---------------------------------------------------------------------


@pytest.fixture()
def fast_settings():
    """快速轮询 + 全局并发默认值 + 关闭资源保护暂停，保证测试节奏。

    资源保护阈值置 100：调度类测试只验证并发/重试/状态机逻辑，不应因
    测试机自身内存/CPU 短时偏高（如 92%）触发暂停派发而导致超时抖动；
    资源保护本身的行为由 test_resource_pause_blocks_dispatch 单独验证。
    """
    db = SessionLocal()
    try:
        db.merge(Setting(key="poll_interval", value=json.dumps(0.05)))
        db.merge(Setting(key="max_global_concurrency", value=json.dumps(8)))
        db.merge(Setting(key="cpu_pause_threshold", value=json.dumps(100)))
        db.merge(Setting(key="mem_pause_threshold", value=json.dumps(100)))
        db.commit()
    finally:
        db.close()
    yield


@pytest.fixture(autouse=True)
def short_retry_delay(monkeypatch):
    """重试延迟 3s → 0.2s（模块常量在调用时读取，可安全 monkeypatch）。"""
    monkeypatch.setattr(scheduler_module, "RETRY_DELAY_SECONDS", 0.2)


@pytest.fixture()
def sched(fast_settings):
    """独立 Scheduler 实例（测试结束强制关闭，避免线程泄漏）。"""
    instance = Scheduler()
    yield instance
    instance.shutdown()


_seq = {"n": 0}


def make_question(db, content):
    """创建唯一内容的 agent 题（exact 判分，期望值=内容尾部标记）。"""
    _seq["n"] += 1
    unique = f"{content}-{_seq['n']}-{time.time_ns()}"
    question = Question(
        dataset="agentbench",
        category="agent",
        content=unique,
        reference_answer="42",
        metadata_json=json.dumps({"checker": "exact", "expected_output": "42", "tools": ["calculator"]}),
        content_hash=content_hash("agentbench", unique),
    )
    db.add(question)
    db.flush()
    return question


def make_model(db, name, concurrency=2):
    _seq["n"] += 1
    model = ModelConfig(
        name=f"{name}-{_seq['n']}-{time.time_ns()}",
        base_url="http://localhost/v1",
        api_key="sk-test",
        model_id="fake-model",
        concurrency=concurrency,
    )
    db.add(model)
    db.flush()
    return model


def make_task(db, model, question_ids, status="pending", max_retries=0, concurrency=4):
    task = EvalTask(
        name=f"task-{time.time_ns()}",
        model_ids=json.dumps([model.id]),
        question_filter=json.dumps({"question_ids": question_ids}),
        status=status,
        total_cases=len(question_ids),
        max_retries=max_retries,
        concurrency=concurrency,
        agent_config=json.dumps({"max_steps": 4, "enable_tools": True, "enable_python": True}),
    )
    db.add(task)
    db.flush()
    for question_id in question_ids:
        db.add(CaseRun(task_id=task.id, question_id=question_id, model_config_id=model.id, status="pending"))
    db.commit()
    return task


def success_result(answer="42"):
    return CaseResult(
        final_answer=answer,
        transcript=[{"role": "assistant", "content": answer}],
        usage={"prompt_tokens": 11, "completion_tokens": 7},
        tool_call_count=1,
        steps=[{"type": "answer", "content": answer}],
    )


def mock_engine(monkeypatch, behavior):
    """替换 agent_engine.run_case，返回调用记录列表。"""
    calls = []

    def fake_run_case(question, model_cfg, agent_config, step_logger=None, cancel_check=None):
        calls.append({"question_id": question.id, "model_id": model_cfg.id})
        return behavior(question, model_cfg, agent_config, step_logger, cancel_check)

    monkeypatch.setattr(scheduler_module.agent_engine, "run_case", fake_run_case)
    return calls


def wait_until(predicate, timeout=15, interval=0.05):
    """轮询等待条件成立（调度为异步线程，断言前必须等待终态）。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


def read_db(fn):
    """独立会话读取最新已提交状态。"""
    db = SessionLocal()
    try:
        return fn(db)
    finally:
        db.close()


# ---------------------------------------------------------------------
# 并发上限
# ---------------------------------------------------------------------


def test_model_concurrency_limit(sched, monkeypatch):
    """每模型信号量：concurrency=1 时同模型用例严格串行。"""
    db = SessionLocal()
    try:
        question = make_question(db, "并发题")
        model = make_model(db, "串行模型", concurrency=1)
        task = make_task(db, model, [question.id], concurrency=4)
        # 追加 3 个用例（同模型）
        for _ in range(3):
            db.add(CaseRun(task_id=task.id, question_id=question.id, model_config_id=model.id, status="pending"))
        task.total_cases = 4
        db.commit()
    finally:
        db.close()

    active = {"now": 0, "max": 0}
    lock = threading.Lock()

    def behavior(question, model_cfg, agent_config, step_logger=None, cancel_check=None):
        with lock:
            active["now"] += 1
            active["max"] = max(active["max"], active["now"])
        time.sleep(0.15)
        with lock:
            active["now"] -= 1
        return success_result()

    mock_engine(monkeypatch, behavior)
    db = SessionLocal()
    try:
        task = db.get(EvalTask, task.id)
        task.status = "running"
        db.commit()
    finally:
        db.close()
    sched.start()

    assert wait_until(lambda: read_db(
        lambda d: d.query(CaseRun).filter(CaseRun.task_id == task.id, CaseRun.status == "success").count() == 4
    ))
    assert active["max"] == 1


def test_global_concurrency_limit(sched, monkeypatch):
    """全局信号量：max_global_concurrency=2 时全局并发不超过 2。"""
    db = SessionLocal()
    try:
        db.merge(Setting(key="max_global_concurrency", value=json.dumps(2)))
        db.commit()
        question = make_question(db, "全局并发题")
        model_a = make_model(db, "模型A", concurrency=4)
        model_b = make_model(db, "模型B", concurrency=4)
        task = make_task(db, model_a, [question.id], concurrency=8)
        extra = []
        for model in (model_a, model_b):
            for _ in range(3):
                extra.append((question.id, model.id))
        for question_id, model_id in extra:
            db.add(CaseRun(task_id=task.id, question_id=question_id, model_config_id=model_id, status="pending"))
        task.total_cases = 7
        db.commit()
        task_id = task.id
    finally:
        db.close()

    active = {"now": 0, "max": 0}
    lock = threading.Lock()

    def behavior(question, model_cfg, agent_config, step_logger=None, cancel_check=None):
        with lock:
            active["now"] += 1
            active["max"] = max(active["max"], active["now"])
        time.sleep(0.15)
        with lock:
            active["now"] -= 1
        return success_result()

    mock_engine(monkeypatch, behavior)
    db = SessionLocal()
    try:
        db.get(EvalTask, task_id).status = "running"
        db.commit()
    finally:
        db.close()
    sched.start()

    assert wait_until(lambda: read_db(
        lambda d: d.query(CaseRun).filter(CaseRun.task_id == task_id, CaseRun.status != "pending").count() == 7
    ))
    assert active["max"] <= 2


# ---------------------------------------------------------------------
# 重试
# ---------------------------------------------------------------------


def test_retry_then_success(sched, monkeypatch):
    """attempt < max_retries 时重置 pending 重试，最终成功。"""
    db = SessionLocal()
    try:
        question = make_question(db, "重试题")
        model = make_model(db, "重试模型")
        task = make_task(db, model, [question.id], max_retries=2)
        task_id, case_id = task.id, db.query(CaseRun).filter(CaseRun.task_id == task.id).first().id
    finally:
        db.close()

    attempts = {"n": 0}

    def behavior(question, model_cfg, agent_config, step_logger=None, cancel_check=None):
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise RuntimeError("模拟瞬时失败")
        return success_result()

    mock_engine(monkeypatch, behavior)
    db = SessionLocal()
    try:
        db.get(EvalTask, task_id).status = "running"
        db.commit()
    finally:
        db.close()
    sched.start()

    assert wait_until(lambda: read_db(lambda d: d.get(CaseRun, case_id).status == "success"))
    case = read_db(lambda d: d.get(CaseRun, case_id))
    assert case.attempt == 2
    assert attempts["n"] == 3
    # 任务收尾与用例成功分属两个事务，终态断言需等待（与 test_retry_exhausted 同款写法）
    assert wait_until(lambda: read_db(lambda d: d.get(EvalTask, task_id).status == "completed"))


def test_retry_exhausted_marks_failed(sched, monkeypatch):
    """重试耗尽置 failed；全部失败时任务标 failed 但用例留痕。"""
    db = SessionLocal()
    try:
        question = make_question(db, "必败题")
        model = make_model(db, "必败模型")
        task = make_task(db, model, [question.id], max_retries=1)
        task_id, case_id = task.id, db.query(CaseRun).filter(CaseRun.task_id == task.id).first().id
    finally:
        db.close()

    def behavior(question, model_cfg, agent_config, step_logger=None, cancel_check=None):
        raise RuntimeError("永久失败")

    mock_engine(monkeypatch, behavior)
    db = SessionLocal()
    try:
        db.get(EvalTask, task_id).status = "running"
        db.commit()
    finally:
        db.close()
    sched.start()

    assert wait_until(lambda: read_db(lambda d: d.get(EvalTask, task_id).status == "failed"))
    case = read_db(lambda d: d.get(CaseRun, case_id))
    assert case.status == "failed"
    assert case.attempt == 1
    assert "永久失败" in case.error
    task = read_db(lambda d: d.get(EvalTask, task_id))
    assert "全部用例执行失败" in (task.error or "")


def test_single_case_failure_does_not_block_others(sched, monkeypatch):
    """单用例异常不影响其他用例（任务正常完成）。"""
    db = SessionLocal()
    try:
        q1 = make_question(db, "失败题")
        q2 = make_question(db, "成功题")
        model = make_model(db, "混合模型")
        task = make_task(db, model, [q1.id, q2.id])
        task_id = task.id
        case_ids = {c.question_id: c.id for c in db.query(CaseRun).filter(CaseRun.task_id == task.id).all()}
    finally:
        db.close()

    def behavior(question, model_cfg, agent_config, step_logger=None, cancel_check=None):
        if question.content.startswith("失败题"):
            raise ValueError("boom")
        return success_result()

    mock_engine(monkeypatch, behavior)
    db = SessionLocal()
    try:
        db.get(EvalTask, task_id).status = "running"
        db.commit()
    finally:
        db.close()
    sched.start()

    assert wait_until(lambda: read_db(lambda d: d.get(EvalTask, task_id).status == "completed"))
    statuses = read_db(lambda d: {c.id: c.status for c in d.query(CaseRun).filter(CaseRun.task_id == task_id).all()})
    assert statuses[case_ids[q1.id]] == "failed"
    assert statuses[case_ids[q2.id]] == "success"


# ---------------------------------------------------------------------
# pause / resume / cancel
# ---------------------------------------------------------------------


def test_pause_and_resume(sched, monkeypatch):
    """pause 停止派发新用例（运行中跑完）；resume 恢复调度。"""
    db = SessionLocal()
    try:
        question = make_question(db, "暂停题")
        model = make_model(db, "暂停模型")
        task = make_task(db, model, [question.id], concurrency=1)
        for _ in range(2):
            db.add(CaseRun(task_id=task.id, question_id=question.id, model_config_id=model.id, status="pending"))
        task.total_cases = 3
        db.commit()
        task_id = task.id
    finally:
        db.close()

    def behavior(question, model_cfg, agent_config, step_logger=None, cancel_check=None):
        time.sleep(0.4)
        return success_result()

    mock_engine(monkeypatch, behavior)
    db = SessionLocal()
    try:
        db.get(EvalTask, task_id).status = "running"
        db.commit()
    finally:
        db.close()
    sched.start()

    # 等第一个用例进入 running 后立即暂停
    assert wait_until(lambda: read_db(
        lambda d: d.query(CaseRun).filter(CaseRun.task_id == task_id, CaseRun.status == "running").count() == 1
    ))
    db = SessionLocal()
    try:
        db.get(EvalTask, task_id).status = "paused"
        db.commit()
    finally:
        db.close()
    # 等运行中的用例跑完，确认不再派发新用例
    assert wait_until(lambda: read_db(
        lambda d: d.query(CaseRun).filter(CaseRun.task_id == task_id, CaseRun.status == "success").count() == 1
    ))
    time.sleep(0.6)
    counts = read_db(lambda d: {
        c.status: d.query(CaseRun).filter(CaseRun.task_id == task_id, CaseRun.status == c.status).count()
        for c in d.query(CaseRun.status).filter(CaseRun.task_id == task_id).distinct()
    })
    assert counts.get("pending") == 2
    assert read_db(lambda d: d.get(EvalTask, task_id).status) == "paused"

    # resume 后全部完成
    db = SessionLocal()
    try:
        db.get(EvalTask, task_id).status = "running"
        db.commit()
    finally:
        db.close()
    sched.wake()
    assert wait_until(lambda: read_db(lambda d: d.get(EvalTask, task_id).status == "completed"))


def test_cancel_pending_and_running(sched, monkeypatch):
    """cancel：pending→cancelled；运行中置协作取消标志后置 cancelled。"""
    db = SessionLocal()
    try:
        question = make_question(db, "取消题")
        model = make_model(db, "取消模型")
        task = make_task(db, model, [question.id], concurrency=1)
        for _ in range(2):
            db.add(CaseRun(task_id=task.id, question_id=question.id, model_config_id=model.id, status="pending"))
        task.total_cases = 3
        db.commit()
        task_id = task.id
    finally:
        db.close()

    def behavior(question, model_cfg, agent_config, step_logger=None, cancel_check=None):
        # 模拟引擎在步骤边界响应协作取消
        for _ in range(100):
            if cancel_check():
                raise CaseCancelled("用例已被取消")
            time.sleep(0.05)
        return success_result()

    mock_engine(monkeypatch, behavior)
    db = SessionLocal()
    try:
        db.get(EvalTask, task_id).status = "running"
        db.commit()
    finally:
        db.close()
    sched.start()

    assert wait_until(lambda: read_db(
        lambda d: d.query(CaseRun).filter(CaseRun.task_id == task_id, CaseRun.status == "running").count() == 1
    ))
    # 模拟 API cancel 逻辑：pending→cancelled + 运行中标记 + 任务置 cancelled
    db = SessionLocal()
    try:
        running_ids = [row[0] for row in db.query(CaseRun.id)
                       .filter(CaseRun.task_id == task_id, CaseRun.status == "running").all()]
        db.query(CaseRun).filter(CaseRun.task_id == task_id, CaseRun.status == "pending").update(
            {"status": "cancelled"})
        task = db.get(EvalTask, task_id)
        task.status = "cancelled"
        db.commit()
    finally:
        db.close()
    sched.request_cancel(running_ids)

    assert wait_until(lambda: read_db(
        lambda d: d.query(CaseRun).filter(CaseRun.task_id == task_id, CaseRun.status == "cancelled").count() == 3
    ))
    assert read_db(lambda d: d.get(EvalTask, task_id).status) == "cancelled"


# ---------------------------------------------------------------------
# 断点续跑 / 孤儿恢复
# ---------------------------------------------------------------------


def test_recover_orphans_and_auto_resume(sched, monkeypatch):
    """服务重启：running 孤儿用例重置 pending；running 任务自动恢复调度。"""
    db = SessionLocal()
    try:
        question = make_question(db, "孤儿题")
        model = make_model(db, "孤儿模型")
        # 模拟重启遗留：任务 running、一个用例 running（孤儿）、一个 pending
        task = make_task(db, model, [question.id], status="running")
        orphan = db.query(CaseRun).filter(CaseRun.task_id == task.id).first()
        orphan.status = "running"
        extra_question = make_question(db, "孤儿题2")
        db.add(CaseRun(task_id=task.id, question_id=extra_question.id, model_config_id=model.id, status="pending"))
        task.total_cases = 2
        db.commit()
        task_id, orphan_id = task.id, orphan.id
    finally:
        db.close()

    mock_engine(monkeypatch, lambda *a, **kw: success_result())
    recovered = sched.recover_orphans()
    assert recovered >= 1
    assert read_db(lambda d: d.get(CaseRun, orphan_id).status) == "pending"

    sched.start()  # 不调用任何 start API：running 任务应被调度循环自动恢复
    assert wait_until(lambda: read_db(lambda d: d.get(EvalTask, task_id).status == "completed"))


# ---------------------------------------------------------------------
# 完成回调与自动判分
# ---------------------------------------------------------------------


def test_completion_auto_check(sched, monkeypatch):
    """任务完成：status=completed + finished_at + 自动客观判分（幂等）。"""
    db = SessionLocal()
    try:
        question = make_question(db, "判分题")  # expected_output=42, checker=exact
        model = make_model(db, "判分模型")
        task = make_task(db, model, [question.id])
        task_id = task.id
        case_id = db.query(CaseRun).filter(CaseRun.task_id == task.id).first().id
    finally:
        db.close()

    mock_engine(monkeypatch, lambda *a, **kw: success_result("42"))
    db = SessionLocal()
    try:
        db.get(EvalTask, task_id).status = "running"
        db.commit()
    finally:
        db.close()
    sched.start()

    assert wait_until(lambda: read_db(lambda d: d.get(EvalTask, task_id).status == "completed"))
    task = read_db(lambda d: d.get(EvalTask, task_id))
    assert task.finished_at is not None
    case = read_db(lambda d: d.get(CaseRun, case_id))
    assert case.is_correct == 1
    assert case.final_answer == "42"
    assert case.duration_ms is not None
    assert case.prompt_tokens == 11


def test_completion_wrong_answer_scores_zero(sched, monkeypatch):
    mock_engine(monkeypatch, lambda *a, **kw: success_result("错误答案"))
    db = SessionLocal()
    try:
        question = make_question(db, "判错题")
        model = make_model(db, "判错模型")
        task = make_task(db, model, [question.id])
        task_id = task.id
        case_id = db.query(CaseRun).filter(CaseRun.task_id == task.id).first().id
        db.get(EvalTask, task_id).status = "running"
        db.commit()
    finally:
        db.close()
    sched.start()
    assert wait_until(lambda: read_db(lambda d: d.get(EvalTask, task_id).status == "completed"))
    assert read_db(lambda d: d.get(CaseRun, case_id).is_correct) == 0


def test_step_logs_accumulate_across_retries(sched, monkeypatch):
    """重试后 step_logs 保留历史尝试且 step_index 连续递增。"""
    db = SessionLocal()
    try:
        question = make_question(db, "留痕题")
        model = make_model(db, "留痕模型")
        task = make_task(db, model, [question.id], max_retries=1)
        task_id = task.id
        case_id = db.query(CaseRun).filter(CaseRun.task_id == task.id).first().id
        db.get(EvalTask, task_id).status = "running"
        db.commit()
    finally:
        db.close()

    attempts = {"n": 0}

    def behavior(question, model_cfg, agent_config, step_logger=None, cancel_check=None):
        attempts["n"] += 1
        if step_logger:
            step_logger({"type": "thought", "content": f"第{attempts['n']}次尝试"})
        if attempts["n"] == 1:
            raise RuntimeError("首次失败")
        return success_result()

    mock_engine(monkeypatch, behavior)
    sched.start()
    assert wait_until(lambda: read_db(lambda d: d.get(CaseRun, case_id).status == "success"))
    logs = read_db(lambda d: d.query(StepLog).filter(StepLog.case_run_id == case_id)
                   .order_by(StepLog.step_index).all())
    indexes = [log.step_index for log in logs]
    assert indexes == list(range(len(indexes)))
    types = [log.type for log in logs]
    assert types[0] == "thought"  # 第一次尝试的思考留痕
    assert "error" in types
    assert types[-1] == "system"  # 判分说明


# ---------------------------------------------------------------------
# 资源保护
# ---------------------------------------------------------------------


def test_resource_monitor_samples_history(sched, monkeypatch):
    """监控线程按周期采样并写入环形缓冲。"""
    monkeypatch.setattr(scheduler_module, "RESOURCE_SAMPLE_INTERVAL", 0.1)
    sched.start()
    assert wait_until(lambda: len(sched.resource_history()) >= 2, timeout=5)
    sample = sched.resource_history()[-1]
    assert set(sample.keys()) == {"ts", "cpu_percent", "mem_percent", "mem_used_gb", "gpu"}
    assert isinstance(sample["gpu"], list)


def test_resource_pause_blocks_dispatch(sched, monkeypatch):
    """CPU 超阈值暂停派发（不杀运行中），恢复后自动继续。"""
    # 夹具默认关闭资源保护（阈值 100）；本测试专门验证保护行为，恢复默认阈值
    db = SessionLocal()
    try:
        db.merge(Setting(key="cpu_pause_threshold", value=json.dumps(90)))
        db.merge(Setting(key="mem_pause_threshold", value=json.dumps(85)))
        db.commit()
    finally:
        db.close()
    try:
        question = make_question(db, "资源题")
        model = make_model(db, "资源模型")
        task = make_task(db, model, [question.id])
        task_id = task.id
        db.get(EvalTask, task_id).status = "running"
        db.commit()
    finally:
        db.close()
    mock_engine(monkeypatch, lambda *a, **kw: success_result())

    # 直接驱动监控逻辑：CPU 99 → 暂停
    sched._sample_resources = lambda: {"ts": "t", "cpu_percent": 99.0, "mem_percent": 10.0,
                                       "mem_used_gb": 1.0, "gpu": []}
    sched._monitor_once()
    assert sched.resource_paused is True

    sched.start()
    time.sleep(1.0)
    assert read_db(lambda d: d.query(CaseRun).filter(CaseRun.task_id == task_id,
                                                     CaseRun.status == "running").count()) == 0

    # 资源恢复 → 自动继续派发
    sched._sample_resources = lambda: {"ts": "t", "cpu_percent": 10.0, "mem_percent": 10.0,
                                       "mem_used_gb": 1.0, "gpu": []}
    assert wait_until(lambda: read_db(
        lambda d: d.query(CaseRun).filter(CaseRun.task_id == task_id, CaseRun.status == "success").count() == 1
    ))


# ---------------------------------------------------------------------
# 设置热生效 / 进度重算
# ---------------------------------------------------------------------


def test_settings_hot_reload_limits_concurrency(sched, monkeypatch):
    """PUT settings 后调度器下一周期读取新值（max_global_concurrency=1）。"""
    db = SessionLocal()
    try:
        db.merge(Setting(key="max_global_concurrency", value=json.dumps(1)))
        db.commit()
        question = make_question(db, "热生效题")
        model_a = make_model(db, "热生效A", concurrency=4)
        model_b = make_model(db, "热生效B", concurrency=4)
        task = make_task(db, model_a, [question.id], concurrency=8)
        for model in (model_a, model_b):
            for _ in range(2):
                db.add(CaseRun(task_id=task.id, question_id=question.id, model_config_id=model.id, status="pending"))
        task.total_cases = 5
        db.commit()
        task_id = task.id
    finally:
        db.close()

    active = {"now": 0, "max": 0}
    lock = threading.Lock()

    def behavior(question, model_cfg, agent_config, step_logger=None, cancel_check=None):
        with lock:
            active["now"] += 1
            active["max"] = max(active["max"], active["now"])
        time.sleep(0.1)
        with lock:
            active["now"] -= 1
        return success_result()

    mock_engine(monkeypatch, behavior)
    db = SessionLocal()
    try:
        db.get(EvalTask, task_id).status = "running"
        db.commit()
    finally:
        db.close()
    sched.start()
    assert wait_until(lambda: read_db(
        lambda d: d.query(CaseRun).filter(CaseRun.task_id == task_id, CaseRun.status != "pending").count() == 5
    ))
    assert active["max"] == 1


def test_recount_task_progress():
    """进度重算：done=success+failed+timeout（SPEC 口径），failed 含 timeout。"""
    db = SessionLocal()
    try:
        question = make_question(db, "进度题")
        model = make_model(db, "进度模型")
        task = make_task(db, model, [question.id])
        statuses = ["success", "failed", "timeout", "cancelled", "pending", "running"]
        for index, status in enumerate(statuses):
            db.add(CaseRun(task_id=task.id, question_id=question.id,
                           model_config_id=model.id, status=status))
        task.total_cases = len(statuses)
        db.commit()
        recount_task_progress(db, task)
        db.commit()
        assert task.done_cases == 3  # success+failed+timeout
        assert task.failed_cases == 2  # failed+timeout
    finally:
        db.close()


# ---------------------------------------------------------------------
# AI 故障自愈预算（防止「失败→自愈→失败」死循环）
# ---------------------------------------------------------------------


def _make_failed_case(db, attempt, max_retries=1):
    """创建带自愈设置的任务 + 指定 attempt 的失败用例。"""
    question = make_question(db, "自愈题")
    model = make_model(db, "自愈模型")
    task = make_task(db, model, [question.id], status="completed", max_retries=max_retries)
    case = CaseRun(task_id=task.id, question_id=question.id, model_config_id=model.id,
                   status="failed", attempt=attempt, error="[api] 模型服务返回错误")
    db.add(case)
    # 自愈开关默认开启，还需主控模型 id
    db.merge(Setting(key="master_model_id", value=json.dumps(model.id)))
    db.commit()
    return task, case


def test_self_heal_respects_attempt_budget(sched):
    """attempt 已超预算（> max_retries）的失败用例不再被自愈重置。"""
    db = SessionLocal()
    try:
        task, case = _make_failed_case(db, attempt=2, max_retries=1)
        sched._maybe_self_heal(db, task)
        db.refresh(case)
        assert case.status == "failed"  # 预算耗尽，保持失败终态
    finally:
        db.close()


def test_self_heal_resets_and_increments_attempt(sched):
    """预算内（attempt <= max_retries）的失败用例被自愈重置且 attempt+1。"""
    db = SessionLocal()
    try:
        task, case = _make_failed_case(db, attempt=1, max_retries=1)
        sched._maybe_self_heal(db, task)
        db.refresh(case)
        assert case.status == "pending"
        assert case.attempt == 2  # 递增后预算耗尽，下次完成不再自愈
        # 再次自愈：无预算可重置
        sched._maybe_self_heal(db, task)
        db.refresh(case)
        assert case.status == "pending"  # 未被再次改动
    finally:
        db.close()
