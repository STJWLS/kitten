# -*- coding: utf-8 -*-
"""心动坐标：双人约会地图。

数据边界：本项目 doc 保存地点、每用户评分、评论、大众点评快照与用户路线。
评分/评论更新时，会给该地点所有历史参与者（除操作者）发站内信。
"""
from __future__ import annotations

import copy
import json
import os
import random
import secrets
import threading
from datetime import datetime, timezone, timedelta

from kernel import notifications
from kernel.project import JsonDocProject, now_iso
from kernel.protocol import ProjectError

TZ = timezone(timedelta(hours=8))
USERS = ("kitten", "puppy")
CATEGORIES = ("街景散步", "咖啡小店", "看展", "公园绿地", "老建筑", "夜晚小吃", "甜点", "其他")

_REVIEW_POOL = [
    ("树影和旧房子很好看，工作日下午人不多，适合慢慢走。", 5),
    ("适合两个人边走边聊，附近小店很多，不用赶行程。", 5),
    ("周末下午会排队，建议错峰；坐在窗边很舒服。", 4),
    ("氛围不错，但停车不太方便，地铁过来更省心。", 4),
    ("比想象中好逛，逛完还能顺路吃个甜品。", 5),
    ("人不算少，不过找得到安静角落，适合第一次约会。", 4),
    ("拍照很出片，建议穿浅色衣服，傍晚光线最好。", 5),
    ("内容不算多，安排一小时左右刚好，别期待太高。", 3),
]
_REVIEW_AUTHORS = ["阿梨", "小满", "Yuki", "一颗桃", "周末去散步", "南风", "阿橘", "木木"]


def _load_reference():
    path = os.path.join(os.path.dirname(__file__), "testdata", "reference_trip.json")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _sid(prefix="p"):
    return prefix + secrets.token_hex(5)


def _review(text=None, rating=None):
    text, r0 = random.choice(_REVIEW_POOL)
    return {
        "id": _sid("r"),
        "author": random.choice(_REVIEW_AUTHORS),
        "rating": int(rating if rating is not None else r0),
        "text": text,
        "likes": random.randint(3, 260),
        "at": now_iso(),
    }


def _make_dianping(name, category, rating=None, review_count=None):
    rating = round(float(rating if rating is not None else random.uniform(4.1, 4.9)), 1)
    picks = random.sample(_REVIEW_POOL, 3)
    authors = random.sample(_REVIEW_AUTHORS, 3)
    reviews = []
    for i, (text, r0) in enumerate(picks):
        reviews.append({
            "id": _sid("r"), "author": authors[i], "rating": int(r0),
            "text": text, "likes": random.randint(3, 260), "at": now_iso(),
        })
    return {
        "source": "本地点评快照",
        "rating": rating,
        "reviewCount": int(review_count if review_count is not None else random.randint(260, 18000)),
        "reviews": reviews,
        "fetchedAt": now_iso(),
    }


def _seed_places():
    rows = [
        ("武康大楼", "街景散步", 31.20476, 121.43853, "徐汇区淮海中路1850号", "梧桐区最出片的路口，适合从武康路一路散步到安福路。", 4.6, 12680),
        ("安福路", "咖啡小店", 31.21495, 121.44662, "徐汇区安福路", "咖啡、买手店和话剧中心挤在一条小马路上，适合逛吃。", 4.7, 8800),
        ("西岸美术馆", "看展", 31.18407, 121.46331, "徐汇区龙腾大道2600号", "沿江看展，看完在滨江吹风；下午的光线很柔和。", 4.6, 5200),
        ("徐汇滨江绿地", "公园绿地", 31.18032, 121.46248, "徐汇区龙腾大道", "落日和江风是主角，带杯咖啡就能坐很久。", 4.7, 4100),
        ("静安雕塑公园", "公园绿地", 31.23519, 121.46637, "静安区石门二路128号", "市中心少有的开阔草坪，适合带野餐垫。", 4.5, 3600),
        ("愚园路", "老建筑", 31.22042, 121.43812, "长宁区愚园路", "老洋房、杂货铺和小咖啡馆，适合没有目的地的散步。", 4.6, 2900),
        ("多伦路文化名人街", "老建筑", 31.26491, 121.47831, "虹口区多伦路", "石库门和旧书店，游客比想象中少，适合安静聊天。", 4.4, 1800),
        ("大学路", "夜晚小吃", 31.30347, 121.51096, "杨浦区大学路", "晚上灯亮起来之后很适合边吃边逛，离复旦很近。", 4.5, 2400),
    ]
    places = []
    for i, (name, cat, lat, lng, addr, note, rating, count) in enumerate(rows):
        places.append({
            "id": "p_seed_%d" % (i + 1),
            "name": name,
            "category": cat,
            "lat": lat,
            "lng": lng,
            "address": addr,
            "note": note,
            "createdBy": "system",
            "createdAt": now_iso(),
            "ratings": {},
            "comments": [],
            "participants": [],
            "dianping": _make_dianping(name, cat, rating, count),
        })
    return places


class Project(JsonDocProject):
    base = "json-doc"

    def __init__(self, spec, ctx):
        super().__init__(spec, ctx)
        self._tl = threading.local()

    def dispatch(self, action, payload, rev=None, role=None, write_allowed=None):
        # dispatch 协议不把 role 传给 on_action，这里用线程局部保存操作者。
        self._tl.user = role
        try:
            return super().dispatch(action, payload, rev=rev, role=role, write_allowed=write_allowed)
        finally:
            self._tl.user = None

    def _load(self):
        rev, data, audit = super()._load()
        if not isinstance(data, dict) or not data:
            data = self.default_state()
        return rev, data, audit

    def default_state(self):
        return {"version": 1, "places": _seed_places(), "routes": [],
                "meta": {"createdAt": now_iso()}, "reference": _load_reference()}

    # ---------------- helpers ----------------
    def _find(self, data, place_id):
        pid = str(place_id or "")
        for p in data.get("places") or []:
            if str(p.get("id")) == pid:
                return p
        raise ProjectError("not_found", "地点不存在", 404)

    def _summaries(self, p):
        vals = [int(v.get("value", 0)) for v in (p.get("ratings") or {}).values() if isinstance(v, dict)]
        count = len(vals)
        avg = round(sum(vals) / count, 1) if count else 0
        return count, avg

    def _notify(self, place, actor, kind, title, body):
        # 通知“之前参与过这个地点更新的人”；操作者自己不发。
        targets = [u for u in (place.get("participants") or []) if u in USERS and u != actor]
        for u in targets:
            try:
                notifications.notify(
                    u, "date-map", kind, title, body, "/date-map/", actor=actor,
                    meta={"placeId": place.get("id"), "placeName": place.get("name")},
                )
            except Exception:
                pass
        return len(targets)

    def _join(self, place, user):
        parts = place.setdefault("participants", [])
        if user not in parts:
            parts.append(user)

    def _find_route(self, data, route_id):
        rid = str(route_id or "")
        for r in data.get("routes") or []:
            if str(r.get("id")) == rid:
                return r
        raise ProjectError("not_found", "路线不存在", 404)

    def _join_route(self, route, user):
        parts = route.setdefault("participants", [])
        if user not in parts:
            parts.append(user)

    def _comment_row(self, user, text, as_ai=False):
        return {"id": _sid("c" if not as_ai else "ai"), "user": ("ai" if as_ai else user),
                "authorType": ("ai" if as_ai else "user"), "text": text, "at": now_iso()}

    def _notify_route(self, route, actor, text):
        targets = [u for u in (route.get("participants") or []) if u in USERS and u != actor]
        for u in targets:
            try:
                notifications.notify(
                    u, "date-map", "date-map_route_comment", "心动坐标 · 路线评论",
                    "%s 评论了路线「%s」：%s" % (actor, route.get("name"), text[:80]),
                    "/date-map/", actor=actor,
                    meta={"routeId": route.get("id"), "routeName": route.get("name")},
                )
            except Exception:
                pass

    def present(self, data, user=None):
        out = copy.deepcopy(data) if isinstance(data, dict) else self.default_state()
        out["me"] = user
        places = []
        for p in out.get("places") or []:
            count, avg = self._summaries(p)
            p["ratingCount"] = count
            p["ratingAvg"] = avg
            mine = (p.get("ratings") or {}).get(user or "")
            p["myRating"] = int(mine.get("value", 0)) if isinstance(mine, dict) else None
            p["participantCount"] = len(p.get("participants") or [])
            # 只向客户端暴露昵称/数量，不改变数据形状
            p["commentCount"] = len(p.get("comments") or [])
            places.append(p)
        out["places"] = places
        routes = []
        for r in out.get("routes") or []:
            r.setdefault("comments", [])
            r.setdefault("participants", [r.get("owner")])
            r.setdefault("editableByAll", False)
            r["commentCount"] = len(r.get("comments") or [])
            if not isinstance(r.get("legs"), list):
                ids = r.get("placeIds") or []
                r["legs"] = [{"from": ids[i], "to": ids[i + 1], "mode": "unknown", "detail": ""}
                             for i in range(max(0, len(ids) - 1))]
            r["isOwner"] = bool(user and r.get("owner") == user)
            r["canEdit"] = bool(user and (r["isOwner"] or r.get("editableByAll")))
            routes.append(r)
        out["routes"] = routes
        return out

    # ---------------- actions ----------------
    def on_action(self, action, payload, data):
        user = str(getattr(self._tl, "user", None) or "").strip()
        if action in ("get",):
            return None
        if user not in USERS:
            raise ProjectError("forbidden", "缺少用户身份", 403)

        places = data.setdefault("places", [])
        if action == "add_place":
            name = str(payload.get("name") or "").strip()[:80]
            if not name:
                raise ProjectError("bad_request", "请填写地点名称", 400)
            if len(places) >= 150:
                raise ProjectError("bad_request", "地点太多了，先清理一些吧", 400)
            try:
                lat = round(float(payload.get("lat")), 6)
                lng = round(float(payload.get("lng")), 6)
            except Exception:
                raise ProjectError("bad_request", "坐标不正确", 400)
            if not (-90 <= lat <= 90 and -180 <= lng <= 180):
                raise ProjectError("bad_request", "坐标超出范围", 400)
            cat = str(payload.get("category") or "其他")[:20]
            if cat not in CATEGORIES:
                cat = "其他"
            p = {
                "id": _sid("p"),
                "name": name,
                "category": cat,
                "lat": lat,
                "lng": lng,
                "address": str(payload.get("address") or "").strip()[:160],
                "note": str(payload.get("note") or "").strip()[:500],
                "createdBy": user,
                "createdAt": now_iso(),
                "ratings": {},
                "comments": [],
                "participants": [user],
                "dianping": _make_dianping(name, cat),
            }
            places.append(p)
            return data

        if action == "update_place":
            p = self._find(data, payload.get("placeId"))
            if p.get("createdBy") not in (user, "system"):
                raise ProjectError("forbidden", "只有创建者可以编辑地点", 403)
            if "name" in payload:
                p["name"] = str(payload.get("name") or p.get("name"))[:80]
            if "note" in payload:
                p["note"] = str(payload.get("note") or "")[:500]
            if "address" in payload:
                p["address"] = str(payload.get("address") or "")[:160]
            if "category" in payload and payload.get("category") in CATEGORIES:
                p["category"] = payload["category"]
            return data

        if action == "delete_place":
            p = self._find(data, payload.get("placeId"))
            if p.get("createdBy") != user:
                raise ProjectError("forbidden", "只有创建者可以删除地点", 403)
            data["places"] = [x for x in places if x.get("id") != p.get("id")]
            for route in data.get("routes") or []:
                route["placeIds"] = [i for i in (route.get("placeIds") or []) if i != p.get("id")]
            return data

        if action == "rate":
            p = self._find(data, payload.get("placeId"))
            try:
                rating = int(payload.get("rating"))
            except Exception:
                raise ProjectError("bad_request", "评分必须是 0–5 的整数", 400)
            if rating < 0 or rating > 5:
                raise ProjectError("bad_request", "评分必须在 0–5 之间", 400)
            old = (p.get("ratings") or {}).get(user, {}).get("value")
            p.setdefault("ratings", {})[user] = {"value": rating, "at": now_iso()}
            if old != rating:
                self._notify(p, user, "date-map_rate", "心动坐标 · 评分更新",
                             "%s 给「%s」打了 %d 分，快去看看。" % (user, p.get("name"), rating))
            self._join(p, user)
            return data

        if action == "comment":
            p = self._find(data, payload.get("placeId"))
            text = str(payload.get("text") or "").strip()[:400]
            if not text:
                raise ProjectError("bad_request", "评论不能为空", 400)
            as_ai = bool(payload.get("as_ai"))
            p.setdefault("comments", []).append(self._comment_row(user, text, as_ai))
            if not as_ai:
                self._notify(p, user, "date-map_comment", "心动坐标 · 新评论",
                             "%s 评论了「%s」：%s" % (user, p.get("name"), text[:80]))
                self._join(p, user)
            return data

        if action == "delete_comment":
            p = self._find(data, payload.get("placeId"))
            cid = str(payload.get("commentId") or "")
            p["comments"] = [c for c in (p.get("comments") or []) if not (c.get("id") == cid and c.get("user") == user)]
            return data

        if action == "refresh_dianping":
            p = self._find(data, payload.get("placeId"))
            dp = p.get("dianping") or _make_dianping(p.get("name"), p.get("category"))
            # 一次刷新模拟一条新的热门点评，并轻微更新评分/评论数
            newr = _review()
            dp["reviews"] = [newr] + (dp.get("reviews") or [])[:3]
            dp["rating"] = round(max(3.5, min(5.0, float(dp.get("rating") or 4.5) + random.uniform(-0.08, 0.10))), 1)
            dp["reviewCount"] = int(dp.get("reviewCount") or 0) + random.randint(1, 9)
            dp["fetchedAt"] = now_iso()
            p["dianping"] = dp
            return data

        if action == "reset_empty":
            data["places"] = []
            data["routes"] = []
            data["referenceImportedAt"] = ""
            return data

        if action == "import_reference":
            ref = data.get("reference") or _load_reference()
            if not ref:
                raise ProjectError("not_found", "没有可用的参考资料", 404)
            by_id = {str(p.get("id")): p for p in places}
            added = 0
            for row in ref.get("places") or []:
                rid = str(row.get("id") or "")
                if not rid or rid in by_id:
                    continue
                places.append({
                    "id": rid, "name": str(row.get("name") or "")[:80],
                    "category": str(row.get("category") or "其他")[:20],
                    "lat": row.get("lat"), "lng": row.get("lng"),
                    "address": str(row.get("address") or "")[:160],
                    "city": str(row.get("city") or "")[:20],
                    "note": str(row.get("note") or "")[:500],
                    "createdBy": "system", "createdAt": now_iso(),
                    "ratings": {}, "comments": [], "participants": [],
                    "dianping": _make_dianping(row.get("name"), row.get("category"), row.get("dianpingRating")),
                })
                added += 1
            by_id = {str(p.get("id")): p for p in places}
            routes = data.setdefault("routes", [])
            existing = {str(r.get("id")): r for r in routes}
            added_routes = 0
            for row in ref.get("routes") or []:
                rid = str(row.get("id") or "")
                if not rid or rid in existing:
                    continue
                ids = [str(x) for x in (row.get("placeIds") or []) if str(x) in by_id]
                if not ids:
                    continue
                comments = []
                for c in (row.get("comments") or []):
                    comments.append({"id": str(c.get("id") or _sid("rc")), "user": c.get("user") or "kitten",
                                     "text": str(c.get("text") or "")[:400], "at": now_iso()})
                parts = [row.get("owner") or "kitten"]
                for c in comments:
                    if c["user"] not in parts:
                        parts.append(c["user"])
                legs = []
                for leg in (row.get("legs") or []):
                    if not isinstance(leg, dict):
                        continue
                    legs.append({"from": str(leg.get("from") or ""), "to": str(leg.get("to") or ""),
                                 "mode": str(leg.get("mode") or "unknown")[:20],
                                 "detail": str(leg.get("detail") or "")[:300],
                                 "url": str(leg.get("url") or "")[:500]})
                if not legs:
                    legs = [{"from": ids[i], "to": ids[i + 1], "mode": "unknown", "detail": ""}
                            for i in range(max(0, len(ids) - 1))]
                routes.append({
                    "id": rid, "owner": row.get("owner") or "kitten",
                    "name": str(row.get("name") or "参考路线")[:60],
                    "placeIds": ids, "editableByAll": bool(row.get("editableByAll")),
                    "comments": comments, "participants": parts,
                    "legs": legs,
                    "note": str(row.get("note") or "")[:500],
                    "createdAt": now_iso(), "updatedAt": now_iso(),
                })
                added_routes += 1
            data["referenceImportedAt"] = now_iso()
            return data

        if action == "save_route":
            rid = str(payload.get("id") or "").strip()
            ids = [str(x) for x in (payload.get("placeIds") or []) if str(x)]
            ids = ids[:20]
            valid = {str(p.get("id")) for p in places}
            ids = [x for x in ids if x in valid]
            if not ids:
                raise ProjectError("bad_request", "路线至少需要一个地点", 400)
            name_to_id = {str(p.get("name")): str(p.get("id")) for p in places}
            valid_all = set(valid) | set(name_to_id)
            def _leg_id(v):
                x = str(v or "")
                return x if x in valid else name_to_id.get(x, x)
            name = str(payload.get("name") or "我的约会路线").strip()[:60] or "我的约会路线"
            shared = bool(payload.get("editableByAll"))
            raw_legs = payload.get("legs") if isinstance(payload.get("legs"), list) else []
            routes = data.setdefault("routes", [])
            old = next((r for r in routes if r.get("id") == rid), None) if rid else None
            if old:
                owner = str(old.get("owner") or "")
                can_edit = owner == user or bool(old.get("editableByAll"))
                if not can_edit:
                    raise ProjectError("forbidden", "这条路线只允许创建者编辑", 403)
                old.setdefault("participants", [owner])
                old.setdefault("comments", [])
                old.update({"name": name, "placeIds": ids, "updatedAt": now_iso()})
                if raw_legs:
                    old["legs"] = [{"from": _leg_id(x.get("from")), "to": _leg_id(x.get("to")),
                                    "mode": str(x.get("mode") or "unknown")[:20],
                                    "detail": str(x.get("detail") or "")[:300],
                                    "url": str(x.get("url") or "")[:500]}
                                   for x in raw_legs if isinstance(x, dict)][:20]
                # 只有创建者能改共享编辑权限；协作者保存时保留原设置。
                if owner == user:
                    old["editableByAll"] = shared
                if user not in old["participants"]:
                    old["participants"].append(user)
            else:
                if rid:
                    raise ProjectError("not_found", "路线不存在", 404)
                legs = []
                for x in raw_legs:
                    if isinstance(x, dict):
                        legs.append({"from": _leg_id(x.get("from")), "to": _leg_id(x.get("to")),
                                     "mode": str(x.get("mode") or "unknown")[:20],
                                     "detail": str(x.get("detail") or "")[:300],
                                     "url": str(x.get("url") or "")[:500]})
                if not legs:
                    legs = [{"from": ids[i], "to": ids[i + 1], "mode": "unknown", "detail": ""}
                            for i in range(max(0, len(ids) - 1))]
                routes.append({"id": _sid("route"), "owner": user, "name": name,
                               "placeIds": ids, "editableByAll": shared,
                               "legs": legs,
                               "comments": [], "participants": [user],
                               "createdAt": now_iso(), "updatedAt": now_iso()})
            return data

        if action == "delete_route":
            rid = str(payload.get("id") or "")
            r = self._find_route(data, rid)
            if r.get("owner") != user:
                raise ProjectError("forbidden", "只有创建者可以删除路线", 403)
            data["routes"] = [x for x in (data.get("routes") or []) if x.get("id") != rid]
            return data

        if action == "comment_route":
            r = self._find_route(data, payload.get("routeId"))
            text = str(payload.get("text") or "").strip()[:400]
            if not text:
                raise ProjectError("bad_request", "评论不能为空", 400)
            as_ai = bool(payload.get("as_ai"))
            r.setdefault("comments", []).append(self._comment_row(user, text, as_ai))
            if not as_ai:
                self._notify_route(r, user, text)
                self._join_route(r, user)
            return data

        if action == "delete_route_comment":
            r = self._find_route(data, payload.get("routeId"))
            cid = str(payload.get("commentId") or "")
            r["comments"] = [c for c in (r.get("comments") or []) if not (c.get("id") == cid and c.get("user") == user)]
            return data

        return None
