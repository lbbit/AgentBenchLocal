"""种子数据脚本：测试模型 + 12 道内置 Agent 工具题。

功能：
1. 创建 backend/.env.test（已存在则跳过），内容为网关地址与密钥占位
   （真实值请自行填写，也可用环境变量覆盖）；
2. 读取 .env.test（自实现极简解析，不引入 python-dotenv；环境变量优先），
   model_configs 表为空时插入两个测试模型（qwen3.8-flash / hy3）；
3. 无 seed 来源的 Agent 题时插入 12 道内置 Agent 工具调用题
   （dataset=agentbench, category=agent），涵盖计算器多步运算、文本检索、
   python_exec 计算三类，metadata 含 tools/expected_output/checker，
   reference_answer 填期望值，判分逻辑明确（exact/contains/numeric）。

可重复执行（幂等）。运行：backend/.venv/Scripts/python.exe backend/scripts/seed.py
"""
import json
import sys
from pathlib import Path

# 保证直接运行本脚本时能导入 app 包（将 backend/ 加入 sys.path）
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import config  # noqa: E402
from app.database import SessionLocal, init_db  # noqa: E402
from app.models import ModelConfig, Question  # noqa: E402
from app.services.dataset_hub import content_hash  # noqa: E402

# .env.test 路径与默认内容（密钥不入 git：.gitignore 已忽略 .env.*）。
# 默认仅生成占位配置：真实网关地址与 API Key 请自行填入 .env.test，
# 或通过环境变量 AB_TEST_BASE_URL / AB_TEST_API_KEY 提供（环境变量优先）。
ENV_TEST_PATH = config.BASE_DIR / ".env.test"
ENV_TEST_DEFAULT_CONTENT = (
    "AB_TEST_BASE_URL=https://api.example.com/v1\n"
    "AB_TEST_API_KEY=\n"
)

# 种子题统一来源标记（幂等判断依据，与下载导入的题目区分）
SEED_SOURCE = "seed"


def parse_env_file(path: Path) -> dict:
    """极简 .env 解析：忽略空行与 # 注释，按第一个 = 分割键值。"""
    result = {}
    if not path.exists():
        return result
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        result[key.strip()] = value.strip()
    return result


def ensure_env_test() -> None:
    """创建 .env.test（已存在则跳过，避免覆盖用户改动）。"""
    if ENV_TEST_PATH.exists():
        print(f"[seed] .env.test 已存在，跳过创建: {ENV_TEST_PATH}")
        return
    ENV_TEST_PATH.write_text(ENV_TEST_DEFAULT_CONTENT, encoding="utf-8")
    print(f"[seed] 已创建 {ENV_TEST_PATH}")


def seed_models(db) -> int:
    """model_configs 表为空时插入两个测试模型，返回插入数量。"""
    if db.query(ModelConfig).count() > 0:
        print("[seed] model_configs 非空，跳过模型种子")
        return 0
    env = parse_env_file(ENV_TEST_PATH)
    # 环境变量优先于 .env.test 文件（SPEC 第 9 节）
    base_url = env.get("AB_TEST_BASE_URL")
    api_key = env.get("AB_TEST_API_KEY")
    if not base_url or not api_key:
        print("[seed][WARN] 缺少 AB_TEST_BASE_URL / AB_TEST_API_KEY，跳过模型种子")
        return 0
    db.add(ModelConfig(name="qwen3.8-flash", base_url=base_url, api_key=api_key, model_id="ai1-qwen3.8-flash"))
    db.add(ModelConfig(name="hy3", base_url=base_url, api_key=api_key, model_id="hy3"))
    db.commit()
    print(f"[seed] 已插入 2 个测试模型（base_url={base_url}）")
    return 2


def _agent_question(
    title: str, content: str, tools: list, expected: str, checker: str, difficulty: str,
) -> dict:
    """构造一道 Agent 工具题草稿（metadata 结构统一）。"""
    return {
        "title": title,
        "content": content,
        "reference_answer": expected,
        "metadata": {
            "tools": tools,
            "expected_output": expected,
            "checker": checker,
            "answer_type": "agent",
        },
        "difficulty": difficulty,
    }


# 12 道内置 Agent 工具题：计算器 4 + 文本检索 4 + python_exec 4
# checker 语义（供后续 checker 模块使用）：
#   exact   → 最终答案与 expected_output 去空格后完全一致
#   contains → 最终答案包含 expected_output 即可
#   numeric → 提取答案中的数值与 expected_output 做数值比较
AGENT_QUESTIONS = [
    # ---- 计算器多步运算（4 题）----
    _agent_question(
        "计算器：混合四则运算",
        "请使用 calculator 工具分步计算：(128 + 372) × 4 - 500，完成后给出最终数值答案。",
        ["calculator"], "1500", "numeric", "easy",
    ),
    _agent_question(
        "计算器：百分比与除法",
        "请使用 calculator 工具计算：240 的 15% 加上 360 除以 9 的商（即 240*0.15 + 360/9），给出最终数值答案。",
        ["calculator"], "76", "numeric", "easy",
    ),
    _agent_question(
        "计算器：幂运算与乘法",
        "请使用 calculator 工具计算：2 的 10 次方减去 24 乘 3（即 2**10 - 24*3），给出最终数值答案。",
        ["calculator"], "952", "numeric", "medium",
    ),
    _agent_question(
        "计算器：括号嵌套",
        "请使用 calculator 工具计算：(17 - 5) × (23 + 9) ÷ 8，给出最终数值答案。",
        ["calculator"], "48", "numeric", "medium",
    ),
    # ---- 文本检索（4 题）----
    _agent_question(
        "文本检索：日期统计",
        "请使用 text_search 工具在下面的项目安排文本中检索所有 YYYY-MM-DD 格式的日期，并报告出现的次数。\n"
        "文本：项目启动会定于 2024-03-01 举行，第一轮评审安排在 2024-04-15，最终验收时间为 2024-06-30，逾期将按合同条款处理。",
        ["text_search"], "3", "exact", "easy",
    ),
    _agent_question(
        "文本检索：邮箱提取",
        "请使用 text_search 工具在下面的文本中找出第一个电子邮箱地址并原样输出。\n"
        "文本：如有问题请联系 support@example.com 获取支持，备用邮箱为 admin@test.org，请勿外发。",
        ["text_search"], "support@example.com", "exact", "easy",
    ),
    _agent_question(
        "文本检索：前缀单词",
        "请使用 text_search 工具在下面的文本中找出所有以 un 开头的英文单词，用逗号分隔输出。\n"
        "文本：He was unhappy with the unusual result, so he decided to unlock the box and undo the changes.",
        ["text_search"], "unhappy", "contains", "medium",
    ),
    _agent_question(
        "文本检索：日志错误统计",
        "请使用 text_search 工具统计下面日志中 ERROR 级别日志出现的次数，并报告该数字。\n"
        "日志：\n"
        "2024-01-01 10:00:01 INFO service started\n"
        "2024-01-01 10:00:05 ERROR db connection refused\n"
        "2024-01-01 10:00:09 INFO retry scheduled\n"
        "2024-01-01 10:00:12 ERROR db connection refused\n"
        "2024-01-01 10:00:15 WARN slow query detected\n"
        "2024-01-01 10:00:20 ERROR timeout while reading replica\n"
        "2024-01-01 10:00:25 ERROR disk usage above threshold",
        ["text_search"], "4", "exact", "medium",
    ),
    # ---- python_exec 计算（4 题）----
    _agent_question(
        "Python 执行：等差求和",
        "请使用 python_exec 工具编写 Python 代码计算 1+2+...+100 的和，并输出结果数值。",
        ["python_exec"], "5050", "numeric", "easy",
    ),
    _agent_question(
        "Python 执行：阶乘大数",
        "请使用 python_exec 工具计算 20 的阶乘（20!），输出完整精确数值（不要使用科学计数法）。",
        ["python_exec"], "2432902008176640000", "exact", "medium",
    ),
    _agent_question(
        "Python 执行：质数判断",
        "请使用 python_exec 工具判断 7919 是否为质数：是质数输出 yes，否则输出 no。",
        ["python_exec"], "yes", "exact", "medium",
    ),
    _agent_question(
        "Python 执行：斐波那契",
        "请使用 python_exec 工具计算斐波那契数列第 30 项（F(1)=F(2)=1），输出该数值。",
        ["python_exec"], "832040", "numeric", "medium",
    ),
]


def seed_agent_questions(db) -> int:
    """无种子 Agent 题时插入 12 道内置题，返回插入数量。

    幂等依据：source=seed 且 dataset=agentbench 的题目数；下载导入的
    agentbench 题目（source 为 URL）不会阻塞种子插入。
    """
    existing = (
        db.query(Question)
        .filter(Question.dataset == "agentbench", Question.source == SEED_SOURCE)
        .count()
    )
    if existing > 0:
        print(f"[seed] 已存在 {existing} 道种子 Agent 题，跳过")
        return 0
    for draft in AGENT_QUESTIONS:
        digest = content_hash("agentbench", draft["content"])
        conflict = db.query(Question.id).filter(Question.content_hash == digest).first()
        if conflict is not None:
            continue  # 同内容已存在（如曾以其他来源导入），跳过不重复插入
        db.add(Question(
            dataset="agentbench",
            category="agent",
            difficulty=draft["difficulty"],
            title=draft["title"],
            content=draft["content"],
            reference_answer=draft["reference_answer"],
            metadata_json=json.dumps(draft["metadata"], ensure_ascii=False),
            tags=json.dumps(["agent", "tool-use", "内置"], ensure_ascii=False),
            source=SEED_SOURCE,
            content_hash=digest,
        ))
    db.commit()
    print(f"[seed] 已插入 {len(AGENT_QUESTIONS)} 道内置 Agent 工具题")
    return len(AGENT_QUESTIONS)


def main() -> None:
    """种子入口：建表 → .env.test → 模型 → Agent 题 → 汇总输出。"""
    init_db()
    ensure_env_test()
    db = SessionLocal()
    try:
        models_seeded = seed_models(db)
        questions_seeded = seed_agent_questions(db)
        print(
            "[seed] 完成：模型 +{m}，Agent 题 +{q}，"
            "当前模型 {mc} 个、题目 {qc} 道".format(
                m=models_seeded, q=questions_seeded,
                mc=db.query(ModelConfig).count(),
                qc=db.query(Question).count(),
            )
        )
    finally:
        db.close()


if __name__ == "__main__":
    main()
