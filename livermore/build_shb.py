# -*- coding: utf-8 -*-
"""生成只做多版利弗莫尔行情记录报告（近一年 · 上海银行/申能股份/比亚迪 · 点数口径）"""
import json
import numpy as np
from engine import load, zigzag, classify, state, pending, _dn, _up, BUFF, NAT
import long as engine_long
from trig import trig_text

START = "2025-01-01"
RAW = True   # 不复权：用交易所原始价，不做前复权

# 本版口径：点数（元）。上海银行、申能 0.6 元摆动 / 0.3 元突破；比亚迪 6 元摆动 / 3 元突破
PTS = True
PARAMS = {"SHB": (0.6, 0.3), "SN": (0.6, 0.3), "BYD": (6.0, 3.0)}
NAT, BUFF, CONFIRM, PAD, BAND = 0.6, 0.3, 0.3, 0.3, 0.3
CFG = dict(engine_long.CFG, near=BAND, rebound=BAND, pb_near=BAND/2)
ASSETS = [
    ("SHB", "上海银行", "元", "601229.SH · 沪市主板", "#1f6fb2"),
    ("SN", "申能股份", "元", "600642.SH · 沪市主板", "#d97706"),
    ("BYD", "比亚迪", "元", "002594.SZ · 深市主板", "#c8172a"),
]
COLS = ["次级回升", "自然回升", "上涨趋势", "下跌趋势", "自然回调", "次级回调"]

def why_txt(reason, band):
    if reason == "到点受阻离场":
        return f"冲到压力位附近没站住、回落 {band:g} 元"
    if reason == "跌破关键点转空":
        return f"盘中跌破支撑 {band:g} 元"
    if reason.startswith("最高点回撤"):
        return f"自最高点回落 {band:g} 元"
    return reason

GEAR_DESC = {
    "次级回升": "再一次反弹，仍未创新高",
    "自然回升": "第一次反弹，走满一档、未创新高",
    "上涨趋势": "高点、低点同时抬高",
    "下跌趋势": "高点、低点同时下移",
    "自然回调": "第一次回落，走满一档、未破前低",
    "次级回调": "再一次回落，仍未创新低",
}

# 归属：趋势栏没被 3 点归位改写，摆动栏就挂在原趋势名下
PARENT = {"上涨趋势": "上涨趋势", "自然回调": "上涨趋势", "次级回升": "上涨趋势",
          "下跌趋势": "下跌趋势", "自然回升": "下跌趋势", "次级回调": "下跌趋势"}
STATES = ["上涨趋势", "自然回调", "次级回升", "下跌趋势", "自然回升", "次级回调"]
# 六栏从外到内：左三栏属上升方向，右三栏属下降方向
GROUPS = [("上涨趋势", ["次级回升", "自然回升", "上涨趋势"]),
          ("下跌趋势", ["下跌趋势", "自然回调", "次级回调"])]


def turn_label(g):
    """下一道门槛的性质：摆动档回到趋势栏叫回栏，趋势栏翻到对面叫转空/转升"""
    if g["name"] == "下跌趋势":
        return "转自然回升"
    if g["name"] == "上涨趋势":
        return "转自然回调"
    if g["name"] in ("自然回升", "次级回升"):
        # 回升档：顺着趋势越过就是回上涨趋势栏，逆着趋势越过才是翻成上升
        return "回上涨趋势栏" if g["parent"] == "上涨趋势" else "转上涨趋势"
    # 回撤档：顺着趋势越过就是回下跌趋势栏，逆着趋势越过才是翻成下降
    return "回下跌趋势栏" if g["parent"] == "下跌趋势" else "转下跌趋势"


def r2(x):
    return round(x + 1e-9, 2)


def gear(df, recs, nat=None, buff=None, pts=False):
    """当前档位 = 记录本最后一笔所在栏；其后未走完的一段若反向走满门槛，就按规则 6 预记到下一栏。
    trig/key 一律取最后一笔（recs[-1]）的关键点，这样“距转某栏 X%”与上方/下方关键点始终一致。"""
    nat = NAT if nat is None else nat
    buff = BUFF if buff is None else buff
    cur = recs[-1]
    last = cur
    seg = df.iloc[last["idx"] + 1:]
    base = last["price"]
    name = last["label"]
    low = float(seg.low.min()) if len(seg) else float("inf")
    high = float(seg.high.max()) if len(seg) else -float("inf")
    # 摆动状态：记入趋势栏即两方向重算；up_free/dn_free = 该方向这一轮的“自然”名额还没用掉
    up_free = dn_free = True
    for r in recs:
        if r["label"] in ("上涨趋势", "下跌趋势"):
            up_free = dn_free = True
        elif r["label"] in ("自然回升", "次级回升"):
            up_free = False
        else:
            dn_free = False
    # 记录本里最新一个趋势栏的方向 = 大方向（决定这一档是“回栏”还是“翻趋势”）
    trend = PARENT[last["label"]]
    for r in reversed(recs):
        if r["label"] in ("上涨趋势", "下跌趋势"):
            trend = r["label"]
            break
    # 趋势栏最后记录（新口径：上涨趋势必须高过上涨趋势栏最后记录的最高点，下跌趋势同理），
    # 转趋势的门槛不能只看关键点±一个突破：栏内已有记录时，栏内那个极值才是硬门槛。
    ut_last = dt_last = None
    for r in recs:
        if r["label"] == "上涨趋势":
            ut_last = r["price"]
        elif r["label"] == "下跌趋势":
            dt_last = r["price"]
    if last["kind"] == "H":
        if low <= _dn(base, nat, pts):
            name = "自然回调" if dn_free else "次级回调"
            if last["key_l"] and low < (_dn(last["key_l"], buff, pts) if trend == "上涨趋势" else last["key_l"]):
                name = "下跌趋势"
    else:
        if high >= _up(base, nat, pts):
            name = "自然回升" if up_free else "次级回升"
            if last["key_h"] and high > _up(last["key_h"], buff, pts):
                name = "上涨趋势"
    close = float(df.close.iloc[-1])
    if name == "下跌趋势":
        lo = min([base] + ([low] if last["kind"] == "H" else []))
        trig, how = round(_up(lo, nat, pts), 2), "盘中站上即转自然回升"
    elif name == "上涨趋势":
        hi = max([base] + ([high] if last["kind"] == "L" else []))
        trig, how = round(_dn(hi, nat, pts), 2), "盘中跌破即转自然回调"
    elif name in ("次级回升", "自然回升"):
        # 上涨趋势中「回上涨趋势栏」＝创新高（不加突破）；下跌趋势中「转上涨趋势」＝
        # 高过自然回升最高点＋一个突破（5(a) 逆转）
        if trend == "上涨趋势":
            hi_ref = ut_last if ut_last is not None else cur["key_h"]
            trig = round(hi_ref, 2) if hi_ref else None
            how = "盘中站上即回上涨趋势栏"
        else:
            trig = round(_up(cur["key_h"], buff, pts), 2) if cur["key_h"] else None
            how = "盘中站上即转上涨趋势栏"
    else:  # 次级回调 / 自然回调
        # 下跌趋势中「回下跌趋势栏」＝创新低（不减突破）；上涨趋势中「转下跌趋势」＝
        # 低过自然回调最低点−一个突破（5(b) 逆转）
        if trend == "下跌趋势":
            lo_ref = dt_last if dt_last is not None else cur["key_l"]
            trig = round(lo_ref, 2) if lo_ref else None
            how = "盘中跌破即回下跌趋势栏"
        else:
            trig = round(_dn(cur["key_l"], buff, pts), 2) if cur["key_l"] else None
            how = "盘中跌破即转下跌趋势栏"
    # 前半 = 记录本里最新一条趋势栏记录的方向；后半 = 当前摆动档（当前就是趋势档时两边相同）
    # 不能按档位静态归属去猜：次级回升/次级回调也会出现在对面趋势的整理段里
    trend = PARENT[name]
    for r in reversed(recs):
        if r["label"] in ("上涨趋势", "下跌趋势"):
            trend = r["label"]
            break
    # 次级档若逆着记录本趋势，越过门槛是翻趋势而不是“回栏”，文案跟着改
    if name == "次级回升" and trend != "上涨趋势":
        how = "盘中站上即转上涨趋势栏"
    elif name == "次级回调" and trend != "下跌趋势":
        how = "盘中跌破即转下跌趋势栏"
    return dict(name=name, parent=trend, full=f"{trend}·{name}", idx=COLS.index(name),
                trig=trig, how=how, base=round(base, 2),
                gap=round((trig / close - 1) * 100, 1) if trig else None,
                gap_pts=round(trig - close, 2) if trig else None,
                key_h=cur["key_h"], key_l=cur["key_l"])


def build(sym):
    nat, buff = PARAMS[sym]
    confirm = pad = band = buff
    df = load(sym, start=START, raw=RAW).reset_index(drop=True)
    recs = classify(df, zigzag(df, nat, pts=PTS), buff, nat, pts=PTS)
    off = 0
    st = state(df, recs)
    c = df.close
    _pre = load(sym, start="2000-01-01", raw=RAW)
    _pre = _pre[_pre.date <= "2025-12-31"]
    ytd_base = float(_pre.close.iloc[-1]) if len(_pre) else float(df.open.iloc[0])
    ih, il = int(np.argmax(df.high)), int(np.argmin(df.low))
    _pend = pending(df, None, nat, recs=recs, pts=PTS)
    if _pend:
        _pend["idx"] = _pend["idx"] - off
        if _pend.get("base_idx") is not None:
            _pend["base_idx"] = _pend["base_idx"] - off
    d = dict(
        sym=sym,
        dates=[x.strftime("%Y-%m-%d") for x in df.date],
        ohlc=[[round(min(max(o, lo), hi), 2), round(min(max(cl, lo), hi), 2),
               round(lo, 2), round(hi, 2)]
              for o, cl, lo, hi in zip(df.open, df.close, df.low, df.high)],
        pivots=[dict(i=r["idx"], d=r["date"], p=round(r["price"], 2),
                     l=r["label"], k=r["kind"], conf=bool(r.get("conf", True)),
                     fill=bool(r.get("fill")),
                     kp=bool(r.get("conf", True) and not r.get("fill") and
                             ((r["kind"] == "H" and abs(r["price"] - r["key_h"]) < 1e-6) or
                              (r["kind"] == "L" and abs(r["price"] - r["key_l"]) < 1e-6))))
              for r in recs],
        recs=[dict(date=r["date"], price=round(r["price"], 2), label=r["label"], kind=r["kind"])
              for r in recs],
        close=round(float(c.iloc[-1]), 2),
        d1=round(float((c.iloc[-1] / c.iloc[-2] - 1) * 100), 2),
        ytd=round(float((c.iloc[-1] / ytd_base - 1) * 100), 2),
        hi=round(float(df.high.max()), 2), hi_date=str(df.date.iloc[ih].date())[5:].replace("-", "/"),
        lo=round(float(df.low.min()), 2), lo_date=str(df.date.iloc[il].date())[5:].replace("-", "/"),
        from_hi=round(float((c.iloc[-1] / df.high.max() - 1) * 100), 2),
        vol20=round(float(c.pct_change().tail(20).std() * np.sqrt(252) * 100), 1),
        trend=st["trend"], draw=round(float(st["draw"]), 2),
        res=round(float(st["prev_high"]), 2), sup=round(float(st["prev_low"]), 2),
        res_date=st["prev_high_date"][5:].replace("-", "/"),
        sup_date=st["prev_low_date"][5:].replace("-", "/"),
        last=recs[-1],
        gear=gear(df, recs, nat=nat, buff=buff, pts=PTS),
        pend=_pend,
    )
    shadow = []
    sg, tr, keys, _ = engine_long.run(df, **dict(CFG, near=band, rebound=band, pb_near=band/2), shadow=shadow,
                                       nat=nat, confirm=confirm, pad=pad, buff=buff, pts=PTS)
    d["sig"] = [dict(i=x["i"], k="B", p=x["price"], key=x["key"], t=x["kind"],
                     kd=x["key_date"][5:].replace("-", "/"), stop=round(_dn(x["key"], band, PTS), 2)) for x in sg]
    d["shadow"] = [dict(i=x["i"], k="B", p=x["price"], key=x["key"], t=x["kind"],
                        kd=x["key_date"][5:].replace("-", "/"), stop=round(_dn(x["key"], band, PTS), 2),
                        ed=x["entry_date"][5:].replace("-", "/"), held=x["held"]) for x in shadow]
    _kdate = {}
    for _r in recs:
        _kdate.setdefault(round(_r["price"], 2), _r["date"][5:].replace("-", "/"))
    d["exits"] = [dict(i=x["i"], p=x["exit"], d=x["exit_date"], r=x["ret_pct"],
                       key=(round(x["xkey"], 2) if x.get("xkey") else None),
                       kd=(x["xkey_date"][5:].replace("-", "/") if x.get("xkey_date")
                           else _kdate.get(round(x["xkey"], 2), "") if x.get("xkey") else ""),
                       why=why_txt(x["reason"], band), best=(x["reason"] == "到点受阻离场"))
                  for x in tr if not x.get("open")]
    d["trades"] = tr
    d["stat"] = engine_long.stats(tr)
    _after = df[df.date > st["prev_low_date"]]
    if len(_after):
        _jl = int(np.argmin(_after.low.values))
        d["seg_lo"] = round(float(_after.low.iloc[_jl]), 2)
        d["seg_lo_date"] = str(_after.date.iloc[_jl].date())[5:].replace("-", "/")
    else:
        d["seg_lo"], d["seg_lo_date"] = d["lo"], d["lo_date"]
    _afth = df[df.date > st["prev_high_date"]]
    if len(_afth):
        _jh = int(np.argmax(_afth.high.values))
        d["seg_hi"] = round(float(_afth.high.iloc[_jh]), 2)
        d["seg_hi_date"] = str(_afth.date.iloc[_jh].date())[5:].replace("-", "/")
    else:
        d["seg_hi"], d["seg_hi_date"] = d["hi"], d["hi_date"]
    d["next_buy"] = r2(_up(d["res"], band, PTS)) if d["res"] else None
    d["next_best"] = r2(_up(d["sup"], band, PTS)) if d["sup"] else None
    d["next_sell"] = None
    d["pos"] = tr[-1]["dir"] if (tr and tr[-1].get("open")) else 0
    d["nat"], d["band"] = nat, band

    hs = [r for r in recs if r["kind"] == "H"][-4:]
    ls = [r for r in recs if r["kind"] == "L"][-4:]
    d["highs"] = [(r["date"][5:].replace("-", "/"), round(r["price"], 2)) for r in hs]
    d["lows"] = [(r["date"][5:].replace("-", "/"), round(r["price"], 2)) for r in ls]
    return d


DATA = {s: build(s) for s, *_ in ASSETS}

TEXT = {
    "SHB": dict(
        pts=[
            "11/14 的 <b>10.45</b> 是全年最高，此后逐级下台阶：1/28 跌到 9.11、6/29 见 8.61、11/03 见 <b>8.11</b>——距高点 <b>−15.7%</b>；"
            "11/20 收 8.81，比 8.11 回升 0.70 元、早够一档，11/19 的 8.87 已记自然回升（待确认）；0.6 元门槛下全年 <b>11 条</b>记录",
            "判定：<b>3 个买点</b>（都是回踩），已平 3 笔 <b>1 胜 2 负</b> <b>−3.3%</b>、胜率 33%，无在场；"
            "最好的 2/06 的 9.77 → 3/23 的 9.78（<b>+0.1%</b>，25 天，几乎原地）；两笔亏的是 11/27 的 10.04 → 12/05 的 9.93（<b>−1.1%</b>，6 天）、"
            "12/19 的 10.13 → 1/06 的 9.90（<b>−2.3%</b>，10 天）",
        ],
        read="0.6 元在 8.81 元的上海银行上相当于 <b>6.8%</b>，一年写出 <b>11 条</b>记录——比 0.8 元口径的 6 条多出五条，把 8 月底那波反弹里的次级回升也照了出来。"
             "11/14 的 10.45 是起点，也是全年最高；12/09 回落到 9.56（<b>−8.5%</b>）、走满一档，记自然回调；"
             "12/30 反弹 10.20，差 0.25 元没越过 10.45，记自然回升；1/28 的 <b>9.11</b> 低过 9.56−0.3＝9.26，按 5(b) 逆转、记进下跌趋势栏；"
             "2/11 反弹 10.14 是确认下跌之后的第一次自然回升，上关键点跟着落到 10.14；6/29 的 <b>8.61</b> 低过 9.11、续记下跌趋势栏；"
             "8/24 反弹 <b>9.97</b> 又记自然回升，上关键点降到 9.97；8/28 回落 9.23 记自然回调，9/14 反弹 9.87 差 0.10 元没过 9.97、只能记次级回升；"
             "11/03 的 <b>8.11</b> 再低过 8.61、下跌趋势延续；11/19 从 8.11 回升到 8.87（0.76 元、够一档）记自然回升，但它自己还没被反向确认，只是待确认极值。"
             "两次大反弹一次比一次低（10.14 → 9.97），这就是这只票一年的全部结构：<b>一个顶、三个依次降低的底</b>（9.11 → 8.61 → 8.11）。"
             "3 个买点都是回踩：11/27 的 10.04（关键点 9.92，止损 9.62）、12/19 的 10.13（关键点 9.56，止损 9.26）、2/06 的 9.77（关键点 9.11，止损 8.81）。"
             "三笔只走了 6、10、25 天，全靠 0.3 元的到点带落袋或止损：前两笔贴着上关键点买在 10 元上方，一回落就走；第三笔接在 9.11 上方，横了 25 天、只落 +0.1。"
             "读数 <b>下跌趋势·自然回升</b>：上关键点 <b>9.97</b>（08/24 自然回升最高点）、下 <b>8.11</b>（11/03 下跌趋势栏最低点）——"
             "站上 <b>10.27</b>（9.97＋0.3）才转上涨趋势栏，跌破 <b>7.81</b>（8.11−0.3）是下跌延续。",
    ),
    "SN": dict(
        pts=[
            "1/05 见 <b>7.76</b>（全年最低）后一路抬高：3/26 的 9.38 高过 8.53、续记上涨趋势栏，此后 4/22 的 9.52、5/12 的 9.91、5/19 的 10.18、"
            "6/02 的 <b>10.98</b>（全年最高）逐级创高；7/16 一根跌回 8.14，7/23 反弹 9.10、8/05 回落 8.22，10/14 再抬到 9.36；"
            "11/18 的 <b>9.79</b> 高过 9.36＋0.3＝9.66、按 5(a) 逆转记进上涨趋势栏（待确认）；0.6 元门槛下全年 <b>19 条</b>记录",
            "判定：<b>7 个买点</b>（2 突破 + 5 回踩），已平 6 笔 <b>3 胜 3 负</b>、合计 <b>−5.5%</b>、胜率 50%，另 1 笔 11/18 的 9.66 在场 <b>−0.4%</b>，净 <b>−5.9%</b>；"
            "最好 4/15 的 8.97 → 5/14 的 9.57（<b>+6.7%</b>，18 天），最差 7/02 的 9.05 → 7/16 的 8.16（<b>−9.8%</b>，10 天，跌破 8.46 那道底）",
        ],
        read="0.6 元在申能相当于 <b>6.2%</b>，全年 <b>19 条</b>记录——比上海银行（11 条）密得多，因为这只票一年里高点和低点都在抬，"
             "每一次 0.6 元以上的回撤都单独成栏。11/07 的 8.53 是起点；1/05 跌到 <b>7.76</b>（全年最低）、走满一档，记自然回调；"
             "3/26 高过 8.53、续记上涨趋势栏——从这里开始是连续五个台阶：4/22 的 9.52、5/12 的 9.91、5/19 的 10.18、6/02 的 <b>10.98</b>，"
             "每一级之间都夹一次 0.6 元以上的自然回调（8.55、8.86、9.23、9.35）。"
             "6/29 回落 8.46 是第六次自然回调；7/02 反弹 9.24 记自然回升；7/16 的 <b>8.14</b> 低过 8.46−0.3＝8.16，按 5(b) 逆转、记进下跌趋势栏；"
             "7/23 反弹 9.10 记自然回升，8/05 回落 8.22 记自然回调，10/14 的 <b>9.36</b> 高过 9.10、把自然回升最高点抬到 9.36；"
             "11/02 回落 8.69（没低过 8.14）记次级回调；11/18 的 <b>9.79</b> 高过 9.36＋0.3＝9.66，按 5(a) 逆转、记进上涨趋势栏，但它自己还没被反向确认。"
             "7 个买点：3/02 的 8.83（突破 8.53）、11/18 的 9.66（突破 9.36）是两次追突破，其余五次都是回踩——"
             "1/20 的 8.25、4/15 的 8.97、5/15 的 9.51、7/02 的 9.05、7/22 的 8.77。"
             "3 胜 3 负咬得很紧：4/15 那笔 +6.7、7/22 那笔持 55 天 +3.3、3/02 那笔 +0.2；亏的是 1/20 的 −1.1、5/15 的 −4.8、7/02 的 −9.8。"
             "六笔相抵 −5.5，加上 11/18 在场 −0.4，净 <b>−5.9</b>。"
             "读数 <b>上涨趋势·上涨趋势</b>：上关键点 <b>9.36</b>（10/14 自然回升最高点）、下 <b>8.14</b>（07/16 下跌趋势栏最低点）——"
             "9.79 已经越过 9.36＋0.3、记进上涨趋势栏，但要等它自己走满一档才算确认；盘中跌破 <b>9.19</b>（9.79−0.6）即转自然回调，跌破 <b>7.84</b>（8.14−0.3）才是趋势翻面。",
    ),
    "BYD": dict(
        pts=[
            "3/23 冲到 <b>111.82</b>（全年最高）后一路下行，6/29 见 <b>77.60</b>（全年最低）；7/21 反弹 96.80、10/23 又回到 78.49，11/05 反抽 86.98，"
            "11/19 再探 <b>78.09</b>——现价 79.68，距高点 <b>−28.7%</b>；6 元门槛下全年 <b>20 条</b>记录",
            "判定：<b>5 个买点</b>（都是回踩），1 胜 3 负、已平 4 笔 <b>−8.4%</b>、胜率 25%，另 1 笔 10/16 的 83.11 在场 <b>−4.1%</b>，净 <b>−12.5%</b>；"
            "最好 12/12 的 97.20 → 12/31 的 98.45（<b>+1.3%</b>，13 天），最差 6/02 的 96.60 → 6/11 的 89.61（<b>−7.2%</b>，7 天）",
        ],
        read="6 元在比亚迪相当于 <b>7.5%</b>，全年 <b>20 条</b>记录——比 8 元口径多出八条，4 月那波高位震荡来回记了四次。"
             "11/13 的 100.50 是起点；11/21 跌到 91.70、走满一档，记自然回调；12/26 的 101.45 高过 100.50、续记上涨趋势栏；"
             "2/03 的 <b>85.88</b> 低过 91.70−3＝88.70——但 12/26 刚确认过延续，这一跌只算“第一次回调”、记自然回调，不作逆转；"
             "3/17 的 106.66、3/23 的 <b>111.82</b>（全年最高）连续创高，中间 3/18 的 100.05 记自然回调；"
             "4/07 回落 97.45 记自然回调，4/16 反弹 105.97 记自然回升，4/24 回 98.70 记次级回调，4/29 再抬 105.64 记次级回升——四次来回，价格始终没越过 111.82；"
             "5/22 的 <b>92.61</b> 低过 97.45−3＝94.45，按 5(b) 记进下跌趋势栏；5/29 反弹 99.50 记自然回升，6/29 见 <b>77.60</b>（全年最低）、下跌趋势延续；"
             "7/21 反弹 96.80 记自然回升，7/23 回落 90.01 记自然回调，7/30 反弹 96.66 差 0.14 元没过 96.80、记次级回升；"
             "10/23 的 78.49 低过 90.01、但没低过 77.60，仍记自然回调、最低点下移；11/05 反抽 86.98 只够次级回升；11/19 的 <b>78.09</b> 再把这档自然回调压低一格（待确认）。"
             "5 个买点全是回踩：11/25 的 95.20、12/12 的 97.20、3/03 的 96.39、6/02 的 96.60、10/16 的 <b>83.11</b>。"
             "−0.4、+1.3、−2.0、−7.2，加上 10/16 在途 −4.1，五笔净 <b>−12.5</b>——一笔 +1.3 抵不掉三笔亏，最狠的是 6/02 那笔，7 天就吃满 −7.2。"
             "10/16 的 83.11 接的是 77.60 上方 5.51 元，比 6 元一档还近一点；二十五天后走到 79.68、浮亏 4.1%，中途最低 78.09（−6.0%）。"
             "读数 <b>下跌趋势·自然回调</b>：上关键点 <b>96.80</b>（07/21 自然回升最高点）、下 <b>77.60</b>（06/29 下跌趋势栏最低点）——"
             "盘中跌破 <b>77.60</b> 就回下跌趋势栏，站上 <b>99.80</b>（96.80＋3）才转上涨趋势。",
    ),
}

def card(sym, name, unit):
    on = " on" if sym == ASSETS[0][0] else ""
    d = DATA[sym]
    t = TEXT[sym]
    up = d["d1"] >= 0
    cls = "up" if up else "dn"
    hold = "<i>·在场 1</i>" if d.get("pos") == 1 else ""
    _op = next((t for t in d["trades"] if t.get("open")), None)
    totv = round(d["stat"]["tot"] + (_op["ret_pct"] if _op else 0.0), 1)
    cnt = len(d["trades"])
    g = d["gear"]
    soft = "b-soft-up" if g["parent"] == "上涨趋势" else "b-soft-dn"
    turn = turn_label(g)
    uni = "" if unit == "点" else f'<span class="unit">{unit}</span>'
    return f'''
    <div class="card{on}" data-t="{sym}" role="button" tabindex="0" aria-pressed="{'true' if on else 'false'}"
         onclick="showTab('{sym}')" onkeydown="if(event.key==='Enter'||event.key===' '){{event.preventDefault();showTab('{sym}')}}">
      <div class="card-top">
        <div>
          <div class="cname">{name}{uni}</div>
          <div class="price">{d["close"]:,.2f}
            <span class="chg {cls}">{d["d1"]:+.2f}%</span>
          </div>
          <div class="thr" title="反向摆动 {PARAMS[sym][0]:g} 元 / 正向突破 {PARAMS[sym][1]:g} 元">记录阈值 <b>{PARAMS[sym][0]:g} / {PARAMS[sym][1]:g}</b> 元</div>
        </div>
        <div class="badge {soft}"><span>{g["full"]}</span><em>距{turn} {abs(g["gap_pts"]):.2f} 元</em></div>
      </div>
      <div class="stats">
        <span>距区间高点 <b>{sp(d["from_hi"])}</b></span>
        <span>年内 <b class="{cls}">{d["ytd"]:+.1f}%</b></span>
        <span style="flex-basis:100%">做多 <b>{cnt} 笔</b>{hold} <b class="{"up" if totv >= 0 else "dn"}">{sp(totv)}</b></span>
      </div>
    </div>'''


NAMES = {"SHB": "上海银行", "SN": "申能股份", "BYD": "比亚迪"}
SHORT = {"SHB": "沪行", "SN": "申能", "BYD": "比亚迪"}
ACCENT = {s: ac for s, n, u, src, ac in ASSETS}


def gearbar():
    cells = []
    for i, g in enumerate(COLS):
        tone = "#b02330" if g == "上涨趋势" else ("#0f7d45" if g == "下跌趋势" else "#b9c0cf")
        who = [(SHORT[s], ACCENT[s], DATA[s]["gear"]) for s, *_ in ASSETS
               if DATA[s]["gear"]["name"] == g]
        on = " on" if who else ""
        style = f' style="box-shadow:inset 0 3px 0 0 {tone}"' if who else ""
        chips = "".join(f'<span class="gchip"><i style="background:{ac}"></i>{n}</span>'
                        for n, ac, _ in who) or '<span class="gempty">当前无</span>'
        note = ('<div class="gtrigs">' + "".join(
            f'<div class="gtrig{" dn" if "跌破" in x["how"] else ""}">'
            f'{n} {x["trig"]:,.2f} {x["how"].replace("盘中", "")}</div>' for n, _, x in who) + '</div>') if who else ""
        mid = " mid" if i == 3 else ""
        cells.append(f'<div class="gcell{on}{mid}"{style}>'
                     f'<div class="gn">{g}</div>'
                     f'<div class="gd">{GEAR_DESC[g]}</div>'
                     f'<div class="gwho">{chips}</div>{note}</div>')
    return f'''
    <div class="gearbar">
      <div class="ghead"><b>六栏行情</b>
        <span>六栏是一条环：上涨趋势 → 自然回调 → 自然回升 → 次级回调 → 下跌趋势 → 自然回升 → 自然回调 → 次级回升 → 回到上涨趋势。上升方向走五栏（跳过下跌趋势），下降方向走五栏（跳过上涨趋势）。页面上以 上涨趋势｜下跌趋势 为轴，向左是 自然回升、次级回升，向右是 自然回调、次级回调；品种落在哪栏就进哪一格</span>
      </div>
      <div class="grow">{"".join(cells)}</div>
      <p class="gnote">标签前段＝记录本里最新一个趋势栏的方向，后段＝当前摆动档；当前档本身就是趋势栏时两段相同——「下跌趋势·下跌趋势」＝趋势向下、眼下就停在下跌趋势栏，「下跌趋势·自然回升」＝趋势向下、眼下记在自然回升栏。
        价格反向走满各自的摆动幅度才换栏，越过前一同类端点一个突破以上才改写栏位——摆动栏改写叫「回栏」，趋势栏被反方向击穿叫「转空／转升」。
        {gear_where()}</p>
    </div>'''


def _split_gear():
    """趋势栏 / 顺势的次级档 / 逆势的反向摆动档"""
    trend, mid, swing = [], [], []
    for s, *_ in ASSETS:
        g = DATA[s]["gear"]
        if g["name"] == g["parent"]:
            trend.append(SHORT[s])
        elif (g["name"] in ("自然回升", "次级回升")) == (g["parent"] == "上涨趋势"):
            # 回升档遇到上涨趋势、回撤档遇到下跌趋势 = 顺着趋势退一档的摆动
            mid.append(SHORT[s])
        else:
            swing.append(SHORT[s])
    return trend, mid, swing


def gear_where():
    trend, mid, swing = _split_gear()
    parts = []
    if trend:
        parts.append(f"{'、'.join(trend)} 就停在趋势栏")
    if mid:
        parts.append(f"{'、'.join(mid)} 在顺势的摆动档上——方向没变，只是退了一档")
    if swing:
        parts.append(f"{'、'.join(swing)} 落在逆势的反向摆动栏")
    return "；".join(parts) + f"，读作 {gear_now()}。"


def gear_now():
    parts = []
    for s, *_ in ASSETS:
        g = DATA[s]["gear"]
        parts.append(f'<span class="nw">{SHORT[s]} <b>{g["full"]}</b>（距{turn_label(g)} {abs(g["gap_pts"]):.2f} 元）</span>')
    return "、".join(parts)


def subline():
    trend, mid, swing = _split_gear()
    tail = []
    if mid:
        tail.append(f"{'、'.join(mid)} 在顺势的摆动档上，方向没变")
    if swing:
        tail.append(f"{'、'.join(swing)} 落在逆势的反向摆动栏，中期方向还没翻面")
    if not tail:
        tail.append("三只持仓前后两段都相同，中期方向没翻面")
    return ("三只持仓，各按自己的点数门槛（上海银行、申能 0.6 元 / 0.3 元，比亚迪 6 元 / 3 元）。记录本读数："
            + "、".join(f'{SHORT[s]} <b>{DATA[s]["gear"]["full"]}</b>' for s, *_ in ASSETS)
            + "——" + "；".join(tail) + "。")


REASON = {"跌破关键点转空": "次佳卖点（向下突破）", "到点受阻离场": "最佳卖点（突破受阻）",
          "最高点回撤 3% 离场": "回撤止盈", "持有中": "持有中"}

SCOMMENT = {
    "SHB": "5 个买点（1 突破 + 4 回踩），3 胜 2 负、<b>+4.7%</b>、盈亏比 1.38。"
           "最赚 2025/03/31 的 9.64 → 6/04 的 10.84 <b>+12.4%</b>（42 天，途中浮盈 17.5%）；2025/07/02 的 10.81 七天 +3.3%、2025/06/18 的 10.62 四天 +1.5%（旧 6/05 的滞留回踩改由 6/18 进带后达标接上）；"
           "最亏 2025/10/14 的 9.43 一路扛 256 天，2026/11/03 在 8.31 跌破关键点 <b>−11.9%</b>。"
           "0.6 元的摆动幅度两年只给 5 次机会，这只票在 8.11—11.47 之间来回——赢的三笔吃满波段，亏的那笔却扛了八个多月才认。",
    "SN": "8 个买点（2 突破 + 6 回踩），7 笔平仓 5 胜 2 负 <b>−0.9%</b>，另 1 笔 11/18 的 9.66 在场 −0.4%，净 <b>−1.3%</b>。"
          "最赚 2026/04/15 的 8.97 → 5/14 的 9.57 <b>+6.7%</b>（18 天，途中浮盈 10.5%）；2026/07/22 的 8.77 → 10/15 的 9.06 +3.3%（55 天）；"
          "两笔亏的是 5/25 的 9.63 → 6/24 的 9.05 −6.0%、7/09 的 8.85 → 7/16 的 8.16 <b>−7.8%</b>（旧 5/15、7/02 那两笔盘中触及却收盘没站稳，收盘确认后分别顺延到 5/25、7/09，亏损也收窄了）。"
          "五笔小赚抵掉两笔亏损基本打平：这只票两年从 7.58 抬到 10.98 又回 9.62，0.6 元档反复在支撑位接刀，赢的都是拿满一两个月的长持，亏的全在回落里。",
    "BYD": "16 个买点（4 突破 + 12 回踩），15 笔平仓 6 胜 9 负 <b>−46.8%</b>，另 1 笔 10/19 的 83.11 在场 −4.1%，净 <b>−50.9%</b>。"
           "最好 2025/02/06 的 290.43 → 2/25 的 370.00 <b>+27.4%</b>（13 天）、2025/04/10 的 334.50 → 4/24 的 372.48 +11.3%；"
           "最亏 2025/07/16 的 323.06 九天 −65.3%——那正是 7/29 的 10 转 20 除权（价格从 337 直接除到 112），不复权价把它记成了一笔 −65% 的暴跌。"
           "扣掉这笔除权，其余十四笔在小赚小亏里反复磨，2026 年 5 笔里 4 笔都是 −2 到 −9.5 的碎亏。"
           "6 元在 79.68 元的票上是 7.5%，可这只票从 2025 年的 416.98 一路下台阶到 79.68（含除权），越接越深。",
}


def record_table(sym):
    rows = []
    n_all = len(DATA[sym]["pivots"])
    n_show = len(DATA[sym]["recs"])
    # 日期由新到旧；同一天内保持记录本的原顺序（原栏收尾在前、新栏接棒在后）
    for ordinal, r in sorted(enumerate(DATA[sym]["recs"]),
                             key=lambda x: x[1]["date"], reverse=True):
        pv = DATA[sym]["pivots"][ordinal]
        is_kp = pv.get("kp", True)
        cells = []
        for c in COLS:
            if c == r["label"]:
                cls = "hit up" if r["kind"] == "H" else "hit dn"
                style = '' if is_kp else ' style="opacity:.5;font-weight:400"'
                # 记录本只记「走到就记」，不标确认状态；是不是关键点只看颜色深浅
                if pv.get("fill"):
                    tip = ' title="原栏收尾：这一段的反向已经走满、要换栏了，先把最终极值记在原栏位上"'
                else:
                    tip = '' if is_kp else ' title="只记在记录本：走满一个摆动幅度即入册，还没从它自己反向走满，未定为关键点"'
                mark = ''
                cells.append(f'<td class="v"{tip}><span class="{cls}"{style}>{r["price"]:,.2f}</span>{mark}</td>')
            else:
                cells.append("<td></td>")
        sign = "▲" if r["kind"] == "H" else "▼"
        rows.append(f'<tr onclick="focusPivot(\'{sym}\',{ordinal})" title="点击定位到图上"><td class="dt">{r["date"][2:].replace("-", "/")}<i>{sign}</i></td>'
                    f'{"".join(cells)}</tr>')
    head = "".join(f"<th>{c}</th>" for c in COLS)
    return (f'<div class="tscroll"><table class="key"><thead><tr><th class="dt">日期</th>{head}</tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>')


def trig_rows(sym):
    """把触发说明拆成「标签 + 正文」两列，逐项对齐"""
    import re as _re
    parts = _re.findall(r"<b>(.*?)</b>(.*?)(?=<b>|$)", trig_text(DATA[sym], DATA[sym]["band"], pts=True, unit="元"), _re.S)
    clean = [(k, v.strip().lstrip("：").strip()) for k, v in parts]
    return "".join(f"<b>{k}</b><span>{v}</span>" for k, v in clean)


def keybar_top(sym):
    return keybar(sym).replace('<div class="keybar">',
                               '<div class="keybar" style="margin:2px 0 14px">')


def keybar(sym):
    d = DATA[sym]
    up = abs(d["close"] / d["res"] - 1) * 100
    dn = abs(d["close"] / d["sup"] - 1) * 100
    if d["seg_hi"] > d["res"]:
        up_txt = (f'已被突破 {(d["seg_hi"] / d["res"] - 1) * 100:.1f}% · 之后最高 {d["seg_hi"]:,.2f}'
                  f'（{d["seg_hi_date"]}），要回落到 {_dn(d["seg_hi"], PARAMS[sym][0], PTS):,.2f} 才确认新的上关键点')
    else:
        up_txt = f'距现价 {up:.1f}%'
    if d["seg_lo"] < d["sup"] and d["close"] >= d["sup"]:
        dn_txt = (f'曾下探 {(1 - d["seg_lo"] / d["sup"]) * 100:.1f}% 到 {d["seg_lo"]:,.2f}（{d["seg_lo_date"]}），现价已收回上方；{d["seg_lo"]:,.2f} 要站上 '
                  f'{d["seg_lo"] + PARAMS[sym][0]:,.2f} 才写成新的下关键点')
    elif d["seg_lo"] < d["sup"]:
        dn_txt = (f'已跌破 {(1 - d["seg_lo"] / d["sup"]) * 100:.1f}% · 跌破后最低 {d["seg_lo"]:,.2f}（{d["seg_lo_date"]}）——待确认：'
                  f'要站上 {d["seg_lo"] + PARAMS[sym][0]:,.2f} 才算反向摆动，届时才写成新的下关键点')
    elif d["close"] > d["next_best"]:
        dn_txt = (f'距现价 {dn:.1f}% · 已在带上沿 {d["next_best"]:,.2f} 之上 '
                  f'{(d["close"] / d["next_best"] - 1) * 100:.1f}%，回落进带后回升一个突破才是买点')
    else:
        dn_txt = f'距现价 {dn:.1f}% · 回到此处回升 {d["band"]:g} 元约 {d["next_best"]:,.2f} 即最佳买点'
    return f'''
      <div class="keybar">
        <div class="kb"><em>上方关键点</em><b class="gold">{d["res"]:,.2f}</b>
          <span>{d["res_date"]} 关键点 · {up_txt}</span></div>
        <div class="kb now"><em>现价</em><b>{d["close"]:,.2f}</b>
          <span>{d["dates"][-1]} 收盘</span></div>
        <div class="kb"><em>下方关键点</em><b class="blue">{d["sup"]:,.2f}</b>
          <span>{d["sup_date"]} 关键点 · {dn_txt}</span></div>
        <p class="trig">{trig_rows(sym)}</p>
      </div>'''


def sig_block(sym):
    d = DATA[sym]
    st = d["stat"]
    pos = d["pos"]
    op = next((t for t in d["trades"] if t.get("open")), None)
    if pos == 1 and op:
        postxt = f"持多 {op['days']} 天 · {op['ret_pct']:+.1f}%"
    else:
        postxt = "空仓"
    ratio = round(st["avg_win"] / st["avg_loss"], 1) if st["avg_win"] and st["avg_loss"] else "—"
    tot_cls = "up" if st["tot"] > 0 else "dn"
    if op:
        xk = op["stop"]
        gap = (xk / d["close"] - 1) * 100
        rc = "up" if op["ret_pct"] >= 0 else "dn"
        posline = (f'<p class="posline on"><b>当前持仓</b>　{op["entry_date"][5:].replace("-", "/")} 以 '
                   f'<b>{op["entry"]:,.2f}</b> 买入　现价 {d["close"]:,.2f}（<b class="{rc}">{op["ret_pct"]:+.1f}%</b>）'
                   f'　止损点 <b>{xk:,.2f}</b>（距现价 {gap:+.1f}%）　区间最高浮盈 <b>{op["mfe"]:+.1f}%</b></p>')
    elif d["close"] < d["sup"]:
        posline = (f'<p class="posline"><b>下一个买点</b>　下方关键点 {d["sup"]:,.2f} 已跌破、原支撑失效，'
                   f'新的支撑看 {d["seg_lo"]:,.2f}（{d["seg_lo_date"]} 低点）——回踩此处不破、回升 {d["band"]:g} 元即最佳买点；'
                   f'或次佳买点（{d["next_buy"]:,.2f}，盘中站上即买）</p>')
    else:
        posline = (f'<p class="posline"><b>下一个买点</b>　最佳买点（下方关键点 {d["sup"]:,.2f} 上下 {d["band"]/2:g} 元，'
                   f'即 {_dn(d["sup"], d["band"]/2, PTS):,.2f}~{_up(d["sup"], d["band"]/2, PTS):,.2f} 带内回踩、回升 {d["band"]:g} 元）'
                   f'或次佳买点（{d["next_buy"]:,.2f}，盘中站上即买）</p>')
    KIND = {"brk": ("次佳买点", "sec"), "pb": ("最佳买点", "best")}
    rows = []
    for t in reversed(d["trades"]):
        up = t["ret_pct"] >= 0
        kn, kc = KIND.get(t.get("kind"), ("突破买点", "b"))
        rowcls = ' class="hold"' if t.get("open") else ""
        if t.get("open"):
            ex = '持有中 <i class="holdtag">在场</i>'
            exv = f'{d["close"]:,.2f}<i class="fltag">现</i>'
            pc = f'{t["ret_pct"]:+.2f}%<i class="fltag">浮</i>'
            xk = "—"
            rc = '<span class="holdtag">关注离场</span>'
        else:
            ex = t["exit_date"][2:].replace("-", "/")
            exv = f"{t['exit']:,.2f}"
            pc = f"{t['ret_pct']:+.2f}%"
            xk = "—" if not t.get("xkey") else f"{t['xkey']:,.2f}"
            rc = REASON.get(t["reason"], t["reason"])
        rows.append(f'''<tr{rowcls}>
            <td><span class="dir {kc}">{kn}</span></td>
            <td class="dt">{t["entry_date"][2:].replace("-", "/")}</td>
            <td class="num">{t["entry"]:,.2f}</td>
            <td class="num dim">{t["key"]:,.2f}</td>
            <td class="num dim">{t["stop"]:,.2f}</td>
            <td class="dt">{ex}</td>
            <td class="num">{exv}</td>
            <td class="num dim">{xk}</td>
            <td class="rc {"best" if t.get("reason") == "到点受阻离场" else "sec"}">{rc}</td>
            <td class="num {"up" if up else "dn"}"><b>{pc}</b></td></tr>''')
    return f'''
      <div class="sigblock">
        <div class="sighead"><h3>交易记录</h3>
          <span class="posbadge{' on' if pos == 1 else ''}">{postxt}</span>
          <span class="sighint">记录阈值 <b>{d["nat"]:g} / {d["band"]:g}</b> 元（摆动 / 突破）</span>
        </div>
        {posline}
        <div class="sigstat">
          <div><em>已平仓</em><b>{st["n"]} 笔</b></div>
          <div><em>胜率</em><b>{st["win"]}%</b></div>
          <div><em>盈亏比</em><b>{ratio}</b></div>
          <div><em>累计</em><b class="{tot_cls}">{st["tot"]:+.1f}%</b></div>
          <div><em>最好单笔</em><b class="{"up" if st["best"] >= 0 else "dn"}">{st["best"]:+.1f}%</b></div>
          <div><em>次佳买点</em><b class="buy">{d["next_buy"]:,.2f}</b></div>
        </div>
        <div class="tscroll"><table class="sigt">
          <thead><tr><th>买点规则</th><th>入场时间</th><th>入场价</th><th>入场关键点</th><th>止损点</th>
            <th>离场时间</th><th>离场价</th><th>离场关键点</th><th>离场规则</th><th>盈亏</th></tr></thead>
          <tbody>{"".join(rows)}</tbody>
        </table></div>
        {('<p class="note">持有中一行：离场价一栏显示最新收盘价（标「现」），盈亏为该价对入场价的浮动盈亏（标「浮」，未实现），不计入上方「已平仓 / 胜率 / 盈亏比 / 累计」。</p>' if any(x.get("open") for x in d["trades"]) else "")}
        <p class="scomment">{SCOMMENT[sym]}</p>
      </div>'''


from cmp_split import split_cmp

def panel(sym, name, unit, src, accent, first=False, cmp=""):
    d = DATA[sym]
    t = TEXT[sym]
    sub = src if unit == "点" else f"{src} · {unit}"
    unote = "" if unit == "点" else f"单位：{unit}　"
    return f'''
    <div class="panel" id="p-{sym}"{' style="display:block"' if first else ""}>
      <h2 class="panel-h">行情趋势</h2>
      <div class="chart-head">
        <div class="ch-l"><span class="dot" style="background:{accent}"></span>{name}
          <span class="ch-sub">{sub}</span></div>
        <div class="ch-r">
          <span class="hint"><b>{d["nat"]:g} 元摆动 / {d["band"]:g} 元突破</b></span>
        </div>
      </div>
      {keybar_top(sym)}
      <div class="chart" id="chart-{sym}"></div>
      <div class="legendrow">
        <span class="kitem"><i class="sw" style="background:{accent}"></i>日K</span>
        <span><i class="kdot" style="background:#d92e3e"></i>上方关键点（高点）</span>
        <span><i class="kdot" style="background:#12924e"></i>下方关键点（低点）</span>
        <span><i class="sw" style="background:#93a1ba"></i>栏位极值轨迹</span>
        <span><i class="kdot" style="background:#93a1ba;width:6px;height:6px;opacity:.85"></i>仅记录（未定为关键点）</span>
        <span><i class="kdot" style="background:#ffffff;border:1.4px solid #8a93a6"></i>最新一段（已记录、未定关键点）</span>
        <div class="ch-acts">
          <button class="ghost on kbtn" onclick="toggleK(this)" title="隐藏 K 线与四类买卖点，只留栏位极值轨迹；再点「收起数值」可只保留折线">只看轨迹</button>
          <button class="ghost on vbtn" onclick="toggleVals(this)">收起数值</button>
        </div>
        <span class="lgbreak"></span>
        <span class="sitem"><svg class="tri" width="13" height="11" viewBox="0 0 13 11"><path d="M6.5 1.6 L11.6 9.4 H1.4 Z" fill="#c8172a"/></svg>最佳买点（回踩支撑）</span>
        <span class="sitem"><svg class="tri" width="13" height="11" viewBox="0 0 13 11"><path d="M6.5 1.6 L11.6 9.4 H1.4 Z" fill="none" stroke="#c8172a" stroke-width="1.7"/></svg>次佳买点（向上突破）</span>
        <span class="sitem"><svg class="tri" width="13" height="11" viewBox="0 0 13 11"><path d="M6.5 9.4 L11.6 1.6 H1.4 Z" fill="#12924e"/></svg>最佳卖点（突破受阻）</span>
        <span class="sitem"><svg class="tri" width="13" height="11" viewBox="0 0 13 11"><path d="M6.5 9.4 L11.6 1.6 H1.4 Z" fill="none" stroke="#12924e" stroke-width="1.7"/></svg>次佳卖点（向下突破）</span>
      </div>

      <div class="inspect" id="ins-{sym}" style="margin-top:14px"><span class="on">最新一笔 {d["last"]["date"][2:].replace("-", "/")}</span>　记录：<b>{d["last"]["label"]}</b>　{d["last"]["price"]:,.2f}　<span style="color:#8a93a6">（{"高点" if d["last"]["kind"] == "H" else "低点"}）· 点击图中任一标记查看对应记录</span></div>

      <div class="split">
        <div class="rec">
          <h3>行情记录 · 区间内 {len(d["recs"])} 笔</h3>
          {record_table(sym)}
          <p class="note">▲ 高点　▼ 低点　日期由新到旧　{unote}点击任一行可在图上定位　<b>浅色数字</b>＝已入册、但没越过趋势栏极值（或还没被反向确认），未定为关键点　<b>一栏两条</b>＝进栏的初始值＋这一段的最终极值（同向再创新极值只就地更新最终值，不另起一条）　<b>同一天两条</b>＝原栏先收尾、新栏再接棒</p>
        </div>
      </div>

      {sig_block(sym)}

      {cmp}
    </div>'''


def _mdd(eq):
    peak, m = eq[0], 0.0
    for x in eq:
        peak = max(peak, x)
        m = min(m, x / peak - 1)
    return m * 100


def perf():
    """关键点进出 vs 第一笔买入后一直持有（各自复利）"""
    out = {}
    for s, *_ in ASSETS:
        d = DATA[s]; o = d["ohlc"]; ds = d["dates"]; tr = d["trades"]
        cur, eq = 1.0, []
        for i, day in enumerate(ds):
            for t in tr:
                if not t.get("open") and t["exit_date"] == day:
                    cur *= 1 + t["ret_pct"] / 100
            held = [t for t in tr if t["entry_date"] <= day and (t.get("open") or t["exit_date"] > day)]
            if held:
                eq.append(cur * (o[i][1] / held[-1]["entry"]))
            else:
                eq.append(cur)
        t0 = min(tr, key=lambda x: x["entry_date"])
        i0 = ds.index(t0["entry_date"]); px = t0["entry"]
        hq = [1.0] * i0 + [o[j][1] / px for j in range(i0, len(o))]
        out[s] = dict(s_ret=(eq[-1] - 1) * 100, h_ret=(hq[-1] - 1) * 100,
                      s_dd=_mdd(eq), h_dd=_mdd(hq), eq=eq, hq=hq,
                      d0=t0["entry_date"], px0=px, n=len(tr),
                      mfe=(max(o[j][3] for j in range(i0, len(o))) / px - 1) * 100,
                      mae=(min(o[j][2] for j in range(i0, len(o))) / px - 1) * 100,
                      days=len(o) - 1 - i0)
    n = min(len(out[s]["eq"]) for s in out)
    ps = [sum(out[s]["eq"][i] for s in out) / len(ASSETS) for i in range(n)]
    ph = [sum(out[s]["hq"][i] for s in out) / len(ASSETS) for i in range(n)]
    out["PORT"] = dict(s_ret=(ps[-1] - 1) * 100, h_ret=(ph[-1] - 1) * 100,
                       s_dd=_mdd(ps), h_dd=_mdd(ph))
    return out


def _bar(label, val, dd, cls):
    w = max(1.0, min(abs(val) / 80, 1) * 100)
    tone = " up" if val >= 0 else " dn"
    return (f'<div class="cbar"><span class="cbl">{label}</span>'
            f'<div class="ct"><i class="cf {cls}" style="width:{w:.1f}%"></i></div>'
            f'<b class="cv{tone}">{val:+.1f}%</b>'
            f'<span class="cd">回撤 {abs(dd):.1f}%</span></div>')


def sp(x):
    return f"{x:+.1f}%".replace("-", "−")


# 五档：本页口径居中，向左收窄两档、向右放宽两档（单位元）
TRIPLE = {"SHB": [(0.2, 0.1), (0.4, 0.2), (0.6, 0.3), (0.8, 0.4), (1.0, 0.5)],
          "SN": [(0.2, 0.1), (0.4, 0.2), (0.6, 0.3), (0.8, 0.4), (1.0, 0.5)],
          "BYD": [(2, 1), (4, 2), (6, 3), (8, 4), (10, 5)]}


def param_cmp(sym):
    """同一段行情跑三档门槛，只比统计，不画资金曲线"""
    out = []
    df = load(sym, start=START, raw=RAW)
    for nat, cf in TRIPLE[sym]:
        label = f"{('1.0' if abs(nat - 1) < 1e-9 else f'{nat:g}')} 元 / {cf:g} 元"
        cfg = dict(engine_long.CFG, near=cf, rebound=cf, pb_near=cf/2)
        sg, tr, k, _ = engine_long.run(df, **cfg, nat=nat, confirm=cf, pad=cf, buff=cf, pts=PTS)
        st = engine_long.stats(tr)
        op = next((t for t in tr if t.get("open")), None)
        out.append(dict(label=label, n=len(sg), done=st["n"], win=st["win"], tot=st["tot"],
                        op=op, net=round(st["tot"] + (op["ret_pct"] if op else 0), 1),
                        nat=nat, band=cf))
    return out


def param_block():
    PH = perf()
    blocks, S, PK = [], {}, {}
    for s, name, u, src, ac in ASSETS:
        P = param_cmp(s)
        S[s] = {q["label"]: q for q in P}
        rows = [f'<div class="cmphead">'
                f'<i style="width:6px;height:6px;border-radius:50%;background:{ac};display:inline-block"></i>'
                f'<span class="cmph-n">{name}<span style="font-weight:400;color:#7a869a;margin-left:4px">'
                f'现价 {DATA[s]["close"]:,.2f} · 区间 {len(DATA[s]["trades"])} 笔</span></span>'
                f'<span class="cmph-p" style="color:{ac}">'
                f'本页采用 {DATA[s]["nat"]:g} 元 / {DATA[s]["band"]:g} 元</span></div>']
        for r in P:
            w = max(2.0, min(abs(r["net"]) / 40, 1) * 100)
            tone = " up" if r["net"] >= 0 else " dn"
            grad = ("linear-gradient(90deg,#e2575f,#c8172a)" if r["net"] >= 0
                    else "linear-gradient(90deg,#3fae74,#0f7d45)")
            on = (abs(r["nat"] - DATA[s]["nat"]) < 1e-9 and abs(r["band"] - DATA[s]["band"]) < 1e-9)
            if on:
                PK[s] = r["net"]
            bg = ' style="background:#fffdf3"' if on else ""
            tag = ('<span style="font-size:10px;font-weight:700;color:#8a6d1f;background:#f6e8bf;'
                   'border-radius:3px;padding:1px 5px;margin-left:6px">本页</span>' if on else "")
            opline = (f'在场 {sp(r["op"]["ret_pct"])}' if r["op"] else "已平仓")
            rows.append(
                f'<div class="cmprow"{bg}><div class="cmn">{r["label"]}{tag}'
                f'<em>' + (f'{r["n"]} 买点 · 已平 {r["done"]} · 胜率 {r["win"]}%' if r["done"] else f'{r["n"]} 买点 · 持有中') + '</em></div>'
                f'<div class="cbars"><div class="cbar"><span class="cbl">净额</span>'
                f'<div class="ct"><i class="cf" style="width:{w:.1f}%;background:{grad}"></i></div>'
                f'<b class="cv{tone}">{sp(r["net"])}</b><span class="cd">{opline}</span></div>'
                f'</div></div>')
        hx = PH[s]
        hw = max(2.0, min(abs(hx["h_ret"]) / 40, 1) * 100)
        htone = " up" if hx["h_ret"] >= 0 else " dn"
        rows.append(
            f'<div class="cmprow" style="border-top:1px dashed #dde4ee"><div class="cmn">买入持有'
            f'<em>{hx["d0"][5:].replace("-", "/")} @{hx["px0"]:,.2f} · {hx["days"]} 日</em></div>'
            f'<div class="cbars"><div class="cbar"><span class="cbl">同期不动</span>'
            f'<div class="ct"><i class="cf" style="width:{hw:.1f}%;'
            f'background:linear-gradient(90deg,#c3ccd9,#93a1b4)"></i></div>'
            f'<b class="cv{htone}">{sp(hx["h_ret"])}</b><span class="cd">回撤 {abs(hx["h_dd"]):.1f}%</span></div>'
            f'</div></div>')
        blocks.append(f'<div class="cmp">{"".join(rows)}</div>')

    LB = {k: list(S[k]) for k in S}

    def g(k, idx=2):
        return sp(S[k][LB[k][idx]]["net"])

    def alln(idx):
        return round(sum(S[s][LB[s][idx]]["net"] for s, *_ in ASSETS), 1)

    TOT = [alln(i) for i in range(5)]

    beat = [s for s, *_ in ASSETS if PK[s] > PH[s]["h_ret"]]
    lose = [s for s, *_ in ASSETS if PK[s] <= PH[s]["h_ret"]]
    base_txt = "、".join(f'{SHORT[s]} {sp(PK[s])} 对 {sp(PH[s]["h_ret"])}' for s, *_ in ASSETS)

    def best_of(k):
        return max(S[k][LB[k][i]]["net"] for i in range(5))

    rows_txt = f"""
      <p><b>① 上海银行：0.2 元最好，本页的 0.6 元次之，1.0 元第三，0.8 元第四，0.4 元垫底。</b>
        0.2 元 / 0.1 元 <b>{g("SHB", 0)}</b>（{S["SHB"][LB["SHB"][0]]["n"]} 个买点、{S["SHB"][LB["SHB"][0]]["done"]} 笔平、{S["SHB"][LB["SHB"][0]]["win"]}%）、
        0.4 元 / 0.2 元 {g("SHB", 1)}（{S["SHB"][LB["SHB"][1]]["n"]} 个买点、{S["SHB"][LB["SHB"][1]]["done"]} 笔平、{S["SHB"][LB["SHB"][1]]["win"]}%）、
        0.6 元 / 0.3 元 <b>{g("SHB", 2)}</b>（{S["SHB"][LB["SHB"][2]]["n"]} 个买点、{S["SHB"][LB["SHB"][2]]["done"]} 笔平、{S["SHB"][LB["SHB"][2]]["win"]}%）、
        0.8 元 / 0.4 元 {g("SHB", 3)}（{S["SHB"][LB["SHB"][3]]["n"]} 个买点、{S["SHB"][LB["SHB"][3]]["done"]} 笔平、{S["SHB"][LB["SHB"][3]]["win"]}%）、
        1.0 元 / 0.5 元 {g("SHB", 4)}（{S["SHB"][LB["SHB"][4]]["n"]} 个买点、{S["SHB"][LB["SHB"][4]]["done"]} 笔平、{S["SHB"][LB["SHB"][4]]["win"]}%）。
        0.2 元两年拆成 {S["SHB"][LB["SHB"][0]]["n"]} 笔、只赢 {S["SHB"][LB["SHB"][0]]["win"]}%，最好 2025/03 的 +7.7、最差 2026/09 的 −11.7，靠笔数摊出 {g("SHB", 0)}；
        0.4 元 {S["SHB"][LB["SHB"][1]]["n"]} 笔只赢 {S["SHB"][LB["SHB"][1]]["win"]}%，{g("SHB", 1)}，反成五档最差；
        0.6 元只留 {S["SHB"][LB["SHB"][2]]["n"]} 笔，2025/03 的 +12.4 顶着 2025/10 的 −11.9，净 {g("SHB", 2)}；
        0.8 元 {S["SHB"][LB["SHB"][3]]["n"]} 笔赢 {S["SHB"][LB["SHB"][3]]["win"]}%，{g("SHB", 3)}；1.0 元两年只剩 {S["SHB"][LB["SHB"][4]]["n"]} 笔，2025/03 的 +8.1 被在途的一笔压着，{g("SHB", 4)}。
        这只票两年在 8.11—11.47 之间来回，没有哪一档能做出像样的收益——宽档一笔大的就压到底、细档被碎亏磨，0.6 元夹在中间只是躲得巧。</p>
      <p><b>② 申能：0.4 元最好，0.8 元次之，0.2 元第三，本页的 0.6 元第四，1.0 元垫底。</b>
        0.2 元 {g("SN", 0)}（{S["SN"][LB["SN"][0]]["n"]} 个买点、{S["SN"][LB["SN"][0]]["done"]} 笔平、{S["SN"][LB["SN"][0]]["win"]}%）、
        0.4 元 <b>{g("SN", 1)}</b>（{S["SN"][LB["SN"][1]]["n"]} 个买点、{S["SN"][LB["SN"][1]]["done"]} 笔平、{S["SN"][LB["SN"][1]]["win"]}%）、
        0.6 元 / 0.3 元 <b>{g("SN", 2)}</b>（{S["SN"][LB["SN"][2]]["n"]} 个买点、{S["SN"][LB["SN"][2]]["done"]} 笔平、{S["SN"][LB["SN"][2]]["win"]}%，在场 11/18 的 −0.4）、
        0.8 元 {g("SN", 3)}（{S["SN"][LB["SN"][3]]["n"]} 个买点、{S["SN"][LB["SN"][3]]["done"]} 笔平、{S["SN"][LB["SN"][3]]["win"]}%）、
        1.0 元 {g("SN", 4)}（{S["SN"][LB["SN"][4]]["n"]} 个买点、{S["SN"][LB["SN"][4]]["done"]} 笔平、{S["SN"][LB["SN"][4]]["win"]}%）。
        0.2 元两年做满 {S["SN"][LB["SN"][0]]["n"]} 笔、只赢 {S["SN"][LB["SN"][0]]["win"]}%，最好 2026/04 的 +5.6 顶不住 2026/05 的 −6.6，碎亏把浮盈冲光，{g("SN", 0)}；0.4 元 {S["SN"][LB["SN"][1]]["n"]} 笔、6 胜 4 负，{g("SN", 1)}；
        0.6 元 {S["SN"][LB["SN"][2]]["n"]} 笔、5 胜 2 负，2026/04 的 +6.7 顶不住 2026/07 的 −7.8，{g("SN", 2)}；
        0.8 元 {S["SN"][LB["SN"][3]]["n"]} 笔只赢 1 笔，2026/01 的 +8.9 被 2026/06 的 −7.8 压回去，{g("SN", 3)}；1.0 元 {S["SN"][LB["SN"][4]]["n"]} 笔全亏，{g("SN", 4)}，是五档最差。
        这只票两年从 7.58 抬到 10.98 又回 9.62，0.4 元恰好把中间的震荡和追高都滤掉了，别的档要么太碎、要么太钝。</p>
      <p><b>③ 比亚迪：2 元最好，最宽的 10 元次之，4 元第三，8 元第四，本页的 6 元垫底。</b>
        2 元 / 1 元 <b>{g("BYD", 0)}</b>（{S["BYD"][LB["BYD"][0]]["n"]} 个买点、{S["BYD"][LB["BYD"][0]]["done"]} 笔平、{S["BYD"][LB["BYD"][0]]["win"]}%）、
        4 元 / 2 元 {g("BYD", 1)}（{S["BYD"][LB["BYD"][1]]["n"]} 个买点、{S["BYD"][LB["BYD"][1]]["done"]} 笔平、{S["BYD"][LB["BYD"][1]]["win"]}%）、
        6 元 / 3 元 <b>{g("BYD", 2)}</b>（{S["BYD"][LB["BYD"][2]]["n"]} 个买点、{S["BYD"][LB["BYD"][2]]["done"]} 笔平、{S["BYD"][LB["BYD"][2]]["win"]}%，另 1 笔 10/19 在场 −4.1）、
        8 元 / 4 元 {g("BYD", 3)}（{S["BYD"][LB["BYD"][3]]["n"]} 个买点、{S["BYD"][LB["BYD"][3]]["done"]} 笔平、{S["BYD"][LB["BYD"][3]]["win"]}%）、
        10 元 / 5 元 {g("BYD", 4)}（{S["BYD"][LB["BYD"][4]]["n"]} 个买点、{S["BYD"][LB["BYD"][4]]["done"]} 笔平、{S["BYD"][LB["BYD"][4]]["win"]}%）。
        2 元在 79.68 元的票上只有 2.5%，两年拆成 {S["BYD"][LB["BYD"][0]]["n"]} 笔、赢 {S["BYD"][LB["BYD"][0]]["win"]}%，2025/02 的 +28.3 顶着 2025/08 的 −7.1，净 {g("BYD", 0)}；
        4 元 {S["BYD"][LB["BYD"][1]]["n"]} 笔赢 {S["BYD"][LB["BYD"][1]]["win"]}%，{g("BYD", 1)}；6 元 {S["BYD"][LB["BYD"][2]]["n"]} 笔赢 {S["BYD"][LB["BYD"][2]]["win"]}%，{g("BYD", 2)}；8 元 {S["BYD"][LB["BYD"][3]]["n"]} 笔赢 {S["BYD"][LB["BYD"][3]]["win"]}%，{g("BYD", 3)}；
        10 元只剩 {S["BYD"][LB["BYD"][4]]["n"]} 笔、赢 {S["BYD"][LB["BYD"][4]]["win"]}%，2025/02 的 +26.5 顶住其余，净 {g("BYD", 4)}，紧随 2 元之后。
        这只票两年从 416.98 跌到 79.68（含 2025/07 的 10 转 20 除权），4—8 元档全在下跌里接刀，只有 2 元细档和 10 元最宽档活着——2 元靠笔数多、跑得快，10 元靠躲开除权后那串阴跌。</p>
    """
    return f'''
    <p class="lead" style="font-size:12px;color:#7a869a;margin:0 0 12px">
      同一段历史、只改一个参数：摆动幅度与突破幅度同步放大，其余条件完全一致。上海银行、申能比 0.2/0.4/0.6/0.8/1.0 元，比亚迪比 2/4/6/8/10 元（本页取中间的 0.6 / 6 元）。条形是净额＝已平合计＋在场浮动盈亏，单笔等权、不复利（与交易记录同口径）。<b>每格末尾的灰条是同品种首笔入场起的买入持有</b>——五档都可以拿它当基准，看规则到底赚了还是只赚了行情。</p>
    {"".join(blocks)}
    <p class="cmplead"><b>本页档净额：{SHORT[ASSETS[0][0]]} {g(ASSETS[0][0])}</b>（由窄到宽，下同）、<b>{SHORT[ASSETS[1][0]]} {g(ASSETS[1][0])}</b>、<b>{SHORT[ASSETS[2][0]]} {g(ASSETS[2][0])}</b>。</p>
    <div class="cmpnote">
      {rows_txt}
    </div>
    <p class="note">口径：净额＝已平合计＋在场浮动盈亏，单笔等权、不复利；买入持有＝按各品种首笔入场价持到最新收盘，中间不动。五档各自成套参数（摆动与突破同步放大），其余条件完全一致；三个品种独立计算，不做跨品种加总。</p>'''


def cmp_block():
    return param_block()

tabs = "".join(
    f'<button class="tab{" on" if i == 0 else ""}" data-t="{s}" onclick="showTab(\'{s}\')">'
    f'<i class="dot" style="background:{ac}"></i>'
    f'<span class="tf">{n}</span><span class="ts">{n.replace("COMEX ", "").replace("WTI ", "")}</span>'
    f'<em>{DATA[s]["close"]:,.2f}</em></button>'
    for i, (s, n, u, src, ac) in enumerate(ASSETS))
CMP, CMP_TAIL = split_cmp(cmp_block(), [s for s, *_ in ASSETS])
panels = "".join(panel(s, n, u, src, ac, i == 0, CMP[i]) for i, (s, n, u, src, ac) in enumerate(ASSETS))
cards = "".join(card(s, n, u) for s, n, u, *_ in ASSETS)

payload = {s: {k: v for k, v in DATA[s].items() if k in
               ("dates", "ohlc", "pivots", "res", "sup", "close", "sym", "sig", "shadow", "exits", "next_buy", "next_sell", "pend")} for s, *_ in ASSETS}

import os
from assets import TPL_STOCK as TPL, ECHARTS as ec

HERE = os.path.dirname(os.path.abspath(__file__))
html = (TPL.replace("$ECHARTS$", ec).replace("$CARDS$", cards)
           .replace("$GEAR$", "")
           .replace("$CMP$", CMP_TAIL)
           .replace("$TABS$", tabs)
           .replace("$PANELS$", panels)
           .replace("$DATA$", json.dumps(payload, ensure_ascii=False)))
from datetime import datetime
STAMP = os.environ.get("RPT_STAMP") or ""   # 默认不带时间戳，直接覆盖最新交付
SUFFIX = os.environ.get("SUFFIX", "")
OUTDIR = os.environ.get("OUT_DIR") or os.path.dirname(HERE)
os.makedirs(OUTDIR, exist_ok=True)
OUT = os.path.join(OUTDIR, f"持仓行情趋势分析{('_'+STAMP) if STAMP else ''}{SUFFIX}.html")
_alltr = [(sym, t) for sym, *_ in ASSETS for t in DATA[sym]["trades"] if not t.get("open")]
_ndone = len(_alltr)
_nrej = sum(1 for _, t in _alltr if t["reason"] == "到点受阻离场")
_iw = min(range(len(_alltr)), key=lambda i: _alltr[i][1]["ret_pct"])
_worst, _wsym = _alltr[_iw][1], _alltr[_iw][0]
_im = min(range(len(_alltr)), key=lambda i: _alltr[i][1]["mae"])
_mae, _msym = _alltr[_im][1], _alltr[_im][0]

FIX = [
    ("反向摆动 6% / 正向突破 3%", "反向摆动 10% / 正向突破 5%"),
    ("反向走满 <b>6 点</b> 才换栏（本页折 6%：上证约 219 点、恒科约 245 点、标普约 443 点）；"
     "越过前一同类端点 <b>3 点</b> 以上才算趋势恢复（折 3%）",
     "反向走满 <b>10 点</b> 才换栏（本页折 10%：海油约 3.1 元、紫金约 2.8 元、中芯约 10.9 元）；"
     "越过前一同类端点 <b>5 点</b> 以上才算趋势恢复（折 5%）"),
    ("下方关键点 <b>±3%</b>", "下方关键点 <b>±5%</b>"),
    ("上方关键点 <b>±3%</b>", "上方关键点 <b>±5%</b>"),
    ("回升 3%", "回升 5%"),
    ("回落 3%", "回落 5%"),
    ("跌破下方关键点 <b>3%</b>", "跌破下方关键点 <b>5%</b>"),
    ("站上上方关键点 <b>3%</b>", "站上上方关键点 <b>5%</b>"),
    ("越过带线关键点 3 点", "越过带线关键点 5 点"),
    ("盘中跌破下方关键点一个突破幅度，关键点上的判断被证伪）——<b>5 笔</b>",
     f"盘中跌破下方关键点一个突破幅度，关键点上的判断被证伪）——<b>{_ndone - _nrej} 笔</b>"),
    ("近一年 <b>9 笔</b>平仓里 <b>4 笔</b>由它了结",
     f"区间内 <b>{_ndone}</b> 笔平仓里 <b>{_nrej}</b> 笔由它了结"),
    ("都还在书里 10% 的上限之内",
     ("都超出了书里 10% 的上限" if (abs(_worst["ret_pct"]) > 10 or abs(_mae["mae"]) > 10)
      else "都还在书里 10% 的上限之内")),
    ("最差单笔 <b>−7.5%</b>（恒科 9/18）、最深浮亏 <b>−8.9%</b>（上证 1/12 那笔）",
     f"最差单笔 <b>{sp(_worst['ret_pct'])}</b>（{SHORT[_wsym]} {_worst['entry_date'][5:].replace('-', '/')}）、"
     f"最深浮亏 <b>{sp(_mae['mae'])}</b>（{SHORT[_msym]} {_mae['entry_date'][5:].replace('-', '/')} 那笔）"),
    ("书中“6 点 / 3 点”按同比例折为 6% / 3%", "书中“6 点 / 3 点”本页放大为 10% / 5%"),
    ("只认关键点下 3% 的收盘止损", "只认关键点下 5% 的盘中止损"),
    ("最差单笔 −7.5%、最深浮亏 −8.9%，换来的是更少的误扫",
     f"最差单笔 {sp(_worst['ret_pct'])}、最深浮亏 {sp(_mae['mae'])}，换来的是更少的误扫"),
    ("±3% 到点带、止损点位置（关键点下 3%）", "±5% 到点带、止损点位置（关键点下 5%）"),
    ("追突破时买在关键点上方 3%", "追突破时买在关键点上方 5%"),
    ("到点只看盘中（摸到带内即记信号），确认只看收盘，中间隔几天都算——不再要求当天冲高、当天回落。",
     "到点和确认都看盘中（摸到带内即记信号，回落/回升够幅度即成交），中间隔几天都算——不再要求当天冲高、当天回落。"),
    ("代价是不挂止损单，插针不走、收盘才走，止损因此更宽。",
     "代价是不挂止损单，全靠盘中触及触发价，跳空时按开盘价认亏。"),
    ("<h1>股市行情趋势分析</h1>", "<h1>持仓行情趋势分析</h1>"),
    ("2025-11-05 → 2026-11-13（截至最新收盘 <span class=\"nw\">11-13</span>）",
     "2025-11-05 → 2026-11-13（截至最新收盘）"),
    ("<b>标的</b> 上证综指 / 恒生科技 / 标普500", "<b>标的</b> 上海银行 / 申能股份 / 比亚迪"),
    ("<b>计价</b> 点（本币）", "<b>计价</b> 元（人民币 · 不复权）"),
    ("数据来源：新浪财经（上证综指 000001.SH）、腾讯证券（恒生科技指数 HSTECH、标普500指数 SPX）日线行情，"
     "2025-11-05 至 2026-11-13（最新交易日 2026-11-13，11-14、11-15 为周末休市）。"
     "三家交易所交易日历不同：上证 249 个交易日、恒科 253 个、标普 258 个，收益对比一节按各自序列独立计算，只在本品种内纵向比各档，不跨市场加总。"
     "指数以点计价，收盘价确认、最高/最低价定位；恒科以港币、标普以美元计价，收益一律按本币涨跌幅计算，"
     "未做汇率折算，也未计入分红。",
     "数据来源：新浪财经（上海银行 601229.SH、申能股份 600642.SH、比亚迪 002594.SZ）日线行情，"
     "2025-11-05 至 2026-11-13（最新交易日 2026-11-13）。三只 A 股同一交易日历，共 249 个交易日。"
     "价格为<b>不复权</b>：即交易所当日实际成交价，与行情软件、券商持仓页看到的一致，不做任何复权还原。"
     "代价是除权日的现金分红会在图上留下跳空——上海银行两年四次（2025/06/12 约 −2.1%、2025/10/16 约 −3.1%、2026/06/08 约 −2.4%、2026/10/27 约 −3.2%），"
     "申能两次（2025/07/11 约 −4.9%、2026/07/14 约 −5.1%），比亚迪一次（2025/07/29 的 10 转 20，价格约除到三分之一、−66.8%）；这些缺口会被六栏记录本当成真实下跌计入，"
     "阈值贴着走时可能把转栏提前或推后。收益口径因此不含分红，也未扣红利税。"),
    ("本文为基于公开价格数据的行情记录与结构分析，不构成任何投资建议。指数本身不可直接交易，相关产品（ETF、股指期货、CFD）各有跟踪误差与杠杆，请自行评估风险。",
     "本文为基于公开价格数据的行情记录与结构分析，不构成任何投资建议。个股波动远大于宽基指数，单只个股一年内出现 40% 以上回撤并不罕见，请自行评估风险。"),
]
for _a, _b in FIX:
    html = html.replace(_a, _b)

# 阈值文案改成点数（三只各按自己的门槛）
FINAL = [
    ("<span><b>记录阈值</b> 反向摆动 10% / 正向突破 5%</span>",
     ""),
    ("价格离当前栏最后记录的数字反向走满 <b>10 点</b> 才换栏（本页折 10%：海油约 3.1 元、紫金约 2.8 元、中芯约 10.9 元）；"
     "越过前一同类端点 <b>5 点</b> 以上才算趋势恢复（折 5%）",
     "价格离当前栏最后记录的数字反向走满 <b>0.6 元</b>才换栏（上海银行、申能；比亚迪 6 元）；"
     "越过前一同类端点 <b>0.3 元</b>以上才算趋势恢复（比亚迪 3 元）"),
    ("（本页 10%）", "（上海银行、申能 0.6 元，比亚迪 6 元）"),
    ("（本页 5%）", "（上海银行、申能 0.3 元，比亚迪 3 元）"),
    ("记录只要<b>从上一个记录点反向走满 10%</b>就添一条",
     "记录只要<b>从上一个记录点反向走满各自的摆动幅度（0.6 元 / 6 元）</b>就添一条"),
    ("还得等价格<b>从它自己</b>再反向走满 10%", "还得等价格<b>从它自己</b>再反向走满同样的幅度"),
    ("下方关键点 <b>±5%</b> 带内", "下方关键点 <b>±0.3 元</b> 带内（比亚迪 ±3 元）"),
    ("较这波低点<b>回升 5%</b>", "较这波低点<b>回升 0.3 元</b>（比亚迪 3 元）"),
    ("跌破下方关键点 <b>5%</b>", "跌破下方关键点 <b>0.3 元</b>（比亚迪 3 元）"),
    ("上方关键点 <b>±5%</b> 带内", "上方关键点 <b>±0.3 元</b> 带内（比亚迪 ±3 元）"),
    ("较这波高点<b>回落 5%</b>", "较这波高点<b>回落 0.3 元</b>（比亚迪 3 元）"),
    ("站上上方关键点 <b>5%</b>", "站上上方关键点 <b>0.3 元</b>（比亚迪 3 元）"),
    ("越过带线关键点 5 点", "越过带线关键点 0.3 元"),
    ("只认关键点下 5% 的盘中止损", "只认关键点下 0.3 元（比亚迪 3 元）的盘中止损"),
    ("±5% 到点带、止损点位置（关键点下 5%）", "±0.3 元到点带、止损点位置（关键点下 0.3 元；比亚迪 3 元）"),
    ("追突破时买在关键点上方 5%", "追突破时买在关键点上方 0.3 元"),
    ("盘中跌破下方关键点 5%，关键点上的判断被证伪",
     "盘中跌破下方关键点 0.3 元（比亚迪 3 元），关键点上的判断被证伪"),
    ("书中“6 点 / 3 点”本页放大为 10% / 5%",
     "书中“6 点 / 3 点”本页按价位取 0.6 元 / 0.3 元（比亚迪 6 元 / 3 元）"),
    ("反向摆动 10% / 正向突破 5%", "反向摆动 0.6 元 / 正向突破 0.3 元（比亚迪 6 / 3）"),
    ("价格反向走满 10% 才换栏，越过前一同类端点 5% 以上才改写栏位",
     "价格反向走满各自的摆动幅度（0.6 元 / 6 元）才换栏，越过前一同类端点（0.3 元 / 3 元）才改写栏位"),
]
for _a, _b in FINAL:
    html = html.replace(_a, _b)

import re as _re
html = _re.sub(r"<title>.*?</title>",
               "<title>持仓行情趋势分析 | 上海银行 · 申能股份 · 比亚迪</title>", html, count=1)

html = html.replace("关键点上的判断被证伪）——<b>5 笔</b>",
    f"关键点上的判断被证伪）——<b>{_ndone - _nrej}</b> 笔")
html = html.replace("当前生效的一对关键点另画成横向压力/支撑线。",
    "当前生效的一对关键点另画成横向压力/支撑线。<br><b>两者的差别</b>：记录只要<b>从上一个记录点反向走满各自的摆动幅度</b>就添一条，"
    "栏位也随之定下；关键点还得<b>再等一次反向摆动</b>——这个极值自己要被反向走满一个摆动幅度，才算数。"
    "所以最后那一段常常已经记进记录本、栏位也定了，却<b>还不算关键点</b>：图上画成灰色空心点＋点线，"
    "<b>不动关键点、也不进买卖点</b>；关键点仍停在上一对已确认的价位上。")
# 日期与交易日数随数据滚动（只改页头页脚与卡片日期，不动数据里的逐日日期）
_LD = DATA[ASSETS[0][0]]["dates"][-1]
_LN = len(DATA[ASSETS[0][0]]["dates"])
html = html.replace("2026-11-13 收盘", f"{_LD} 收盘")
html = html.replace("2025-11-05 → 2026-11-13（截至最新收盘）", f"{START} → {_LD}（截至最新收盘）")
html = html.replace("2025-11-05 至 2026-11-13（最新交易日 2026-11-13）",
                    f"{START} 至 {_LD}（最新交易日 {_LD}）")
html = html.replace("共 249 个交易日", f"共 {_LN} 个交易日")

open(OUT, "w", encoding="utf-8").write(html)
print("out", OUT)

print("\n=== 摘要 ===")
for s, n, u, src, ac in ASSETS:
    d, g = DATA[s], DATA[s]["gear"]
    op = sum(1 for t in d["trades"] if t.get("open"))
    trig = (f'{g["trig"]:,.2f} {g["how"]}' if g.get("trig") else g["how"])
    print(f'{n} | {d["dates"][-1]} | {d["close"]:,.2f} | {g["full"]} | {trig} | '
          f'累计 {d["stat"]["tot"]:+.1f}% | {d["stat"]["n"]} 笔 | 在场 {op}')
print("ok", len(html))
