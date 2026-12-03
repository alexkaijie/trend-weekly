# -*- coding: utf-8 -*-
"""抓取三只 A 股个股日线（新浪不复权 + 前复权因子），写入 ./data/*.json

个股必须复权：现金分红会在除权日制造假跳空，10%/5% 的摆动体系会把
这种缺口读成一次真实的下跌。新浪的 qfq.js 给出按段累计的复权因子，
前复权价 = 原始价 / 因子（最新一段因子为 1.0，现价不变）。
"""
import json
import os
import re
import subprocess
import sys

import livek

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/122 Safari/537.36")


def curl(url, ref="https://finance.sina.com.cn/"):
    r = subprocess.run(
        ["curl", "-sS", "--max-time", "60", "-A", UA, "-H", "Referer: " + ref, url],
        capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip()[:120])
    return r.stdout


def kline(sym, n=1200):
    url = ("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
           f"CN_MarketData.getKLineData?symbol={sym}&scale=240&ma=no&datalen={n}")
    arr = json.loads(curl(url))
    return [dict(date=x["day"], open=float(x["open"]), high=float(x["high"]),
                 low=float(x["low"]), close=float(x["close"]),
                 volume=float(x.get("volume") or 0)) for x in arr]


def factors(sym):
    """[(起始日, 因子)]，按日期升序；因子为累计值，最新一段为 1.0"""
    txt = curl(f"https://finance.sina.com.cn/realstock/company/{sym}/qfq.js")
    m = re.search(r"=\s*(\{.*\})", txt, re.S)
    if not m:
        raise RuntimeError("复权因子格式异常")
    arr = json.loads(m.group(1))["data"]
    out = sorted(((x["d"], float(x["f"])) for x in arr), key=lambda x: x[0])
    return out


def adjust(rows, fac):
    if not fac:
        return rows
    out = []
    for r in rows:
        f = fac[0][1]
        for d, v in fac:
            if d <= r["date"]:
                f = v
            else:
                break
        out.append(dict(r, open=round(r["open"] / f, 3), high=round(r["high"] / f, 3),
                        low=round(r["low"] / f, 3), close=round(r["close"] / f, 3),
                        raw_close=r["close"], factor=f))
    return out


JOBS = [
    ("ZJKY",    "紫金矿业", "sh601899"),
    ("XY",      "兴业银锡", "sz000426"),
    ("CATL",    "宁德时代", "sz300750"),
    ("SUNGROW", "阳光电源", "sz300274"),
    ("SMIC",    "中芯国际", "sh688981"),
    ("CAMBR",   "寒武纪",   "sh688256"),
    ("HRY",     "恒瑞医药", "sh600276"),
    ("UNITREE", "宇树科技", "sh688836"),
]


AS_OF = os.environ.get("STK_AS_OF", "")   # 可选：统一截止日 YYYY-MM-DD，保证四只同一交易日


def main():
    os.makedirs(DATA, exist_ok=True)
    for sym, name, code in JOBS:
        try:
            raw = kline(code)                      # 交易所原始价（不复权）
            raw.sort(key=lambda x: x["date"])
            # 当日补全：历史日 K 还没出今天那根时，用新浪实时接口补一根（不复权，与 raw 同口径）
            try:
                raw, _ = livek.merge(raw, livek.sina_a(code))
            except Exception:
                pass
            if AS_OF:
                raw = [r for r in raw if r["date"] <= AS_OF]
            raw_out = [dict(date=r["date"], open=r["open"], high=r["high"],
                            low=r["low"], close=r["close"], volume=r["volume"])
                       for r in raw]
            json.dump(raw_out, open(os.path.join(DATA, f"{sym}.raw.json"), "w", encoding="utf-8"),
                      ensure_ascii=False)
            rows = adjust(raw_out, factors(code))  # 前复权版（备查）
            json.dump(rows, open(os.path.join(DATA, f"{sym}.json"), "w", encoding="utf-8"),
                      ensure_ascii=False)
            n_div = sum(1 for r in rows if r["factor"] != 1.0)
            print(f"{sym:<7}{name:<8}{code:<10}{len(rows):>6} 条  "
                  f"{rows[0]['date']} ~ {rows[-1]['date']}  最新 {rows[-1]['close']:.2f}"
                  f"  （复权段 {len(set(r['factor'] for r in rows))} / {n_div} 天）")
        except Exception as e:
            print(f"{sym:<7}{name:<8}{code:<10} 失败：{e}")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
