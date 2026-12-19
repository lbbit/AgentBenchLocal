"""任务配置模板 API（阶段6）：列表 / 创建 / 删除。

模板保存任务创建参数快照（config 为任意 JSON 对象），供"从模板新建任务"复用；
本模块不校验 config 内部结构（创建任务时由 /api/tasks 校验）。
"""
import json
import logging

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import TaskTemplate
from ..schemas import TaskTemplateCreate, task_template_to_dict
from ..utils.response import fail, ok

router = APIRouter()
logger = logging.getLogger("agentbench.api.templates")


@router.get("")
def list_templates(db: Session = Depends(get_db)):
    """模板列表（id 升序）。"""
    items = db.query(TaskTemplate).order_by(TaskTemplate.id.asc()).all()
    return ok([task_template_to_dict(t) for t in items])


@router.post("")
def create_template(payload: TaskTemplateCreate, db: Session = Depends(get_db)):
    """创建模板；name 唯一。"""
    name = payload.name.strip()
    if not name:
        return fail("模板名不能为空")
    exists = db.query(TaskTemplate.id).filter(TaskTemplate.name == name).first()
    if exists is not None:
        return fail(f"模板名称已存在: {name}")
    template = TaskTemplate(
        name=name,
        config_json=json.dumps(payload.config, ensure_ascii=False),
    )
    db.add(template)
    db.commit()
    db.refresh(template)
    logger.info("已创建任务模板: %s (id=%s)", name, template.id)
    return ok(task_template_to_dict(template))


@router.delete("/{template_id}")
def delete_template(template_id: int, db: Session = Depends(get_db)):
    """删除模板。"""
    template = db.get(TaskTemplate, template_id)
    if template is None:
        return fail(f"模板不存在: {template_id}")
    db.delete(template)
    db.commit()
    return ok({"deleted": template_id})
