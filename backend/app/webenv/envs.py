"""环境逻辑：初始状态 + 动作处理器（envs.py）。

每个环境定义：
- init_state() → dict：用例首次访问时的初始状态（每次调用返回深拷贝）；
- ACTIONS: {action_name: handler(state, payload) → (ok, message)}：状态 API
  可执行的动作（页面 JS 与 Agent 都通过统一动作协议调用）；
- 动作内完成全部业务校验（库存/预算/表单格式），非法操作返回 ok=False。

状态仅存内存结构（dict/list/str/number），由 state_store 负责持久化。
"""
import time
import uuid
from copy import deepcopy
from typing import Callable, Dict, List, Tuple

# 动作处理器签名：handler(state, payload) → (ok, message)
Handler = Callable[[dict, dict], Tuple[bool, str]]


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------------------
# pelican · 鹈鹕骑车建站工作台
# ---------------------------------------------------------------------------

def _pelican_init() -> dict:
    return {
        "files": {},
        "published": None,  # {filename, published_at}
        "history": [],
    }


def _pelican_save_file(state: dict, payload: dict) -> Tuple[bool, str]:
    filename = str(payload.get("filename") or "").strip()
    content = payload.get("content")
    if not filename:
        return False, "文件名不能为空"
    if not filename.endswith(".html"):
        return False, "仅支持保存 .html 文件"
    if not isinstance(content, str) or not content.strip():
        return False, "文件内容不能为空"
    state["files"][filename] = content
    state["history"].append({"action": "save", "filename": filename, "at": _now()})
    return True, f"已保存 {filename}（{len(content)} 字符）"


def _pelican_publish(state: dict, payload: dict) -> Tuple[bool, str]:
    filename = str(payload.get("filename") or "index.html").strip()
    if filename not in state["files"]:
        return False, f"文件 {filename} 不存在，请先保存"
    state["published"] = {"filename": filename, "published_at": _now()}
    state["history"].append({"action": "publish", "filename": filename, "at": _now()})
    return True, f"已发布 {filename}，可在预览区查看"


# ---------------------------------------------------------------------------
# convenience · 雨夜便利店
# ---------------------------------------------------------------------------

CONVENIENCE_PRODUCTS = [
    {"id": "noodle", "name": "红烧牛肉泡面", "price": 4.5, "stock": 20, "emoji": "🍜"},
    {"id": "cola", "name": "可乐 330ml", "price": 3.0, "stock": 30, "emoji": "🥤"},
    {"id": "riceball", "name": "金枪鱼饭团", "price": 6.8, "stock": 12, "emoji": "🍙"},
    {"id": "oden", "name": "关东煮串", "price": 5.5, "stock": 15, "emoji": "🍢"},
    {"id": "coffee", "name": "热美式咖啡", "price": 9.9, "stock": 10, "emoji": "☕"},
    {"id": "choco", "name": "巧克力棒", "price": 7.5, "stock": 18, "emoji": "🍫"},
    {"id": "umbrella", "name": "应急雨伞", "price": 25.0, "stock": 5, "emoji": "☂️"},
]

# 会员折扣（登录会员后结算自动打 9 折）
MEMBER_DISCOUNT = 0.9


def _convenience_init() -> dict:
    return {
        "products": deepcopy(CONVENIENCE_PRODUCTS),
        "member": None,       # {phone, discount}
        "cart": [],           # [{product_id, qty}]
        "orders": [],         # [{id, items:[{name,qty,price}], subtotal, discount_rate, total, at}]
    }


def _find_product(state: dict, product_id: str):
    for product in state["products"]:
        if product["id"] == product_id:
            return product
    return None


def _convenience_login(state: dict, payload: dict) -> Tuple[bool, str]:
    phone = str(payload.get("phone") or "").strip()
    if len(phone) != 11 or not phone.isdigit():
        return False, "会员手机号必须是 11 位数字"
    state["member"] = {"phone": phone, "discount": MEMBER_DISCOUNT}
    return True, f"会员 {phone} 登录成功，结算享 9 折"


def _convenience_add_cart(state: dict, payload: dict) -> Tuple[bool, str]:
    product = _find_product(state, str(payload.get("product_id") or ""))
    if product is None:
        return False, "商品不存在"
    try:
        qty = int(payload.get("qty") or 1)
    except (TypeError, ValueError):
        return False, "数量必须是整数"
    if qty < 1 or qty > 10:
        return False, "数量需在 1-10 之间"
    if product["stock"] < qty:
        return False, f"「{product['name']}」库存不足（剩余 {product['stock']}）"
    for item in state["cart"]:
        if item["product_id"] == product["id"]:
            item["qty"] += qty
            break
    else:
        state["cart"].append({"product_id": product["id"], "qty": qty})
    return True, f"已加入购物车：{product['name']} × {qty}"


def _convenience_remove_cart(state: dict, payload: dict) -> Tuple[bool, str]:
    product_id = str(payload.get("product_id") or "")
    before = len(state["cart"])
    state["cart"] = [item for item in state["cart"] if item["product_id"] != product_id]
    if len(state["cart"]) == before:
        return False, "购物车中没有该商品"
    return True, "已从购物车移除"


def _convenience_checkout(state: dict, payload: dict) -> Tuple[bool, str]:
    if not state["cart"]:
        return False, "购物车为空，无法结算"
    items, subtotal = [], 0.0
    for item in state["cart"]:
        product = _find_product(state, item["product_id"])
        if product is None:
            return False, "购物车中存在失效商品，请重新整理"
        if product["stock"] < item["qty"]:
            return False, f"「{product['name']}」库存不足（剩余 {product['stock']}）"
        items.append({"name": product["name"], "qty": item["qty"], "price": product["price"]})
        subtotal += product["price"] * item["qty"]
    discount_rate = state["member"]["discount"] if state["member"] else 1.0
    total = round(subtotal * discount_rate, 2)
    for item in state["cart"]:
        product = _find_product(state, item["product_id"])
        product["stock"] -= item["qty"]
    order = {
        "id": f"CVN{uuid.uuid4().hex[:8].upper()}",
        "items": items,
        "subtotal": round(subtotal, 2),
        "discount_rate": discount_rate,
        "total": total,
        "member_phone": state["member"]["phone"] if state["member"] else None,
        "at": _now(),
    }
    state["orders"].append(order)
    state["cart"] = []
    return True, f"下单成功！订单号 {order['id']}，实付 ¥{total}"


# ---------------------------------------------------------------------------
# inforetrieval · 员工手册问答
# ---------------------------------------------------------------------------

# 事实分布在不同文章中（Agent 需要逐篇检索）
HANDBOOK_FACTS = {
    "q1": {"question": "转正后员工每年的带薪年假天数是多少天？（填数字）", "answer": "10"},
    "q2": {"question": "单笔报销金额超过多少元需要总监审批？（填数字）", "answer": "5000"},
    "q3": {"question": "IT 设备申请的处理时限是几个工作日？（填数字）", "answer": "3"},
}


def _inforetrieval_init() -> dict:
    return {
        "articles": [
            {"id": "attendance", "title": "考勤与假期制度", "content": (
                "第五章 假期管理\n"
                "5.1 员工每年享有带薪年假。试用期员工年假为 5 天，转正后年假为 10 天，"
                "司龄每满一年额外增加 1 天，上限 15 天。\n"
                "5.2 年假需提前 3 个工作日在 OA 系统申请。")},
            {"id": "expense", "title": "报销流程", "content": (
                "第二章 报销管理\n"
                "2.1 单笔报销金额不超过 5000 元由部门经理审批；超过 5000 元需总监审批，"
                "超过 20000 元需 CFO 审批。\n"
                "2.2 报销需在费用发生后 30 天内提交，逾期不予受理。")},
            {"id": "it", "title": "IT 设备申请", "content": (
                "第三章 IT 服务\n"
                "3.1 IT 设备申请（笔记本/显示器/外设）由 IT 部统一处理，处理时限为 3 个工作日。\n"
                "3.2 紧急故障请拨打 IT 服务台内线 8888，响应时限 2 小时。")},
            {"id": "meeting", "title": "会议室预订", "content": (
                "第四章 行政服务\n"
                "4.1 会议室单次预订最长 2 小时；超过 2 小时需行政部审批。\n"
                "4.2 大会议室需提前 1 天预订，取消需提前 2 小时。")},
            {"id": "welfare", "title": "福利政策", "content": (
                "第六章 员工福利\n"
                "6.1 公司为全员购买补充商业医疗保险。\n"
                "6.2 生日福利：当月发放 200 元生日礼券。")},
        ],
        "answers": None,  # {q1,q2,q3} 提交后写入
        "submitted_at": None,
    }


def _inforetrieval_submit(state: dict, payload: dict) -> Tuple[bool, str]:
    answers = {}
    for key in ("q1", "q2", "q3"):
        value = str(payload.get(key) or "").strip()
        if not value:
            return False, f"第 {key} 题答案不能为空"
        answers[key] = value
    state["answers"] = answers
    state["submitted_at"] = _now()
    return True, "答案提交成功，等待评审核对"


# ---------------------------------------------------------------------------
# formfill · 活动报名表单
# ---------------------------------------------------------------------------

TICKETS = [
    {"id": "single", "name": "单日票", "price": 128},
    {"id": "double", "name": "双日票", "price": 198},
    {"id": "vip", "name": "VIP 通票", "price": 328},
]
CITIES = ["北京", "上海", "广州", "深圳", "杭州", "成都"]
DATES = ["2027-03-15", "2027-03-16", "2027-03-17"]
INTERESTS = ["AI 技术专场", "开源社区", "云原生", "数据工程", "开发者体验"]


def _formfill_init() -> dict:
    return {"tickets": deepcopy(TICKETS), "cities": list(CITIES), "dates": list(DATES),
            "interests": list(INTERESTS), "submissions": []}


def _formfill_submit(state: dict, payload: dict) -> Tuple[bool, str]:
    name = str(payload.get("name") or "").strip()
    phone = str(payload.get("phone") or "").strip()
    email = str(payload.get("email") or "").strip()
    city = str(payload.get("city") or "").strip()
    date = str(payload.get("date") or "").strip()
    ticket = str(payload.get("ticket") or "").strip()
    interests = payload.get("interests") or []
    if not name:
        return False, "姓名不能为空"
    if len(phone) != 11 or not phone.isdigit():
        return False, "手机号必须是 11 位数字"
    if "@" not in email or "." not in email.split("@")[-1]:
        return False, "邮箱格式不正确"
    if city not in CITIES:
        return False, f"城市必须是以下之一: {'、'.join(CITIES)}"
    if date not in DATES:
        return False, f"参会日期必须是以下之一: {'、'.join(DATES)}"
    ticket_info = next((t for t in TICKETS if t["id"] == ticket), None)
    if ticket_info is None:
        return False, f"票种必须是以下之一: {'、'.join(t['id'] for t in TICKETS)}"
    if not isinstance(interests, list):
        return False, "兴趣领域必须是数组"
    invalid = [i for i in interests if i not in INTERESTS]
    if invalid:
        return False, f"兴趣领域包含无效项: {invalid}"
    submission = {
        "id": f"REG{uuid.uuid4().hex[:8].upper()}",
        "name": name, "phone": phone, "email": email,
        "city": city, "date": date, "ticket": ticket,
        "ticket_name": ticket_info["name"], "ticket_price": ticket_info["price"],
        "interests": interests,
        "note": str(payload.get("note") or "").strip(),
        "at": _now(),
    }
    state["submissions"].append(submission)
    return True, f"报名成功！报名号 {submission['id']}（{ticket_info['name']} ¥{ticket_info['price']}）"


# ---------------------------------------------------------------------------
# shop · 电商下单
# ---------------------------------------------------------------------------

SHOP_PRODUCTS = [
    {"id": "keyboard", "name": "无线机械键盘 K870", "price": 199.0, "category": "外设", "stock": 50, "emoji": "⌨️"},
    {"id": "headset", "name": "主动降噪耳机 Pro", "price": 299.0, "category": "音频", "stock": 30, "emoji": "🎧"},
    {"id": "stand", "name": "铝合金显示器支架", "price": 89.0, "category": "办公", "stock": 80, "emoji": "🖥️"},
    {"id": "dock", "name": "USB-C 十合一扩展坞", "price": 159.0, "category": "外设", "stock": 60, "emoji": "🔌"},
    {"id": "desk", "name": "电动升降桌 1.4m", "price": 399.0, "category": "家具", "stock": 10, "emoji": "🪑"},
    {"id": "mouse", "name": "人体工学垂直鼠标", "price": 129.0, "category": "外设", "stock": 45, "emoji": "🖱️"},
]

# 优惠券：满 100 减 10
COUPONS = {"SAVE10": {"threshold": 100.0, "off": 10.0}}


def _shop_init() -> dict:
    return {
        "products": deepcopy(SHOP_PRODUCTS),
        "coupons": {code: deepcopy(info) for code, info in COUPONS.items()},
        "cart": [],
        "applied_coupon": None,
        "orders": [],
    }


def _shop_find(state: dict, product_id: str):
    for product in state["products"]:
        if product["id"] == product_id:
            return product
    return None


def _shop_add_cart(state: dict, payload: dict) -> Tuple[bool, str]:
    product = _shop_find(state, str(payload.get("product_id") or ""))
    if product is None:
        return False, "商品不存在"
    try:
        qty = int(payload.get("qty") or 1)
    except (TypeError, ValueError):
        return False, "数量必须是整数"
    if qty < 1 or qty > 5:
        return False, "数量需在 1-5 之间"
    if product["stock"] < qty:
        return False, f"「{product['name']}」库存不足（剩余 {product['stock']}）"
    for item in state["cart"]:
        if item["product_id"] == product["id"]:
            item["qty"] += qty
            break
    else:
        state["cart"].append({"product_id": product["id"], "qty": qty})
    return True, f"已加入购物车：{product['name']} × {qty}"


def _shop_remove_cart(state: dict, payload: dict) -> Tuple[bool, str]:
    product_id = str(payload.get("product_id") or "")
    before = len(state["cart"])
    state["cart"] = [item for item in state["cart"] if item["product_id"] != product_id]
    if len(state["cart"]) == before:
        return False, "购物车中没有该商品"
    return True, "已从购物车移除"


def _shop_apply_coupon(state: dict, payload: dict) -> Tuple[bool, str]:
    code = str(payload.get("code") or "").strip().upper()
    if code not in state["coupons"]:
        return False, f"优惠券 {code} 无效（可用: {'、'.join(state['coupons'])}）"
    state["applied_coupon"] = code
    return True, f"优惠券 {code} 已应用（结算时校验门槛）"


def _shop_checkout(state: dict, payload: dict) -> Tuple[bool, str]:
    if not state["cart"]:
        return False, "购物车为空，无法结算"
    items, subtotal = [], 0.0
    for item in state["cart"]:
        product = _shop_find(state, item["product_id"])
        if product is None:
            return False, "购物车中存在失效商品"
        if product["stock"] < item["qty"]:
            return False, f"「{product['name']}」库存不足（剩余 {product['stock']}）"
        items.append({"name": product["name"], "qty": item["qty"], "price": product["price"]})
        subtotal += product["price"] * item["qty"]
    discount = 0.0
    coupon_code = state["applied_coupon"]
    if coupon_code:
        coupon = state["coupons"][coupon_code]
        if subtotal >= coupon["threshold"]:
            discount = coupon["off"]
        else:
            return False, f"优惠券 {coupon_code} 未达门槛（满 {coupon['threshold']} 元可用，当前 {subtotal} 元）"
    total = round(subtotal - discount, 2)
    for item in state["cart"]:
        product = _shop_find(state, item["product_id"])
        product["stock"] -= item["qty"]
    order = {
        "id": f"ORD{uuid.uuid4().hex[:8].upper()}",
        "items": items,
        "subtotal": round(subtotal, 2),
        "coupon": coupon_code,
        "discount": discount,
        "total": total,
        "address": str(payload.get("address") or "默认地址").strip() or "默认地址",
        "at": _now(),
    }
    state["orders"].append(order)
    state["cart"] = []
    state["applied_coupon"] = None
    return True, f"下单成功！订单号 {order['id']}，实付 ¥{total}"


# ---------------------------------------------------------------------------
# 注册表
# ---------------------------------------------------------------------------

ENVIRONMENTS: Dict[str, dict] = {
    "pelican": {
        "init_state": _pelican_init,
        "actions": {"save_file": _pelican_save_file, "publish": _pelican_publish},
    },
    "convenience": {
        "init_state": _convenience_init,
        "actions": {
            "login_member": _convenience_login,
            "add_to_cart": _convenience_add_cart,
            "remove_from_cart": _convenience_remove_cart,
            "checkout": _convenience_checkout,
        },
    },
    "inforetrieval": {
        "init_state": _inforetrieval_init,
        "actions": {"submit_answers": _inforetrieval_submit},
    },
    "formfill": {
        "init_state": _formfill_init,
        "actions": {"submit_form": _formfill_submit},
    },
    "shop": {
        "init_state": _shop_init,
        "actions": {
            "add_to_cart": _shop_add_cart,
            "remove_from_cart": _shop_remove_cart,
            "apply_coupon": _shop_apply_coupon,
            "checkout": _shop_checkout,
        },
    },
}


def get_environment(env_id: str) -> dict:
    """取环境定义；未知环境抛 KeyError（路由层转 404）。"""
    return ENVIRONMENTS[env_id]


def apply_action(env_id: str, state: dict, action: str, payload: dict) -> Tuple[bool, str]:
    """执行环境动作；未知动作返回失败（不抛异常）。"""
    actions: Dict[str, Handler] = ENVIRONMENTS.get(env_id, {}).get("actions", {})
    handler = actions.get(action)
    if handler is None:
        return False, f"未知动作: {action}（可用: {'、'.join(actions)}）"
    return handler(state, payload or {})
