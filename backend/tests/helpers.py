"""测试共享造数工具：临时 DB 造题/模型/任务/用例 + mock 裁判 LLM。

供 test_scorer.py / test_reporter.py 复用；全部基于 conftest 覆盖的临时库，
不依赖网络（裁判调用经 mock_judge 拦截）。
"""
import json
import time

from app.models import CaseRun, EvalTask, ModelConfig, Question, Score, StepLog
from app.services import scorer
from app.services.dataset_hub import content_hash

_seq = {"n": 0}


def make_question(db, category="agent", reference="42", metadata=None, content=None, difficulty=None):
    """创建唯一内容的题目（content_hash 全局唯一；title 默认取题面前 20 字）。"""
    _seq["n"] += 1
    unique = content or f"题面-{_seq['n']}-{time.time_ns()}"
    question = Question(
        dataset="agentbench",
        category=category,
        difficulty=difficulty,
        title=unique[:20],
        content=unique,
        reference_answer=reference,
        metadata_json=json.dumps(metadata, ensure_ascii=False) if metadata else None,
        content_hash=content_hash("agentbench", unique),
    )
    db.add(question)
    db.commit()
    return question


def make_model(db, name="模型", model_id="fake-model"):
    """创建模型配置（name 唯一）。"""
    _seq["n"] += 1
    model = ModelConfig(
        name=f"{name}-{_seq['n']}-{time.time_ns()}",
        base_url="http://localhost/v1",
        api_key="sk-test",
        model_id=model_id,
    )
    db.add(model)
    db.commit()
    return model


def make_task(db, model, question_ids, judge_model_id=None, name=None):
    """创建已完成任务（status=completed，便于打分/报告语义）。"""
    task = EvalTask(
        name=name or f"task-{time.time_ns()}",
        model_ids=json.dumps([model.id]),
        question_filter=json.dumps({"question_ids": question_ids}),
        status="completed",
        total_cases=len(question_ids),
        judge_model_id=judge_model_id,
    )
    db.add(task)
    db.commit()
    return task


def make_case(db, task, question, model, status="success", is_correct=1,
              duration_ms=1000, prompt_tokens=100, completion_tokens=50,
              tool_call_count=2, final_answer="42"):
    """创建已完成用例（默认成功且判对）。"""
    case = CaseRun(
        task_id=task.id, question_id=question.id, model_config_id=model.id,
        status=status, is_correct=is_correct, duration_ms=duration_ms,
        prompt_tokens=prompt_tokens, completion_tokens=completion_tokens,
        tool_call_count=tool_call_count, final_answer=final_answer,
    )
    db.add(case)
    db.commit()
    return case


def add_tool_steps(db, case, results):
    """写入 tool_call/tool_result 步骤；result 以"工具执行出错"开头模拟失败观察。"""
    for index, result in enumerate(results):
        db.add(StepLog(case_run_id=case.id, step_index=index * 2, type="tool_call",
                       tool_name="calculator", arguments=json.dumps({"expression": "1+1"})))
        db.add(StepLog(case_run_id=case.id, step_index=index * 2 + 1, type="tool_result",
                       tool_name="calculator", result=result))
    db.commit()


def add_score(db, case, objective=None, judge=None, human=None, final_score=None):
    """直接插入评分行（reporter 测试与 scorer 实现解耦）。"""
    row = Score(
        case_run_id=case.id, task_id=case.task_id, model_config_id=case.model_config_id,
        objective=json.dumps(objective, ensure_ascii=False) if objective is not None else None,
        judge=json.dumps(judge, ensure_ascii=False) if judge is not None else None,
        human=json.dumps(human, ensure_ascii=False) if human is not None else None,
        final_score=final_score,
    )
    db.add(row)
    db.commit()
    return row


def judge_response(completeness=8, reasoning=7, logic=9, reason="理由充分"):
    """构造裁判 chat 响应（content 为严格 JSON）。"""
    return {"content": json.dumps({
        "completeness": completeness, "reasoning": reasoning, "logic": logic, "reason": reason,
    }, ensure_ascii=False)}


def mock_judge(monkeypatch, responses):
    """mock llm_client.chat：responses 依次消费（Exception 元素表示抛出），超出后复用最后一个。

    返回调用记录 {"count": 次数, "messages": [每次的 messages]}。
    """
    calls = {"count": 0, "messages": []}

    def fake_chat(model_cfg, messages, **kwargs):
        calls["count"] += 1
        calls["messages"].append(messages)
        response = responses[min(calls["count"] - 1, len(responses) - 1)]
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(scorer.llm_client, "chat", fake_chat)
    return calls


def get_score(db, case_run_id):
    """按 case_run_id 取评分行。"""
    return db.query(Score).filter(Score.case_run_id == case_run_id).first()
