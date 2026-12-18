# -*- coding: utf-8 -*-
"""阶段5 E2E 全链路联调测试：健康检查→题库→模型连通→建任务→执行→打分→报告导出→步骤留痕审计。"""
import requests, json, time, sys, os

sys.stdout.reconfigure(encoding="utf-8")
B = "http://127.0.0.1:8765/api"
HERE = os.path.dirname(os.path.abspath(__file__))
OUT_JSON = os.path.join(HERE, "phase5_e2e_result.json")
OUT_DIR = os.path.join(HERE, "phase5_out")

results = []
TASK_ID = None
CASES = []


def record(step, ok, detail, seconds):
    results.append({"step": step, "ok": ok, "seconds": round(seconds, 2), "detail": str(detail)})
    print(f"[{'PASS' if ok else 'FAIL'}] {step} ({seconds:.1f}s) {str(detail)[:500]}", flush=True)


def run(step, fn):
    t0 = time.time()
    try:
        detail = fn()
        ok = True
    except Exception as e:
        detail = f"EXCEPTION: {type(e).__name__}: {e}"
        ok = False
    record(step, ok, detail, time.time() - t0)
    return ok


def expect(cond, msg_ok, msg_bad):
    if not cond:
        raise AssertionError(msg_bad)
    return msg_ok


def api(method, path, **kw):
    r = requests.request(method, B + path, timeout=kw.pop("timeout", 30), **kw)
    body = r.json()
    if body.get("code") != 0:
        raise AssertionError(f"{method} {path} -> HTTP {r.status_code} body={json.dumps(body, ensure_ascii=False)[:300]}")
    return body["data"]


def s_health():
    d = api("GET", "/health", timeout=10)
    return expect(d["status"] == "ok" and d["db"] == "ok",
                  f"status={d['status']} version={d['version']} db={d['db']}", f"健康检查异常: {d}")


def s_questions():
    out = {}
    for cat in ("code", "reasoning", "knowledge", "agent"):
        d = api("GET", "/questions", params={"category": cat, "page_size": 1}, timeout=10)
        out[cat] = d["total"]
    empty = [k for k, v in out.items() if v == 0]
    return expect(not empty, f"各分类题数={out}，无空分类，跳过数据集下载", f"存在空分类: {empty}，题数={out}")


def s_models():
    d = api("GET", "/models", timeout=10)
    items = d["items"] if isinstance(d, dict) else d
    byname = {m["model_id"]: m for m in items}
    missing = [n for n in ("ai1-qwen3.8-flash", "hy3") if n not in byname]
    if missing:
        raise AssertionError(f"缺少测试模型: {missing}，现有={[m['model_id'] for m in items]}")
    out = {}
    for name in ("ai1-qwen3.8-flash", "hy3"):
        m = byname[name]
        t = api("POST", f"/models/{m['id']}/test", timeout=90)
        out[name] = {"ok": t.get("ok"), "latency_ms": t.get("latency_ms"), "error": t.get("error")}
    bad = {k: v for k, v in out.items() if not v["ok"]}
    return expect(not bad, f"2个测试模型连通性通过: {json.dumps(out, ensure_ascii=False)}", f"连通性失败: {json.dumps(out, ensure_ascii=False)}")


def s_create_task():
    ids = []
    for cat, n in (("code", 2), ("reasoning", 2)):
        d = api("GET", "/questions", params={"category": cat, "page_size": n, "page": 1}, timeout=10)
        ids += [q["id"] for q in d["items"][:n]]
    body = {
        "name": f"phase5-e2e-{time.strftime('%m%d-%H%M%S')}",
        "model_ids": [1, 2],
        "question_filter": {"question_ids": ids},
        "judge_model_id": 1,
        "concurrency": 2,
        "max_retries": 1,
    }
    d = api("POST", "/tasks", json=body, timeout=30)
    global TASK_ID
    TASK_ID = d["id"]
    return expect(d["total_cases"] == len(ids) * 2,
                  f"task_id={TASK_ID} total_cases={d['total_cases']}（{len(ids)}题x2模型）question_ids={ids} status={d['status']}",
                  f"case数不符: {d['total_cases']} != {len(ids)*2}")


def s_run_task():
    api("POST", f"/tasks/{TASK_ID}/start", timeout=15)
    deadline = time.time() + 600
    last, polls = None, 0
    while time.time() < deadline:
        last = api("GET", f"/tasks/{TASK_ID}", timeout=15)
        polls += 1
        if last["status"] in ("completed", "failed", "cancelled"):
            break
        time.sleep(5)
    if not last:
        raise AssertionError("未获取到任务状态")
    if last["status"] != "completed":
        raise AssertionError(f"任务未完成: status={last['status']} done={last['done_cases']}/{last['total_cases']} error={last.get('error')}")
    return f"status=completed done={last['done_cases']}/{last['total_cases']} 轮询{polls}次"


def s_case_results():
    d = api("GET", f"/tasks/{TASK_ID}/cases", params={"page_size": 50}, timeout=15)
    global CASES
    CASES = d["items"]
    rows = [{k: c[k] for k in ("id", "model_config_id", "status", "is_correct", "duration_ms", "tool_call_count", "error")} for c in CASES]
    succ = [c for c in CASES if c["status"] == "success"]
    judged = [c for c in CASES if c["is_correct"] is not None]
    return expect(succ and judged,
                  f"成功{len(succ)}/{len(CASES)}，客观判分非空{len(judged)}条；明细={json.dumps(rows, ensure_ascii=False)}",
                  f"无成功用例或判分缺失: {json.dumps(rows, ensure_ascii=False)}")


def s_score():
    d = api("POST", f"/tasks/{TASK_ID}/score", json={"use_judge": True}, timeout=600)
    return expect(d.get("scored", 0) > 0,
                  f"scored={d.get('scored')} skipped={d.get('skipped')}", f"打分结果异常: {d}")


def s_report():
    d = api("GET", f"/tasks/{TASK_ID}/report", timeout=60)
    models = d.get("models") or d.get("ranking") or []
    brief = [{k: m.get(k) for k in ("model_name", "model_id", "final_score", "success_rate", "objective_score")} for m in models] if isinstance(models, list) else list(d.keys())
    return expect(bool(d), f"报告聚合字段={list(d.keys())}；模型指标={json.dumps(brief, ensure_ascii=False)[:400]}", f"报告为空: {d}")


def s_export():
    os.makedirs(OUT_DIR, exist_ok=True)
    sizes = {}
    for fmt in ("md", "html"):
        r = requests.get(B + f"/tasks/{TASK_ID}/report/export", params={"format": fmt}, timeout=60)
        path = os.path.join(OUT_DIR, f"report_task{TASK_ID}.{fmt}")
        with open(path, "wb") as f:
            f.write(r.content)
        sizes[fmt] = len(r.content)
    return expect(all(v > 0 for v in sizes.values()), f"md={sizes['md']}B html={sizes['html']}B -> {OUT_DIR}", f"导出文件为空: {sizes}")


def s_steps():
    # 留痕审计不变量：step_logs 忠实镜像 transcript——
    #   1) assistant 带 tool_calls 且有文本的消息数 == thought 步骤数（SPEC 6.5：有内容才记 thought）；
    #   2) tool_call/tool_result 步骤数与 tool_call_count 配对一致；
    #   3) 最终答案有留痕（answer 步骤或 final_answer 非空）。
    tool_cases = sorted(CASES, key=lambda c: c["tool_call_count"] or 0, reverse=True)
    cid = tool_cases[0]["id"]
    target = tool_cases[0]["tool_call_count"] or 0
    d = api("GET", f"/cases/{cid}/steps", timeout=15)
    items = d["items"] if isinstance(d, dict) else d
    types = {}
    for st in items:
        types[st["type"]] = types.get(st["type"], 0) + 1
    detail = api("GET", f"/cases/{cid}", timeout=15)
    tr = detail.get("transcript")
    if isinstance(tr, str):
        tr = json.loads(tr) if tr else []
    expected_thought = sum(1 for m in (tr or [])
                           if m.get("role") == "assistant" and m.get("tool_calls") and (m.get("content") or "").strip())
    actual_thought = types.get("thought", 0)
    paired = types.get("tool_call", 0) == types.get("tool_result", 0) == target
    has_answer = types.get("answer", 0) > 0 or bool(tool_cases[0].get("final_answer"))
    ok = bool(items) and paired and has_answer and actual_thought == expected_thought
    return expect(ok,
                  f"case={cid} 共{len(items)}条步骤，类型分布={types}；tool_call/tool_result与tool_call_count={target}配对一致；"
                  f"thought镜像transcript({actual_thought}/{expected_thought})；答案有留痕",
                  f"case={cid} 留痕不全: 类型分布={types} tool_call_count={target} "
                  f"thought实际={actual_thought} 预期={expected_thought} answer留痕={has_answer}")


def main():
    t0 = time.time()
    run("B1健康检查", s_health)
    run("B2题库分类覆盖", s_questions)
    run("B3模型存在与连通", s_models)
    run("B4创建批量任务", s_create_task)
    run("B5执行任务至完成", s_run_task)
    run("B5b用例客观判分结果", s_case_results)
    run("B6打分(含裁判)", s_score)
    run("B6b报告聚合", s_report)
    run("B6c导出md+html", s_export)
    run("B7步骤日志留痕审计", s_steps)
    total = round(time.time() - t0, 1)
    passed = sum(1 for r in results if r["ok"])
    summary = {"task_id": TASK_ID, "total_seconds": total, "passed": passed, "total": len(results), "steps": results}
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print(f"\n===== E2E 汇总: {passed}/{len(results)} 通过, 总耗时 {total}s, task_id={TASK_ID} =====")
    print(f"结果已写入 {OUT_JSON}")


if __name__ == "__main__":
    main()
