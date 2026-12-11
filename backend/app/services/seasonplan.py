"""季末计划领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.services.version_hold import CHANGE_PENDING_HOLD_CONFIG


class SeasonplanService(BaseModuleService):
    MODULE = "seasonplan"
    ENTITY = "季末计划"
    OPERATION_TERM = "发布计划"
    # 与变更签收共用同一份版本核验规则（app.services.version_hold）。
    ACTION_HOLD = dict(CHANGE_PENDING_HOLD_CONFIG)
    LIST_FIELDS = ["季度名称", "耕种方案", "植保方案", "收割方案", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["季度名称", "耕种方案", "植保方案"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"发布计划": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
