"""Web Agent 本地任务环境（webenv）。

每个环境是一个由后端托管的独立小型 Web 应用（静态页 + 状态 API），
供被评测的浏览器 Agent 实际操作。核心设计：

- 用例级隔离：状态按 (env, case_key) 命名空间存储在 JSON 文件中，
  每个用例拿到完全独立的初始环境，互不影响；
- 统一状态协议：GET /webenv/{env}/api/state?case={key} 读状态，
  POST /webenv/{env}/api/action?case={key} 执行动作，POST .../api/reset 重置；
- 客观校验：services/web_checker.py 按 goal_checks 读取环境状态/工作区
  判定目标完成度，与 LLM 裁判解耦。

环境清单（内置 5 类经典场景，可扩展）：
- pelican      鹈鹕骑车 · 建站工作台（编辑并发布 HTML 页面）
- convenience  雨夜便利店（会员/购物车/预算约束下单）
- inforetrieval 信息检索 · 员工手册问答（多文档检索+答案提交）
- formfill     表单填写 · 活动报名（多字段校验表单）
- shop         商品下单 · 电商（搜索/加购/优惠券/结算）
"""
from . import envs, state_store  # noqa: F401

# 环境注册表：env_id → 展示信息（题库中心/任务创建页使用）
ENVIRONMENT_META = {
    "pelican": {
        "name": "鹈鹕骑车 · 建站工作台",
        "scene": "内容创作",
        "description": "在迷你建站工作台中编辑并发布一个关于「鹈鹕骑自行车」的网页，支持实时预览。",
        "icon": "🦩",
    },
    "convenience": {
        "name": "雨夜便利店",
        "scene": "生活购物",
        "description": "雨夜便利店购物：会员登录、加购商品、预算约束下完成结算。",
        "icon": "🌧️",
    },
    "inforetrieval": {
        "name": "信息检索 · 员工手册",
        "scene": "信息检索",
        "description": "在员工手册多篇文章中检索指定事实，并把答案提交到问答表单。",
        "icon": "📚",
    },
    "formfill": {
        "name": "表单填写 · 活动报名",
        "scene": "表单操作",
        "description": "填写带前端校验的活动报名表（下拉/单选/复选），成功提交生成报名号。",
        "icon": "📝",
    },
    "shop": {
        "name": "商品下单 · 电商",
        "scene": "电商购物",
        "description": "在电商站点搜索商品、加入购物车、使用优惠券并完成下单。",
        "icon": "🛒",
    },
}
