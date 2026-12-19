"""数据库查询性能基准（阶段6）。

对题库列表与 dashboard 端点做量化计时与 SQL 查询计数，验证索引与查询合并的
优化效果。使用独立临时库（backend/data/bench/agentbench_bench.db），不触碰真实数据库。

用法（在 backend/ 目录下）：
  .venv/Scripts/python.exe scripts/bench.py                        # 播种 + 前后对比
  .venv/Scripts/python.exe scripts/bench.py --questions 5000 --cases 2000
  .venv/Scripts/python.exe scripts/bench.py --skip-seed            # 复用已有临时库
  .venv/Scripts/python.exe scripts/bench.py --cleanup              # 仅删除临时库

流程：
1. 环境变量指向临时库 → 导入 app（建表 + 轻量迁移）；
2. 播种大数据量（题目/任务/用例/步骤日志/打分）；
3. "优化前"：删除阶段6新增复合索引后测量（模拟旧库）；
4. "优化后"：重建索引后测量；
5. 输出对比表（平均耗时 ms、每次请求 SQL 查询条数）。
"""
import argparse
import os
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

BENCH_DIR = Path(__file__).resolve().parent.parent / "data" / "bench"
BENCH_DB = BENCH_DIR / "agentbench_bench.db"


def _setup_env():
    BENCH_DIR.mkdir(parents=True, exist_ok=True)
    os.environ["DB_URL"] = "sqlite:///" + BENCH_DB.as_posix()
    os.environ["AB_DATA_DIR"] = str(BENCH_DIR)
    os.environ["AB_SCHEDULER_DISABLED"] = "1"


_setup_env()

from sqlalchemy import event, text  # noqa: E402

from app.database import engine, init_db  # noqa: E402

# 阶段6新增复合索引（与 app.database._EXTRA_INDEXES 一致）
COMPOSITE_INDEXES = (
    "ix_case_runs_task_status",
    "ix_scores_model_task",
    "ix_step_logs_case_type",
)

ENDPOINTS = (
    ("GET", "/api/questions?page=1&page_size=20"),
    ("GET", "/api/questions?page=1&page_size=50&tags=bench"),
    ("GET", "/api/dashboard/summary"),
    ("GET", "/api/reports/trend?model_id=1&limit=10"),
    ("GET", "/api/tasks?page=1&page_size=20"),
    ("GET", "/api/tasks/1/cases?status=success&page_size=50"),
    ("GET", "/api/tasks/1/scores?page=1&page_size=50"),
)

REPEATS = 7


def seed(questions: int, cases: int, steps_per_case: int):
    """批量播种基准数据（bulk_insert_mappings，秒级完成）。"""
    from app.models import CaseRun, EvalTask, ModelConfig, Question, Score, StepLog
    from app.services.dataset_hub import content_hash

    db = engine.connect()
    db.close()
    from app.database import SessionLocal

    session = SessionLocal()
    try:
        if session.query(Question.id).first() is not None:
            print("临时库已有数据，跳过播种")
            return
        print(f"播种: questions={questions}, case_runs={cases}, step_logs={cases * steps_per_case} ...")
        t0 = time.perf_counter()

        question_rows = []
        for i in range(questions):
            content = f"bench 题目 {i}: 计算 {i} * {i} 并给出答案"
            question_rows.append({
                "dataset": ["gsm8k", "mbpp", "humaneval"][i % 3],
                "category": ["reasoning", "code", "code"][i % 3],
                "difficulty": ["easy", "medium", "hard"][i % 3],
                "title": f"bench-{i}",
                "content": content,
                "reference_answer": str(i * i),
                "tags": '["bench"]' if i % 2 == 0 else None,
                "source": "bench",
                "content_hash": content_hash("bench", content),
            })
        session.bulk_insert_mappings(Question, question_rows)

        model_rows = [
            {"name": "bench-model-a", "base_url": "http://localhost/v1", "api_key": "sk-bench",
             "model_id": "bench-a", "status": "unknown"},
            {"name": "bench-model-b", "base_url": "http://localhost/v1", "api_key": "sk-bench",
             "model_id": "bench-b", "status": "unknown"},
        ]
        session.bulk_insert_mappings(ModelConfig, model_rows)

        task_rows = [
            {"name": f"bench-task-{i}", "model_ids": "[1,2]",
             "question_filter": '{"datasets": ["gsm8k"]}', "status": "completed",
             "total_cases": cases // 3, "judge_model_id": None}
            for i in range(3)
        ]
        session.bulk_insert_mappings(EvalTask, task_rows)
        session.flush()

        case_rows = []
        for i in range(cases):
            case_rows.append({
                "task_id": (i % 3) + 1,
                "question_id": (i % questions) + 1,
                "model_config_id": (i % 2) + 1,
                "status": "success",
                "is_correct": i % 2,
                "duration_ms": 1000 + i % 500,
                "prompt_tokens": 100, "completion_tokens": 50, "tool_call_count": 2,
            })
        session.bulk_insert_mappings(CaseRun, case_rows)
        session.flush()

        step_rows = []
        for i in range(cases):
            for s in range(steps_per_case):
                step_rows.append({
                    "case_run_id": i + 1,
                    "step_index": s,
                    "type": ["thought", "tool_call", "tool_result", "answer"][s % 4],
                    "content": f"bench step {s}",
                    "tool_name": "calculator" if s % 4 == 1 else None,
                    "result": f"= {i * s}" if s % 4 == 2 else None,
                })
        session.bulk_insert_mappings(StepLog, step_rows)

        score_rows = []
        for i in range(cases):
            score_rows.append({
                "case_run_id": i + 1,
                "task_id": (i % 3) + 1,
                "model_config_id": (i % 2) + 1,
                "objective": '{"is_correct": %d, "duration_ms": 1000}' % (i % 2),
                "judge": '{"completeness": 8, "reasoning": 7, "logic": 9, "reason": "bench"}' if i % 3 else None,
                "final_score": 60.0 + (i % 40),
            })
        session.bulk_insert_mappings(Score, score_rows)

        session.commit()
        print(f"播种完成: {time.perf_counter() - t0:.1f}s")
    finally:
        session.close()


class QueryCounter:
    """统计代码块内执行的 SQL 条数。"""

    def __init__(self):
        self.count = 0

    def _inc(self, *args, **kwargs):
        self.count += 1

    def __enter__(self):
        event.listen(engine, "before_cursor_execute", self._inc)
        return self

    def __exit__(self, *exc):
        event.remove(engine, "before_cursor_execute", self._inc)
        return False


def measure(client):
    """测量全部端点：返回 {路径: (平均耗时ms, 每次请求SQL条数)}。"""
    results = {}
    for method, path in ENDPOINTS:
        durations = []
        query_count = 0
        for _ in range(REPEATS):
            with QueryCounter() as counter:
                start = time.perf_counter()
                resp = client.get(path)
                elapsed = (time.perf_counter() - start) * 1000
            assert resp.status_code == 200, f"{path} -> {resp.status_code}"
            assert resp.json()["code"] == 0, f"{path} -> {resp.json()}"
            durations.append(elapsed)
            query_count += counter.count
        results[path] = (sum(durations) / len(durations), query_count // REPEATS)
    return results


def warmup(client):
    """每个索引状态下先预热一遍，减少缓存冷热带来的顺序偏差。"""
    for _, path in ENDPOINTS:
        client.get(path)


def set_indexes(enabled: bool):
    """建/删阶段6复合索引（模拟优化前后的库状态）。"""
    ddl = {
        "ix_case_runs_task_status": "CREATE INDEX {act} ix_case_runs_task_status ON case_runs (task_id, status)",
        "ix_scores_model_task": "CREATE INDEX {act} ix_scores_model_task ON scores (model_config_id, task_id, final_score)",
        "ix_step_logs_case_type": "CREATE INDEX {act} ix_step_logs_case_type ON step_logs (case_run_id, type)",
    }
    with engine.begin() as conn:
        for name, template in ddl.items():
            action = "IF NOT EXISTS" if enabled else ""
            if not enabled:
                conn.execute(text(f"DROP INDEX IF EXISTS {name}"))
            else:
                conn.execute(text(template.format(act=action)))


# 阶段6复合索引直接服务的核心 SQL（调度/打分/趋势热路径）
SQL_PROBES = (
    ("case_runs 按任务+状态筛选（调度取用例）",
     "SELECT id, status FROM case_runs WHERE task_id = 1 AND status = 'success'"),
    ("scores 按模型聚合任务分（趋势/排名）",
     "SELECT task_id, AVG(final_score) FROM scores WHERE model_config_id = 1 GROUP BY task_id"),
    ("step_logs 工具结果统计（客观判分，按任务联表）",
     "SELECT s.case_run_id, COUNT(*), SUM(CASE WHEN s.result IS NULL OR s.result LIKE '工具执行出错%' THEN 1 ELSE 0 END) "
     "FROM step_logs s JOIN case_runs c ON s.case_run_id = c.id "
     "WHERE s.type = 'tool_result' AND c.task_id = 1 GROUP BY s.case_run_id"),
    ("case_runs 任务进度计数",
     "SELECT status, COUNT(*) FROM case_runs WHERE task_id = 1 GROUP BY status"),
)
SQL_PROBE_ITERATIONS = 30


def probe_sql():
    """直接计时核心 SQL（无 HTTP/序列化开销），返回 {名称: (前ms, 后ms, 前计划, 后计划)}。

    每个索引状态使用全新连接，避免 sqlite3 预编译语句缓存拿到旧执行计划。
    """
    import sqlite3

    results = {}

    def _measure_phase(enabled):
        set_indexes(enabled)
        conn = sqlite3.connect(BENCH_DB.as_posix())
        try:
            cur = conn.cursor()
            timings = {}
            plans = {}
            for name, sql in SQL_PROBES:
                cur.execute(sql).fetchall()  # 预热
                start = time.perf_counter()
                for _ in range(SQL_PROBE_ITERATIONS):
                    cur.execute(sql).fetchall()
                timings[name] = (time.perf_counter() - start) * 1000 / SQL_PROBE_ITERATIONS
                plan_rows = cur.execute("EXPLAIN QUERY PLAN " + sql).fetchall()
                plans[name] = " | ".join(row[3] for row in plan_rows)
            return timings, plans
        finally:
            conn.close()

    before_timings, before_plans = _measure_phase(False)
    after_timings, after_plans = _measure_phase(True)
    set_indexes(True)
    for name, _ in SQL_PROBES:
        results[name] = (before_timings[name], after_timings[name], before_plans[name], after_plans[name])
    return results


def print_sql_probes(probes):
    print("\n核心 SQL 微基准（直接计时，非 HTTP）：")
    for name, (before_ms, after_ms, before_plan, after_plan) in probes.items():
        speedup = f"{before_ms / after_ms:.1f}x" if after_ms else "-"
        print(f"\n  {name}")
        print(f"    优化前: {before_ms:.2f} ms   优化后: {after_ms:.2f} ms   加速: {speedup}")
        print(f"    优化前计划: {before_plan}")
        print(f"    优化后计划: {after_plan}")


def print_table(before, after):
    print(f"\n{'端点':<52}{'优化前 ms':>10}{'优化后 ms':>10}{'前SQL':>7}{'后SQL':>7}")
    print("-" * 86)
    for path in before:
        b_ms, b_q = before[path]
        a_ms, a_q = after[path]
        print(f"{path:<52}{b_ms:>10.1f}{a_ms:>10.1f}{b_q:>7}{a_q:>7}")


def main():
    parser = argparse.ArgumentParser(description="AgentBench 数据库查询基准")
    parser.add_argument("--questions", type=int, default=5000)
    parser.add_argument("--cases", type=int, default=2000)
    parser.add_argument("--steps-per-case", type=int, default=5)
    parser.add_argument("--skip-seed", action="store_true")
    parser.add_argument("--cleanup", action="store_true", help="删除临时库后退出")
    args = parser.parse_args()

    # Windows 控制台 GBK 编码下避免中文输出乱码
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    if args.cleanup:
        shutil.rmtree(BENCH_DIR, ignore_errors=True)
        print(f"已删除临时库目录: {BENCH_DIR}")
        return

    init_db()
    if not args.skip_seed:
        seed(args.questions, args.cases, args.steps_per_case)

    import logging

    from fastapi.testclient import TestClient

    from app.main import app

    # 压掉 httpx2 每请求一条的 INFO 日志，保持输出可读
    logging.getLogger("httpx2").setLevel(logging.WARNING)

    with TestClient(app) as client:
        # 预热（连接池/ORM 缓存）
        client.get("/api/health")

        set_indexes(False)
        warmup(client)
        before = measure(client)
        set_indexes(True)
        warmup(client)
        after = measure(client)

    print_table(before, after)
    print_sql_probes(probe_sql())
    from app.database import SessionLocal
    from app.models import CaseRun, Question, Score, StepLog

    session = SessionLocal()
    try:
        actual = {
            "questions": session.query(Question.id).count(),
            "case_runs": session.query(CaseRun.id).count(),
            "step_logs": session.query(StepLog.id).count(),
            "scores": session.query(Score.id).count(),
        }
    finally:
        session.close()
    print(f"\n实际数据规模: questions={actual['questions']}, case_runs={actual['case_runs']}, "
          f"step_logs={actual['step_logs']}, scores={actual['scores']}; "
          f"每端点重复 {REPEATS} 次取平均，SQL 微基准重复 {SQL_PROBE_ITERATIONS} 次取平均")


if __name__ == "__main__":
    main()
