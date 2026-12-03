# -*- coding: utf-8 -*-
"""生成只做多版利弗莫尔行情记录报告（近一年 · 中国海油/紫金矿业/宁德时代/阳光电源/中芯国际/寒武纪 · 点数口径）"""
import json
import numpy as np
from engine import load, zigzag, classify, state, pending, _dn, _up, BUFF, NAT
import long as engine_long
from trig import trig_text

START = "2025-01-01"
RAW = True   # 不复权：交易所原始价

# 本版口径：点数（元）。海油、紫金 4 元摆动 / 2 元突破；宁德 40 元摆动 / 20 元突破；阳光 6 元摆动 / 3 元突破；中芯 8 元摆动 / 4 元突破；寒武纪 60 元摆动 / 30 元突破
PTS = True
PARAMS = {"CNOOC": (4.0, 2.0), "ZJKY": (4.0, 2.0), "CATL": (40.0, 20.0), "SUNGROW": (6.0, 3.0), "SMIC": (8.0, 4.0), "CAMBR": (60.0, 30.0)}
NAT, BUFF, CONFIRM, PAD, BAND = 4.0, 2.0, 2.0, 2.0, 2.0
CFG = dict(engine_long.CFG, near=BAND, rebound=BAND, pb_near=BAND/2)
ASSETS = [
    ("CNOOC", "中国海油", "元", "600938.SH · 沪市主板", "#d92e3e"),
    ("ZJKY", "紫金矿业", "元", "601899.SH · 沪市主板", "#a67c2e"),
    ("CATL", "宁德时代", "元", "300750.SZ · 深市创业板", "#1e9e7a"),
    ("SUNGROW", "阳光电源", "元", "300274.SZ · 深市创业板", "#e08a1e"),
    ("SMIC", "中芯国际", "元", "688981.SH · 科创板", "#2f6fd0"),
    ("CAMBR", "寒武纪", "元", "688256.SH · 科创板", "#8e44ad"),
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
    df = load(sym, start=START, raw=RAW)
    recs = classify(df, zigzag(df, nat, pts=PTS), buff, nat, pts=PTS)
    off = 0
    st = state(df, recs)
    c = df.close
    _pre = load(sym, start="2025-12-01", raw=RAW)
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
    "CNOOC": dict(
        pts=[
            "1/29 记 <b>36.90</b>，2/06 回落到 32.72；3/04 冲到 44.50、<b>当天</b>又回落到 39.07——同一天两条记录",
            "3/09 见顶 <b>44.54</b>，4/15 跌破 36.60 转下跌，7/02 见 <b>26.40</b>（距高点 −40.7%）；10/14 反弹到 36.14、11/17 又回落到 29.50——4 元门槛下全年 <b>14 条</b>",
            "判定：<b>6 个买点</b>（2 突破 + 4 回踩），3 胜 3 负、合计 <b>−5.0%</b>；"
            "最好 1/22 的 32.07 → 2/27 的 35.30（<b>+10.1%</b>，20 天），最差 3/30 的 41.99 → 4/08 的 36.51（<b>−13.1%</b>，6 天）",
        ],
        read="4 元在 30.53 元的海油上约合 <b>13.1%</b>，记录本全年 <b>14 条</b>。3/04 仍是同日双记录：冲到 44.50、当天回落到 39.07，一条进上涨趋势栏、一条进自然回调栏。"
             "6 个买点里 4 个是回踩（3/06 的 41.07、3/19 的 41.32、3/30 的 41.99、5/20 的 37.65），2 个是突破（1/22 的 32.07、3/02 的 39.46）。"
             "全年 <b>−5.0%</b>：前两笔吃到了 3 月主升——1/22 的 32.07 持 20 天到 2/27 的 35.30（<b>+10.1%</b>）、3/02 的 39.46 三天到 42.00（+6.4%），"
             "3/06 那笔回踩又收 +1.4%；但 3 月见顶之后的三笔 −1.0、−13.1、−9.0 把前面 17.9 个点的利润全吐回去，还倒亏 5 个点。"
             "回踩买点没错，错在接的位置——3/19、3/30 那两笔都买在 41 元上方，而那已是全年的顶。"
             "记录本读数 <b>下跌趋势·自然回调</b>：7/02 的 <b>26.40</b> 是这一段低点，10/14 反弹到 <b>36.14</b> 记自然回升（走满 4 元、离逆转线 45.66 还差 9.5 元），"
             "11/17 的 <b>29.50</b> 是趋势确认后的第一次回调、记自然回调，还没走满反向 4 元。"
             "上关键点 <b>36.14</b>（10/14）、下 <b>26.40</b>（7/02）：站上 <b>38.14</b>（36.14＋2）才转上涨趋势，跌破 <b>26.40</b> 就回下跌趋势栏；"
             "最佳买点仍在下方 24.40~28.40 那条带里——现价 30.29 高出带上沿 6.7%，得先回落进带。",
    ),
    "ZJKY": dict(
        pts=[
            "1/29 冲 <b>44.94</b> 见顶，2/06 回落到 35.50；3/02 的 40.90 是延续之后的第一次回升、记自然回升（逆转线在 44.94＋2＝46.94，还差 6 元）；3/23 又跌到 29.80、按 5(b) 翻回下跌趋势",
            "此后 24~36 之间反复：4/15 的 36.00 记自然回升，6/11 的 <b>26.80</b> 低过 29.80、续记下跌趋势栏，7/01 见 <b>24.42</b> 的一年低，8/06 反弹到 <b>35.80</b> 记自然回升；"
            "11/02 回落到 25.90、11/05 反抽 29.95（没越过 35.80，只记次级回升）、11/20 又跌破 24.42 到 <b>22.56</b>；4 元门槛下全年 <b>13 条</b>记录",
            "判定：<b>3 个买点</b>（1 突破 + 2 回踩），已平 2 笔 1 胜 1 负 <b>−0.2%</b>，另 1 笔 11/04 的 27.90 在场 <b>−14.9%</b>，净 <b>−15.1%</b>；"
            "最差 12/26 的 33.12 → 6/30 的 24.80（<b>−25.1%</b>，119 天），最好 7/02 的 26.80 → 8/25 的 33.47（<b>+24.9%</b>，38 天）",
        ],
        read="紫金在 4 元门槛下全年 <b>13 条</b>记录——它这一年先冲 44.94、再跌到 22.56，4 元约合现价的 17%，一个月未必够一条。"
             "3 个买点：12/26 的 33.12 是突破，7/02 的 26.80 与 11/04 的 27.90 都是“关键点＋2 元”的回踩。"
             "12/26 那笔最值得看：33.12 买入，1/29 最高浮盈 <b>+35.7%</b>，规则只认“跌破关键点”才走，"
             "一路扛到 6/30 才在 24.80 认亏 <b>−25.1%</b>（119 天）——浮盈 35 个点变成亏 25 个点，全在“再拿一会儿”里。"
             "7/02 的 26.80 买在 24.42 上方 2 元的带内，38 天吃到 <b>+24.9%</b>，是全年唯一像样的顺势单；"
             "11/04 的 27.90 接的是 25.90 回调低点上方 2 元，十三天后 11/20 又跌破 24.42，现在 <b>−14.9%</b>。"
             "两笔平仓相抵 −0.2，含在场 <b>−15.1%</b>。"
             "记录本读数 <b>下跌趋势·下跌趋势</b>：上关键点 <b>35.80</b>（08/06 自然回升最高点）、下 <b>24.42</b>（07/01 下跌趋势栏最低点）——"
             "11/20 的 22.56 已经低过 24.42、续记下跌趋势栏，但它自己还得站上 <b>26.56</b>（＋4）才写成新的下关键点；"
             "高过 <b>37.80</b>（35.80＋2）才翻上涨趋势。",
    ),
    "SUNGROW": dict(
        pts=[
            "6 元一档、突破 3 元，一年 <b>139 条记录</b>——4/09 见底 <b>52.98</b>，一路涨到 11/06 的 <b>209.88</b>（近四倍），"
            "2026 年又从高点跌回 70.41，距高点 <b>−66.5%</b>，一个完整的过山车",
            "上涨段记录密：8/19 的 99.92 记上涨趋势，9/08 冲到 <b>146.87</b>、9/29 到 169.80、11/06 见顶 <b>209.88</b>；"
            "11/05 的 181.31 从 200.11 回落 18.8 元、记下跌趋势，转势那一刻高点已现",
            "判定：<b>26 个买点</b>（10 突破 + 16 回踩），已平 26 笔 15 胜 11 负、合计 <b>+99.8%</b>，另 1 笔 11/03 的 72.03 在场 −2.2%，净 <b>+97.5%</b>；"
            "最好 8/29 的 99.55 → 9/19 的 141.07（<b>+41.7%</b>，15 天），最差 11/20 的 181.00 → 11/24 的 164.51（<b>−9.1%</b>，2 天）",
        ],
        read="6 元摆动在阳光电源现价 70.41 元上约合 <b>8.5%</b>，记录本两年写出 <b>139 条</b>——这只票波动极大，2025 年从 52.98 涨到 209.88、2026 年又跌回 70.41。"
             "26 个买点里 16 个是回踩、10 个是突破，绝大多数利润出自 2025 年 4—11 月那段主升："
             "4/25 的 58.50 持到 7/07 的 67.40（<b>+15.2%</b>）、8/08 的 81.09 到 8/27 的 95.55（+17.8%）、"
             "8/29 的 99.55 到 9/19 的 141.07（<b>+41.7%</b>，15 天）、9/24 的 152.32 到 161.88（+6.3%）、10/29 的 175.63 到 193.07（+9.9%）——"
             "这段越涨越买、每一笔回踩都接在关键点上方 3 元，把趋势从头吃到尾。"
             "11 月见顶之后的买点开始亏：11/13 的 190.23 三天 −6.6%、11/20 的 181.00 两天 <b>−9.1%</b>，均是跌破关键点认亏。"
             "26 笔已平 15 胜 11 负、合计 <b>+99.8%</b>、盈亏比 2.88，靠主升段的几笔大单撑起全部利润；"
             "同期若 1/20 的 77.20 买入不动、持到现在 70.41 只有 <b>−8.8%</b>——规则把过山车的上半段吃到了，下半段靠“跌破关键点就走”躲开。"
             "记录本读数 <b>下跌趋势·自然回调</b>：11/02 的 <b>62.00</b> 是本轮低点、记下跌趋势，11/05 反弹到 <b>91.30</b> 记自然回升，11/19 的 <b>69.41</b> 记自然回调；"
             "上关键点 <b>91.30</b>（11/05）、下 <b>62.00</b>（11/02）：站上 <b>94.30</b> 才转上涨趋势，跌破 <b>62.00</b> 就回下跌趋势栏。",
    ),
    "SMIC": dict(
        pts=[
            "8 元一档、突破 4 元，一年 <b>56 条记录</b>——7/10 冲到 <b>176.34</b>（全年最高），7/13 一天里先砸到 160.01、再反抽 172.44（<b>同一天两条，先低后高</b>）；"
            "10/23 跌到 <b>94.80</b>，距 7 月高点 <b>−46.2%</b>，随后一个月一路爬回 125",
            "11 月这段从 96.36 一路抬到 125.68：10/30 的 96.36 是最后一次回调，11/05 的 <b>113.84</b> 从 94.80 回升 19.04 元、记自然回升，"
            "11/13 的 <b>116.28</b> 高过它、未及一个突破，只把最高点再抬一档；11/20 的 <b>125.68</b> 高过 116.28＋4＝120.28，按 5(a) 记上涨趋势（待确认）",
            "判定：<b>13 个买点</b>（7 突破 + 6 回踩），已平 12 笔 5 胜 7 负、合计 <b>+2.4%</b>，另 1 笔 11/19 的 120.28 在场 <b>+4.3%</b>，净 <b>+6.7%</b>；"
            "最好 6/10 的 125.00 → 6/29 的 147.80（<b>+18.2%</b>，12 天），其次 10/26 的 103.13 → 11/09 的 109.49（+6.2%）、12/08 的 114.98 → 12/26 的 121.99（+6.1%）；"
            "最差 8/26 的 121.88 → 10/08 的 109.60（<b>−10.1%</b>，25 天），另有 7/22 的 156.00 → 7/24 的 145.31（−6.8%）、11/13 的 119.74 → 11/24 的 111.74（−6.7%）",
        ],
        read="8 元摆动在中芯只相当于 <b>6.4%</b>，记录本全年写出 <b>56 条</b>——是海油（14 条）的四倍，一年 252 个交易日平均 4.5 天记一条。"
             "7 月那段最典型：7/10 的 176.34 是全年最高，7/13 一天里先砸到 160.01（记自然回调）、再反抽到 172.44（记自然回升），"
             "7/30 跌破 121.82 转下跌，10/23 见 94.80（距高点 −46.2%）。"
             "13 个买点里 7 个是突破、6 个回踩：突破的是 11/06 的 125.10、1/05 的 129.50、4/27 的 114.32、5/20 的 132.12、5/25 的 141.63、7/09 的 170.88、11/19 的 120.28。"
             "十二笔平仓 5 胜 7 负：最好的一笔是 6/10 的 125.00 → 6/29 的 147.80（<b>+18.2%</b>，12 天），其次 10/26 的 103.13 → 11/09 的 109.49（+6.2%）、"
             "12/08 的 114.98 → 12/26 的 121.99（+6.1%）、5/25 的 141.63 → 5/27 的 150.00（+5.9%）、4/27 的 114.32 → 5/13 的 119.00（+4.1%）；"
             "亏的七笔从 −2.1% 到 <b>−10.1%</b>（8/26 的 121.88 → 10/08 的 109.60，25 天），另 7/22 的 156.00 → 7/24 的 145.31（−6.8%）、11/13 的 119.74 → 11/24 的 111.74（−6.7%）。"
             "十二笔相加 <b>+2.4%</b>——平均持 8 天，赢的五笔平均 +8.1%、亏的七笔平均 −5.4%，胜率 42%，刚好把亏的抵平。"
             "最后 11/19 在 120.28 接的那笔，两天涨到 125.46、浮盈 <b>+4.3%</b>，才把净额从 +2.4 抬到 <b>+6.7</b>。"
             "记录本读数 <b>上涨趋势·上涨趋势</b>：11/20 的 125.68 高过 116.28＋4＝120.28、按 5(a) 记上涨趋势（待确认）；"
             "上关键点 <b>116.28</b>（11/13 自然回升最高点）、下 <b>94.80</b>（10/23 下跌趋势栏最低点——转势那一刻沿用上一段的最低，要等确认上涨之后的第一段自然回调才下移）——"
             "跌破 <b>92.80</b>（94.80−2）才回下跌趋势栏。",
    ),
    "CATL": dict(
        pts=[
            "40 元摆动、20 元突破，两年 <b>18 条记录</b>——2025/04/07 见底 <b>209.11</b>，一路涨到 2026/05/07 的 <b>468.75</b>（翻倍多），"
            "随后掉头腰斩，11/20 跌到 <b>225.19</b>，距高点 <b>−51.4%</b>、年内 <b>−38.0%</b>，两年走完一整轮暴涨暴跌",
            "7 月那波见顶后的两笔追高单都吃到破位：5/29 的 423.00 → 7/08 的 361.49（<b>−14.5%</b>，27 天）、"
            "7/27 的 398.01 → 9/08 的 326.16（<b>−18.1%</b>，31 天），都在跌破关键点后才认",
            "判定：<b>7 个买点</b>（1 突破 + 6 回踩），全部平仓 3 胜 4 负、合计 <b>+23.4%</b>、盈亏比 1.67；"
            "最好 2025/08/29 的 299.99 → 10/31 的 389.08（<b>+29.7%</b>，39 天），最差 7/27 的 398.01 → 9/08 的 326.16（<b>−18.1%</b>，31 天）",
        ],
        read="40 元摆动在宁德时代现价 227.78 元上约合 <b>17.6%</b>，记录本两年只写出 <b>18 条</b>——是五只票里门槛最宽的一只，"
             "因为它单价高、波动也大；2025/04 见底 209.11，一路涨到 2026/05/07 的 468.75（翻倍多），随后腰斩回 225.19，距高点 <b>−51.4%</b>。"
             "7 个买点里只有 1 个突破（8/29 的 299.99），其余 6 个都是回踩：突破那笔持 39 天到 10/31 的 389.08（<b>+29.7%</b>），是全程最大一笔；"
             "回踩里 3/06 的 354.20 持到 5/15 的 428.08（+20.9%）也不错，但 5 月见顶后的两笔回踩——5/29 的 423.00（−14.5%）、7/27 的 398.01（−18.1%）——"
             "都在半山腰接刀、跌破关键点才走，把利润吐掉大半。"
             "三笔赢的平均 +19.5、四笔亏的平均 −8.7，7 笔相加 <b>+23.4%</b>。"
             "对照买入持有：5/08 的 241.08 拿到现在 227.78 是 <b>−5.5%</b>、途中最大回撤 <b>−52%</b>——规则靠“跌破关键点就走”在这轮过山车里守住了正收益。"
             "记录本读数 <b>下跌趋势·自然回调</b>：10/23 的 <b>216.51</b> 是本轮低点、记下跌趋势，11/05 反抽到 272.19 记自然回升，11/20 回落到 225.19 记自然回调；"
             "上关键点 <b>272.19</b>（11/05 自然回升高点）、下 <b>216.51</b>（10/23 低点）——盘中跌破 <b>216.51</b> 就回下跌趋势栏。",
    ),
    "CAMBR": dict(
        pts=[
            "60 元摆动、30 元突破，两年 <b>153 条记录</b>——2025/07/10 见底 <b>520.67</b>，一路疯涨到 2026/05/06 的 <b>1,966</b>（近四倍），"
            "随后腰斩回 11/20 的 <b>940</b>，距高点 <b>−53.2%</b>、年内 <b>−32.1%</b>，是六只票里波动最剧烈的一只",
            "全程 26 个买点：2025/08/12 的 765 突破 → 9/04 的 1,328.75（<b>+73.7%</b>，17 天）是最大一笔，"
            "9/08 的 1,245 → 9/16 的 1,468（+17.9%）、10/15 的 1,220 → 10/28 的 1,505（+23.4%）紧随其后，全吃在 2025 下半年那波主升",
            "判定：<b>26 个买点</b>（7 突破 + 19 回踩），已平 25 笔 15 胜 10 负、合计 <b>+120.3%</b>、盈亏比 2.79，"
            "另 1 笔 11/18 的 922.89 在场 −0.3%，净 <b>+120.0%</b>；最差 2025/01/07 的 695 → 1/16 的 583.80（<b>−16.0%</b>，7 天）",
        ],
        read="60 元摆动在寒武纪现价 920 元上约合 <b>6.5%</b>，记录本两年写出 <b>153 条</b>——这只票单价最高、波动也最猛，"
             "2025/07/10 从 520.67 起步、一路疯涨到 2026/05/06 的 1,966（近四倍），随后腰斩回 920，距高点 <b>−53.2%</b>。"
             "26 个买点里 7 个突破、19 个回踩：最大一笔是 8/12 的 765 突破，持 17 天到 9/04 的 1,328.75（<b>+73.7%</b>），"
             "吃满了 2025 下半年那波主升；10/15 的 1,220 → 10/28 的 1,505（+23.4%）、9/08 的 1,245 → 1,468（+17.9%）紧随其后。"
             "亏损的多是见顶后的回踩接刀：5/20 的 1,300 持 48 天到 7/28 的 1,126（−13.4%）、11/06 的 1,386 → 11/21 的 1,253（−9.6%），"
             "都在跌破关键点才走，亏得浅、没扛成深套。"
             "十五笔赢的平均 +12.5、十笔亏的平均 −6.7，25 笔相加 <b>+120.3%</b>，盈亏比 2.79。"
             "对照买入持有：1/07 的 695 拿到现在 920 是 <b>+32.4%</b>、途中最大回撤 <b>−58.9%</b>——规则 +120.3% 大幅跑赢，"
             "靠的就是暴涨段一路加仓、暴跌段靠“跌破关键点就走”躲开大半腰斩。"
             "记录本读数 <b>上涨趋势·次级回升</b>：11/19 的 <b>876</b> 是自然回调低点，11/20 回到 940 记次级回升；"
             "上关键点 <b>1,033.18</b>（11/13 上涨趋势高点）、下 <b>876</b>（11/19 低点）——站上 <b>1,033.18</b> 才回上涨趋势栏，"
             "在场那笔 11/18 的 922.89 浮亏 0.3%。",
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


NAMES = {"CNOOC": "中国海油", "ZJKY": "紫金矿业", "CATL": "宁德时代", "SUNGROW": "阳光电源", "SMIC": "中芯国际", "CAMBR": "寒武纪"}
SHORT = {"CNOOC": "海油", "ZJKY": "紫金", "CATL": "宁德", "SUNGROW": "阳光", "SMIC": "中芯", "CAMBR": "寒武"}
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
        tail.append("六只个股前后两段都相同，中期方向没翻面")
    return ("六只个股，各按自己的点数门槛（海油、紫金 4 元 / 2 元，宁德 40 元 / 20 元，阳光 6 元 / 3 元，中芯 8 元 / 4 元，寒武 60 元 / 30 元）。记录本读数："
            + "、".join(f'{SHORT[s]} <b>{DATA[s]["gear"]["full"]}</b>' for s, *_ in ASSETS)
            + "——" + "；".join(tail) + "。")


REASON = {"跌破关键点转空": "次佳卖点（向下突破）", "到点受阻离场": "最佳卖点（突破受阻）",
          "最高点回撤 3% 离场": "回撤止盈", "持有中": "持有中"}

SCOMMENT = {
    "CNOOC": "4 个买点（2 突破 + 2 回踩），3 胜 1 负、累计 <b>+18.3%</b>，平均每笔 +4.6。"
             "赢的三笔都在 2026 年 1—3 月的冲高段：1/22 的 31.72 → 2/27 的 35.30（<b>+11.3%</b>，20 天）、3/02 的 39.46 → 3/05 的 42.00（+6.4%，3 天）、"
             "3/11 的 41.03 → 3/16 的 41.66（+1.5%，4 天）；唯一亏单是 3/19 的 41.32，三天 −1.0。"
             "旧口径里 3/09 的 44.54 那笔已剔除：39.07 这个下关键点要到 3/09 盘中反弹满 4 元才确认，确认那一刻价格已经 44.54、远在买点带（39.07–41.07）之外，"
             "根本没有“回踩”可买，旧算法把同日双记录的两条关键点混作一条、提前 3 天用上了它。"
             "4/28 与 6/08 那两笔在旧口径里分别复用了已被跌破的 38.60、36.28 关键点：4/15 跌到 36.28 时 38.60 已经作废，"
             "新规要等新关键点确认后才允许再买，这两笔（−12.1、−5.6）因此不再成立——海油也由 −7.4 变成 <b>+18.3</b>。"
             "赢的合计 19.3、亏的合计 1.0：4 元门槛两年只在 2026 年 1—3 月触发 4 次，2025 年海油窄幅横盘，一次都没够着门槛。",
    "ZJKY": "5 个买点（3 突破 + 2 回踩），已平 4 笔 2 胜 2 负 <b>+36.5%</b>，另 1 笔 11/04 的 27.90 在场 −14.9%，含在场净额 <b>+21.6%</b>。"
            "最赚 2025/06/12 的 18.72 → 11/03 的 29.60 <b>+58.1%</b>（96 天，途中浮盈 74.4%）——2025 年那波主升从头拿到尾；"
            "7/23 的 33.35 是突破买点，23 天 +0.4%；"
            "亏的两笔：2025/12/31 的 34.65 扛 48 天 −4.0%、2026/04/01 的 33.86 扛 44 天 <b>−17.9%</b>——两次都买在 33 元上方、跌破关键点才认。"
            "旧口径 7/03 那笔 27.50 是在 26.80 已被跌破后复用旧关键点，新规作废，那笔 +21.7 也一并退出，改由 7/23 的突破接力。11/04 的 27.90 追在 25.90 上方 2 元，现在 −14.9%。宽门槛两年只给 5 次机会。",
    "SUNGROW": "27 个买点（13 突破 + 14 回踩），已平 26 笔 15 胜 11 负、合计 <b>+102.0%</b>、盈亏比 2.92，另 1 笔 11/03 的 72.03 在场 −2.2%，净 <b>+99.8%</b>。"
               "利润几乎全出自 2025 年 4—11 月那波从 52.98 到 209.88 的主升：4/25 的 58.50 → 7/07 的 67.40 <b>+15.2%</b>（47 天）、"
               "8/08 的 81.09 → 8/27 的 95.55 +17.8%、8/29 的 99.55 → 9/19 的 141.07 <b>+41.7%</b>（15 天，全程最大一笔）、"
               "10/29 的 175.63 → 11/03 的 193.07 +9.9%——每笔回踩都接在关键点上方 3 元，趋势从头吃到尾。"
               "11 月见顶后转亏：11/13 的 190.23 三天 −6.6%、11/20 的 181.00 两天 <b>−9.1%</b>（最差一笔），都是跌破关键点立刻认、没扛。"
               "对照买入持有：1/20 的 77.20 拿到现在 70.41 是 <b>−8.8%</b>——策略把上半段吃满、下半段靠“破关键点就走”躲开，才有了这 +102.0；"
               "在场那笔 11/03 的 72.03 浮亏 2.2%，是见顶后的第一笔回踩单。",
    "SMIC": "18 个买点（8 突破 + 10 回踩），17 笔平仓 8 胜 9 负、累计 <b>+17.9%</b>（另 1 笔 11/19 的 120.28 在场 <b>+4.3%</b>，净 <b>+22.2%</b>）。"
            "最好的两笔都是长持：2025/06/24 的 84.90 → 8/26 的 101.00 <b>+19.0%</b>（45 天）、2026/06/10 的 125.00 → 6/29 的 147.80 <b>+18.2%</b>（12 天）；"
            "最差 2026/08/26 的 121.88 → 10/08 的 109.60 <b>−10.1%</b>（25 天）；"
            "旧口径 10/21 那笔 126.00 是在 126.00 关键点已被跌破后复用，新规作废，改由 10/23 的新关键点 120.87 触发，结果 −8.6。"
            "八笔赢的合计 68.6、九笔亏的合计 −50.7——8 元门槛把最碎的回踩滤掉了，靠两笔趋势单把盈亏拉到 +17.9。",
    "CATL": "6 个买点（1 突破 + 5 回踩），全部平仓 2 胜 4 负、累计 <b>+15.6%</b>、盈亏比 1.44，平均每笔 +2.6。"
            "唯一一笔突破是 2025/08/29 的 299.99 → 10/31 的 389.08 <b>+29.7%</b>（39 天，最大一笔），"
            "回踩里 2026/03/06 的 354.20 → 5/15 的 428.08 <b>+20.9%</b>（46 天）紧随其后——两笔都吃在主升段；"
            "5 月见顶 468.75 之后接刀就亏：5/29 的 423.00 → 7/08 的 361.49 <b>−14.5%</b>、7/27 的 398.01 → 9/08 的 326.16 <b>−18.1%</b>（31 天，最差一笔），"
            "都是跌破关键点才认、没扛成深度套牢。旧口径 5/08 的 241.08 那笔在 238.03 已被跌破后复用旧关键点，新规作废，+7.8 也一并退出。"
            "两笔赢的合计 +50.6、四笔亏的合计 −35.0——40 元门槛把碎回踩滤得只剩 6 次，靠主升段那两笔把盈亏拉到 +15.6。"
            "宁德两年从 209.11 涨到 468.75 再腰斩回 227.78，买入持有从首笔 277.72 起算 <b>−18.0%</b>、途中最大回撤 <b>−52%</b>——规则守住了正收益，靠的正是“跌破关键点就走”。",
    "CAMBR": "26 个买点（8 突破 + 18 回踩），已平 25 笔 15 胜 10 负、合计 <b>+116.6%</b>、盈亏比 2.64，另 1 笔 11/18 的 922.89 在场 −0.3%，净 <b>+116.3%</b>。"
             "利润几乎全出自 2025 下半年那波主升：8/12 的 765 → 9/04 的 1,328.75 <b>+73.7%</b>（17 天，全程最大一笔）、"
             "10/15 的 1,220 → 10/28 的 1,505 <b>+23.4%</b>、9/08 的 1,245 → 9/16 的 1,468 +17.9%——三段回踩都接在关键点上方 30 元，趋势吃到尾。"
             "最差 2025/01/07 的 695 → 1/16 的 583.80 <b>−16.0%</b>（7 天，破关键点认）；见顶后的回踩单也亏：5/20 的 1,300 → 7/28 的 1,126 −13.4%（48 天）、"
             "11/06 的 1,386 → 11/21 的 1,253 −9.6%，都是跌破关键点才走、没扛成深套。"
             "十五笔赢的合计 +187.5、十笔亏的合计 −71.0——60 元门槛把最碎的回踩滤掉，靠主升段那几笔把盈亏比做到 2.64。"
             "寒武纪两年从 520.67 涨到 1,966 再腰斩回 920，买入持有 <b>+32.4%</b>、途中最大回撤 <b>−58.9%</b>——规则 +116.6% 大幅跑赢 84 个点，"
             "靠的是暴涨段吃满、暴跌段靠破关键点躲开大半，在场那笔浮亏 0.3% 无伤大局。",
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
    ps = [sum(out[s]["eq"][i] for s in out) / 3 for i in range(n)]
    ph = [sum(out[s]["hq"][i] for s in out) / 3 for i in range(n)]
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
TRIPLE = {"CNOOC": [(1, 0.5), (2, 1), (4, 2), (6, 3), (8, 4)],
          "ZJKY": [(1, 0.5), (2, 1), (4, 2), (6, 3), (8, 4)],
          "CATL": [(20, 10), (30, 15), (40, 20), (50, 25), (60, 30)],
          "SUNGROW": [(2, 1), (4, 2), (6, 3), (8, 4), (10, 5)],
          "SMIC": [(4, 2), (6, 3), (8, 4), (10, 5), (12, 6)],
          "CAMBR": [(40, 20), (50, 25), (60, 30), (70, 35), (80, 40)]}


def param_cmp(sym):
    """同一段行情跑五档门槛，只比统计，不画资金曲线"""
    out = []
    df = load(sym, start=START, raw=RAW)
    for nat, cf in TRIPLE[sym]:
        label = f"{nat:g} 元 / {cf:g} 元"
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

    tot5 = [alln(i) for i in range(5)]
    beat = [s for s, *_ in ASSETS if PK[s] > PH[s]["h_ret"]]
    lose = [s for s, *_ in ASSETS if PK[s] <= PH[s]["h_ret"]]
    base_txt = "、".join(f'{SHORT[s]} {sp(PK[s])} 对 {sp(PH[s]["h_ret"])}' for s, *_ in ASSETS)

    return f'''
    <p class="lead" style="font-size:12px;color:#7a869a;margin:0 0 12px">
      同一段历史、只改一个参数：摆动幅度与突破幅度同步放大，其余条件完全一致。海油、紫金比 1/0.5、2/1、4/2、6/3、8/4 元，宁德比 20/10、30/15、40/20、50/25、60/30 元，阳光比 2/1、4/2、6/3、8/4、10/5 元，中芯比 4/2、6/3、8/4、10/5、12/6 元，寒武比 40/20、50/25、60/30、70/35、80/40 元（各自的本页档居中）。条形是净额＝已平合计＋在场浮动盈亏，单笔等权、不复利（与交易记录同口径）。<b>每格末尾的灰条是同品种首笔入场起的买入持有</b>——五档都可以拿它当基准，看规则到底赚了还是只赚了行情。</p>
    {"".join(blocks)}
    <p class="cmplead"><b>净额：海油 {g("CNOOC")}</b>（由窄到宽，下同）、<b>紫金 {g("ZJKY")}</b>、<b>宁德 {g("CATL")}</b>、<b>阳光 {g("SUNGROW")}</b>、<b>中芯 {g("SMIC")}</b>、<b>寒武 {g("CAMBR")}</b>。</p>
    <div class="cmpnote">
      <p><b>① 海油：1 元最好，本页的 4 元第二，2 元第三，6 元第四，8 元垫底。</b>
        1 元 / 0.5 元 <b>{g("CNOOC", 0)}</b>（{S["CNOOC"][LB["CNOOC"][0]]["n"]} 笔、{S["CNOOC"][LB["CNOOC"][0]]["win"]}% 胜）、
        2 元 / 1 元 {g("CNOOC", 1)}（{S["CNOOC"][LB["CNOOC"][1]]["n"]} 笔、{S["CNOOC"][LB["CNOOC"][1]]["win"]}%）、4 元 / 2 元 {g("CNOOC", 2)}（{S["CNOOC"][LB["CNOOC"][2]]["n"]} 笔、{S["CNOOC"][LB["CNOOC"][2]]["win"]}%）、
        6 元 / 3 元 {g("CNOOC", 3)}（只剩 1 笔、−7.4）、8 元 / 4 元 {g("CNOOC", 4)}（同样 1 笔、−10.2）。
        1 元约合 3.3%，两年做 23 笔、赢 12 笔，最好 2026/01 的 +17.6、最差 2026/06 的 −13.1，靠频繁的小波段攒出 +18.7；
        2 元 9 笔赢 5 笔，+10.2；
        本页 4 元只剩 4 笔，前三笔吃到 2026 年 1—3 月那波 +11.3、+6.4、+1.5，最后一笔 −1.0，净 +18.3——关键点一被有效跌破就作废、只等新关键点，旧口径里 4/28 与 6/08 复用旧关键点的两笔（−12.1、−5.6）不再成立，3/09 那笔在未确认的关键点上追高 44.54 的单也一并剔除，这一档反而由亏转盈；
        再宽到 6 元、8 元，两年各只剩 1 笔，都买在 2026 年 1 月底那波冲高，一个 −7.4、一个 −10.2。</p>
      <p><b>② 紫金：2 元最好，本页的 4 元第二，1 元第三，6 元第四，8 元垫底。</b>
        1 元 / 0.5 元 {g("ZJKY", 0)}（{S["ZJKY"][LB["ZJKY"][0]]["n"]} 笔、{S["ZJKY"][LB["ZJKY"][0]]["win"]}%）、
        2 元 / 1 元 <b>{g("ZJKY", 1)}</b>（{S["ZJKY"][LB["ZJKY"][1]]["n"]} 笔、{S["ZJKY"][LB["ZJKY"][1]]["win"]}%）、4 元 / 2 元 {g("ZJKY", 2)}（{S["ZJKY"][LB["ZJKY"][2]]["n"]} 笔、含在场 −14.9）、
        6 元 / 3 元 {g("ZJKY", 3)}（只剩 1 笔、持有中）、8 元 / 4 元 {g("ZJKY", 4)}（同样 1 笔、持有中）。
        这只票两年从 15.00 涨到 44.94 再跌回 23.73，越宽进场越晚、扛得越深：
        1 元只相当于 4.2%，33 笔赢 15 笔，靠“错了立刻走”做到 +17.3；2 元 16 笔赢 8 笔，+31.4，反成五档最高；
        本页 4 元只给 5 次机会，2025/06 的 +58.1 顶住 2025/12 的 −4.0 与 2026/04 的 −17.9，再扣 11/04 在场的 −14.9，净 +21.6——旧口径 7/03 那笔 +21.7 是在 26.80 已被跌破后复用旧关键点，新规作废，只能等 7/23 的突破买点 +0.4 接力；
        6 元、8 元两年各只剩 1 笔，都买在 1 月底那波冲高的 41 元上方，现在一个 +16.0、一个 +5.5（都还是浮盈、没平）。
        越窄越靠笔数摊平、越宽越要扛住顶部那几刀，2 元这一档恰好两头都占一点。</p>
      <p><b>③ 宁德：30 元最好，本页的 40 元第二，60 元第三，50 元第四，20 元垫底。</b>
        20 元 / 10 元 {g("CATL", 0)}（{S["CATL"][LB["CATL"][0]]["n"]} 笔、{S["CATL"][LB["CATL"][0]]["win"]}%）、
        30 元 / 15 元 <b>{g("CATL", 1)}</b>（{S["CATL"][LB["CATL"][1]]["n"]} 笔、{S["CATL"][LB["CATL"][1]]["win"]}%）、
        40 元 / 20 元 <b>{g("CATL", 2)}</b>（{S["CATL"][LB["CATL"][2]]["n"]} 笔、{S["CATL"][LB["CATL"][2]]["win"]}%）、
        50 元 / 25 元 {g("CATL", 3)}（{S["CATL"][LB["CATL"][3]]["n"]} 笔、{S["CATL"][LB["CATL"][3]]["win"]}%）、
        60 元 / 30 元 {g("CATL", 4)}（{S["CATL"][LB["CATL"][4]]["n"]} 笔、{S["CATL"][LB["CATL"][4]]["win"]}%）。
        这只票两年从 209.11 翻倍到 468.75 再腰斩回 227.78，五档只有 30 元、40 元赚钱，其余三档全在做电梯：
        30 元 6 笔赢 4 笔（67%），8/29 那笔 +29.7 是全程最大，靠能进能出做到 +33.8，五档最高；
        本页 40 元 6 笔赢 2 笔，同样吃住 8/29 与 3/06 两笔主升、5 月后接刀亏 −14.5、−18.1，净 +15.6，居中；
        最窄的 20 元 16 笔赢 44%，碎回踩在主升段反复进出、见顶后又一路接刀，−4.7 垫底；
        50 元 3 笔 −4.6、60 元 4 笔 −2.0，宽到这程度只剩几次机会，错过 8 月主升、又在顶部接了回踩，白忙一场。
        同一段行情、同一套规则，30 元与 20 元两档差了 38.5 个点——这只票门槛既不能太窄（接刀）、也不能太宽（踏空），40 元这一档恰好卡在中间。
        而买入持有从首笔 277.72 拿到现在 227.78 是 <b>−18.0%</b>、途中最大回撤 <b>−52%</b>——五档里只有 30 元、40 元两档跑赢。</p>
      <p><b>④ 阳光：4 元最好，10 元第二，本页的 6 元第三，8 元第四，2 元垫底。</b>
        2 元 / 1 元 {g("SUNGROW", 0)}（{S["SUNGROW"][LB["SUNGROW"][0]]["n"]} 笔、{S["SUNGROW"][LB["SUNGROW"][0]]["win"]}%）、
        4 元 / 2 元 <b>{g("SUNGROW", 1)}</b>（{S["SUNGROW"][LB["SUNGROW"][1]]["n"]} 笔、{S["SUNGROW"][LB["SUNGROW"][1]]["win"]}%）、
        6 元 / 3 元 <b>{g("SUNGROW", 2)}</b>（{S["SUNGROW"][LB["SUNGROW"][2]]["n"]} 笔、含在场 −2.2）、
        8 元 / 4 元 {g("SUNGROW", 3)}（{S["SUNGROW"][LB["SUNGROW"][3]]["n"]} 笔、{S["SUNGROW"][LB["SUNGROW"][3]]["win"]}%）、
        10 元 / 5 元 {g("SUNGROW", 4)}（{S["SUNGROW"][LB["SUNGROW"][4]]["n"]} 笔、{S["SUNGROW"][LB["SUNGROW"][4]]["win"]}%）。
        这只票两年从 52.98 冲到 209.88 再跌回 70.41，五档全部赚钱、全靠 2025 年那段主升，差别只在接了多少回踩、躲开多少下跌：
        4 元 29 笔赢 61%，主升段每一笔回踩都接住、见顶后又够窄能早走，净 +126.3，五档最高；
        10 元 20 笔赢 55%，笔数少却笔笔抓大波段，+115.1；
        本页 6 元 27 笔赢 58%，8/29 那笔 +41.7 是全程最大，净 +97.5；8 元 26 笔 +97.1，与 6 元几乎一样；
        最窄的 2 元 36 笔只 +80.5——碎回踩太多，2026 年下跌段被反复接刀磨掉一块。
        同一段行情、同一套规则，五档从 +80.5 到 +126.3 差了 45.8 个点；而买入持有 1/20 的 77.20 拿到现在只有 <b>−8.8%</b>——这只票最考验的不是选档，是“破关键点就走”这条纪律。</p>
      <p><b>⑤ 中芯：最细的 4 元最好，10 元第二，本页的 8 元第三，6 元第四，12 元垫底。</b>
        4 元 / 2 元 <b>{g("SMIC", 0)}</b>（{S["SMIC"][LB["SMIC"][0]]["n"]} 买 {S["SMIC"][LB["SMIC"][0]]["win"]}%、在场 +8.3）、6 元 / 3 元 {g("SMIC", 1)}（{S["SMIC"][LB["SMIC"][1]]["n"]} 买 {S["SMIC"][LB["SMIC"][1]]["win"]}%、在场 +14.6）、
        8 元 / 4 元 <b>{g("SMIC", 2)}</b>（{S["SMIC"][LB["SMIC"][2]]["n"]} 买 {S["SMIC"][LB["SMIC"][2]]["win"]}%、在场 +4.3）、10 元 / 5 元 {g("SMIC", 3)}（{S["SMIC"][LB["SMIC"][3]]["n"]} 买 {S["SMIC"][LB["SMIC"][3]]["win"]}%、在场 +3.5）、
        12 元 / 6 元 {g("SMIC", 4)}（{S["SMIC"][LB["SMIC"][4]]["n"]} 买 {S["SMIC"][LB["SMIC"][4]]["win"]}%）。
        4 元只相当于 3.2%，中芯一天的振幅常在 4—5 元——细到这程度，等于每段回踩都接，25 个买点做到 +43.1；
        6 元 19 个买点只赢 8 笔，+12.0；本页 8 元 18 个买点、8 胜，+22.2；
        10 元 12 笔赢 6 笔，+31.2；最宽的 12 元只剩 9 笔、4 胜（44%），−3.5，反倒垫底。
        同一只票、同一段行情，4 元与 12 元两档差了 46.6 个点——参数不是微调，而是决定赚不赚。</p>
      <p><b>⑥ 寒武：越窄越好——40 元最好，50 元第二，本页的 60 元第三，70 元第四，80 元垫底。</b>
        40 元 / 20 元 <b>{g("CAMBR", 0)}</b>（{S["CAMBR"][LB["CAMBR"][0]]["n"]} 笔、{S["CAMBR"][LB["CAMBR"][0]]["win"]}%）、
        50 元 / 25 元 {g("CAMBR", 1)}（{S["CAMBR"][LB["CAMBR"][1]]["n"]} 笔、{S["CAMBR"][LB["CAMBR"][1]]["win"]}%）、
        60 元 / 30 元 <b>{g("CAMBR", 2)}</b>（{S["CAMBR"][LB["CAMBR"][2]]["n"]} 笔、含在场 −0.3）、
        70 元 / 35 元 {g("CAMBR", 3)}（{S["CAMBR"][LB["CAMBR"][3]]["n"]} 笔、{S["CAMBR"][LB["CAMBR"][3]]["win"]}%）、
        80 元 / 40 元 {g("CAMBR", 4)}（{S["CAMBR"][LB["CAMBR"][4]]["n"]} 笔、{S["CAMBR"][LB["CAMBR"][4]]["win"]}%）。
        这只票两年从 520.67 疯涨到 1,966 再腰斩回 920，是六只里波动最猛的一只，门槛越窄、能反复吃的波段越多：
        40 元 35 笔赢 51%，8/12 那笔 +73.7 是全程最大，靠高频进出攒出 +152.6，五档最高；
        50 元 27 笔赢 56%，+140.0；本页 60 元 25 笔赢 60%（胜率反而最高），+120.0，居中；
        70 元 22 笔 +109.8、80 元 19 笔 +104.2，宽到这程度只剩主升段几笔大的，接刀也少、但赚得也少。
        五档全是正收益、从 +104.2 到 +152.6 差 48.4 个点——差别只在多接了多少回踩，而买入持有 1/07 的 695 拿到现在 920 是 <b>+32.4%</b>、途中最大回撤 <b>−58.9%</b>，
        五档全线跑赢买入持有 70 个点以上——这只票靠的不是选档，而是“破关键点就走”把近四倍主升吃满、又把腰斩躲开大半。</p>
    </div>
    <p class="note">口径：净额＝已平合计＋在场浮动盈亏，单笔等权、不复利；买入持有＝按各品种首笔入场价持到最新收盘，中间不动。五档各自成套参数（摆动与突破同步放大），其余条件完全一致；六个品种独立计算，不做跨品种加总。</p>'''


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
OUT = os.path.join(OUTDIR, f"个股行情趋势分析{('_'+STAMP) if STAMP else ''}{SUFFIX}.html")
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
    ("<h1>股市行情趋势分析</h1>", "<h1>个股行情趋势分析</h1>"),
    ("2025-11-05 → 2026-11-13（截至最新收盘 <span class=\"nw\">11-13</span>）",
     "2025-11-05 → 2026-11-13（截至最新收盘）"),
    ("<b>标的</b> 上证综指 / 恒生科技 / 标普500", "<b>标的</b> 中国海油 / 紫金矿业 / 宁德时代 / 阳光电源 / 中芯国际 / 寒武纪"),
    ("<b>计价</b> 点（本币）", "<b>计价</b> 元（人民币 · 不复权）"),
    ("数据来源：新浪财经（上证综指 000001.SH）、腾讯证券（恒生科技指数 HSTECH、标普500指数 SPX）日线行情，"
     "2025-11-05 至 2026-11-13（最新交易日 2026-11-13，11-14、11-15 为周末休市）。"
     "三家交易所交易日历不同：上证 249 个交易日、恒科 253 个、标普 258 个，收益对比一节按各自序列独立计算，只在本品种内纵向比各档，不跨市场加总。"
     "指数以点计价，收盘价确认、最高/最低价定位；恒科以港币、标普以美元计价，收益一律按本币涨跌幅计算，"
     "未做汇率折算，也未计入分红。",
     "数据来源：新浪财经（中国海油 600938.SH、紫金矿业 601899.SH、宁德时代 300750.SZ、阳光电源 300274.SZ、中芯国际 688981.SH、寒武纪 688256.SH）日线行情，"
     "2025-11-05 至 2026-11-13（最新交易日 2026-11-13）。六只都是 A 股（海油、紫金沪市主板，宁德、阳光深市创业板，中芯、寒武科创板），同一交易日历，各约 450 个交易日。"
     "价格为<b>不复权</b>：即交易所当日实际成交价，与行情软件、券商持仓页看到的完全一致，不做任何复权还原。"
     "代价是除权日的现金分红会在图上留下跳空——海油两年四次（2025/07/11 约 −2.2%、2025/10/17 约 −2.5%、2026/07/10 约 −1.7%、2026/10/16 约 −2.4%），"
     "这几处缺口会被六栏记录本当真实下跌计入，阈值贴着走时可能把转栏提前或推后；"
     "紫金的三次除权（2025/06/13、2026/06/26、2026/08/21）缺口都在 1.4% 以内，几乎看不出来；"
     "阳光电源 2025/04/07 那根 −10.7% 的跳空含除权与当日大跌两重因素，是本页最刺眼的一处缺口；"
     "中芯两年没有除权，不复权价与前复权价完全一致，所以这一只的数字与复权口径下完全相同。"
     "宁德时代的几次大跳空（如 2025/04/07 的 −7.0%、2025/09/15 的 +6.5%）主要是当日大涨大跌、而非除权，40 元门槛下基本被吸收，影响很小。"
     "寒武纪 2026/05/08 有一次大比例送转除权（因子 1.49→1.0），不复权图上留下 <b>−34.8%</b> 的巨大跳空（1,868→1,217）——这是本页最刺眼的一处缺口，会被六栏当真实暴跌计入；"
     "好在这之后价格一路下行，60 元门槛下那几周的转栏差异对全年结果影响有限，但读图时要心里有数。"
     "收益口径因此不含分红，也未扣红利税。"),
    ("本文为基于公开价格数据的行情记录与结构分析，不构成任何投资建议。指数本身不可直接交易，相关产品（ETF、股指期货、CFD）各有跟踪误差与杠杆，请自行评估风险。",
     "本文为基于公开价格数据的行情记录与结构分析，不构成任何投资建议。个股波动远大于宽基指数，单只个股一年内出现 40% 以上回撤并不罕见，请自行评估风险。"),
]
for _a, _b in FIX:
    html = html.replace(_a, _b)

# 阈值文案改成点数（五只各按自己的门槛）
FINAL = [
    ("<span><b>记录阈值</b> 反向摆动 10% / 正向突破 5%</span>",
     ""),
    ("价格离当前栏最后记录的数字反向走满 <b>10 点</b> 才换栏（本页折 10%：海油约 3.1 元、紫金约 2.8 元、中芯约 10.9 元）；"
     "越过前一同类端点 <b>5 点</b> 以上才算趋势恢复（折 5%）",
     "价格离当前栏最后记录的数字反向走满 <b>4 元</b>才换栏（海油、紫金；宁德 40 元；阳光 6 元；中芯 8 元；寒武 60 元）；"
     "越过前一同类端点 <b>2 元</b>以上才算趋势恢复（宁德 20 元；阳光 3 元；中芯 4 元；寒武 30 元）"),
    ("（本页 10%）", "（海油、紫金 4 元，宁德 40 元，阳光 6 元，中芯 8 元，寒武 60 元）"),
    ("（本页 5%）", "（海油、紫金 2 元，宁德 20 元，阳光 3 元，中芯 4 元，寒武 30 元）"),
    ("记录只要<b>从上一个记录点反向走满 10%</b>就添一条",
     "记录只要<b>从上一个记录点反向走满各自的摆动幅度（4 元 / 40 元 / 6 元 / 8 元 / 60 元）</b>就添一条"),
    ("还得等价格<b>从它自己</b>再反向走满 10%", "还得等价格<b>从它自己</b>再反向走满同样的幅度"),
    ("下方关键点 <b>±5%</b> 带内", "下方关键点 <b>±2 元</b> 带内（宁德 ±20 元、阳光 ±3 元、中芯 ±4 元、寒武 ±30 元）"),
    ("较这波低点<b>回升 5%</b>", "较这波低点<b>回升 2 元</b>（宁德 20 元、阳光 3 元、中芯 4 元、寒武 30 元）"),
    ("跌破下方关键点 <b>5%</b>", "跌破下方关键点 <b>2 元</b>（宁德 20 元、阳光 3 元、中芯 4 元、寒武 30 元）"),
    ("上方关键点 <b>±5%</b> 带内", "上方关键点 <b>±2 元</b> 带内（宁德 ±20 元、阳光 ±3 元、中芯 ±4 元、寒武 ±30 元）"),
    ("较这波高点<b>回落 5%</b>", "较这波高点<b>回落 2 元</b>（宁德 20 元、阳光 3 元、中芯 4 元、寒武 30 元）"),
    ("站上上方关键点 <b>5%</b>", "站上上方关键点 <b>2 元</b>（宁德 20 元、阳光 3 元、中芯 4 元、寒武 30 元）"),
    ("越过带线关键点 5 点", "越过带线关键点 2 元"),
    ("只认关键点下 5% 的盘中止损", "只认关键点下 2 元（宁德 20 元、阳光 3 元、中芯 4 元、寒武 30 元）的盘中止损"),
    ("±5% 到点带、止损点位置（关键点下 5%）", "±2 元到点带、止损点位置（关键点下 2 元；宁德 20 元、阳光 3 元、中芯 4 元、寒武 30 元）"),
    ("追突破时买在关键点上方 5%", "追突破时买在关键点上方各自的突破幅度（2 元 / 20 元 / 3 元 / 4 元 / 30 元）"),
    ("盘中跌破下方关键点 5%，关键点上的判断被证伪",
     "盘中跌破下方关键点 2 元（宁德 20 元、阳光 3 元、中芯 4 元、寒武 30 元），关键点上的判断被证伪"),
    ("书中“6 点 / 3 点”本页放大为 10% / 5%",
     "书中“6 点 / 3 点”本页按价位取 4 元 / 2 元（宁德 40 元 / 20 元、阳光 6 元 / 3 元、中芯 8 元 / 4 元、寒武 60 元 / 30 元）"),
    ("反向摆动 10% / 正向突破 5%", "反向摆动 4 元 / 正向突破 2 元（宁德 40 / 20、阳光 6 / 3、中芯 8 / 4、寒武 60 / 30）"),
    ("价格反向走满 10% 才换栏，越过前一同类端点 5% 以上才改写栏位",
     "价格反向走满各自的摆动幅度（4 元 / 40 元 / 6 元 / 8 元 / 60 元）才换栏，越过前一同类端点（2 元 / 20 元 / 3 元 / 4 元 / 30 元）才改写栏位"),
]
for _a, _b in FINAL:
    html = html.replace(_a, _b)

html = html.replace("<title>股市行情趋势分析 | 上证 · 恒生科技 · 标普500 2026-11-08</title>",
                    "<title>个股行情趋势分析 | 中国海油 · 紫金矿业 · 宁德时代 · 阳光电源 · 中芯国际 · 寒武纪</title>")

html = html.replace("关键点上的判断被证伪）——<b>5 笔</b>",
    f"关键点上的判断被证伪）——<b>{_ndone - _nrej}</b> 笔")
html = html.replace("当前生效的一对关键点另画成横向压力/支撑线。",
    "当前生效的一对关键点另画成横向压力/支撑线。<br><b>两者的差别</b>：记录只要<b>从上一个记录点反向走满各自的摆动幅度</b>就添一条，"
    "栏位也随之定下；关键点还得<b>再等一次反向摆动</b>——这个极值自己要被反向走满一个摆动幅度，才算数。"
    "所以最后那一段常常已经记进记录本、栏位也定了，却<b>还不算关键点</b>：图上画成灰色空心点＋点线，"
    "<b>不动关键点、也不进买卖点</b>；关键点仍停在上一对已确认的价位上。")
# 日期与交易日数随数据滚动（只改页头页脚，不动数据里的逐日日期）
_LD = DATA[ASSETS[0][0]]["dates"][-1]
_SD = _LD[5:]
html = html.replace("2025-11-05 → 2026-11-13（截至最新收盘）",
                    f"{START} → {_LD}（截至最新收盘）")
html = html.replace("2025-11-05 至 2026-11-13（最新交易日 2026-11-13）。六只都是 A 股（海油、紫金沪市主板，宁德、阳光深市创业板，中芯、寒武科创板），同一交易日历，各约 450 个交易日。",
                    f"{START} 至 {_LD}（最新交易日 {_LD}）。六只都是 A 股（海油、紫金沪市主板，宁德、阳光深市创业板，中芯、寒武科创板），同一交易日历，"
                    f"海油 / 紫金 / 宁德 / 阳光各 {len(DATA['CNOOC']['dates'])} 个交易日、中芯 / 寒武 {len(DATA['SMIC']['dates'])} 个交易日。")
html = html.replace("2026-11-13</title>", f"{_LD}</title>")
html = html.replace(">股市行情趋势分析 | 上证 · 恒生科技 · 标普500",
                    ">个股行情趋势分析 | 中国海油 · 紫金矿业 · 宁德时代 · 阳光电源 · 中芯国际 · 寒武纪")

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
