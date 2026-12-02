# -*- coding: utf-8 -*-
"""抓取四个板块指数日线，写入 ./data/{AI,BIO,NE,ROBOT}.json

四个板块指数均走中证官网：人工智能 930713、中证生科 930743、中证新能源 399808、
中证机器人 H30590（历史 T+1 + 当日实时行情合并，稳定且当天更新）。
可用 STK_AS_OF=YYYY-MM-DD 统一截止日，保证与其他报告同一快照。
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/122 Safari/537.36")

JOBS = [
    ("AI",    "人工智能", "930713"),    # 中证官网：历史 T+1 + 当日实时
    ("BIO",   "生物科技", "930743"),    # 中证生科，中证官网实时
    ("NE",    "新能源",   "399808"),    # 中证新能源指数，中证官网
    ("ROBOT", "机器人",   "H30590"),    # 中证机器人指数，中证官网
]
# 走中证官网实时接口（历史 T+1 + 当日行情合并）的代码
CSINDEX_CODES = {"930713", "930743", "399808", "H30590"}
AS_OF = os.environ.get("STK_AS_OF", "")


def kline_eastmoney(secid, n=1023):
    """东方财富中证指数日线。klines 字段: 日期,开盘,收盘,最高,最低,成交量。

    主站在部分网络环境下会直接断连（curl 52），因此按顺序尝试多个节点；
    全部失败时 main() 会沿用 data/AI.json 本地快照。"""
    last = None
    for host in ("https://82.push2his.eastmoney.com",
                 "https://push2his.eastmoney.com",
                 "https://push2.eastmoney.com"):
        url = (f"{host}/api/qt/stock/kline/get"
               f"?secid={secid}&fields1=f1,f2,f3&fields2=f51,f52,f53,f54,f55,f56"
               f"&klt=101&fqt=1&beg=20200101&end=20500101&lmt={n}")
        try:
            r = subprocess.run(["curl", "-sS", "--max-time", "45", "-A", UA,
                                "-H", "Referer: https://quote.eastmoney.com/", url],
                               capture_output=True, text=True)
            if r.returncode != 0:
                raise RuntimeError(r.stderr.strip()[:120])
            d = json.loads(r.stdout)
            if not d.get("data") or not d["data"].get("klines"):
                raise RuntimeError("东方财富返回空数据")
            rows = []
            for line in d["data"]["klines"]:
                dt, o, c, h, l, v = line.split(",")
                rows.append(dict(date=dt, open=float(o), high=float(h), low=float(l),
                                 close=float(c), volume=float(v)))
            rows.sort(key=lambda x: x["date"])
            if AS_OF:
                rows = [r for r in rows if r["date"] <= AS_OF]
            return rows
        except Exception as e:          # 换下一个节点
            last = e
    raise RuntimeError(str(last)[:120])


def kline_csindex(code, n=3000):
    """中证指数官网日线（930713 等中证系列，最稳）。字段 tradeDate/open/high/low/close/tradingVol。"""
    url = ("https://www.csindex.com.cn/csindex-home/perf/index-perf"
           f"?indexCode={code}&startDate=20200101&endDate=20501231")
    r = subprocess.run(["curl", "-sS", "--max-time", "60", "-A", UA,
                        "-H", "Referer: https://www.csindex.com.cn/", url],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip()[:120])
    d = json.loads(r.stdout)
    arr = d.get("data") or []
    if not arr:
        raise RuntimeError("中证官网返回空数据")
    rows = []
    for x in arr:
        dt = str(x["tradeDate"])
        if len(dt) == 8:
            dt = f"{dt[:4]}-{dt[4:6]}-{dt[6:8]}"
        close = float(x["close"])
        # 部分老指数（如 H30590 机器人）历史段 open/high/low 为 null，用收盘价合成 OHLC
        op = float(x["open"]) if x.get("open") is not None else close
        hi = float(x["high"]) if x.get("high") is not None else close
        lo = float(x["low"]) if x.get("low") is not None else close
        rows.append(dict(date=dt, open=op, high=hi, low=lo, close=close,
                         volume=float(x.get("tradingVol") or 0)))
    rows.sort(key=lambda x: x["date"])
    if AS_OF:
        rows = [r for r in rows if r["date"] <= AS_OF]
    return rows[-n:]


def kline_csindex_realtime(code, n=3000):
    """中证指数官网「当日实时行情 + T+1 历史日线」合并，稳定且当天更新。

    历史段走 /perf/index-perf（T+1，机房 IP 稳定直连）；当日段走
    /perf/index-perf-oneday（当天 15:00 收盘后即为终值，同域名同样稳定）。
    用当日段的完整 OHLC 覆盖/追加历史末条，规避历史接口晚一天的问题。
    """
    rows = kline_csindex(code, n)          # T+1 历史段
    url = ("https://www.csindex.com.cn/csindex-home/perf/index-perf-oneday"
           f"?indexCode={code}")
    r = subprocess.run(["curl", "-sS", "--max-time", "60", "-A", UA,
                        "-H", "Referer: https://www.csindex.com.cn/", url],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip()[:120])
    d = json.loads(r.stdout)
    data = d.get("data") or {}
    h = data.get("intraDayHeader") or {}
    dt = str(h.get("tradeDate") or "")
    if len(dt) == 8:
        dt = f"{dt[:4]}-{dt[4:6]}-{dt[6:8]}"
    if not dt or "current" not in h:
        return rows                         # 当日无数据则沿用历史段
    lst = data.get("intraDayPerfList") or []
    highs = [float(x["high"]) for x in lst if float(x.get("high") or 0) > 0]
    lows = [float(x["low"]) for x in lst if float(x.get("low") or 0) > 0]
    hi = max(highs) if highs else float(h["openToday"])
    lo = min(lows) if lows else float(h["current"])
    today = dict(date=dt, open=float(h["openToday"]), high=hi, low=lo,
                 close=float(h["current"]), volume=float(h.get("tradingVol") or 0))
    rows = [x for x in rows if x["date"] != dt]   # 去重：当日以实时接口为准
    rows.append(today)
    rows.sort(key=lambda x: x["date"])
    if AS_OF:
        rows = [x for x in rows if x["date"] <= AS_OF]
    return rows[-n:]


def kline(sym, n=1023):
    url = ("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
           f"CN_MarketData.getKLineData?symbol={sym}&scale=240&ma=no&datalen={n}")
    r = subprocess.run(["curl", "-sS", "--max-time", "60", "-A", UA,
                        "-H", "Referer: https://finance.sina.com.cn/", url],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip()[:120])
    arr = json.loads(r.stdout)
    rows = [dict(date=x["day"], open=float(x["open"]), high=float(x["high"]),
                 low=float(x["low"]), close=float(x["close"]),
                 volume=float(x.get("volume") or 0)) for x in arr]
    rows.sort(key=lambda x: x["date"])
    if AS_OF:
        rows = [r for r in rows if r["date"] <= AS_OF]
    return rows


def main():
    os.makedirs(DATA, exist_ok=True)
    bad = []
    for sym, name, code in JOBS:
        path = os.path.join(DATA, f"{sym}.json")
        try:
            if code in CSINDEX_CODES:
                # 中证官网同域名：历史 T+1 + 当日实时行情合并，稳定且当天更新
                rows = kline_csindex_realtime(code)
            elif code.startswith("2."):
                rows = kline_eastmoney(code)
            else:
                rows = kline(code)
            if not rows:
                raise RuntimeError("空数据")
            json.dump(rows, open(path, "w", encoding="utf-8"), ensure_ascii=False)
            print(f"{sym:<6}{name:<8}{code:<10}{len(rows):>6} 条  "
                  f"{rows[0]['date']} ~ {rows[-1]['date']}  最新 {rows[-1]['close']:.2f}")
        except Exception as e:
            old = ""
            if os.path.exists(path):
                try:
                    o = json.load(open(path, encoding="utf-8"))
                    old = f" 沿用本地 {o[-1]['date']}"
                except Exception:
                    pass
            bad.append(sym)
            print(f"{sym:<6}{name:<8}{code:<10} 失败：{e}{old}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
