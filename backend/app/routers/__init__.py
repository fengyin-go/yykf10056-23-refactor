"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import business, resource

# 跨模块固定路径（/api/business/<固定动作>）必须先于资源动态路由注册：
# 否则 /api/business/change-hold-plan 会被 GET /api/{module}/{entry_id}
# 抢先匹配，并因 entry_id 不是整数返回 422，共用版本核验接口将不可达。
ROUTERS = [business, resource]
