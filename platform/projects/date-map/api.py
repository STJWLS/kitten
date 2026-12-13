# -*- coding: utf-8 -*-
"""心动坐标只读 API：路线交通在线检索。"""
from urllib.parse import parse_qs

from kernel.protocol import ProjectError, ok

PREFIXES = ["/api/date-map/"]


def handle(handler, method, path, parsed):
    if method == "GET" and path == "/api/date-map/transport-search":
        user = handler._require_user()
        if not handler._can_access(user, "date-map"):
            raise ProjectError("forbidden", "没有心动坐标访问权限", 403)
        q = parse_qs(parsed.query or "")
        frm = str((q.get("from") or [""])[0]).strip()[:120]
        to = str((q.get("to") or [""])[0]).strip()[:120]
        date = str((q.get("date") or [""])[0]).strip()[:20]
        mode = str((q.get("mode") or ["train"])[0]).strip().lower()[:20]
        if not frm or not to:
            raise ProjectError("bad_request", "需要 from 和 to", 400)
        labels = {
            "train": "高铁 火车 班次 时刻", "flight": "飞机 航班 时刻",
            "coach": "大巴 班车", "drive": "自驾 路线 时间",
            "taxi": "打车 费用", "subway": "地铁 路线", "walk": "步行 路线",
        }
        query = "%s 到 %s %s %s" % (frm, to, date, labels.get(mode, "交通 班次"))
        if mode == "train":
            trains = handler._ctrip_public_train_search(frm, to, date)
            if trains:
                return handler._json(ok(from_city=frm, to=to, date=date, mode=mode, query=query,
                                       results=[{"title": x["title"], "url": x["url"],
                                                 "snippet": "携程公开时刻表；实际购票请以携程/12306实时页面为准"}
                                                for x in trains[:12]],
                                       trains=trains[:12], source="携程公开时刻表"))
        results = handler._web_search_results(query, 6)
        return handler._json(ok(from_city=frm, to=to, date=date, mode=mode, query=query,
                               results=results, source="公开网页搜索"))
    return False
