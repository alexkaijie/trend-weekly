# -*- coding: utf-8 -*-
"""统一抓取六个品种的日线数据，写入 ./data/*.json

指数：上证（新浪）、恒生科技 / 标普500（腾讯）
商品：WTI 原油 / 白银 / 黄金（新浪全球期货）

任一品种抓取失败时保留本地旧文件，不中断整体流程。
"""
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import livek

ET = ZoneInfo("America/New_York")

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/122 Safari/537.36")


def curl(url, ref):
    r = subprocess.run(
        ["curl", "-sS", "--max-time", "60", "-A", UA, "-H", "Referer: " + ref, url],
        capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip()[:120])
    return r.stdout


def sina_cn(sym, n=1023):
    """A 股指数日线"""
    url = ("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
           f"CN_MarketData.getKLineData?symbol={sym}&scale=240&ma=no&datalen={n}")
    arr = json.loads(curl(url, "https://finance.sina.com.cn/"))
    return [dict(date=x["day"], open=float(x["open"]), high=float(x["high"]),
                 low=float(x["low"]), close=float(x["close"]),
                 volume=float(x.get("volume") or 0)) for x in arr]


def tencent(code, n=900):
    """港股 / 美股指数日线"""
    kind = "hkfqkline" if code.startswith("hk") else "usfqkline"
    url = f"https://web.ifzq.gtimg.cn/appstock/app/{kind}/get?param={code},day,,,{n},qfq"
    js = json.loads(curl(url, "https://gu.qq.com/"))
    rows = js["data"][code].get("qfqday") or js["data"][code].get("day")
    out = []
    for x in rows:
        out.append(dict(date=x[0], open=float(x[1]), close=float(x[2]),
                        high=float(x[3]), low=float(x[4]),
                        volume=float(x[5]) if len(x) > 5 else 0))
    return out


def sina_global(sym):
    """新浪全球期货日线，返回 jsonp 包裹的数组。
    商品 24 小时电子盘，接口在美东交易日尚未收盘时就会给出当日那根「盘中价」，
    其值随行情不停变动，不能当作「截至最新收盘」的定稿 K 线。
    这里按美东时间判定：若最新一根的日期对应交易日还没到 16:00（收盘/结算时刻），
    则剔除该盘中根，回退到上一根完整收盘日。这样任何时段抓取都不会写入未收盘价。
    """
    url = ("https://stock2.finance.sina.com.cn/futures/api/jsonp.php/"
           f"var%20_{sym}=/GlobalFuturesService.getGlobalFuturesDailyKLine?symbol={sym}")
    txt = curl(url, "https://finance.sina.com.cn/")
    m = re.search(r"\((\[.*\])\)", txt, re.S)
    if not m:
        raise RuntimeError("返回格式异常")
    rows = json.loads(m.group(1))
    # 字段全部转成数值，保持与旧文件一致的可读结构
    out = []
    for x in rows:
        out.append(dict(date=x["date"], open=x["open"], high=x["high"], low=x["low"],
                        close=x["close"], volume=x.get("volume", "0"),
                        position=x.get("position", "0"), s=x.get("s", "0.000"),
                        settlement=x.get("settlement", "0")))
    # 未收盘剔除：最新一根日期若为美东「今天」且尚未到 16:00，视为盘中价剔除
    if out:
        last_d = out[-1]["date"]
        try:
            y, mo, d = (int(v) for v in last_d.split("-"))
            close_moment = datetime(y, mo, d, 16, 0, tzinfo=ET)
            if datetime.now(ET) < close_moment:
                out = out[:-1]
        except Exception:
            pass
    return out


JOBS = [
    ("SH",     "上证指数",   lambda: sina_cn("sh000001")),
    ("HSTECH", "恒生科技",   lambda: tencent("hkHSTECH")),
    ("SPX",    "标普500",    lambda: tencent("usINX")),
    ("CL",     "WTI 原油",   lambda: sina_global("CL")),
    ("SI",     "白银",       lambda: sina_global("SI")),
    ("GC",     "黄金",       lambda: sina_global("GC")),
]

# 当日实时补全：历史日 K 尚未补出当天那根时，用实时行情接口合成一根（指数走腾讯）。
# 商品（CL/SI/GC）24 小时交易、已有专门的收盘后时点，不走实时补全。
LIVE = {
    "SH":     lambda: livek.tencent("sh000001"),
    "HSTECH": lambda: livek.tencent("hkHSTECH"),
    "SPX":    lambda: livek.tencent("usINX"),
}


def main():
    os.makedirs(DATA, exist_ok=True)
    # ONLY=SH,HSTECH 可限定本次只抓某几个品种，配合分市场定时运行，
    # 避免 24 小时交易的商品用盘中价反复触发重建
    only = os.environ.get("ONLY", "").strip()
    jobs = JOBS
    if only:
        want = {x.strip().upper() for x in only.split(",") if x.strip()}
        jobs = [j for j in JOBS if j[0] in want]
        print(f"[限定] 只抓取 {', '.join(j[0] for j in jobs) or '（无匹配，跳过）'}")
        if not jobs:
            return 0
    bad = []
    print(f"{'代码':<8}{'名称':<10}{'日线数':>7}  {'区间':<26}{'最新收盘':>10}  状态")
    for sym, name, fn in jobs:
        path = os.path.join(DATA, f"{sym}.json")
        try:
            rows = fn()
            if not rows:
                raise RuntimeError("空数据")
            rows.sort(key=lambda x: x["date"])
            # 当日补全：历史还没出今天那根时，用实时接口补一根（失败则忽略）
            added = False
            if sym in LIVE:
                try:
                    rows, added = livek.merge(rows, LIVE[sym]())
                except Exception:
                    pass
            json.dump(rows, open(path, "w", encoding="utf-8"), ensure_ascii=False)
            last = rows[-1]
            print(f"{sym:<8}{name:<10}{len(rows):>7}  "
                  f"{rows[0]['date']} ~ {rows[-1]['date']}  "
                  f"{float(last['close']):>10.2f}  更新" + ("（含当日实时）" if added else ""))
        except Exception as e:
            old = ""
            if os.path.exists(path):
                try:
                    o = json.load(open(path, encoding="utf-8"))
                    old = f" 沿用本地 {o[-1]['date']}"
                except Exception:
                    pass
            bad.append(sym)
            print(f"{sym:<8}{name:<10}{'-':>7}  {'-':<26}{'-':>10}  失败：{e}{old}")
    if bad:
        print(f"\n[警告] {len(bad)} 个品种未更新：{', '.join(bad)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
