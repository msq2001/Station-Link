# -*- coding: utf-8 -*-
"""
台站互联服务（station-link）
- 台站间文字聊天（WebSocket，按台站建房，支持广播）
- 台站间语音通话（WebSocket 信令 + 浏览器 WebRTC 点对点音频）
- 现有服务代理（环境/告警/电池/门户）与小智语音播报转发
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import secrets
import sqlite3
import time
from pathlib import Path
from typing import Optional

import httpx
import websockets
try:
    import opuslib          # 需要在系统里装 libopus（145 已放 /usr/local/lib/libopus.so.0）
except Exception:
    opuslib = None
from fastapi import FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from urllib.parse import quote

from config import STATIONS, UPSTREAM, PORT, AI_MODEL, TRANSMITTER_DB

ADMIN_ID = "管理员"   # 管理员登录后在聊天里的虚拟台站名（不在 STATIONS 内）

BASE = Path(__file__).parent
app = FastAPI(title="Station Link 台站互联")

# 客户端（Capacitor WebView）与页面不同源，允许跨域访问接口
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def now() -> str:
    return time.strftime("%H:%M:%S")


# ---------------------------------------------------------------- 持久化（SQLite）
DB_PATH = BASE / "data" / "station-link.db"


def _conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=5)
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    with _conn() as conn:
        conn.executescript("""
CREATE TABLE IF NOT EXISTS messages(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL, sender TEXT NOT NULL, target TEXT NOT NULL, text TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_msg_target ON messages(target, id);
CREATE INDEX IF NOT EXISTS idx_msg_sender ON messages(sender, id);
CREATE TABLE IF NOT EXISTS calls(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  caller TEXT NOT NULL, callee TEXT NOT NULL,
  started TEXT NOT NULL, ended TEXT, status TEXT NOT NULL, seconds INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS roles(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT UNIQUE NOT NULL, perms TEXT NOT NULL DEFAULT '[]', builtin INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE NOT NULL, pwd TEXT NOT NULL, salt TEXT NOT NULL,
  role_id INTEGER, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tts_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL, station TEXT NOT NULL DEFAULT '', text TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS message_reads(
  message_id INTEGER NOT NULL, reader TEXT NOT NULL, ts TEXT NOT NULL,
  PRIMARY KEY(message_id, reader));
CREATE TABLE IF NOT EXISTS alerts(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  akey TEXT UNIQUE NOT NULL,
  station TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT '',
  device_id TEXT NOT NULL DEFAULT '', type TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT '', description TEXT NOT NULL DEFAULT '',
  reason TEXT NOT NULL DEFAULT '', ts TEXT NOT NULL, detected TEXT NOT NULL,
  confirmed TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS idx_alert_station ON alerts(station, id);
CREATE TABLE IF NOT EXISTS alert_blacklist(
  akey TEXT PRIMARY KEY, ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS xz_chat(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  device_id TEXT NOT NULL DEFAULT '', session_id TEXT NOT NULL DEFAULT '',
  role TEXT NOT NULL, text TEXT NOT NULL, ts TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_xz_chat_device ON xz_chat(device_id, id);
CREATE TABLE IF NOT EXISTS xz_device_station(
  device_id TEXT PRIMARY KEY, stations TEXT NOT NULL DEFAULT '[]', updated TEXT NOT NULL);
""")
        # 旧库升级：alerts 表补 suggestion 列
        cols = [r[1] for r in conn.execute("PRAGMA table_info(alerts)").fetchall()]
        if "suggestion" not in cols:
            conn.execute("ALTER TABLE alerts ADD COLUMN suggestion TEXT NOT NULL DEFAULT ''")
        if "confirmed" not in cols:
            conn.execute("ALTER TABLE alerts ADD COLUMN confirmed TEXT NOT NULL DEFAULT ''")
            # 旧数据视为已确认，只统计升级后的新告警
            conn.execute("UPDATE alerts SET confirmed=detected WHERE confirmed=''")


def _hash_pwd(pwd: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", pwd.encode(), bytes.fromhex(salt), 120_000).hex()


def seed_accounts():
    """首次启动：内置「管理员 / 值班员」两个角色，并创建 admin 账户"""
    with _conn() as conn:
        if conn.execute("SELECT COUNT(*) FROM roles").fetchone()[0] == 0:
            conn.execute("INSERT INTO roles(name,perms,builtin) VALUES(?,?,1)",
                         ("管理员", json.dumps(["chat", "voice", "data", "tts", "admin"], ensure_ascii=False)))
            conn.execute("INSERT INTO roles(name,perms,builtin) VALUES(?,?,1)",
                         ("值班员", json.dumps(["chat", "voice", "data", "tts"], ensure_ascii=False)))
    with _conn() as conn:
        if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
            salt = secrets.token_hex(16)
            pwd = os.environ.get("ADMIN_PASSWORD", "admin123")
            role_id = conn.execute("SELECT id FROM roles WHERE name='管理员'").fetchone()[0]
            conn.execute("INSERT INTO users(username,pwd,salt,role_id,created) VALUES(?,?,?,?,?)",
                         ("admin", _hash_pwd(pwd, salt), salt, role_id,
                          time.strftime("%Y-%m-%d %H:%M:%S")))
            print(f"[init] 已创建管理员账号 admin / {pwd}（请登录后修改密码）", flush=True)


def save_message(sender: str, target: str, text: str) -> Optional[int]:
    try:
        with _conn() as conn:
            cur = conn.execute("INSERT INTO messages(ts,sender,target,text) VALUES(?,?,?,?)",
                               (time.strftime("%Y-%m-%d %H:%M:%S"), sender, target, text))
            return cur.lastrowid
    except Exception:
        return None


def message_reads(ids: list[int]) -> dict[int, list[str]]:
    """批量查已读者：{消息id: [已读台站/管理员]}"""
    if not ids:
        return {}
    try:
        with _conn() as conn:
            q = ",".join("?" * len(ids))
            rows = conn.execute(
                f"SELECT message_id,reader FROM message_reads WHERE message_id IN ({q})", ids).fetchall()
    except Exception:
        return {}
    out: dict[int, list[str]] = {}
    for mid, rd in rows:
        out.setdefault(mid, []).append(rd)
    return out


def mark_read(reader: str, ids: list[int]) -> list[tuple[int, str]]:
    """标记已读，返回本次新增的 [(消息id, 发送者)]，供服务端通知发送方"""
    if not ids:
        return []
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    out: list[tuple[int, str]] = []
    try:
        with _conn() as conn:
            q = ",".join("?" * len(ids))
            rows = conn.execute(
                f"SELECT id,sender,target FROM messages WHERE id IN ({q})", ids).fetchall()
            for mid, sender, target in rows:
                # 自己发的不记；私聊必须是收件人；广播任何人都可标记
                if sender == reader or (target != reader and target != "广播"):
                    continue
                cur = conn.execute("INSERT OR IGNORE INTO message_reads(message_id,reader,ts) "
                                   "VALUES(?,?,?)", (mid, reader, ts))
                if cur.rowcount:          # 已读过的不再重复通知，避免两端来回触发
                    out.append((mid, sender))
    except Exception:
        return []
    return out


def save_tts_log(station: str, text: str):
    try:
        with _conn() as conn:
            conn.execute("INSERT INTO tts_log(ts,station,text) VALUES(?,?,?)",
                         (time.strftime("%Y-%m-%d %H:%M:%S"), station, text))
    except Exception:
        pass


def recent_tts(limit: int = 10) -> list:
    try:
        with _conn() as conn:
            rows = conn.execute(
                "SELECT ts,station,text FROM tts_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    except Exception:
        return []
    return [{"time": ts, "station": st, "text": x} for ts, st, x in rows]


def room_history(room: str, limit: int = 100, self_station: str = "") -> list:
    """房间历史：广播房间取 target='广播'；与台站/管理员的房间只取双方往来的私聊
    self_station 为空时退回旧逻辑（供 /api/history 使用）"""
    try:
        with _conn() as conn:
            if room == "广播":
                rows = conn.execute(
                    "SELECT id,ts,sender,target,text FROM messages WHERE target='广播' "
                    "ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            elif self_station and self_station != room:
                rows = conn.execute(
                    "SELECT id,ts,sender,target,text FROM messages WHERE "
                    "(sender=? AND target=?) OR (sender=? AND target=?) "
                    "ORDER BY id DESC LIMIT ?",
                    (self_station, room, room, self_station, limit)).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id,ts,sender,target,text FROM messages WHERE target=? "
                    "OR (sender=? AND target!='广播') ORDER BY id DESC LIMIT ?",
                    (room, room, limit)).fetchall()
    except Exception:
        return []
    reads = message_reads([r[0] for r in rows])
    return [{"type": "msg", "id": i, "from": s, "to": t, "text": x, "time": ts[11:],
             "readBy": reads.get(i, [])}
            for i, ts, s, t, x in reversed(rows)]


def save_call(caller: str, callee: str, started: str, ended: str, status: str, seconds: int = 0):
    try:
        with _conn() as conn:
            conn.execute("INSERT INTO calls(caller,callee,started,ended,status,seconds) "
                         "VALUES(?,?,?,?,?,?)", (caller, callee, started, ended, status, seconds))
    except Exception:
        pass


def recent_calls(limit: int = 50) -> list:
    try:
        with _conn() as conn:
            rows = conn.execute(
                "SELECT id,caller,callee,started,ended,status,seconds FROM calls "
                "ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    except Exception:
        return []
    keys = ["id", "caller", "callee", "started", "ended", "status", "seconds"]
    return [dict(zip(keys, r)) for r in rows]


# ---------------------------------------------------------------- 告警中心（来自 5001 告警系统）
def _alert_key(a: dict) -> str:
    # DeviceID 在 5001 各次轮询间会变（数值 / "无" / 空），不参与去重，避免同一告警反复入库、重复推送
    return "|".join([str(a.get("Station") or ""), str(a.get("Source") or ""),
                     str(a.get("Type") or ""),
                     str(a.get("Status") or ""), str(a.get("Description") or "")])


def save_alerts(items: list) -> list:
    """写入 alerts 表（akey 去重），返回本次新增的记录"""
    if not items:
        return []
    ts_now = time.strftime("%Y-%m-%d %H:%M:%S")
    new: list[dict] = []
    try:
        with _conn() as conn:
            blocked = {r[0] for r in conn.execute("SELECT akey FROM alert_blacklist").fetchall()}
            for a in items:
                key = _alert_key(a)
                if key in blocked:
                    continue
                cur = conn.execute(
                    "INSERT OR IGNORE INTO alerts(akey,station,source,device_id,type,status,"
                    "description,reason,ts,detected) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (key, str(a.get("Station") or ""), str(a.get("Source") or ""),
                     str(a.get("DeviceID") or ""), str(a.get("Type") or ""),
                     str(a.get("Status") or ""), str(a.get("Description") or ""),
                     str(a.get("Reason") or ""), str(a.get("Timestamp") or ""), ts_now))
                if cur.rowcount:
                    new.append({"id": cur.lastrowid, "station": str(a.get("Station") or ""),
                                "source": str(a.get("Source") or ""), "type": str(a.get("Type") or ""),
                                "status": str(a.get("Status") or ""),
                                "description": str(a.get("Description") or ""),
                                "reason": str(a.get("Reason") or ""),
                                "suggestion": "",
                                "ts": str(a.get("Timestamp") or ""), "detected": ts_now})
    except Exception:
        return []
    return new


def alert_center(station: str = "", status: str = "", q: str = "", start: str = "",
                 end: str = "", limit: int = 100) -> list:
    try:
        with _conn() as conn:
            sql = ("SELECT id,station,source,type,status,description,reason,suggestion,"
                   "ts,detected,confirmed FROM alerts WHERE 1=1")
            args: list = []
            if station:
                sql += " AND station=?"
                args.append(station)
            if status:
                sql += " AND status=?"
                args.append(status)
            if q:
                sql += " AND (description LIKE ? OR source LIKE ?)"
                args += [f"%{q}%", f"%{q}%"]
            if start:
                sql += " AND substr(detected,1,10)>=?"
                args.append(start)
            if end:
                sql += " AND substr(detected,1,10)<=?"
                args.append(end)
            sql += " ORDER BY id DESC LIMIT ?"
            args.append(max(1, min(limit, 500)))
            rows = conn.execute(sql, args).fetchall()
    except Exception:
        return []
    keys = ["id", "station", "source", "type", "status", "description", "reason",
            "suggestion", "ts", "detected", "confirmed"]
    return [dict(zip(keys, r)) for r in rows]


def alert_stats() -> dict:
    today = time.strftime("%Y-%m-%d")
    try:
        with _conn() as conn:
            total = conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]
            today_count = conn.execute(
                "SELECT COUNT(*) FROM alerts WHERE substr(detected,1,10)=?", (today,)).fetchone()[0]
            unconfirmed = conn.execute(
                "SELECT COUNT(*) FROM alerts WHERE COALESCE(confirmed,'')=''").fetchone()[0]
    except Exception:
        return {"total": 0, "today": 0, "unconfirmed": 0}
    return {"total": total, "today": today_count, "unconfirmed": unconfirmed}


def alert_delete(ids: list) -> int:
    """删除告警并记录 akey，防止下一轮轮询重新入库"""
    ids = [int(i) for i in ids if str(i).isdigit()]
    if not ids:
        return 0
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        with _conn() as conn:
            marks = ",".join("?" * len(ids))
            rows = conn.execute(
                f"SELECT akey FROM alerts WHERE id IN ({marks})", ids).fetchall()
            for (akey,) in rows:
                conn.execute("INSERT OR IGNORE INTO alert_blacklist(akey,ts) VALUES(?,?)",
                             (akey, ts))
            cur = conn.executemany("DELETE FROM alerts WHERE id=?", [(i,) for i in ids])
            return max(0, cur.rowcount or 0)
    except Exception:
        return 0


def alert_confirm(ids: list) -> int:
    ids = [int(i) for i in ids if str(i).isdigit()]
    if not ids:
        return 0
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        with _conn() as conn:
            cur = conn.executemany(
                "UPDATE alerts SET confirmed=? WHERE id=? AND COALESCE(confirmed,'')=''",
                [(ts, i) for i in ids])
            return max(0, cur.rowcount or 0)
    except Exception:
        return 0


def alert_get(aid: int):
    try:
        with _conn() as conn:
            row = conn.execute(
                "SELECT id,station,source,device_id,type,status,description,suggestion,ts "
                "FROM alerts WHERE id=?", (aid,)).fetchone()
    except Exception:
        return None
    if not row:
        return None
    keys = ["id", "station", "source", "device_id", "type", "status",
            "description", "suggestion", "ts"]
    return dict(zip(keys, row))


def alert_set_suggestion(aid: int, text: str):
    try:
        with _conn() as conn:
            conn.execute("UPDATE alerts SET suggestion=? WHERE id=?", (text, aid))
    except Exception:
        pass


# ---- AI 告警建议（OpenAI 兼容接口 /v1/chat/completions，模型 pi-chat）
async def get_ai_suggestion(info: dict) -> str:
    """info: {Type, DeviceDescription, Content, Organization}；失败返回 ''"""
    prompt = (
        "用中文直接给出处理建议，不要输出任何思考过程或分析。\n\n"
        f"告警类型：{info.get('Type', '')}\n"
        f"设备描述：{info.get('DeviceDescription', '')}\n"
        f"告警内容：{info.get('Content', '')}\n"
        f"所属台站：{info.get('Organization', '')}\n\n"
        "输出格式：最终建议如下：\n1. ...\n2. ...\n3. ..."
    )
    payload = {
        "model": AI_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.3,
        "max_tokens": 800,
    }
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=5.0)) as c:
            r = await c.post(UPSTREAM["ai_suggest"], json=payload)
            r.raise_for_status()
            msg = ((r.json().get("choices") or [{}])[0].get("message") or {})
        # 只取 content，reasoning_content 是模型思考过程，不展示
        result = (msg.get("content") or "").strip()
    except Exception:
        return ""
    if "最终建议如下：" in result:
        result = result.split("最终建议如下：")[-1].strip()
    elif "最终建议如下" in result:
        result = result.split("最终建议如下")[-1].strip()
    return result[:1500]


# ---- 上级平台告警推送（自签名证书，verify=False；来自《开发文档_告警推送》）
async def push_alarm(rec: dict) -> bool:
    data = {
        "Time": rec.get("ts") or time.strftime("%Y-%m-%d %H:%M:%S"),
        "Type": rec.get("type") or "发射机",
        "DeviceID": str(rec.get("device_id") or ""),
        "DeviceDescription": rec.get("source") or "",
        "Content": rec.get("description") or "",
        "Level": 0 if "更换" in (rec.get("type") or "") else 1,
        "Organization": rec.get("station") or "",
        "Suggestion": rec.get("suggestion") or "",
    }
    try:
        async with httpx.AsyncClient(timeout=8, verify=False) as c:
            r = await c.post(UPSTREAM["alarm_push"], json=data)
            return r.status_code < 400
    except Exception:
        return False


def alert_active_count() -> int:
    try:
        with _conn() as conn:
            return conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]
    except Exception:
        return 0


async def alert_watcher():
    """每 10 秒轮询 5001 的最新告警：新告警落库 → AI 建议 → 推送上级平台 → 聊天 WS 广播"""
    import asyncio
    await asyncio.sleep(8)   # 等服务与 WS 就绪
    while True:
        try:
            async with httpx.AsyncClient(timeout=6) as c:
                r = await c.get(UPSTREAM["alerts"])
                items = r.json().get("alerts") or []
            new = save_alerts(items)
            for rec in new:
                # AI 建议（失败不阻塞推送，Suggestion 置空）
                sug = await get_ai_suggestion({
                    "Type": rec["type"], "DeviceDescription": rec["source"],
                    "Content": rec["description"], "Organization": rec["station"]})
                if sug:
                    rec["suggestion"] = sug
                    alert_set_suggestion(rec["id"], sug)
                await push_alarm(rec)
            if new:
                for wss in list(chat.clients.values()):
                    await chat.send_many(wss, {"type": "alert", "alerts": new})
        except Exception:
            pass
        await asyncio.sleep(10)


init_db()
seed_accounts()


# ---------------------------------------------------------------- 账号与权限
TOKENS: dict[str, dict] = {}
TOKEN_TTL = 12 * 3600
PERMS = ["chat", "voice", "data", "tts", "admin"]


def _auth(authorization: Optional[str]) -> dict | None:
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    token = authorization.split(None, 1)[1].strip()
    info = TOKENS.get(token)
    if not info:
        return None
    if time.time() - info["ts"] > TOKEN_TTL:
        TOKENS.pop(token, None)
        return None
    info["ts"] = time.time()
    info["token"] = token
    return info


def _require(authorization: Optional[str], perm: Optional[str] = None) -> dict:
    info = _auth(authorization)
    if not info:
        raise HTTPException(401, "未登录或登录已过期")
    if perm and perm not in info["perms"]:
        raise HTTPException(403, "无权限")
    return info


def _roles() -> list:
    with _conn() as conn:
        rows = conn.execute("SELECT id,name,perms,builtin FROM roles ORDER BY id").fetchall()
    return [{"id": r[0], "name": r[1], "perms": json.loads(r[2] or "[]"), "builtin": r[3]} for r in rows]


def _users() -> list:
    with _conn() as conn:
        rows = conn.execute(
            "SELECT u.id,u.username,u.role_id,r.name,u.created FROM users u "
            "LEFT JOIN roles r ON r.id=u.role_id ORDER BY u.id").fetchall()
    return [{"id": r[0], "username": r[1], "role_id": r[2], "role": r[3] or "", "created": r[4]}
            for r in rows]


# ---------------------------------------------------------------- 小智自动播报
_TTS_LAST: dict[str, float] = {}
TTS_ANNOUNCE_GAP = 5      # 同一台站 5 秒内只播一次，防止消息刷屏
MESSAGE_TTS_DELAY = 10    # 新消息播报延迟（秒），给对方留出看手机的时间
CHAT_ACTIVE_WINDOW = 30   # 收件台站 30 秒内有过聊天操作，视为正在聊天，不播报


async def announce(station: str, message: str):
    """自动播报到指定台站的小智音箱（不写 tts_log，与人工播报区分）"""
    if station not in STATIONS:
        return
    t = time.time()
    if t - _TTS_LAST.get(station, 0) < TTS_ANNOUNCE_GAP:
        return
    _TTS_LAST[station] = t
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            # direct=true 让 135 跳过 AI 改写、原样播报，保证每次内容与长度一致
            await c.post(UPSTREAM["tts"],
                         json={"message": message, "Station": station, "direct": True})
    except Exception:
        pass


# ---------------------------------------------------------------- 文字聊天
class ChatManager:
    def __init__(self):
        self.clients: dict[str, list[WebSocket]] = {}   # station -> 该台站的所有连接（支持多端同时登录）
        self.last_active: dict[str, float] = {}         # station -> 最近一次收发消息的时间

    def mark_active(self, station: str):
        """记录台站最近一次聊天操作（发消息/标已读）"""
        self.last_active[station] = time.time()

    async def announce_later(self, to: str, frm: str):
        """延迟播报新消息；等待期间若收件方正在聊天则跳过"""
        await asyncio.sleep(MESSAGE_TTS_DELAY)
        if time.time() - self.last_active.get(to, 0) < CHAT_ACTIVE_WINDOW:
            return
        await announce(to, f"{frm}新消息")

    async def join(self, ws: WebSocket, station: str):
        lst = self.clients.setdefault(station, [])
        first = not lst
        lst.append(ws)
        if first:
            await self.system(f"{station} 上线", exclude=station)
        await ws.send_json({"type": "stations", "stations": STATIONS, "self": station})
        rooms = ["广播", *[s for s in STATIONS if s != station]]
        if station != ADMIN_ID:
            rooms.append(ADMIN_ID)   # 台站用户与管理员的会话也需要历史
        for room in rooms:
            msgs = room_history(room, self_station=station)
            if msgs:
                await ws.send_json({"type": "history", "room": room, "messages": msgs})

    def remove(self, station: str, ws: WebSocket) -> bool:
        """移除一个连接；返回该台站是否已完全没有连接"""
        lst = self.clients.get(station)
        if not lst:
            return False
        if ws in lst:
            lst.remove(ws)
        if lst:
            return False
        self.clients.pop(station, None)
        return True

    async def send_many(self, wss, msg) -> bool:
        """向一组连接推送，返回是否至少成功推送一个"""
        ok = False
        for ws in list(wss):
            try:
                await ws.send_json(msg)
                ok = True
            except Exception:
                pass
        return ok

    async def system(self, text: str, exclude: str = ""):
        msg = {"type": "sys", "text": f"{text} ({now()})"}
        for st, wss in list(self.clients.items()):
            if st != exclude:
                await self.send_many(wss, msg)

    async def relay(self, frm: str, to: str, text: str):
        rooms = list(STATIONS) if to == "广播" else [to]
        mid = save_message(frm, to, text)
        msg = {"type": "msg", "id": mid, "from": frm, "to": to, "text": text,
               "time": now(), "readBy": []}
        delivered: set[str] = set()
        for room in rooms:
            if await self.send_many(self.clients.get(room) or [], msg):
                delivered.add(room)
            elif room != frm:
                await self.system(f"消息已发送，但 {room} 当前不在线")
        # 私聊时发送方不在 rooms 内，回显给发送台站的所有设备
        if frm not in delivered:
            await self.send_many(self.clients.get(frm) or [], msg)
        # 小智播报：仅私聊播给收件台站（延迟播报，对方正在聊天则跳过）
        if to != "广播":
            asyncio.create_task(self.announce_later(to, frm))

    async def read(self, reader: str, ids: list[int]):
        """标记已读，并把「谁读了哪些消息」通知给发送方"""
        by_sender: dict[str, list[int]] = {}
        for mid, sender in mark_read(reader, ids):
            by_sender.setdefault(sender, []).append(mid)
        for sender, mids in by_sender.items():
            await self.send_many(self.clients.get(sender) or [],
                                 {"type": "read", "ids": mids, "by": reader})


chat = ChatManager()


@app.websocket("/ws/chat")
async def ws_chat(ws: WebSocket, station: str, name: str = ""):
    await ws.accept()
    await chat.join(ws, station)
    try:
        while True:
            data = await ws.receive_json()
            mtype = data.get("type")
            if mtype == "ping":
                # 心跳只回 pong，不算聊天操作；否则会一直刷新 last_active，小智新消息播报永远被跳过
                await ws.send_json({"type": "pong"})
                continue
            chat.mark_active(station)   # 发消息/标已读才算“正在使用聊天”
            if mtype == "msg" and data.get("text"):
                await chat.relay(station, data.get("to") or "广播", str(data["text"])[:2000])
            elif mtype == "read":
                ids = []
                for x in (data.get("ids") or [])[:200]:
                    try:
                        ids.append(int(x))
                    except (TypeError, ValueError):
                        pass
                if ids:
                    await chat.read(station, ids)
    except WebSocketDisconnect:
        pass
    except Exception as e:
        print(f"[chat] ws error ({station}): {e}", flush=True)
    finally:
        if chat.remove(station, ws):
            await chat.system(f"{station} 离线")


# ---------------------------------------------------------------- 实时对讲（多人语音）
def _fmt(ts: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))


class VoiceManager:
    """对讲房间：成员管理 + 信令转发（房间内全互联，随时可加入/退出）"""

    def __init__(self):
        self.clients: dict[str, WebSocket] = {}
        self.room: dict[str, float] = {}     # 房间成员 -> 加入时间

    def online(self) -> list[str]:
        return list(self.clients)

    def members(self) -> list[str]:
        return list(self.room)

    def join(self, station: str) -> list[str]:
        """加入对讲，返回加入前已在房间的成员"""
        existing = [s for s in self.room if s != station]
        self.room.setdefault(station, time.time())
        return existing

    def leave(self, station: str, status: str = "finished"):
        start = self.room.pop(station, None)
        if start is None:
            return
        secs = max(0, int(time.time() - start))
        save_call(station, "对讲频道", _fmt(start), _fmt(time.time()), status, secs)


voice = VoiceManager()


async def _vsend(ws: WebSocket, payload: dict):
    """给其他连接发信令；对端已断开时静默忽略，不影响当前连接"""
    try:
        await ws.send_json(payload)
    except Exception:
        pass


@app.websocket("/ws/voice")
async def ws_voice(ws: WebSocket, station: str, name: str = ""):
    await ws.accept()
    voice.clients[station] = ws
    for st, c in list(voice.clients.items()):
        if st != station:
            await _vsend(c, {"action": "peer-online", "from": station})
    await _vsend(ws, {"action": "peers", "peers": voice.online(),
                      "members": voice.members()})
    try:
        while True:
            data = await ws.receive_json()
            action = data.get("action")
            to = data.get("to")
            if action == "peers":
                await _vsend(ws, {"action": "peers", "peers": voice.online(),
                                  "members": voice.members()})
            elif action == "call" and to != station and voice.clients.get(station) is ws:
                # 实时呼叫：主叫直接入房，被叫收到 incoming 后自动接通，无需接听
                if to not in voice.clients:
                    await _vsend(ws, {"action": "call-failed", "to": to})
                else:
                    was_member = station in voice.room
                    existing = voice.join(station)
                    if not was_member:
                        await _vsend(ws, {"action": "joined", "members": voice.members(),
                                          "peers": existing})
                        for st in existing:
                            c = voice.clients.get(st)
                            if c:
                                await _vsend(c, {"action": "peer-join", "from": station})
                    if to not in voice.room:
                        await _vsend(voice.clients[to], {"action": "incoming", "from": station})
            elif action == "join" and voice.clients.get(station) is ws:
                existing = voice.join(station)
                await _vsend(ws, {"action": "joined", "members": voice.members(),
                                  "peers": existing})
                for st in existing:
                    c = voice.clients.get(st)
                    if c:
                        await _vsend(c, {"action": "peer-join", "from": station})
            elif action == "leave" and voice.clients.get(station) is ws:
                voice.leave(station)
                await _vsend(ws, {"action": "left"})
                for st in voice.members():
                    c = voice.clients.get(st)
                    if c:
                        await _vsend(c, {"action": "peer-leave", "from": station})
            elif action in ("offer", "answer", "ice") and to in voice.clients:
                data["from"] = station
                data.pop("to", None)
                await _vsend(voice.clients[to], data)
    except WebSocketDisconnect:
        if voice.clients.get(station) is ws:
            voice.clients.pop(station, None)
            was_member = station in voice.room
            voice.leave(station, "dropped")
            for c in list(voice.clients.values()):
                await _vsend(c, {"action": "peer-offline", "from": station})
            if was_member:
                for st in voice.members():
                    c = voice.clients.get(st)
                    if c:
                        await _vsend(c, {"action": "peer-leave", "from": station})


# ---------------------------------------------------------------- 现有服务代理
async def proxy_get(url: str):
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            r = await c.get(url)
            return r.json()
    except Exception as e:
        return JSONResponse({"code": -1, "message": f"上游不可达: {e}"}, status_code=502)


async def proxy_post(url: str, payload: dict):
    try:
        async with httpx.AsyncClient(timeout=8) as c:
            r = await c.post(url, json=payload)
            try:
                data = r.json()
            except Exception:
                data = {"status": "error", "message": r.text[:300]}
            return JSONResponse(data, status_code=r.status_code)
    except Exception as e:
        return JSONResponse({"status": "error", "message": f"上游不可达: {e}"}, status_code=502)


# ---------------------------------------------------------------- 仪表巡检（自建页面，数据来自 11.69）
async def _inspect_get(path: str, timeout: float = 8):
    """代理 11.69 智能仪表识别系统的只读接口"""
    try:
        async with httpx.AsyncClient(timeout=timeout) as c:
            r = await c.get(f"{UPSTREAM['inspect']}{path}")
            try:
                data = r.json()
            except Exception:
                data = {"status": "error", "message": r.text[:300]}
            return JSONResponse(data, status_code=r.status_code)
    except Exception as e:
        return JSONResponse({"status": "error", "message": f"巡检服务不可达: {e}"}, status_code=502)


@app.get("/inspect")
async def inspect_page():
    """独立的仪表巡检页面（不加载 11.69 的界面，只取它的数据）"""
    return FileResponse(BASE / "static" / "inspect.html",
                        headers={"Cache-Control": "no-cache, must-revalidate"})


@app.get("/api/inspect/status")
async def api_inspect_status():
    return await _inspect_get("/api/status")


@app.get("/api/inspect/pending_queue")
async def api_inspect_queue():
    return await _inspect_get("/api/pending_queue")


@app.get("/api/inspect/all_device_latest")
async def api_inspect_devices():
    return await _inspect_get("/api/all_device_latest", timeout=15)


@app.get("/api/inspect/latest_data")
async def api_inspect_latest():
    return await _inspect_get("/api/latest_data")


@app.get("/api/inspect/config")
async def api_inspect_config():
    return await _inspect_get("/api/config", timeout=10)


@app.get("/api/inspect/device_history")
async def api_inspect_history(device_label: str = ""):
    if not device_label:
        raise HTTPException(400, "device_label 不能为空")
    return await _inspect_get("/api/device_history?device_label=" + quote(device_label), timeout=15)


@app.get("/api/inspect/img")
async def api_inspect_img(path: str):
    """代理 11.69 的抓拍图；只允许 /captures/ 与 /uploads/ 下的文件"""
    if not (path.startswith("/captures/") or path.startswith("/uploads/")):
        raise HTTPException(400, "非法图片路径")
    try:
        async with httpx.AsyncClient(timeout=12) as c:
            r = await c.get(f"{UPSTREAM['inspect']}{path}")
        if r.status_code >= 400:
            raise HTTPException(r.status_code, "图片不存在")
        return Response(content=r.content,
                        media_type=r.headers.get("content-type", "image/jpeg"),
                        headers={"Cache-Control": "public, max-age=3600"})
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, f"巡检图片服务不可达: {e}")


def _filter_station(items, station: str, key: str = "机房"):
    """按台站过滤上游列表。station 为空时原样返回；该台站暂无数据时返回空列表。

    这是给 712 / 宁海 / 象山 预留的台站过滤接口：等这些台站的采集设备接入
    9090 后，只要数据里带 station（或 机房）字段，前端传 ?station= 即可显示。
    """
    if not station or not isinstance(items, list):
        return items
    return [x for x in items if isinstance(x, dict) and x.get(key) == station]


@app.get("/api/realtime")
async def api_realtime(station: str = ""):
    data = await proxy_get(UPSTREAM["realtime"])
    if not station or not isinstance(data, dict):
        return data
    d = data.get("data")
    if not isinstance(d, dict):
        return data
    return {**data, "data": {
        **d,
        "传感器": _filter_station(d.get("传感器"), station, "机房"),
        "电力柜": _filter_station(d.get("电力柜"), station, "机房"),
        "台站": station,
    }}


@app.get("/api/alerts")
async def api_alerts():
    return await proxy_get(UPSTREAM["alerts"])


@app.get("/api/alerts/center")
async def api_alerts_center(station: str = "", status: str = "", q: str = "",
                            start: str = "", end: str = "", limit: int = 100):
    """告警中心：本库 alerts 表（由 5001 轮询落库），支持台站/状态/关键词/日期过滤"""
    stats = alert_stats()
    return {"alerts": alert_center(station, status, q, start, end, limit),
            "total": stats["total"], "stats": stats}


@app.get("/api/alerts/detection")
async def api_detection_get():
    return await proxy_get(f"{UPSTREAM['alert_base']}/api/detection/status")


@app.post("/api/alerts/detection/{state}")
async def api_detection_set(state: str, authorization: Optional[str] = Header(default=None)):
    _require(authorization, "admin")
    if state not in ("on", "off"):
        raise HTTPException(400, "state 必须是 on 或 off")
    action = "enable" if state == "on" else "disable"
    return await proxy_post(f"{UPSTREAM['alert_base']}/api/detection/{action}", {})


@app.post("/api/alerts/delete")
async def api_alerts_delete(payload: dict, authorization: Optional[str] = Header(default=None)):
    _require(authorization, "admin")
    ids = payload.get("ids") or []
    if not isinstance(ids, list):
        ids = [ids]
    n = alert_delete(ids)
    return {"ok": True, "deleted": n, "stats": alert_stats()}


@app.post("/api/alerts/confirm")
async def api_alerts_confirm(payload: dict):
    """确认告警（145 本地状态，所有客户端共享）"""
    ids = payload.get("ids") or []
    if not isinstance(ids, list):
        ids = [ids]
    n = alert_confirm(ids)
    return {"ok": True, "confirmed": n, "stats": alert_stats()}


@app.post("/api/alerts/test")
async def api_alerts_test(payload: Optional[dict] = None,
                          authorization: Optional[str] = Header(default=None)):
    """仅在 145 本地生成一条测试告警：入库 + WebSocket 广播。

    需要管理员；不推 119、不写 105、不触发 AI 与小智，用于验证弹窗/告警中心。
    """
    _require(authorization, "admin")
    payload = payload or {}
    station = str(payload.get("station") or "宁波中波台")
    if station not in STATIONS:
        raise HTTPException(400, f"台站名必须精确匹配: {STATIONS}")
    atype = str(payload.get("type") or "测试告警")[:40]
    desc = str(payload.get("description") or
               "这是一条 145 本地测试告警，用于验证弹窗与告警中心显示，无需处理。")[:500]
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    akey = f"TEST|{station}|{atype}|报警|{desc}|{time.time_ns()}"
    try:
        with _conn() as conn:
            cur = conn.execute(
                "INSERT INTO alerts(akey,station,source,device_id,type,status,"
                "description,reason,ts,detected) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (akey, station, "145 本地测试", "", atype, "报警", desc, "", ts, ts))
            aid = cur.lastrowid
    except Exception as e:
        raise HTTPException(500, f"写入告警失败: {e}")
    rec = {"id": aid, "station": station, "source": "145 本地测试", "type": atype,
           "status": "报警", "description": desc, "reason": "", "suggestion": "",
           "ts": ts, "detected": ts, "confirmed": ""}
    for wss in list(chat.clients.values()):
        await chat.send_many(wss, {"type": "alert", "alerts": [rec]})
    return {"ok": True, "alert": rec}


@app.post("/api/alerts/suggest")
async def api_alerts_suggest(aid: int, authorization: str = Header(None)):
    """手动获取/重试某条告警的 AI 建议（需登录）"""
    _require(authorization, "chat")
    rec = alert_get(aid)
    if not rec:
        raise HTTPException(404, "告警不存在")
    sug = await get_ai_suggestion({
        "Type": rec["type"], "DeviceDescription": rec["source"],
        "Content": rec["description"], "Organization": rec["station"]})
    if not sug:
        raise HTTPException(502, "AI 服务不可达或超时")
    alert_set_suggestion(aid, sug)
    return {"ok": True, "suggestion": sug}


@app.get("/api/battery")
async def api_battery(station: str = ""):
    data = await proxy_get(UPSTREAM["battery"])
    if not station or not isinstance(data, dict):
        return data
    empty = {"batteries": [], "battery_count": 0, "total_records": 0}
    if station == "宁波中波台":
        out = {**data, "beilun_summary": empty}
        return {**out, **_battery_totals(out)}
    if station == "北仑茅洋山台站发电机电池":
        out = {**data, "summary": empty}
        return {**out, **_battery_totals(out)}
    return {"status": "no_data", "station": station, "db_connected": False,
            "summary": empty, "beilun_summary": empty,
            "total_battery_count": 0, "total_records": 0, "available": False}


def _battery_totals(data: dict) -> dict:
    s = data.get("summary") or {}
    b = data.get("beilun_summary") or {}
    return {"total_battery_count": s.get("battery_count", 0) + b.get("battery_count", 0),
            "total_records": s.get("total_records", 0) + b.get("total_records", 0)}


@app.get("/api/battery/installation")
async def api_battery_installation():
    return await proxy_get(f"{UPSTREAM['battery_base']}/api/battery/installation_date")


@app.post("/api/battery/installation")
async def api_battery_installation_save(payload: dict,
                                        authorization: Optional[str] = Header(default=None)):
    _require(authorization, "admin")
    return await proxy_post(f"{UPSTREAM['battery_base']}/api/battery/installation_date", payload)


@app.get("/api/battery/station-ip")
async def api_battery_station_ip():
    return await proxy_get(f"{UPSTREAM['battery_base']}/api/station_ip")


@app.post("/api/battery/station-ip")
async def api_battery_station_ip_save(payload: dict,
                                      authorization: Optional[str] = Header(default=None)):
    _require(authorization, "admin")
    return await proxy_post(f"{UPSTREAM['battery_base']}/api/station_ip", payload)


@app.post("/api/battery/beilun/{bid}/update")
async def api_beilun_battery_update(bid: int, payload: dict,
                                    authorization: Optional[str] = Header(default=None)):
    _require(authorization, "admin")
    return await proxy_post(
        f"{UPSTREAM['battery_base']}/api/beilun/battery/{bid}/update", payload)


@app.post("/api/battery/{bid}/update")
async def api_battery_update(bid: int, payload: dict,
                             authorization: Optional[str] = Header(default=None)):
    _require(authorization, "admin")
    return await proxy_post(f"{UPSTREAM['battery_base']}/api/battery/{bid}/update", payload)


@app.get("/api/battery/threshold")
async def api_battery_default_threshold():
    return await proxy_get(f"{UPSTREAM['battery_base']}/api/threshold")


@app.post("/api/battery/beilun/{bid}/threshold")
async def api_beilun_threshold(bid: int, payload: dict,
                               authorization: Optional[str] = Header(default=None)):
    _require(authorization, "admin")
    return await proxy_post(
        f"{UPSTREAM['battery_base']}/api/beilun/battery/{bid}/threshold", payload)


@app.post("/api/battery/{bid}/threshold")
async def api_battery_threshold(bid: int, payload: dict,
                                authorization: Optional[str] = Header(default=None)):
    _require(authorization, "admin")
    return await proxy_post(f"{UPSTREAM['battery_base']}/api/battery/{bid}/threshold", payload)


@app.get("/api/tools")
async def api_tools():
    return await proxy_get(UPSTREAM["tools"])


# ---------------------------------------------------------------- 环境监控（9090 代理）
# 所有环境接口都支持 ?station=台站名，为 712 / 宁海 / 象山 预留；不传则返回全部。
@app.get("/api/env/devices")
async def api_env_devices(station: str = ""):
    return _filter_station(await proxy_get(f"{UPSTREAM['sensor']}/api/devices"), station, "station")


@app.get("/api/env/power")
async def api_env_power(station: str = ""):
    return _filter_station(await proxy_get(f"{UPSTREAM['sensor']}/api/power_cabinets"), station, "station")


@app.get("/api/env/ac")
async def api_env_ac(station: str = ""):
    data = await proxy_get(f"{UPSTREAM['sensor']}/api/ha/ac")
    if station and isinstance(data, dict) and isinstance(data.get("acs"), dict):
        acs = {k: v for k, v in data["acs"].items()
               if isinstance(v, dict) and v.get("station") == station}
        return {**data, "acs": acs, "online": bool(acs) and bool(data.get("online")),
                "station": station}
    return data


@app.get("/api/env/ac/scripts")
async def api_env_ac_scripts():
    return await proxy_get(f"{UPSTREAM['sensor']}/api/ha/scripts")


@app.post("/api/env/ac/control")
async def api_env_ac_control(payload: dict, authorization: Optional[str] = Header(default=None)):
    _require(authorization, "admin")
    return await proxy_post(f"{UPSTREAM['sensor']}/api/v1/ac/control", payload)


@app.get("/api/env/device/{device_id}/history")
async def api_env_history(device_id: int, hours: int = 24):
    hours = max(1, min(hours, 24 * 90))
    return await proxy_get(f"{UPSTREAM['sensor']}/api/device/{device_id}/history?hours={hours}")


# ---------------------------------------------------------------- 发射机实时数据（Fszx_HZG 只读视图）
def _num(v):
    try:
        return None if v is None else float(v)
    except Exception:
        return None


def _calc_swr(power, reflected):
    """由发射功率/反射功率反算驻波比；库里 SWR 字段单位不可靠，不直接使用"""
    p, r = _num(power), _num(reflected)
    if p is None or r is None or p <= 0 or r < 0 or r >= p:
        return None
    sp, sr = math.sqrt(p), math.sqrt(r)
    d = sp - sr
    return round((sp + sr) / d, 2) if d > 0 else None


def _freq_label(freq):
    f = _num(freq)
    if f is None:
        return ""
    if f > 5000:
        return f"{f / 1000:.3f}".rstrip("0").rstrip(".") + " MHz"
    return f"{int(f)} kHz"


def _query_transmitters(station: str) -> dict:
    import pymysql
    conn = pymysql.connect(
        host=TRANSMITTER_DB["host"], port=TRANSMITTER_DB["port"],
        user=TRANSMITTER_DB["user"], password=TRANSMITTER_DB["password"],
        database=TRANSMITTER_DB["database"], charset=TRANSMITTER_DB["charset"],
        cursorclass=pymysql.cursors.DictCursor,
        connect_timeout=4, read_timeout=6, write_timeout=6,
    )
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT t.原始设备ID AS device_id, t.主备类型 AS role_code, "
                "       t.设备别名 AS alias, t.发射功率 AS nominal_kw, "
                "       f.频率 AS freq, f.频率名称 AS name, f.频率类型 AS freq_type "
                "FROM 发射机表 t "
                "LEFT JOIN 频率表 f ON f.频率编号 = t.所属频率 "
                "WHERE t.所在台站 = %s "
                "ORDER BY f.频率, t.主备类型 DESC, t.原始设备ID",
                (station,))
            rows = cur.fetchall()
            # 视图单独查再在内存合并：与发射机表联查时 MariaDB 会选极慢计划，
            # 对 875 万行的 Qz_Transmitter_log 做排序，读超时后接口 502。
            cur.execute(
                "SELECT DEVICEID, POWER, REPOWER, SWR, VOLTAGE, CURRENT, TIME "
                "FROM 发射机最新指标")
            metrics = {str(m.get("DEVICEID") or ""): m for m in cur.fetchall()}
    finally:
        conn.close()

    out, latest = [], ""
    for r in rows:
        m = metrics.get(str(r.get("device_id") or ""), {})
        power = _num(m.get("POWER"))
        reflected = _num(m.get("REPOWER"))
        nominal_kw = _num(r.get("nominal_kw"))
        tm = str(m.get("TIME") or "")
        if tm > latest:
            latest = tm
        out.append({
            "device_id": str(r.get("device_id") or ""),
            "freq": r.get("freq"),
            "freq_label": _freq_label(r.get("freq")),
            "freq_type": r.get("freq_type") or "",
            "name": r.get("name") or "",
            "alias": r.get("alias") or "",
            "role": "主机" if int(r.get("role_code") or 0) == 1 else "备机",
            "nominal_kw": nominal_kw,
            "nominal_w": (nominal_kw * 1000) if nominal_kw is not None else None,
            "power": power,
            "reflected": reflected,
            "swr": _calc_swr(power, reflected),
            "swr_raw": _num(m.get("SWR")),
            "voltage": _num(m.get("VOLTAGE")),
            "current": _num(m.get("CURRENT")),
            "time": tm,
            "online": bool(tm),
        })
    return {"station": station, "updated": latest, "source": "Fszx_HZG", "transmitters": out}


@app.get("/api/transmitter")
async def api_transmitter(station: str = ""):
    """发射机实时数据：发射功率/反射功率/驻波比/电压/电流，只读查询 Fszx_HZG。"""
    if not station:
        return {"station": "", "updated": "", "source": "Fszx_HZG", "transmitters": []}
    if station not in STATIONS:
        raise HTTPException(400, f"台站名必须精确匹配: {STATIONS}")
    try:
        return await asyncio.to_thread(_query_transmitters, station)
    except Exception as e:
        return JSONResponse({"station": station, "transmitters": [], "source": "Fszx_HZG",
                             "error": f"发射机数据源不可达: {e}"}, status_code=502)


# ---------------------------------------------------------------- 配置中心（105 代理）
@app.get("/api/config/push")
async def cfg_push_get():
    return await proxy_get(f"{UPSTREAM['alert_base']}/api/push/config")


@app.post("/api/config/push")
async def cfg_push_save(payload: dict, authorization: Optional[str] = Header(default=None)):
    _require(authorization, "admin")
    return await proxy_post(f"{UPSTREAM['alert_base']}/api/push/config", payload)


@app.get("/api/config/daily")
async def cfg_daily_get():
    return await proxy_get(f"{UPSTREAM['alert_base']}/api/daily_report/config")


@app.post("/api/config/daily")
async def cfg_daily_save(payload: dict, authorization: Optional[str] = Header(default=None)):
    _require(authorization, "admin")
    return await proxy_post(f"{UPSTREAM['alert_base']}/api/daily_report/config", payload)


@app.get("/api/config/shielding")
async def cfg_shield_get():
    return await proxy_get(f"{UPSTREAM['alert_base']}/api/shielding/settings")


@app.post("/api/config/shielding")
async def cfg_shield_save(payload: dict, authorization: Optional[str] = Header(default=None)):
    _require(authorization, "admin")
    return await proxy_post(f"{UPSTREAM['alert_base']}/api/shielding/settings", payload)


@app.get("/api/portal/tools")
async def api_portal_tools():
    return await proxy_get(f"{UPSTREAM['portal_base']}/api/tools")


@app.post("/api/tts")
async def api_tts(payload: dict):
    """转发到小智语音播报（会实际出声）。payload: {message, station?}
    转发时统一加「人工播报：」前缀，与小智原生的故障播报区分。"""
    message = payload.get("message") or payload.get("text") or payload.get("content")
    if not message:
        return JSONResponse({"code": -1, "message": "缺少 message"}, status_code=400)
    body = {"message": f"人工播报：{message}"}
    station = payload.get("station")
    if station:
        if station not in STATIONS:
            return JSONResponse({"code": -1, "message": f"台站名必须精确匹配: {STATIONS}"},
                                status_code=400)
        body["Station"] = station
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.post(UPSTREAM["tts"], json=body)
            data = r.json()
    except Exception as e:
        return JSONResponse({"code": -1, "message": f"播报服务不可达: {e}"}, status_code=502)
    if data.get("code") in (200, "200"):
        save_tts_log(station or "", message)
    return data


@app.get("/api/tts/log")
async def api_tts_log(limit: int = 10):
    """最近的人工播报记录（不含小智原生故障播报）"""
    return {"logs": recent_tts(max(1, min(limit, 50)))}


# ---------------------------------------------------------------- 小智语音（145 代理 + 对话历史）
def save_xz_chat(device_id: str, session_id: str, messages: list):
    if not isinstance(messages, list):
        return
    try:
        with _conn() as conn:
            for m in messages:
                if not isinstance(m, dict):
                    continue
                role = str(m.get("role") or "")[:20]
                text = str(m.get("text") or "").strip()
                if role not in ("user", "assistant") or not text:
                    continue
                ts = time.strftime("%Y-%m-%d %H:%M:%S")
                raw = m.get("ts")
                if isinstance(raw, (int, float)) and raw > 0:
                    ts = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(raw / 1000))
                conn.execute(
                    "INSERT INTO xz_chat(device_id,session_id,role,text,ts) VALUES(?,?,?,?,?)",
                    (device_id[:128], session_id or "", role, text[:2000], ts))
    except Exception:
        pass


def xz_chat_query(device_id: str, date: str = "", q: str = "", limit: int = 2000):
    sql = "SELECT role,text,ts FROM xz_chat WHERE device_id=?"
    args: list = [device_id]
    if date:
        sql += " AND substr(ts,1,10)=?"
        args.append(date)
    if q.strip():
        sql += " AND text LIKE ?"
        args.append(f"%{q.strip()}%")
    sql += " ORDER BY id ASC LIMIT ?"
    args.append(max(1, min(limit, 5000)))
    try:
        with _conn() as conn:
            rows = conn.execute(sql, args).fetchall()
            dates = [r[0] for r in conn.execute(
                "SELECT DISTINCT substr(ts,1,10) FROM xz_chat WHERE device_id=? "
                "ORDER BY 1 DESC", (device_id,)).fetchall()]
    except Exception:
        return [], []
    msgs = [{"role": role, "text": text, "date": ts[:10], "time": ts[11:16]}
            for role, text, ts in rows]
    return dates, msgs


def xz_filters() -> dict:
    """读取本机各浏览器的台站过滤：{device_id: [台站]}，空列表=全部台站"""
    try:
        with _conn() as conn:
            rows = conn.execute("SELECT device_id,stations FROM xz_device_station").fetchall()
    except Exception:
        return {}
    out = {}
    for device_id, raw in rows:
        try:
            out[device_id] = json.loads(raw) if raw else []
        except Exception:
            out[device_id] = []
    return out


def xz_save_filter(device_id: str, stations: list):
    with _conn() as conn:
        conn.execute(
            "INSERT INTO xz_device_station(device_id,stations,updated) VALUES(?,?,?) "
            "ON CONFLICT(device_id) DO UPDATE SET stations=excluded.stations, "
            "updated=excluded.updated",
            (device_id[:128], json.dumps(stations, ensure_ascii=False),
             time.strftime("%Y-%m-%d %H:%M:%S")))


async def xz_push_stations(device_id: str, stations: list) -> tuple[bool, str]:
    """把设备台站归属推给小智服务端，空白数组表示接收所有台站"""
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            r = await c.post(UPSTREAM["xiaozhi_station"],
                             json={"device_id": device_id, "stations": stations})
        if r.status_code == 200:
            return True, ""
        return False, f"小智服务端返回 {r.status_code}: {r.text[:200]}"
    except Exception as e:
        return False, f"小智服务端不可达: {e}"


@app.get("/xiaozhi")
async def xiaozhi_page():
    """小智语音交互页（主应用内嵌，也可直接访问）"""
    return FileResponse(BASE / "static" / "xiaozhi.html",
                        headers={"Cache-Control": "no-cache, must-revalidate"})


@app.get("/api/device/stations")
async def xz_stations_get(device_id: str = ""):
    """查询本机小智设备的台站过滤配置"""
    filters = xz_filters()
    if device_id:
        return {"status": "success", "device_id": device_id,
                "stations": filters.get(device_id, [])}
    return {"status": "success", "filters": filters}


@app.post("/api/device/stations")
async def xz_stations_save(payload: dict):
    """保存本机小智设备的台站过滤并推给小智服务端（空数组=全部台站）"""
    device_id = str(payload.get("device_id") or "").strip()
    stations = payload.get("stations")
    if not device_id:
        raise HTTPException(400, "device_id 不能为空")
    if stations is None:
        stations = []
    if not isinstance(stations, list):
        raise HTTPException(400, "stations 必须是数组")
    cleaned = []
    for s in stations:
        s = str(s).strip()
        if s and s in STATIONS and s not in cleaned:
            cleaned.append(s)
    xz_save_filter(device_id, cleaned)
    ok, err = await xz_push_stations(device_id, cleaned)
    if not ok:
        return JSONResponse({"status": "error", "message": err}, status_code=502)
    return {"status": "success",
            "message": f"已同步设备 {device_id} 的台站过滤",
            "data": {"device_id": device_id, "stations": cleaned}}


@app.post("/api/device/stations/sync")
async def xz_station_sync(payload: dict):
    """语音页连接/定时调用：读取本机已保存的勾选并转发给小智服务端

    无记录时保留小智服务端现有配置，不强制覆盖为“全部”。
    device_id 为本次 WS 连接的会话级 ID，source_device_id 为保存过滤配置的稳定 ID。
    """
    device_id = str(payload.get("device_id") or "").strip()
    source_id = str(payload.get("source_device_id") or "").strip() or device_id
    if not device_id:
        raise HTTPException(400, "device_id 不能为空")
    filters = xz_filters()
    if source_id not in filters:
        return {"status": "success",
                "message": f"设备 {source_id} 无勾选配置，保留小智服务端现有配置"}
    stations = filters[source_id]
    ok, err = await xz_push_stations(device_id, stations)
    if not ok:
        return JSONResponse({"status": "error", "message": err}, status_code=502)
    return {"status": "success",
            "message": f"已同步设备 {device_id} 的台站过滤",
            "data": {"device_id": device_id, "stations": stations}}


@app.post("/api/voice/chat")
async def xz_chat_save(payload: dict):
    save_xz_chat(str(payload.get("device_id") or ""), str(payload.get("session_id") or ""),
                 payload.get("messages") or [])
    return {"status": "success"}


@app.get("/api/voice/chat/history")
async def xz_chat_history(device_id: str = "", date: str = "", q: str = ""):
    dates, msgs = xz_chat_query(device_id, date, q)
    return {"status": "success", "dates": dates, "messages": msgs}


@app.get("/api/voice/chat/export")
async def xz_chat_export(device_id: str = "", date: str = "", q: str = ""):
    _, msgs = xz_chat_query(device_id, date, q)
    lines = ["时间,角色,内容"]
    for m in msgs:
        who = "我" if m["role"] == "user" else "小智"
        text = (m["text"] or "").replace('"', '""')
        lines.append(f'{m["date"]} {m["time"]},"{who}","{text}"')
    body = "\ufeff" + "\n".join(lines) + "\n"
    return Response(body, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="xiaozhi_chat.csv"'})


def _opus_packet_samples(data: bytes) -> int:
    """按 Opus TOC 计算一包解码后的 48kHz 样本数（兼容 20/40/60ms 等不同帧长）。"""
    if not data:
        return 2880
    toc = data[0]
    cfg = toc >> 3
    code = toc & 0x03
    if cfg <= 11:
        dur_ms = (10.0, 20.0, 40.0, 60.0)[cfg & 0x03]
    elif cfg <= 15:
        dur_ms = (10.0, 20.0)[cfg & 0x01]
    else:
        dur_ms = (2.5, 5.0, 10.0, 20.0)[cfg & 0x03]
    if code in (1, 2):
        frames = 2
    elif code == 3:
        frames = (data[1] & 0x3F) if len(data) > 1 else 1
    else:
        frames = 1
    n = int(dur_ms * frames * 48)
    return n if n > 0 else 2880


@app.websocket("/ws/xiaozhi")
async def ws_xiaozhi(ws: WebSocket, device_id: str = "", pcm: int = 0, diag: int = 0):
    """把浏览器语音终端代理到 135 的小智服务

    pcm=1 为兼容模式：浏览器传 16k/16bit 单声道 PCM，145 转 Opus 给 135；
    135 返回的 Opus 由 145 解码成 48k/16bit PCM 再回传，供没有 WebCodecs 的旧 WebView 使用。
    """
    # 前端用 device-id（连字符），FastAPI 参数名是 device_id（下划线），
    # 不做兼容会导致所有终端都退化成一个 SL:WEB，小智服务端只保留最后一条连接，
    # 告警只会播到其中一端。
    device_id = ws.query_params.get("device-id") or device_id
    await ws.accept()
    enc = dec = None
    if pcm:
        if opuslib is None:
            await ws.send_text(json.dumps({"type": "error",
                                           "message": "服务端缺少 Opus 编解码库"}))
            await ws.close()
            return
        try:
            enc = opuslib.Encoder(16000, 1, opuslib.APPLICATION_VOIP)
            try:
                enc.bitrate = 32000
            except Exception:
                pass
            dec = opuslib.Decoder(48000, 1)
        except Exception:
            await ws.send_text(json.dumps({"type": "error",
                                           "message": "服务端 Opus 初始化失败"}))
            await ws.close()
            return

    url = UPSTREAM["xiaozhi_ws"] + "?device-id=" + quote(device_id or "SL:WEB")
    try:
        async with websockets.connect(url, open_timeout=10, max_size=8 * 1024 * 1024,
                                      ping_interval=20, ping_timeout=20) as up:
            pending = bytearray()   # PCM 残帧缓冲（兼容模式）
            stats = {"in_frames": 0, "in_bytes": 0, "last_in": 0.0, "max_gap": 0.0,
                     "gaps": 0, "out_frames": 0, "dec_err": 0}

            async def client_to_up():
                while True:
                    msg = await ws.receive()
                    if msg.get("type") == "websocket.disconnect":
                        return
                    if msg.get("text") is not None:
                        await up.send(msg["text"])
                    elif msg.get("bytes") is not None:
                        b = msg["bytes"]
                        now = time.monotonic()
                        if stats["last_in"]:
                            gap = now - stats["last_in"]
                            if gap > stats["max_gap"]:
                                stats["max_gap"] = gap
                            if gap > 0.3:
                                stats["gaps"] += 1
                        stats["last_in"] = now
                        stats["in_frames"] += 1
                        stats["in_bytes"] += len(b)
                        if enc is None:
                            await up.send(b)
                            continue
                        pending.extend(b)
                        while len(pending) >= 1920:      # 960 样本 @16k = 60ms
                            chunk = bytes(pending[:1920])
                            del pending[:1920]
                            await up.send(enc.encode(chunk, 960))

            async def up_to_client():
                async for m in up:
                    if isinstance(m, (bytes, bytearray)):
                        if dec is None:
                            await ws.send_bytes(bytes(m))
                        else:
                            b = bytes(m)
                            stats["out_frames"] += 1
                            try:
                                # 按包内 TOC 的真实帧长解码，避免 20/40ms 帧被当成 60ms 处理而丢帧
                                await ws.send_bytes(dec.decode(b, _opus_packet_samples(b)))
                            except Exception as e:
                                stats["dec_err"] += 1
                                if stats["dec_err"] <= 3:
                                    print(f"[xiaozhi] opus decode failed #{stats['dec_err']}: {e}", flush=True)
                    else:
                        await ws.send_text(m)

            async def diag_loop():
                while True:
                    await asyncio.sleep(10)
                    print("[xiaozhi-diag] in=%d frames/%d KB maxGap=%.0fms gaps>300ms=%d "
                          "out=%d frames decErr=%d"
                          % (stats["in_frames"], stats["in_bytes"] // 1024,
                             stats["max_gap"] * 1000, stats["gaps"],
                             stats["out_frames"], stats["dec_err"]), flush=True)

            tasks = [asyncio.create_task(client_to_up()),
                     asyncio.create_task(up_to_client())]
            if diag:
                tasks.append(asyncio.create_task(diag_loop()))
            try:
                await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for t in tasks:
                    t.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                print("[xiaozhi] session closed: in=%d frames, maxGap=%.0fms, gaps>300ms=%d, "
                      "out=%d, decErr=%d"
                      % (stats["in_frames"], stats["max_gap"] * 1000, stats["gaps"],
                         stats["out_frames"], stats["dec_err"]), flush=True)
    except Exception as e:
        # 上游 135 不可达 / 握手失败时留痕，便于排查（正常客户端断开不会走到这里）
        print(f"[xiaozhi] upstream error: {e!r}", flush=True)
    finally:
        try:
            await ws.close()
        except Exception:
            pass


# ---------------------------------------------------------------- 账号接口
@app.post("/api/login")
async def api_login(payload: dict):
    username = (payload.get("username") or "").strip()
    password = payload.get("password") or ""
    if not username or not password:
        raise HTTPException(400, "请填写用户名和密码")
    with _conn() as conn:
        row = conn.execute(
            "SELECT u.id,u.username,u.pwd,u.salt,r.name,r.perms FROM users u "
            "LEFT JOIN roles r ON r.id=u.role_id WHERE u.username=?", (username,)).fetchone()
    if not row or _hash_pwd(password, row[3]) != row[2]:
        raise HTTPException(401, "用户名或密码错误")
    perms = json.loads(row[5] or "[]")
    token = secrets.token_urlsafe(24)
    TOKENS[token] = {"uid": row[0], "username": row[1], "role": row[4] or "",
                     "perms": perms, "ts": time.time()}
    return {"token": token,
            "user": {"id": row[0], "username": row[1], "role": row[4] or "", "perms": perms}}


@app.post("/api/logout")
async def api_logout(authorization: Optional[str] = Header(default=None)):
    info = _auth(authorization)
    if info:
        TOKENS.pop(info["token"], None)
    return {"ok": True}


@app.get("/api/me")
async def api_me(authorization: Optional[str] = Header(default=None)):
    info = _require(authorization)
    return {"user": {"id": info["uid"], "username": info["username"],
                     "role": info["role"], "perms": info["perms"]}}


@app.post("/api/password")
async def api_password(payload: dict, authorization: Optional[str] = Header(default=None)):
    info = _require(authorization)
    old, new = payload.get("old") or "", payload.get("new") or ""
    if len(new) < 6:
        raise HTTPException(400, "新密码至少 6 位")
    with _conn() as conn:
        row = conn.execute("SELECT pwd,salt FROM users WHERE id=?", (info["uid"],)).fetchone()
        if not row or _hash_pwd(old, row[1]) != row[0]:
            raise HTTPException(400, "原密码不正确")
        salt = secrets.token_hex(16)
        conn.execute("UPDATE users SET pwd=?,salt=? WHERE id=?",
                     (_hash_pwd(new, salt), salt, info["uid"]))
    return {"ok": True}


# ---------------------------------------------------------------- 角色 / 用户管理（需 admin 权限）
@app.get("/api/roles")
async def api_roles(authorization: Optional[str] = Header(default=None)):
    _require(authorization)
    return {"roles": _roles(), "perms": PERMS}


@app.delete("/api/roles/{role_id}")
async def api_role_delete(role_id: int, authorization: Optional[str] = Header(default=None)):
    _require(authorization, "admin")
    with _conn() as conn:
        row = conn.execute("SELECT builtin FROM roles WHERE id=?", (role_id,)).fetchone()
        if not row:
            raise HTTPException(404, "角色不存在")
        if row[0]:
            raise HTTPException(400, "内置角色不能删除")
        used = conn.execute("SELECT COUNT(*) FROM users WHERE role_id=?", (role_id,)).fetchone()[0]
        if used:
            raise HTTPException(400, "该角色还有用户在用")
        conn.execute("DELETE FROM roles WHERE id=?", (role_id,))
    return {"roles": _roles()}


@app.get("/api/users")
async def api_users(authorization: Optional[str] = Header(default=None)):
    _require(authorization, "admin")
    return {"users": _users(), "roles": _roles()}


@app.post("/api/users")
async def api_user_create(payload: dict, authorization: Optional[str] = Header(default=None)):
    _require(authorization, "admin")
    username = (payload.get("username") or "").strip()
    password = payload.get("password") or ""
    role_id = payload.get("role_id")
    if not username or len(password) < 6:
        raise HTTPException(400, "用户名必填，密码至少 6 位")
    with _conn() as conn:
        if not conn.execute("SELECT 1 FROM roles WHERE id=?", (role_id,)).fetchone():
            raise HTTPException(400, "角色不存在")
        salt = secrets.token_hex(16)
        try:
            conn.execute("INSERT INTO users(username,pwd,salt,role_id,created) VALUES(?,?,?,?,?)",
                         (username, _hash_pwd(password, salt), salt, role_id,
                          time.strftime("%Y-%m-%d %H:%M:%S")))
        except sqlite3.IntegrityError:
            raise HTTPException(400, "用户名已存在")
    return {"users": _users()}


@app.delete("/api/users/{user_id}")
async def api_user_delete(user_id: int, authorization: Optional[str] = Header(default=None)):
    info = _require(authorization, "admin")
    if user_id == info["uid"]:
        raise HTTPException(400, "不能删除自己")
    with _conn() as conn:
        if not conn.execute("SELECT 1 FROM users WHERE id=?", (user_id,)).fetchone():
            raise HTTPException(404, "用户不存在")
        conn.execute("DELETE FROM users WHERE id=?", (user_id,))
    return {"users": _users()}


# ---------------------------------------------------------------- 页面与启动
@app.get("/")
async def index():
    # 前端是单文件、无构建，禁止缓存，避免用户看到旧版本
    return FileResponse(BASE / "static" / "index.html",
                        headers={"Cache-Control": "no-cache, must-revalidate"})


@app.get("/twin")
async def twin():
    """Three.js 数字孪生可视化平台"""
    return FileResponse(BASE / "static" / "twin.html",
                        headers={"Cache-Control": "no-cache, must-revalidate"})


@app.get("/api/stations")
async def api_stations():
    return {"stations": STATIONS, "voice_online": voice.online(),
            "chat_online": list(chat.clients)}


@app.get("/api/calls")
async def api_calls(limit: int = 50):
    """最近的通话记录（来自 SQLite）"""
    return {"calls": recent_calls(max(1, min(limit, 500)))}


@app.get("/api/history")
async def api_history(room: str = "广播", limit: int = 100):
    """指定会话的历史消息（来自 SQLite）"""
    return {"room": room, "messages": room_history(room, max(1, min(limit, 500)))}


@app.get("/api/history/search")
async def api_history_search(q: str = "", room: str = "", start: str = "",
                             end: str = "", limit: int = 200,
                             authorization: Optional[str] = Header(default=None)):
    """聊天记录查询（需 admin）：关键词 / 台站或广播 / 起止日期，按时间倒序"""
    _require(authorization, "admin")
    limit = max(1, min(limit, 500))
    sql = "SELECT id,ts,sender,target,text FROM messages WHERE 1=1"
    params: list = []
    if q.strip():
        sql += " AND text LIKE ?"
        params.append(f"%{q.strip()}%")
    if room == "广播":
        sql += " AND target='广播'"
    elif room:
        sql += " AND (sender=? OR target=?)"
        params += [room, room]
    if start:
        sql += " AND ts >= ?"
        params.append(f"{start} 00:00:00")
    if end:
        sql += " AND ts <= ?"
        params.append(f"{end} 23:59:59")
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(limit)
    try:
        with _conn() as conn:
            rows = conn.execute(sql, params).fetchall()
    except Exception:
        rows = []
    msgs = [{"id": i, "time": ts, "from": s, "to": t, "text": x}
            for i, ts, s, t, x in rows]
    return {"messages": msgs, "count": len(msgs)}


app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")


@app.on_event("startup")
async def _start_alert_watcher():
    import asyncio
    asyncio.create_task(alert_watcher())


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=PORT)
