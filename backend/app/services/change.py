"""变更签收领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services import version_hold
from app.services.base import BaseModuleService
from app.store import store


class ChangeService(BaseModuleService):
    MODULE = "change"
    ENTITY = "变更单"
    OPERATION_TERM = "签收变更"
    ACTION_HOLD = None
    LIST_FIELDS = ["变更事项", "影响田块", "生效日期", "签收期限", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["变更事项", "影响田块", "生效日期"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"签收变更": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def check_hold_plan(self) -> dict:
        """变更签收 → 种植计划 action_hold：列出被未签收变更阻塞的种植计划。

        版本匹配与季末计划发布共用 :mod:`app.services.version_hold` 的核验
        规则，保证页面上的阻塞检查与发布动作的实际回执口径一致。
        """
        rule = version_hold.VersionHold.from_config(version_hold.CHANGE_PENDING_HOLD_CONFIG)
        assert rule is not None
        changes = store.rows(rule.source)
        pending_changes = [
            c for c in changes if c.get("status") == rule.source_status
        ]
        plans = store.rows("seasonplan")
        blocked = []
        for plan in plans:
            version = plan.get(rule.match_field, "")
            if version_hold.iter_pending_for_version(pending_changes, version, rule):
                blocked.append({"plan_id": plan["id"], "version": version, "status": plan.get("status")})
        return {
            "ok": True,
            "pending_change_count": len(pending_changes),
            "blocked_plans": blocked,
            "blocked_count": len(blocked),
            "message": rule.message if blocked else version_hold.ALL_CHANGES_SIGNED_MESSAGE,
        }
