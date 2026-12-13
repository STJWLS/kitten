# -*- coding: utf-8 -*-
"""心动坐标只读 API：携程公开时刻表/酒店联想，高德市内路线。"""
from urllib.parse import parse_qs

from kernel.protocol import ProjectError, ok

PREFIXES = ["/api/date-map/"]


def _place(handler, name):
    proj = handler.registry.get("date-map")
    if not proj:
        return None
    _rev, data, _audit = proj._load()
    name = str(name or "").strip()
    for p in (data or {}).get("places") or []:
        if str(p.get("name")) == name or str(p.get("id")) == name:
            return p
    for p in (data or {}).get("places") or []:
        if name and name in str(p.get("name") or ""):
            return p
    return None


def handle(handler, method, path, parsed):
    if method == "GET" and path == "/api/date-map/ctrip":
        user = handler._require_user()
        if not handler._can_access(user, "date-map"):
            raise ProjectError("forbidden", "没有心动坐标访问权限", 403)
        q = parse_qs(parsed.query or "")
        kind = str((q.get("type") or ["train"])[0]).strip().lower()[:20]
        if kind == "train":
            frm = str((q.get("from") or [""])[0]).strip()[:120]
            to = str((q.get("to") or [""])[0]).strip()[:120]
            date = str((q.get("date") or [""])[0]).strip()[:20]
            if not frm or not to:
                raise ProjectError("bad_request", "需要 from 和 to", 400)
            rows = handler._ctrip_public_train_search(frm, to, date)
            return handler._json(ok(kind="train", source="携程公开时刻表", from_city=frm, to=to, date=date,
                                   query="%s → %s %s" % (frm, to, date),
                                   results=[{"title": x["title"], "snippet": "携程公开时刻表", "url": x["url"],
                                             "train": x.get("train"), "depart": x.get("depart"), "arrive": x.get("arrive"),
                                             "price": x.get("price"), "seats": x.get("seats") or []} for x in rows[:20]],
                                   trains=rows[:20]))
        if kind == "hotel_detail":
            hid = str((q.get("id") or [""])[0]).strip()
            if not hid:
                raise ProjectError("bad_request", "需要酒店 id", 400)
            return handler._json(ok(kind="hotel_detail",
                                   detail=handler._ctrip_hotel_detail(hid, (q.get("checkin") or [""])[0], (q.get("checkout") or [""])[0])))

        if kind == "hotel":
            query = str((q.get("q") or q.get("query") or [""])[0]).strip()[:80]
            if not query:
                raise ProjectError("bad_request", "需要 q", 400)
            rows = handler._ctrip_hotel_suggest(query, 12)
            return handler._json(ok(kind="hotel", source="携程公开酒店联想", query=query, results=rows))
        raise ProjectError("bad_request", "type 只支持 train/hotel", 400)

    if method == "GET" and path == "/api/date-map/train-stops":
        user = handler._require_user()
        if not handler._can_access(user, "date-map"):
            raise ProjectError("forbidden", "没有心动坐标访问权限", 403)
        q = parse_qs(parsed.query or "")
        train = str((q.get("train") or [""])[0]).strip()[:16]
        if not train:
            raise ProjectError("bad_request", "需要 train", 400)
        return handler._json(ok(train=train, stops=handler._ctrip_train_stops(train), source="携程公开时刻表"))

    if method == "GET" and path == "/api/date-map/hotel-suggest":
        user = handler._require_user()
        if not handler._can_access(user, "date-map"):
            raise ProjectError("forbidden", "没有心动坐标访问权限", 403)
        q = parse_qs(parsed.query or "")
        query = str((q.get("q") or q.get("query") or [""])[0]).strip()[:80]
        if not query:
            raise ProjectError("bad_request", "需要 q", 400)
        return handler._json(ok(query=query, source="携程公开酒店联想",
                                results=handler._ctrip_hotel_suggest(query, 12)))

    if method == "GET" and path == "/api/date-map/intracity-route":
        user = handler._require_user()
        if not handler._can_access(user, "date-map"):
            raise ProjectError("forbidden", "没有心动坐标访问权限", 403)
        q = parse_qs(parsed.query or "")
        frm = str((q.get("from") or [""])[0]).strip()
        to = str((q.get("to") or [""])[0]).strip()
        mode = str((q.get("mode") or ["taxi"])[0]).strip().lower()
        p1, p2 = _place(handler, frm), _place(handler, to)
        if not p1 or not p2:
            raise ProjectError("not_found", "地点不存在或缺少坐标", 404)
        try:
            origin = "%s,%s" % (float(p1.get("lng")), float(p1.get("lat")))
            dest = "%s,%s" % (float(p2.get("lng")), float(p2.get("lat")))
        except Exception:
            raise ProjectError("bad_request", "地点缺少坐标", 400)
        route = handler._amap_route(origin, dest, mode)
        if not route:
            raise ProjectError("upstream", "高德路线查询失败", 502)
        return handler._json(ok(from_city=p1.get("name"), to=p2.get("name"), mode=mode,
                                route=route, source="高德地图"))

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
        if mode in ("taxi", "walk", "drive", "subway"):
            p1, p2 = _place(handler, frm), _place(handler, to)
            if p1 and p2:
                try:
                    origin = "%s,%s" % (float(p1.get("lng")), float(p1.get("lat")))
                    dest = "%s,%s" % (float(p2.get("lng")), float(p2.get("lat")))
                    route = handler._amap_route(origin, dest, mode)
                    if route:
                        return handler._json(ok(from_city=frm, to=to, date=date, mode=mode,
                                                route=route, source="高德地图",
                                                results=[{"title": route["title"], "snippet": route["detail"], "url": ""}]))
                except Exception:
                    pass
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
