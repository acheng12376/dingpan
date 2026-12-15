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
import requests
from datetime import datetime, timezone, timedelta

BASE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(BASE, "orders.json")

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
API_BASE = "https://api.safew.bot/bot"
CHATS = {"test": 10000932930, "mute": 10000846411}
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
    last = low = high = None
    try:
        r = requests.get(GATE_TICKER, params={"contract": symbol}, timeout=10)
        r.raise_for_status()
        last = float(r.json()[0]["last"])
    except Exception as e:
        print("ticker失败:", e)
    try:
        # 取近 3 根 1 分钟 K 线（约 2-3 分钟窗口）：价格在点位附近前后差 1-2 分钟的波动也能捕捉，播报不必卡准某一分钟
        r2 = requests.get(GATE_KLINE, params={"contract": symbol, "interval": "1m", "limit": 3}, timeout=10)
        r2.raise_for_status()
        ks = r2.json()
        if ks:
            low = min(float(k["l"]) for k in ks)
            high = max(float(k["h"]) for k in ks)
    except Exception as e:
        print("kline失败:", e)
    if last is None and (low is not None or high is not None):
        last = low or high
    return last, low, high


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


def send_order(o, text):
    targets = o.get("chats") or ["test"]
    return any(send(t, text) for t in targets)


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
        title = ("单%s  现价%s快到进场点位" % (no, fmt(price))) if no else ("现价%s快到进场点位" % fmt(price))
        return "%s\n差%.0f点（附近%s可以分批买进）激进可提前买入" % (title, diff, near)
    if key == "tp_pre":
        title = ("单%s  快到目标位置" % no) if no else "快到目标位置"
        if o.get("tp_pre_style") == "point":
            return "%s\n%s %s｜快到目标位置（大家注意分批出局）" % (title, sym, fmt(price))
        return "%s\n%s %s｜快到目标位置（大家注意分批出局）\n\n本单不再提醒" % (title, sym, fmt(price))
    return ""


def process(o, last, low, high):
    side = o["side"]
    entry = o["entry"]
    stop = o["stop"]
    tps = o["tp"]
    pre_offset_tp = o.get("tp_pre_offset", 4)
    tp_pres = [t - pre_offset_tp if side == "long" else t + pre_offset_tp for t in tps]
    sent = o["sent"]
    msgs = []

    # 跨轮累计极值：记住自本单跟踪以来见过的最高/最低价，
    # 避免插针那根 K 线滚出最近几根窗口后漏判止损/止盈
    prev_ch, prev_cl = o.get("cum_high"), o.get("cum_low")
    o["cum_high"] = max(prev_ch, high) if prev_ch is not None else high
    o["cum_low"] = min(prev_cl, low) if prev_cl is not None else low

    probe_stop = o["cum_low"] if side == "long" else o["cum_high"]
    probe_tp = o["cum_high"] if side == "long" else o["cum_low"]

    pre_off = o.get("pre_offset", 5)
    probe_entry = high if side == "short" else low
    near5 = (probe_entry >= entry - pre_off) if side == "short" else (probe_entry <= entry + pre_off)
    alert_count = (1 if sent.get("pre5") else 0) + (1 if sent.get("tp_pre") else 0)
    if alert_count < 2 and not sent["pre5"] and not sent["tp_pre"] and near5 and o.get("notify_entry", True):
        msgs.append(("pre5", probe_entry))

    entered_hit = (probe_entry >= entry - 2) if side == "short" else (probe_entry <= entry + 2)
    if entered_hit and not sent["entry"]:
        if (alert_count < 2 and o.get("notify_entry", True) and not sent["pre5"]
                and "pre5" not in [m[0] for m in msgs]):
            msgs.append(("pre5", probe_entry))
        msgs.append(("_entry_silent", last))

    entered = sent["entry"] or sent["pre5"]
    if not entered and not o.get("notify_entry", True):
        confirm = o.get("entry_confirm_offset", 2)
        line_hit = (high >= entry - confirm) if side == "short" else (low <= entry + confirm)
        if line_hit:
            entered = True
            sent["entry"] = True

    tp_hit = any(probe_tp >= t if side == "long" else probe_tp <= t for t in tps)
    sl_hit = (probe_stop <= stop) if side == "long" else (probe_stop >= stop)

    if entered and not sent["tp_pre"] and alert_count < 2 and any(probe_tp >= p if side == "long" else probe_tp <= p for p in tp_pres):
        msgs.append(("tp_pre", last))

    if entered and not sent["exit"] and (tp_hit or sl_hit):
        key = "exit_sl" if sl_hit else "exit_tp"
        exit_price = probe_stop if sl_hit else probe_tp
        sent["exit"] = True
        o["closed"] = {"at": now_cn(), "price": exit_price,
                       "result": "止损" if sl_hit else "止盈", "reason": key + "_silent"}
    return msgs


def main():
    orders, is_new = load_orders()
    changed = is_new
    fired = []
    for o in orders:
        if o.get("closed"):
            continue
        symbol = o.get("symbol", "ETH_USDT")
        last, low, high = fetch(symbol)
        if last is None:
            continue
        low = low if low is not None else last
        high = high if high is not None else last
        before = (o.get("cum_high"), o.get("cum_low"))
        msgs = process(o, last, low, high)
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
