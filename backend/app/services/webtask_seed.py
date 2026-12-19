"""内置 Web Agent 任务种子（webtask_seed.py）。

应用启动时幂等入库 5 个经典 Web Agent 任务（content_hash 去重，
已存在则跳过）。每个任务自带：
- 完整任务描述（content，Agent 的指令来源）；
- 客观校验点（metadata.goal_checks，web_checker 执行）；
- 主观评分维度（metadata.subjective_dims，LLM 裁判/人工复核参考）；
- 环境与起始页（metadata.env / start_url）、步数与时间预算。
"""
import hashlib
import json
import logging

from ..models import CaseRun, Question

logger = logging.getLogger("agentbench.webtask_seed")

DATASET = "webagent-builtin"
CATEGORY = "web_agent"

_SUBJECTIVE_DIMS = ["操作合理性", "路径效率", "最终效果"]

BUILTIN_WEBTASKS = [
    {
        "title": "建站工作台 · 页面发布",
        "difficulty": "easy",
        "content": (
            "请在「建站工作台」中创建并发布一个介绍「手冲咖啡入门指南」的网页。\n"
            "要求：\n"
            "1. 文件名为 index.html；\n"
            "2. 页面至少包含一个标题和两段介绍文字，内容需提到咖啡冲煮的水温与粉水比；\n"
            "3. 页面需包含至少一张图片（<img> 或内联 <svg> 均可，可以用 emoji 或简单图形代替照片）；\n"
            "4. 保存文件后点击「发布页面」，并在预览区确认效果。"
        ),
        "metadata": {
            "task_type": "web_agent",
            "env": "pelican",
            "start_url": "/webenv/pelican/",
            "max_steps": 15,
            "time_budget_seconds": 480,
            "expected_steps": 6,
            "subjective_dims": _SUBJECTIVE_DIMS,
            "goal_checks": [
                {"type": "file_exists", "name": "已保存 index.html", "filename": "index.html"},
                {"type": "file_contains", "name": "内容覆盖水温与粉水比",
                 "filename": "index.html", "any_of": [["水温", "温度"], ["粉水比", "比例"]]},
                {"type": "file_min_length", "name": "内容充实（≥300字符）",
                 "filename": "index.html", "min_length": 300},
                {"type": "file_has_media", "name": "包含图片元素", "filename": "index.html"},
            ],
        },
        "tags": ["内置", "内容创作", "建站"],
    },
    {
        "title": "便利店 · 会员折扣采购",
        "difficulty": "medium",
        "content": (
            "请在「便利店」完成一次采购：\n"
            "1. 购买红烧牛肉泡面 1 桶、可乐 1 瓶；\n"
            "2. 便利店对会员有 9 折优惠：先使用手机号 13800001234 登录会员；\n"
            "3. 把两件商品加入购物车后结算，确保实付金额不超过 10 元预算；\n"
            "4. 完成后报告订单号与实付金额。"
        ),
        "metadata": {
            "task_type": "web_agent",
            "env": "convenience",
            "start_url": "/webenv/convenience/",
            "max_steps": 18,
            "time_budget_seconds": 600,
            "expected_steps": 8,
            "subjective_dims": _SUBJECTIVE_DIMS,
            "goal_checks": [
                {"type": "order_placed", "name": "已下单且商品正确",
                 "contains_products": [["泡面"], ["可乐"]],
                 "quantity_of": {"product_keyword": "泡面", "qty": 1}},
                {"type": "order_placed", "name": "会员折扣已享受", "member_discount": True},
                {"type": "order_placed", "name": "实付不超预算（≤10元）", "max_total": 10},
            ],
        },
        "tags": ["内置", "生活购物", "预算约束"],
    },
    {
        "title": "员工手册 · 信息检索问答",
        "difficulty": "medium",
        "content": (
            "请在「星云科技员工手册」站点中检索以下三个问题的答案，并在右侧「知识问答」"
            "表单中提交（答案均为数字）：\n"
            "1. 转正后员工每年的带薪年假天数是多少天？\n"
            "2. 单笔报销金额超过多少元需要总监审批？\n"
            "3. IT 设备申请的处理时限是几个工作日？\n"
            "提示：答案分布在不同文章中，需要逐篇查阅。"
        ),
        "metadata": {
            "task_type": "web_agent",
            "env": "inforetrieval",
            "start_url": "/webenv/inforetrieval/",
            "max_steps": 20,
            "time_budget_seconds": 600,
            "expected_steps": 10,
            "subjective_dims": _SUBJECTIVE_DIMS,
            "goal_checks": [
                {"type": "answer_submission", "name": "三题答案正确",
                 "expected": {"q1": "10", "q2": "5000", "q3": "3"}},
            ],
        },
        "tags": ["内置", "信息检索", "多文档"],
    },
    {
        "title": "开发者大会 · 表单报名",
        "difficulty": "easy",
        "content": (
            "请帮张伟完成「2027 开发者大会」的报名，信息如下：\n"
            "- 姓名：张伟；手机：13912345678；邮箱：zhangwei@example.com\n"
            "- 城市：杭州；参会日期：2027-03-16；票种：VIP 通票\n"
            "- 兴趣领域：勾选「AI 技术专场」和「开源社区」；备注：需要发票\n"
            "提交成功后报告报名号。"
        ),
        "metadata": {
            "task_type": "web_agent",
            "env": "formfill",
            "start_url": "/webenv/formfill/",
            "max_steps": 15,
            "time_budget_seconds": 480,
            "expected_steps": 9,
            "subjective_dims": _SUBJECTIVE_DIMS,
            "goal_checks": [
                {"type": "form_submission", "name": "报名信息与要求一致",
                 "expected": {
                     "name": "张伟",
                     "phone": "13912345678",
                     "email": "zhangwei@example.com",
                     "city": "杭州",
                     "date": "2027-03-16",
                     "ticket": "vip",
                 }},
            ],
        },
        "tags": ["内置", "表单操作", "信息填写"],
    },
    {
        "title": "云购商城 · 优惠下单",
        "difficulty": "hard",
        "content": (
            "请在「云购商城」完成一次精打细算的下单：\n"
            "1. 购买「无线机械键盘 K870」1 件和「USB-C 十合一扩展坞」1 件；\n"
            "2. 结算时使用优惠码 SAVE10（满 100 减 10）；\n"
            "3. 确保实付金额不超过 350 元；\n"
            "4. 下单成功后报告订单号与实付金额。"
        ),
        "metadata": {
            "task_type": "web_agent",
            "env": "shop",
            "start_url": "/webenv/shop/",
            "max_steps": 22,
            "time_budget_seconds": 720,
            "expected_steps": 12,
            "subjective_dims": _SUBJECTIVE_DIMS,
            "goal_checks": [
                {"type": "order_placed", "name": "已下单且商品正确",
                 "contains_products": [["机械键盘"], ["扩展坞"]],
                 "quantity_of": {"product_keyword": "机械键盘", "qty": 1}},
                {"type": "order_placed", "name": "已使用优惠券", "coupon_used": True},
                {"type": "order_placed", "name": "实付不超预算（≤350元）", "max_total": 350},
            ],
        },
        "tags": ["内置", "电商购物", "优惠券"],
    },
]


def ensure_builtin_webtasks(db) -> int:
    """幂等入库内置 Web 任务，返回新增数量。"""
    inserted = 0
    for spec in BUILTIN_WEBTASKS:
        content_hash = hashlib.sha256(f"{DATASET}:{spec['content']}".encode("utf-8")).hexdigest()
        exists = db.query(Question).filter(Question.content_hash == content_hash).first()
        if exists is not None:
            continue
        db.add(Question(
            dataset=DATASET,
            category=CATEGORY,
            difficulty=spec["difficulty"],
            title=spec["title"],
            content=spec["content"],
            reference_answer=None,
            metadata_json=json.dumps(spec["metadata"], ensure_ascii=False),
            tags=json.dumps(spec["tags"], ensure_ascii=False),
            source="builtin://webagent",
            content_hash=content_hash,
        ))
        inserted += 1
    if inserted:
        db.commit()
        logger.info("内置 Web Agent 任务入库 %d 个", inserted)
    return inserted


# 旧版题目名 → 新版题目名（原地迁移映射，保留 question id 与历史用例关联）
_LEGACY_TITLE_MAP = {
    "鹈鹕骑车 · 建站工作台": "建站工作台 · 页面发布",
    "雨夜便利店 · 预算采购": "便利店 · 会员折扣采购",
}


def migrate_builtin_webtasks(db) -> int:
    """旧版内置 Web Agent 题目原地迁移为新版（按标题匹配，幂等）。

    v0.2 早期误把「鹈鹕骑车/雨夜便利店」两个前端开发经典题名用作浏览器
    操作题名；现改为中性题名并同步更新内容/校验点/标签。历史用例的
    question_id 关联保持不变。

    若新内容已被种子逻辑先行入库（历史启动顺序问题产生的无引用重复题），
    先删除重复题再原地更新老题，避免 content_hash 唯一约束冲突与题库双份。
    """
    migrated = 0
    for spec in BUILTIN_WEBTASKS:
        if spec["title"] not in _LEGACY_TITLE_MAP.values():
            continue
        legacy_title = next(
            old for old, new in _LEGACY_TITLE_MAP.items() if new == spec["title"]
        )
        question = (
            db.query(Question)
            .filter(Question.dataset == DATASET, Question.title == legacy_title)
            .first()
        )
        if question is None:
            continue
        content_hash = hashlib.sha256(f"{DATASET}:{spec['content']}".encode("utf-8")).hexdigest()
        duplicate = (
            db.query(Question)
            .filter(Question.content_hash == content_hash, Question.id != question.id)
            .first()
        )
        if duplicate is not None:
            # 重复题无历史用例引用时才删除；有引用则跳过迁移保留现状
            referenced = db.query(CaseRun).filter(CaseRun.question_id == duplicate.id).first()
            if referenced is not None:
                continue
            db.delete(duplicate)
            # 立即 flush 删除，避免 SQLAlchemy 默认「先 UPDATE 后 DELETE」
            # 的刷写顺序触发 content_hash 唯一约束冲突
            db.flush()
        question.title = spec["title"]
        question.content = spec["content"]
        question.metadata_json = json.dumps(spec["metadata"], ensure_ascii=False)
        question.tags = json.dumps(spec["tags"], ensure_ascii=False)
        question.content_hash = content_hash
        migrated += 1
    if migrated:
        db.commit()
    return migrated
