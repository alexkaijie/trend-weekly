# -*- coding: utf-8 -*-
"""当日实时 K 线补全：历史日 K 尚未补出当天那根时，用实时行情接口合成一根当日 K。

设计（与 fetch_sector.py 的中证实时合并同思路）：
  · 抓完历史日 K 后，若最新一根的日期 != 实时接口给出的交易日，则补一根
  · 补的 K 用实时接口的 今开/最高/最低/现价(收盘)/成交量 + 交易日
  · 按日期去重，以实时为准；这样历史接口次日补齐后也不会重复/冲突
  · 任一环节异常一律吞掉、返回原 rows，保证抓取流程不中断（沿用历史数据）

数据源：
  · 新浪 A 股（指数/个股）：hq.sinajs.cn  —— 编码 GBK
  · 腾讯指数/港股：qt.gtimg.cn          —— 编码 GBK
"""
import re
import subprocess

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/122 Safari/537.36")


def _get(url, ref, enc="gbk"):
    r = subprocess.run(
        ["curl", "-sS", "--max-time", "30", "-A", UA, "-H", "Referer: " + ref, url],
        capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", "ignore").strip()[:120])
    return r.stdout.decode(enc, "ignore")


def sina_a(code):
    """新浪 A 股实时。code 如 sh000001 / sh600938 / sz002594。
    返回 dict(date,open,high,low,close,volume)；异常返回 None。
    字段：1 今开 3 现价 4 最高 5 最低 8 成交量 30 日期。"""
    txt = _get("https://hq.sinajs.cn/list=" + code, "https://finance.sina.com.cn/")
    m = re.search(r'"([^"]*)"', txt)
    if not m:
        return None
    f = m.group(1).split(",")
    if len(f) < 31:
        return None
    # 指数前缀 s_ 的返回格式不同（只有 名称,现价,涨跌,...），这里只处理个股完整格式
    date = f[30].strip()
    if not re.match(r"\d{4}-\d{2}-\d{2}$", date):
        return None
    op, close, hi, lo = float(f[1]), float(f[3]), float(f[4]), float(f[5])
    if close <= 0 or hi <= 0 or lo <= 0:
        return None
    vol = float(f[8]) if f[8] else 0.0
    return dict(date=date, open=op, high=hi, low=lo, close=close, volume=vol)


def tencent(code):
    """腾讯实时。code 如 sh000001 / hkHSTECH / usINX。
    字段（~分隔）：3 现价 4 昨收 5 今开 30 时间 33 最高 34 最低 6 成交量。
    返回 dict(date,open,high,low,close,volume)；异常返回 None。"""
    txt = _get("https://qt.gtimg.cn/q=" + code, "https://gu.qq.com/")
    m = re.search(r'"([^"]*)"', txt)
    if not m:
        return None
    f = m.group(1).split("~")
    if len(f) < 35:
        return None
    stamp = f[30].strip()            # 20261203161427 或 2026-12-02 16:29:45
    digits = re.sub(r"\D", "", stamp)[:8]
    if len(digits) < 8:
        return None
    date = f"{digits[0:4]}-{digits[4:6]}-{digits[6:8]}"
    close = float(f[3]); op = float(f[5]); hi = float(f[33]); lo = float(f[34])
    if close <= 0 or hi <= 0 or lo <= 0:
        return None
    vol = float(f[6]) if f[6] else 0.0
    return dict(date=date, open=op, high=hi, low=lo, close=close, volume=vol)


def merge(rows, live):
    """把当日实时 K 并入历史 rows。返回 (新 rows, 是否补入)。
    · live 为 None → 原样返回
    · 历史最新日期 == live 日期 → 以实时覆盖当日（盘中会更新，收盘后为终值）
    · 历史最新日期  <  live 日期 → 追加当日
    · 历史最新日期  >  live 日期 → 实时滞后，忽略
    """
    if not live:
        return rows, False
    rows = sorted(rows, key=lambda x: x["date"])
    if not rows:
        return rows, False
    last = rows[-1]["date"]
    if live["date"] < last:
        return rows, False
    out = [x for x in rows if x["date"] != live["date"]]
    out.append(live)
    return sorted(out, key=lambda x: x["date"]), True
