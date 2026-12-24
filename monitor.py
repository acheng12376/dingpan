#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
盯盘 · GitHub Actions 版
每次由 GitHub Actions 定时触发，读仓库里的 orders.json（状态存这里），
按节点判断并推送到 SafeW 群。状态写回 orders.json 由 workflow 自动 commit。
换点位：直接改仓库里的 orders.json 即可。
"""
import os
import json
import time
import requests
from datetime import datetime, timezone, timedelta

BASE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(BASE, "orders.json")

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
API_BASE = "https://api.safew.bot/bot"
CHATS = {"test": 10000932930, "mute": 10000846411}
# 微信同步（PushPlus 群组）：SafeW 两群照常发，另同步一份到微信群组
PUSHPLUS_TOKEN = os.environ.get("PUSHPLUS_TOKEN", "d1c6ad6463af4f00a40f2d73d677460a")
PUSHPLUS_TOPIC = os.environ.get("PUSHPLUS_TOPIC", "dingpan2026a")
PUSHPLUS_API = "https://www.pushplus.plus/send"
GATE_TICKER = "https://api.gateio.ws/api/v4/futures/usdt/tickers"
GATE_KLINE = "https://api.gateio.ws/api/v4/futures/usdt/candlesticks"
NO_EMOJI = {1: "1️⃣", 2: "2️⃣", 3: "3️⃣", 4: "4️⃣", 5: "5️⃣", 6: "6️⃣", 7: "7️⃣", 8: "8️⃣"}

INITIAL_ORDERS = [
    {"name": "ETH空", "code": "E1", "symbol": "ETH_USDT", "side": "short", "entry": 1483, "stop": 1498, "tp": [1465, 1458], "alert_no": 1, "chats": ["test", "mute"], "notify_entry": True, "pre_offset": 2, "tp_pre_offset": 4, "sent": {"pre5": False, "pre2": False, "entry": False, "tp_pre": False, "exit": False}},
    {"name": "ETH多", "code": "E2", "symbol": "ETH_USDT", "side": "long", "entry": 1388, "stop": 1373, "tp": [1406, 1413], "alert_no": 2, "chats": ["test", "mute"], "notify_entry": True, "pre_offset": 2, "tp_pre_offset": 4, "sent": {"pre5": False, "pre2": False, "entry": False, "tp_pre": False, "exit": False}},
    {"name": "BTC空", "code": "B1", "symbol": "BTC_USDT", "side": "short", "entry": 47957, "stop": 48407, "tp": [47457, 47157], "alert_no": 5, "chats": ["test", "mute"], "notify_entry": True, "pre_offset": 50, "tp_pre_offset": 100, "tp_pre_style": "point", "sent": {"pre5": False, "pre2": False, "entry": False, "tp_pre": False, "exit": False}},
    {"name": "BTC多", "code": "B2", "symbol": "BTC_USDT", "side": "long", "entry": 44880, "stop": 44430, "tp": [45380, 45680], "alert_no": 6, "chats": ["test", "mute"], "notify_entry": True, "pre_offset": 50, "tp_pre_offset": 100, "tp_pre_style": "point", "sent": {"pre5": False, "pre2": False, "entry": False, "tp_pre": False, "exit": False}},
]


def now_cn():
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")


def load_orders():
    if os.path.exists(STATE):
        with open(STATE, encoding="utf-8") as f:
            return json.load(f), False
    return json.loads(json.dumps(INITIAL_ORDERS)), True


def save_orders(orders):
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(orders, f, ensure_ascii=False, indent=2)


def fetch(symbol="ETH_USDT"):
    """返回 (last, klines)。klines=[(t秒, high, low), ...]，按时间升序。"""
    last = None
    klines = []
    try:
        r = requests.get(GATE_TICKER, params={"contract": symbol}, timeout=10)
        r.raise_for_status()
        last = float(r.json()[0]["last"])
    except Exception as e:
        print("ticker失败:", e)
    try:
        # 近 3 根 1 分钟 K 线，带时间戳。进场提醒用其 high/low 兜底插针；
        # 出局判断则只取「进场时刻之后」的 K 线，排除进场前的老价位。
        r2 = requests.get(GATE_KLINE, params={"contract": symbol, "interval": "1m", "limit": 3}, timeout=10)
        r2.raise_for_status()
        for k in r2.json():
            klines.append((int(k["t"]), float(k["h"]), float(k["l"])))
    except Exception as e:
        print("kline失败:", e)
    return last, klines


def send(target, text):
    chat_id = CHATS.get(target, target)
    try:
        chat_id = int(chat_id)
    except (ValueError, TypeError):
        return False
    try:
        r = requests.post(API_BASE + BOT_TOKEN + "/sendMessage",
                          json={"chat_id": chat_id, "text": text}, timeout=20)
        return bool(r.json().get("ok"))
    except Exception as e:
        print("发送异常:", e)
        return False


def send_wechat(text):
    """同步一份到 PushPlus 微信群组，失败不影响 SafeW 主通道。"""
    if not PUSHPLUS_TOKEN or not PUSHPLUS_TOPIC:
        return False
    try:
        title = text.splitlines()[0] if text else "盯盘提醒"
        r = requests.post(PUSHPLUS_API, json={
            "token": PUSHPLUS_TOKEN,
            "title": title,
            "content": text,
            "template": "txt",
            "channel": "wechat",
            "topic": PUSHPLUS_TOPIC,
        }, timeout=20)
        data = r.json()
        if data.get("code") != 200:
            print("微信同步失败:", data)
            return False
        return True
    except Exception as e:
        print("微信同步异常:", e)
        return False


def send_order(o, text):
    # 到期提醒：微信群组 + SafeW 测试群/禁言群同时发（逐条发，避免短路漏发）
    results = [send_wechat(text)]
    for chat in ("test", "mute"):
        results.append(send(chat, text))
    return any(results)


def fmt(v):
    f = float(v)
    return str(int(f)) if f == int(f) else ("%f" % f).rstrip("0").rstrip(".")


def build_msg(o, key, price):
    entry = o["entry"]
    sym = (o.get("symbol", "ETH_USDT")).split("_")[0]
    no = NO_EMOJI.get(o.get("alert_no"), "")
    if key == "pre5":
        diff = abs(price - entry)
        near = "2" if sym == "ETH" else "50"
        direction = "买空" if o.get("side") == "short" else "买多"
        title = ("单%s  %s 现价%s快到进场点%s" % (no, direction, fmt(price), fmt(entry))) if no else ("%s 现价%s快到进场点%s" % (direction, fmt(price), fmt(entry)))
        return "%s\n差%.0f点（附近%s可以分批买进）激进可提前买入" % (title, diff, near)
    if key == "exit_tp":
        title = ("单%s  到达目标位置附近" % no) if no else "到达目标位置附近"
        return "%s\n%s ｜分批出局 （尾仓自行把控）" % (title, sym)
    if key == "exit_sl":
        return ("单%s  已止损" % no) if no else "已止损"
    return ""


def process(o, last, low, high, klines):
    side = o["side"]
    entry = o["entry"]
    stop = o["stop"]
    tps = o["tp"]
    sent = o["sent"]
    msgs = []

    pre_off = o.get("pre_offset", 5)
    probe_entry = high if side == "short" else low
    near5 = (probe_entry >= entry - pre_off) if side == "short" else (probe_entry <= entry + pre_off)
    # 每单最多两条：进场 pre5 + 出局（exit_tp / exit_sl）
    alert_count = (1 if sent.get("pre5") else 0) + (1 if sent.get("exit") else 0)
    if alert_count < 2 and not sent["pre5"] and not sent["exit"] and near5 and o.get("notify_entry", True):
        msgs.append(("pre5", probe_entry))

    entered_hit = (probe_entry >= entry - 2) if side == "short" else (probe_entry <= entry + 2)
    if entered_hit and not sent["entry"]:
        if (alert_count < 2 and o.get("notify_entry", True) and not sent["pre5"]
                and not sent["exit"] and "pre5" not in [m[0] for m in msgs]):
            msgs.append(("pre5", probe_entry))
        msgs.append(("_entry_silent", last))

    entered = sent["entry"] or sent["pre5"]
    if not entered and not o.get("notify_entry", True):
        confirm = o.get("entry_confirm_offset", 2)
        line_hit = (high >= entry - confirm) if side == "short" else (low <= entry + confirm)
        if line_hit:
            entered = True
            sent["entry"] = True

    # 【关键修复】出局判断只认「真正进场之后」新产生的价位，绝不用进场前 2-3 分钟
    # K 线窗口里的老极值。否则像 ETH空：进场前老低点 1459 会被当成进场后的价位，
    # 一进场就误判止盈。
    # - armed 那一刻：cum 起点用实时价 last（≈进场价），不用窗口 high/low；
    # - 记录进场时刻 entry_ts（最新一根 K 线的秒级时间戳）；
    # - 之后每轮：只累计时间戳 >= entry_ts 的 K 线极值（进场所在分钟及之后），
    #   进场前的老 K 线一律排除。
    if entered and not o.get("cum_armed"):
        o["cum_high"] = last
        o["cum_low"] = last
        o["entry_ts"] = max((k[0] for k in klines), default=int(time.time()))
        o["cum_armed"] = True
    elif entered:
        ets = o.get("entry_ts", 0)
        fresh = [k for k in klines if k[0] >= ets]
        if fresh:
            o["cum_high"] = max(o.get("cum_high", last), max(k[1] for k in fresh))
            o["cum_low"] = min(o.get("cum_low", last), min(k[2] for k in fresh))

    probe_stop = (o.get("cum_low", last) if side == "long" else o.get("cum_high", last))
    probe_tp = (o.get("cum_high", last) if side == "long" else o.get("cum_low", last))

    tp_hit = any(probe_tp >= t if side == "long" else probe_tp <= t for t in tps)
    sl_hit = (probe_stop <= stop) if side == "long" else (probe_stop >= stop)

    if entered and not sent["exit"] and (tp_hit or sl_hit):
        key = "exit_sl" if sl_hit else "exit_tp"
        exit_price = probe_stop if sl_hit else probe_tp
        sent["exit"] = True
        o["closed"] = {"at": now_cn(), "price": exit_price,
                       "result": "止损" if sl_hit else "止盈", "reason": key}
        # 出局也发一条提醒（止盈/止损），与进场提醒合计每单最多两条
        msgs.append((key, exit_price))
    return msgs


def main():
    orders, is_new = load_orders()
    changed = is_new
    fired = []
    for o in orders:
        if o.get("closed"):
            continue
        symbol = o.get("symbol", "ETH_USDT")
        last, klines = fetch(symbol)
        if last is None:
            continue
        low = min(k[2] for k in klines) if klines else last
        high = max(k[1] for k in klines) if klines else last
        before = (o.get("cum_high"), o.get("cum_low"))
        msgs = process(o, last, low, high, klines)
        if before != (o.get("cum_high"), o.get("cum_low")):
            changed = True
        for k, p in msgs:
            if k == "_entry_silent":
                o["sent"]["entry"] = True
                changed = True
                continue
            ok = send_order(o, build_msg(o, k, p))
            if ok:
                o["sent"][k] = True
                changed = True
                fired.append("%s/%s" % (o["code"], k))
        o["last_price"] = last
    if changed:
        save_orders(orders)
    print(now_cn(), "触发:", fired or "无", "变更:", changed)


if __name__ == "__main__":
    main()
