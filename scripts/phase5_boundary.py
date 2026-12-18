# -*- coding: utf-8 -*-
"""阶段5 边界异常测试：C1接口不可用 C2非法输入 C3超时 C4断点续跑 C5大数据量。
用法: python phase5_boundary.py c1|c2|c3|c4setup|c4verify|c5|all
"""
import requests, json, time, sys, os

sys.stdout.reconfigure(encoding="utf-8")
B = "http://127.0.0.1:8765/api"
HERE = os.path.dirname(os.path.abspath(__file__))
OUT_JSON = os.path.join(HERE, "phase5_boundary_result.json")
SNAP = os.path.join(HERE, "phase5_c4_snapshot.json")
results = []


def _load_test_env():
    """测试密钥从 backend/.env.test 读取（该文件已 gitignore），避免密钥入库。"""
    env_path = os.path.join(HERE, "..", "backend", ".env.test")
    vals = {}
    if os.path.exists(env_path):
        with open(env_path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if "=" in line and not line.startswith("#"):
                    k, v = line.split("=", 1)
                    vals[k.strip()] = v.strip()
    return vals


_TEST_ENV = _load_test_env()
TEST_BASE_URL = os.environ.get("AB_TEST_BASE_URL") or _TEST_ENV.get("AB_TEST_BASE_URL", "")
TEST_API_KEY = os.environ.get("AB_TEST_API_KEY") or _TEST_ENV.get("AB_TEST_API_KEY", "")


def record(cid, name, expected, actual, ok, seconds=None):
    results.append({"id": cid, "name": name, "expected": expected, "actual": str(actual),
                    "ok": ok, "seconds": round(seconds, 2) if seconds else None})
    print(f"[{'PASS' if ok else 'FAIL'}] {cid} {name}\n  预期: {expected}\n  实际: {str(actual)[:600]}", flush=True)


def api(method, path, **kw):
    r = requests.request(method, B + path, timeout=kw.pop("timeout", 30), **kw)
    body = r.json()
    if body.get("code") != 0:
        raise AssertionError(f"{method} {path} -> HTTP {r.status_code} body={json.dumps(body, ensure_ascii=False)[:300]}")
    return body["data"]


def wait_task(tid, timeout=600, target=("completed", "failed", "cancelled")):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = api("GET", f"/tasks/{tid}", timeout=15)
        if last["status"] in target:
            return last
        time.sleep(4)
    return last


def make_model(name, base_url, model_id, timeout, api_key=None):
    d = api("POST", "/models", json={"name": name, "base_url": base_url, "api_key": api_key or TEST_API_KEY,
                                     "model_id": model_id, "concurrency": 1, "timeout": timeout,
                                     "temperature": 0.3, "max_tokens": 512, "enabled": True}, timeout=15)
    return d["id"]


def first_question(category="reasoning"):
    d = api("GET", "/questions", params={"category": category, "page_size": 1}, timeout=10)
    return d["items"][0]["id"]


def cleanup_model(mid):
    try:
        requests.delete(B + f"/models/{mid}", timeout=10)
    except Exception:
        pass


# ---------- C1 接口不可用 ----------
def c1():
    t0 = time.time()
    mid = make_model("qa-fake-unreachable", "http://127.0.0.1:9/none", "fake-model", 10)
    try:
        qid = first_question("reasoning")
        t = api("POST", "/tasks", json={"name": "qa-c1-unreachable", "model_ids": [mid],
                                        "question_filter": {"question_ids": [qid]}, "max_retries": 0}, timeout=20)
        tid = t["id"]
        api("POST", f"/tasks/{tid}/start", timeout=15)
        fin = wait_task(tid, timeout=180)
        cases = api("GET", f"/tasks/{tid}/cases", params={"page_size": 10}, timeout=15)["items"]
        c = cases[0]
        health = api("GET", "/health", timeout=10)
        err = (c.get("error") or "")[:200]
        ok = (fin["status"] in ("completed", "failed") and c["status"] in ("failed", "timeout")
              and err != "" and health["status"] == "ok")
        record("C1", "接口不可用(假base_url)跑1题",
               "任务终止不挂死；用例failed/timeout；错误信息可读；系统仍健康",
               f"task_status={fin['status']} case_status={c['status']} error={err!r} health={health['status']} failed_cases={fin['failed_cases']}/{fin['total_cases']}", ok, time.time() - t0)
    finally:
        cleanup_model(mid)


# ---------- C2 非法输入 ----------
def c2():
    t0 = time.time()
    payloads = [
        ("空question_filter", {"name": "qa-c2a", "model_ids": [1], "question_filter": {}}),
        ("空用例列表", {"name": "qa-c2b", "model_ids": [1], "question_filter": {"question_ids": []}}),
        ("不存在的模型id", {"name": "qa-c2c", "model_ids": [99999], "question_filter": {"limit": 1}}),
        ("并发=0", {"name": "qa-c2d", "model_ids": [1], "question_filter": {"limit": 1}, "concurrency": 0}),
        ("并发=999", {"name": "qa-c2e", "model_ids": [1], "question_filter": {"limit": 1}, "concurrency": 999}),
    ]
    lines, all_ok = [], True
    for label, body in payloads:
        r = requests.post(B + "/tasks", json=body, timeout=15)
        try:
            j = r.json()
            unified = set(j.keys()) >= {"code", "message"}
            desc = f"HTTP {r.status_code} code={j.get('code')} message={str(j.get('message'))[:80]!r} 统一结构={unified}"
        except Exception:
            unified = False
            desc = f"HTTP {r.status_code} 非JSON响应"
        bad = (r.status_code >= 500) or (r.status_code < 400 and r.status_code != 200) or not unified
        if r.status_code == 200:
            bad = not (unified and j.get("code") != 0)  # SPEC设计: HTTP 200 + code!=0 亦为统一错误
        lines.append(f"{label}: {desc}")
        if bad:
            all_ok = False
    record("C2", "非法输入(空filter/空列表/不存在模型/超范围并发)",
           "均返回4xx或200+code!=0的统一错误结构，绝不500", " | ".join(lines), all_ok, time.time() - t0)


# ---------- C3 超时 ----------
def c3():
    t0 = time.time()
    mid = make_model("qa-timeout-1s", TEST_BASE_URL, "ai1-qwen3.8-flash", 1)
    try:
        qid = first_question("reasoning")
        t = api("POST", "/tasks", json={"name": "qa-c3-timeout", "model_ids": [mid],
                                        "question_filter": {"question_ids": [qid]}, "max_retries": 0}, timeout=20)
        tid = t["id"]
        api("POST", f"/tasks/{tid}/start", timeout=15)
        fin = wait_task(tid, timeout=180)
        cases = api("GET", f"/tasks/{tid}/cases", params={"page_size": 10}, timeout=15)["items"]
        c = cases[0]
        err = (c.get("error") or "")[:200]
        dur = c.get("duration_ms")
        ok = fin["status"] in ("completed", "failed") and c["status"] in ("timeout", "failed") and "超时" in err or "timeout" in err.lower() or "tim" in err.lower()
        ok = ok and (dur is None or dur < 60000)
        record("C3", "模型timeout=1s跑1题",
               "超时被捕获记为timeout/failed，快速返回不挂死",
               f"task_status={fin['status']} case_status={c['status']} duration_ms={dur} error={err!r}", bool(ok), time.time() - t0)
    finally:
        cleanup_model(mid)


# ---------- C4 断点续跑 ----------
def c4setup():
    qd = api("GET", "/questions", params={"category": "reasoning", "page_size": 6}, timeout=10)
    qids = [q["id"] for q in qd["items"]]
    t = api("POST", "/tasks", json={"name": "qa-c4-resume", "model_ids": [1],
                                    "question_filter": {"question_ids": qids},
                                    "concurrency": 1, "max_retries": 0}, timeout=20)
    tid = t["id"]
    api("POST", f"/tasks/{tid}/start", timeout=15)
    deadline = time.time() + 300
    snap = []
    while time.time() < deadline:
        cases = api("GET", f"/tasks/{tid}/cases", params={"page_size": 20}, timeout=15)["items"]
        done = [c for c in cases if c["status"] in ("success", "failed", "timeout")]
        if len(done) >= 2:
            snap = [{"id": c["id"], "status": c["status"], "is_correct": c["is_correct"],
                     "final_answer": (c.get("final_answer") or "")[:100]} for c in cases]
            break
        time.sleep(4)
    with open(SNAP, "w", encoding="utf-8") as f:
        json.dump({"task_id": tid, "snapshot": snap}, f, ensure_ascii=False, indent=2)
    done_n = len([c for c in snap if c["status"] != "pending"])
    print(f"C4-SETUP task_id={tid} 中断时快照: {json.dumps(snap, ensure_ascii=False)}")
    print(f"NOW-KILL-SERVER (已完成{done_n}条)")


def c4verify():
    t0 = time.time()
    with open(SNAP, encoding="utf-8") as f:
        data = json.load(f)
    tid = data["task_id"]
    before = {c["id"]: c for c in data["snapshot"]}
    pre_done = {k: v for k, v in before.items() if v["status"] in ("success", "failed", "timeout")}
    fin = wait_task(tid, timeout=480)
    cases = api("GET", f"/tasks/{tid}/cases", params={"page_size": 20}, timeout=15)["items"]
    after = {c["id"]: c for c in cases}
    lost = [cid for cid, v in pre_done.items()
            if after.get(cid, {}).get("status") not in ("success", "failed", "timeout")
            or after[cid]["is_correct"] != v["is_correct"]]
    finished = len([c for c in cases if c["status"] in ("success", "failed", "timeout")])
    ok = fin["status"] == "completed" and not lost and finished == len(cases)
    record("C4", f"断点续跑(task={tid},中断前完成{len(pre_done)}条)",
           "重启后任务自动恢复并跑完；中断前已完成用例结果不丢失",
           f"final_status={fin['status']} 完成{finished}/{len(cases)} 丢失/篡改={lost}", ok, time.time() - t0)


# ---------- C5 大数据量 ----------
def c5():
    t0 = time.time()
    t = api("POST", "/tasks", json={"name": "qa-c5-large-220", "model_ids": [1],
                                    "question_filter": {"datasets": ["gsm8k"], "limit": 220},
                                    "concurrency": 4, "max_retries": 0}, timeout=30)
    tid = t["id"]
    ok_create = t["total_cases"] >= 200
    api("POST", f"/tasks/{tid}/start", timeout=15)
    prog, samples = [], []
    deadline = time.time() + 90
    while time.time() < deadline:
        d = api("GET", f"/tasks/{tid}", timeout=15)
        prog.append((d["done_cases"], d["failed_cases"], d["status"]))
        time.sleep(10)
    api("POST", f"/tasks/{tid}/cancel", timeout=15)
    fin = wait_task(tid, timeout=60, target=("cancelled", "completed", "failed"))
    health = api("GET", "/health", timeout=10)
    increasing = any(prog[i + 1][0] + prog[i + 1][1] > prog[i][0] + prog[i][1] for i in range(len(prog) - 1))
    ok = ok_create and increasing and fin["status"] in ("cancelled", "completed") and health["status"] == "ok"
    record("C5", f"大数据量{t['total_cases']}题建任务+调度",
           "任务创建成功(>=200题)、调度推进(done递增)、可取消、系统不卡死",
           f"total={t['total_cases']} 进度采样={prog} final={fin['status']} health={health['status']}", ok, time.time() - t0)


def main():
    sel = sys.argv[1] if len(sys.argv) > 1 else "all"
    fns = {"c1": c1, "c2": c2, "c3": c3, "c4setup": c4setup, "c4verify": c4verify, "c5": c5}
    if sel == "all":
        for k in ("c1", "c2", "c3"):
            fns[k]()
    else:
        fns[sel]()
    if sel != "c4setup":
        with open(OUT_JSON, "w", encoding="utf-8") as f:
            json.dump(results, f, ensure_ascii=False, indent=2)
        print(f"\n结果已写入 {OUT_JSON}")


if __name__ == "__main__":
    main()
