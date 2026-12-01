# -*- coding: utf-8 -*-
"""抓取三个板块指数日线，写入 ./data/{AI,BIO,AERO}.json

指数：人工智能 930713（东方财富，新浪无此指数）、生物医药 399441（新浪）、中证军工 399967（新浪）。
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
    ("AI",   "人工智能", "930713"),     # 中证指数官网，指数点位
    ("BIO",  "生物医药", "sz399441"),
    ("AERO", "中证军工", "sz399967"),
]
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
        rows.append(dict(date=dt, open=float(x["open"]), high=float(x["high"]),
                         low=float(x["low"]), close=float(x["close"]),
                         volume=float(x.get("tradingVol") or 0)))
    rows.sort(key=lambda x: x["date"])
    if AS_OF:
        rows = [r for r in rows if r["date"] <= AS_OF]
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
            if sym == "AI":
                try:
                    # 中证官网稳定（T+1 发布），机房 IP 可直连；东财当天即有数据但
                    # 对机房 IP 反爬（curl 52），仅作官网不通时的兜底。
                    rows = kline_csindex(code)
                except Exception:
                    rows = kline_eastmoney("2." + code)   # 官网不通时回退东财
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
