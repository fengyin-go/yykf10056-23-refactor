"""模块服务基类：共享查询、登记、动作和统计骨架，业务差异留在各模块文件。"""
from __future__ import annotations

from typing import Any

from app.store import store
from app.services import version_hold


class BaseModuleService:
    MODULE = ""
    ENTITY = ""
    LIST_FIELDS: list[str] = []
    REQUIRED_FIELDS: list[str] = []
    STATUS_ORDER: list[str] = []
    ACTION_RULES: dict[str, str] = {}
    NEGATIVE_ACTIONS: list[str] = []
    ACTION_HOLD = None

    def list_entries(
        self,
        *,
        filters: dict[str, str] | None = None,
        keyword: str | None = None,
        status: str | None = None,
        page: int = 1,
        size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        rows = list(store.rows(self.MODULE))
        for field, expected in (filters or {}).items():
            if field in self.LIST_FIELDS:
                rows = [
                    row for row in rows
                    if expected.casefold() in str(row.get(field, "")).casefold()
                ]
        if keyword and self.LIST_FIELDS:
            field = self.LIST_FIELDS[0]
            rows = [row for row in rows if keyword.casefold() in str(row.get(field, "")).casefold()]
        if status:
            rows = [row for row in rows if row.get("status") == status]
        total = len(rows)
        start = (page - 1) * size
        return rows[start:start + size], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        return store.find(self.MODULE, entry_id)

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        with store.edit(self.MODULE):
            return self._create_entry(values)

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing
        rows = store.rows(self.MODULE)
        entry = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
        entry.update({field: values.get(field) for field in self.LIST_FIELDS})
        entry["status"] = self.STATUS_ORDER[0]
        entry["pending"] = True
        entry["abnormal"] = False
        rows.append(entry)
        return entry, []

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        hold = version_hold.VersionHold.from_config(self.ACTION_HOLD)
        if hold is None or action != hold.action:
            with store.edit(self.MODULE):
                return self._run_action(entry_id, action)
        return self._run_version_held_action(entry_id, action, hold)

    def _run_version_held_action(
        self,
        entry_id: int,
        action: str,
        hold: "version_hold.VersionHold",
    ) -> tuple[dict[str, Any] | None, str]:
        """带跨模块版本阻塞的动作（季末计划发布）：预检 + 提交前新鲜复核。

        预检在本模块写事务之外完成，整份来源记录的慢扫描不持有任何写锁，
        无关版本的签收/提交可以并行；进入写事务后、改写状态前再做一次
        共用版本核验，使最终判定与来源模块的写入在 SQLite 写锁上串行，
        预检之后才提交的同版本待签不会被旧的空结果放行。
        """
        existing = self.get_entry(entry_id)
        if existing is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if self.ACTION_RULES.get(action) is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        version = existing.get(hold.match_field)
        if not version:
            return None, f"缺少{hold.match_field}，无法核验"

        preliminary = version_hold.verify_version_hold(version, hold)
        if preliminary.blocked:
            # 预检阶段就已存在同版本待签：返回既有阻塞回执，且不打开写事务。
            return None, preliminary.message or hold.message

        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            target = self.ACTION_RULES.get(action)
            if target is None:
                return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
            version = entry.get(hold.match_field)
            if not version:
                return None, f"缺少{hold.match_field}，无法核验"
            final = version_hold.verify_version_hold(version, hold)
            if final.blocked:
                # 预检读到空结果之后，同版本待签已先提交：不能把旧结果发出去。
                return None, final.message or hold.message
            return self._apply_action(entry, action, target)

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        hold = version_hold.VersionHold.from_config(self.ACTION_HOLD)
        if hold is not None and action == hold.action:
            field = hold.match_field
            if not entry.get(field):
                return None, f"缺少{field}，无法核验"
            verdict = version_hold.verify_version_hold(entry[field], hold)
            if verdict.blocked:
                return None, verdict.message or hold.message
        return self._apply_action(entry, action, target)

    def _apply_action(
        self,
        entry: dict[str, Any],
        action: str,
        target: str,
    ) -> tuple[dict[str, Any], str]:
        """按动作规则改写条目状态（发布、签收、提交、撤回共用同一套落库语义）。"""
        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"

    def domain_snapshot(self) -> dict[str, Any]:
        """返回本模块的状态统计与业务对象，供其他模块读取。"""
        rows = store.rows(self.MODULE)
        by_status = {
            status: sum(1 for row in rows if row.get("status") == status)
            for status in self.STATUS_ORDER
        }
        return {
            "module": self.MODULE,
            "entity": self.ENTITY,
            "artifact": f"{self.ENTITY}状态记录",
            "count": len(rows),
            "by_status": by_status,
            "abnormal": sum(1 for row in rows if row.get("abnormal")),
        }
