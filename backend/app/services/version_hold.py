"""共用的版本核验：季末计划发布与变更签收阻塞检查的唯一读取边界。

历史问题
--------
季末计划「发布计划」的待签核验原来内联在基类动作里，并且整个动作包在
``store.edit("seasonplan")`` 的 ``BEGIN IMMEDIATE`` 写事务中：先持写锁，
再扫描整份变更记录。变更多时扫描耗时，期间变更签收/提交所需的
``BEGIN IMMEDIATE`` 只能排队等待，连生效版本完全无关的 S8 签收也被拖住；
同时跨模块读取复用写事务连接，读快照在事务开始时固定，预检之后才提交的
同版本待签变更对旧请求不可见，旧发布可能拿着空结果放行。

重构后的边界
------------
1. 核验统一走 :func:`verify_version_hold`，版本匹配规则来自同一份
   ``ACTION_HOLD`` 配置（等值匹配 ``生效版本`` + 来源状态 ``待确认``）。
2. 核验读取使用独立短连接的已提交快照（:meth:`Store.snapshot_rows`），
   不进入任何业务写事务；慢扫描发生在发布写事务之外，不持数据库写锁，
   无关版本的签收可以与扫描并行提交。
3. 发布在写事务提交前会再做一次新鲜复核（见
   ``BaseModuleService._run_version_held_action``），把最终判定收拢到与
   变更写入互斥的序列化点上：预检之后先办成的同版本待签会被这次复核拦下，
   旧发布不能再拿之前读到的空结果发出。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

from app.store import store

#: 季末计划发布 → 变更签收的版本阻塞规则（与 SeasonplanService.ACTION_HOLD 同源）。
CHANGE_PENDING_HOLD_CONFIG: dict[str, Any] = {
    "action": "发布计划",
    "source": "change",
    "match_field": "生效版本",
    "source_status": "待确认",
    "message": "本季还有待确认的变更单，请先签收变更。",
}

#: 所有版本都已签收时，跨模块检查接口使用的回执文案（保持既有返回不变）。
ALL_CHANGES_SIGNED_MESSAGE = "所有变更已签收"


@dataclass(frozen=True)
class VersionHold:
    """一次版本阻塞核验所需的匹配规则。"""

    action: str
    source: str
    match_field: str
    source_status: str
    message: str

    @classmethod
    def from_config(cls, config: dict[str, Any] | "VersionHold | None") -> "VersionHold | None":
        if config is None:
            return None
        if isinstance(config, VersionHold):
            return config
        return cls(
            action=config["action"],
            source=config.get("source", "change"),
            match_field=config.get("match_field", "生效版本"),
            source_status=config.get("source_status", "待确认"),
            message=config.get("message") or CHANGE_PENDING_HOLD_CONFIG["message"],
        )


@dataclass(frozen=True)
class VersionHoldVerdict:
    """版本核验结论：``blocked`` 为 True 时附带既有阻塞文案与命中记录。"""

    blocked: bool
    message: str | None
    matches: tuple[dict[str, Any], ...] = ()

    @property
    def allowed(self) -> bool:
        return not self.blocked


def read_source_rows(hold: VersionHold) -> list[dict[str, Any]]:
    """读取来源模块当前已提交的整份记录（独立短连接，不借写事务快照）。"""
    return store.rows(hold.source)


def iter_pending_for_version(
    rows: Iterable[dict[str, Any]],
    version: Any,
    hold: VersionHold,
) -> list[dict[str, Any]]:
    """纯内存扫描：筛出与目标版本同版本且处于来源待签状态的记录。

    扫描与数据库连接解耦，便于在读取边界上观测或注入延迟；调用方拿到
    ``rows`` 后连接即可关闭，慢扫描不会持有任何数据库锁。
    """
    if version is None or str(version) == "":
        return []
    target = str(version)
    return [
        row
        for row in rows
        if str(row.get(hold.match_field, "") or "") == target
        and row.get("status") == hold.source_status
    ]


def find_pending_same_version(
    version: Any,
    hold: VersionHold | dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """读取来源记录并返回同版本待签命中项（共用核验的便捷入口）。"""
    rule = VersionHold.from_config(hold)
    if rule is None:
        return []
    return iter_pending_for_version(read_source_rows(rule), version, rule)


def verify_version_hold(
    version: Any,
    hold: VersionHold | dict[str, Any] | None,
) -> VersionHoldVerdict:
    """版本核验统一入口：判断目标版本是否被同版本待签来源阻塞。

    每次调用都重新读取已提交快照，因此在发布预检之后、提交复核之前
    新提交的同版本待签变更会被如实读到。
    """
    rule = VersionHold.from_config(hold)
    if rule is None:
        return VersionHoldVerdict(False, None)
    matches = find_pending_same_version(version, rule)
    if matches:
        return VersionHoldVerdict(True, rule.message, tuple(matches))
    return VersionHoldVerdict(False, None)
