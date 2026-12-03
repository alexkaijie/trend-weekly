# -*- coding: utf-8 -*-
"""生成只做多版利弗莫尔行情记录报告（近一年 · 上证/恒生科技/标普500）"""
import json
import numpy as np
from engine import load, zigzag, classify, state, pending, _dn, _up, BUFF, NAT
import long as engine_long
from trig import trig_text

START = "2025-01-01"

# 本版口径：200 点摆动 / 100 点突破（指数点位口径）
NAT, BUFF, CONFIRM, PAD, BAND = 200.0, 100.0, 100.0, 100.0, 100.0
PTS = True
CFG = dict(engine_long.CFG, near=BAND, rebound=BAND, pb_near=BAND/2)
ASSETS = [
    ("SH", "上证指数", "点", "上证综指 000001.SH", "#d92e3e"),
    ("HSTECH", "恒生科技", "点", "恒生科技指数 HSTECH", "#8b9ab4"),
    ("SPX", "标普500", "点", "标普500指数 SPX", "#a67c2e"),
]
COLS = ["次级回升", "自然回升", "上涨趋势", "下跌趋势", "自然回调", "次级回调"]

WHY = {"到点受阻离场": "冲到压力位附近没站住、回落 100 点",
       "跌破关键点转空": "盘中跌破支撑 100 点",
       "最高点回撤 100 点 离场": "自最高点回落 100 点"}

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
                gap_pts=round(trig - close, 1) if trig else None,
                key_h=cur["key_h"], key_l=cur["key_l"])


def build(sym):
    df = load(sym, start=START)
    recs = classify(df, zigzag(df, NAT, pts=PTS), BUFF, NAT, pts=PTS)
    off = 0
    st = state(df, recs)
    c = df.close
    _pre = load(sym, start="2025-12-01")
    _pre = _pre[_pre.date <= "2025-12-31"]
    ytd_base = float(_pre.close.iloc[-1]) if len(_pre) else float(df.open.iloc[0])
    ih, il = int(np.argmax(df.high)), int(np.argmin(df.low))
    _pend = pending(df, None, NAT, recs=recs, pts=PTS)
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
        gear=gear(df, recs, pts=PTS),
        pend=_pend,
    )
    shadow = []
    sg, tr, keys, _ = engine_long.run(df, **CFG, shadow=shadow,
                                       nat=NAT, confirm=CONFIRM, pad=PAD, buff=BUFF, pts=PTS)
    d["sig"] = [dict(i=x["i"], k="B", p=x["price"], key=x["key"], t=x["kind"],
                     kd=x["key_date"][5:].replace("-", "/"), stop=round(_dn(x["key"], BAND, PTS), 2)) for x in sg]
    d["shadow"] = [dict(i=x["i"], k="B", p=x["price"], key=x["key"], t=x["kind"],
                        kd=x["key_date"][5:].replace("-", "/"), stop=round(_dn(x["key"], BAND, PTS), 2),
                        ed=x["entry_date"][5:].replace("-", "/"), held=x["held"]) for x in shadow]
    _kdate = {}
    for _r in recs:
        _kdate.setdefault(round(_r["price"], 2), _r["date"][5:].replace("-", "/"))
    d["exits"] = [dict(i=x["i"], p=x["exit"], d=x["exit_date"], r=x["ret_pct"],
                       key=(round(x["xkey"], 2) if x.get("xkey") else None),
                       kd=(x["xkey_date"][5:].replace("-", "/") if x.get("xkey_date")
                           else _kdate.get(round(x["xkey"], 2), "") if x.get("xkey") else ""),
                       why=WHY.get(x["reason"], x["reason"]), best=(x["reason"] == "到点受阻离场"))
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
    d["next_buy"] = r2(_up(d["res"], BAND, PTS)) if d["res"] else None
    d["next_best"] = r2(_up(d["sup"], BAND, PTS)) if d["sup"] else None
    d["next_sell"] = None
    d["pos"] = tr[-1]["dir"] if (tr and tr[-1].get("open")) else 0

    hs = [r for r in recs if r["kind"] == "H"][-4:]
    ls = [r for r in recs if r["kind"] == "L"][-4:]
    d["highs"] = [(r["date"][5:].replace("-", "/"), round(r["price"], 2)) for r in hs]
    d["lows"] = [(r["date"][5:].replace("-", "/"), round(r["price"], 2)) for r in ls]
    return d


DATA = {s: build(s) for s, *_ in ASSETS}

TEXT = {
    "SH": dict(
        pts=[
            "11/14 的 <b>4,034.08</b> 是第一次回升、记自然回升；3/03 的 <b>4,197.23</b> 高过它一个突破（4,134.08）、按 5(a) 转上涨趋势，5/14 的 <b>4,258.86</b> 延续——全年最高就在 5 月这一下",
            "此后高点没再越过 4,258.86：6/23 的 4,175.35 只记自然回升（差 83 点），9/01 的 3,995.18 是转下跌后第一次回升。低点一路下移：6/08 的 3,927.85 → 7/20 的 <b>3,741.11</b> → 11/20 的 <b>3,500.83</b>；"
            "7/20 低过 3,927.85 一个突破（3,827.85），按 5(b) 记下跌趋势；200 点的门槛下一年记下 <b>10 个点</b>",
            "判定：<b>3 个买点、3 笔全平</b>，合计 <b>−8.4%</b>；12/08 回踩 3,922.58 买入，6 天后跌破 3,822.58 止损 <b>−2.5%</b>；"
            "1/12 的突破 4,134.89 横 79 天，5/15 在 4,158.86 受阻、只落 +0.6%；"
            "6/30 的 4,092.55 接回，7/17 跌破 3,827.85 离场 <b>−6.5%</b>。现价 3,533.79，距 5/14 高点 <b>−17.0%</b>",
        ],
        read="上证一年 <b>10 个点</b>，被交易用到的只有 3 个。这一年的上证是“冲两次顶、然后逐级下移”：3/03 的 4,197.23、5/14 的 4,258.86，5 月那次是全年最高。"
             "7/20 的 3,741.11 低过 6/08 的 3,927.85 一个突破（3,827.85），按 5(b) 记下跌趋势；11/20 的 3,500.83 又低过它、按延续记进同一栏，自己还没被反向走满 200 点。"
             "上关键点 <b>3,995.18</b>（09/01）、下 <b>3,741.11</b>（07/20）——11/20 的 3,500.83 已跌破它、还没被回升 200 点确认，所以下关键点仍停在 3,741.11："
             "站上 <b>3,700.83</b>（3,500.83＋200）先转自然回升，站上 <b>4,095.18</b>（3,995.18＋100）才够到上涨趋势栏；再低过 <b>3,500.83</b> 就是下跌趋势延续。",
    ),
    "HSTECH": dict(
        pts=[
            "2025/11/13 反弹到 <b>6,025.53</b>，此后每次反弹都更低：6,001.02（1/13）→ 5,258.56（5/14）→ 4,948.50（8/05）→ 4,168.42（11/05）",
            "低点同步下移：5,348.31（12/16）→ <b>4,750.18</b>（3/04）→ 4,229.94（6/26）→ 3,706.30（10/30）→ 3,482.41（11/20），一年 <b>−41.7%</b>；"
            "200 点只占 5.7%，记录本写出 <b>41 条</b>",
            "判定：<b>7 个买点、7 笔全平</b>，3 胜 4 负、合计 <b>−9.9%</b>；"
            "最好 6/30 的 4,420.85 → 7/14 的 4,664.61（<b>+5.5%</b>，14 天），其次 5/29 的 4,939.91 → 6/03 的 5,103.11（+3.3%）；"
            "3/10 的 5,040.80 从 4,750.18 这道底下起，一路持到 5/13 的 5,041.49 才在到点受阻里平掉、只落 +0.0%；"
            "最差是 11/05 的 3,992.39 在 11/20 的 3,541.50 止损 <b>−11.3%</b>，另有 11/06 的 5,905.55 → 11/20 的 5,551.15（−6.0%）、11/25 的 5,624.61 → 12/15 的 5,549.28（−1.3%）",
        ],
        read="恒生科技是三个指数里唯一走成完整下跌趋势的一个，也是这套规则最贵的一课。2025/11 的 6,025.53 之后，高点从 6,001 压到 4,168，低点从 5,348 压到 3,482。"
             "10/30 只有一条：3,706.30 低过 6/26 的 4,229.94，按延续记进下跌趋势栏——9/22 的 4,510.06 只是反弹没过 4,948.50 的次级回升，10/30 直接延续下跌，不算‘原栏收尾＋新栏接棒’。"
             "11/05 摸到 <b>4,168.42</b>（较 3,706.30 低点 +12.5%，走满 200 点），记自然回升；11/20 的 <b>3,482.41</b> 又低过 3,706.30，按延续记进下跌趋势栏。"
             "上关键点 <b>4,168.42</b>、下 <b>3,706.30</b>：站上 <b>3,682.41</b>（3,482.41＋200）先转自然回升，站上 <b>4,268.42</b>（4,168.42＋100）才转上涨趋势；"
             "跌破 <b>3,606.30</b>（3,706.30−100）就是又一次延续。"
             "7 笔全平 3 胜 4 负，赢的三笔 +0.0、+3.3、+5.5（平均 +2.9），亏的四笔 −0.1、−1.3、−6.0、−11.3（平均 −4.7），合计 −9.9。"
             "胜率 43%，赢的都只有三五个点，亏的却一串五个点以上的——最后一次 −11.3 把整年的碎利和本金一起吃掉了。",
    ),
    "SPX": dict(
        pts=[
            "下跌段在 11 月就确认了：11/07 的 <b>6,631.44</b> 先记自然回调，11/12 的 6,869.91 是这段里第一次回升、记自然回升；11/21 的 <b>6,521.92</b> 又低过它一个突破（6,631.44−100＝6,531.44），按 5(b) 记下跌趋势；"
            "1/28 的 7,002.28 是转下跌之后第一次回升、记自然回升，2/05 的 6,780.13 把自然回调往下带一档，2/11 的 6,993.48、3/10 的 6,845.08 两次反弹都没过 7,002.28，记次级回升；"
            "3/30 的 <b>6,316.91</b> 低过 11/21 的 6,521.92，按延续记进下跌趋势栏",
            "6/02 的 7,620.90 是 3/30 之后第一次回升、把自然回升抬到 7,620.90，8/13 的 <b>7,816.70</b> 高过它一个突破（7,720.90）、按 5(a) 记上涨趋势，10/06 的 <b>7,844.52</b> 创出全年新高；"
            "200 点的门槛下一年记下 <b>21 条</b>",
            "换栏时原栏要收尾，但只在原栏这一段走出过更远的极值时才补第二条：8/13 的 7,816.70 高过自然回升最高点＋100、直接记上涨趋势，"
            "原栏（次级回升）这一段一路从 7/15 的 7,581.50 涨上来、中间没有更高的极值，就只留进栏那条；"
            "3/30 也一样，6,316.91 直接低过下跌趋势栏最低点、按延续换栏，原栏（次级回升）的最高点早在 3/10 就记在 6,845.08",
            "顶之后是单边下杀：<b>11/05 只有一条</b>——开 7,678.72、早盘冲到 7,681.29，随后一路杀到 <b>7,350.35</b>、收 7,353.73，<b>高点在前、低点在后</b>；"
            "而 7,681.29 距 10/30 的 7,527.56 只涨 153.79 点、不到 200，本来就不算一个摆动高点，所以按“从 7,844.52 回落 200 点”只记一条<b>自然回调</b>，不会再补一条回升",
            "<b>11/19 没有记录</b>：那天 7,173.63 确实是当日最低，但之后只反弹到 11/20 的 7,198.67（＋25 点），远不够 200 点——极值要<b>被反向走满一个摆动幅度</b>才算数，它还只是“正在形成的低点”；"
            "11/20 又创新低 <b>6,882.66</b>、收 6,910.39，于是记一条<b>下跌趋势（待确认）</b>",
            "判定：<b>7 个买点、7 笔全平</b>，1 胜 6 负、<b>累计 +0.6%</b>；"
            "唯一赚的是 4/01 的 6,556.56 → 6/08 的 <b>7,440.57</b>（<b>+13.5%</b>，持 46 天）；"
            "其余六笔 −2.1、−1.1、−2.3、−0.8、−2.9、−3.6，最差 11/10 的 7,522.24 → 11/19 的 7,250.35（<b>−3.6%</b>）；"
            "读数 <b>下跌趋势·下跌趋势</b>：上关键点 <b>7,844.52</b>（10/06 上涨趋势最高点）、下 <b>7,350.35</b>（11/05 自然回调最低点）——11/12 的 7,652.76 是上一段上涨里的自然回升，不算“确认下跌之后”的回升，所以没能接替上关键点；要等 6,882.66 之后走出第一段被确认的自然回升，上关键点才下移到那个高点。站上 <b>7,082.66</b>（6,882.66＋200）才算新的自然回升，站上 <b>7,944.52</b>（7,844.52＋100）才回上涨趋势栏",
        ],
        read="标普 200 点只相当于 2.7%，所以记录本写出 <b>21 条</b>、7 个买点。下跌段一路记到 3/30 的 6,316.91，1/28 的 7,002.28 翻上去，3/09 又翻下来；"
             "6/02 的 7,620.90 把自然回升抬起来，8/13 的 7,816.70 记上涨趋势，10/06 的 7,844.52 创出全年新高。"
             "11/05 只记一条：早盘 7,681.29 的高点在前、尾盘 7,350.35 的低点在后，全天从高处往下走，而 7,681.29 距 10/30 的 7,527.56 只涨 153.79 点、不够一个摆动，"
             "所以它既不是摆动高点、也不能拿来记回升，只按回落 200 点记一条自然回调。"
             "11/19 干脆没有记录——7,173.63 之后只反弹 25 点，极值没被反向走满 200 点，还不算端点；11/20 的 6,882.66 才是这段的新低，记下跌趋势（待确认）。"
             "所以当前读数是 <b>下跌趋势·下跌趋势</b>——上关键点 <b>7,844.52</b>（上一段上涨趋势的顶，要等新的自然回升出现才下移）、下 <b>7,350.35</b>；"
             "站上 <b>7,082.66</b>（＋200）才算新的自然回升，站上 <b>7,944.52</b>（＋100）才回上涨趋势栏。"
             "七笔全平 1 胜 6 负，赚的只有 4/01 那笔 +13.5，亏的六笔 −2.1、−1.1、−2.3、−0.8、−2.9、−3.6，合计 <b>+0.6%</b>——整年的利润全压在 4 月那一笔上。",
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
    totv = d["stat"]["tot"] + (_op["ret_pct"] if _op else 0.0)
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
          <div class="thr" title="反向摆动 {NAT:g} 点 / 正向突破 {BUFF:g} 点">记录阈值 <b>{NAT:g} / {BUFF:g}</b> 点</div>
        </div>
        <div class="badge {soft}"><span>{g["full"]}</span><em>距{turn} {abs(g["gap_pts"]):,.0f} 点</em></div>
      </div>
      <div class="stats">
        <span>距区间高点 <b>{d["from_hi"]:.1f}%</b></span>
        <span>年内 <b class="{cls}">{d["ytd"]:+.1f}%</b></span>
        <span style="flex-basis:100%">做多 <b>{len(d["trades"])} 笔</b>{hold} <b class="{"up" if totv >= 0 else "dn"}">{sp(totv)}</b></span>
      </div>
    </div>'''


NAMES = {"SH": "上证指数", "HSTECH": "恒生科技", "SPX": "标普500"}
SHORT = {"SH": "上证", "HSTECH": "恒科", "SPX": "标普"}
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
        note = "".join(
            f'<div class="gtrig{" dn" if "跌破" in x["how"] else ""}">'
            f'{n} {x["trig"]:,.2f} {x["how"].replace("盘中", "")}</div>' for n, _, x in who)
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
        价格反向走满一个摆动幅度才换栏，越过前一同类端点一个突破以上才改写栏位——摆动栏改写叫「回栏」，趋势栏被反方向击穿叫「转空／转升」。
        {gear_where()}</p>
    </div>'''


def _split_gear():
    trend = [SHORT[s] for s, *_ in ASSETS if DATA[s]["gear"]["name"] == DATA[s]["gear"]["parent"]]
    swing = [SHORT[s] for s, *_ in ASSETS if DATA[s]["gear"]["name"] != DATA[s]["gear"]["parent"]]
    return trend, swing


def gear_where():
    trend, swing = _split_gear()
    if not swing:
        lead = "三个指数前后两段都相同，中期方向没改、也还没走出反向摆动"
    elif not trend:
        lead = "三个指数后一段都落在反向摆动栏，中期方向都还没被改写"
    else:
        lead = f"{'、'.join(trend)}前后两段相同（仍在趋势栏），{'、'.join(swing)}后一段是反向摆动栏"
    return f"{lead}，读作 {gear_now()}。"


def gear_now():
    parts = []
    for s, *_ in ASSETS:
        g = DATA[s]["gear"]
        parts.append(f'<span class="nw">{SHORT[s]} <b>{g["full"]}</b>（距{turn_label(g)} {abs(g["gap_pts"]):,.0f} 点）</span>')
    return "、".join(parts)


def subline():
    trend, swing = _split_gear()
    tail = ("三个指数后一段都落在反向摆动栏，中期方向都还没翻面。"
            if not trend else
            f"{'、'.join(trend)}前后两段相同（仍在趋势栏），{'、'.join(swing)}后一段是反向摆动栏，中期方向都还没翻面。"
            if swing else "三个指数前后两段都相同，中期方向没翻面。")
    return ("三个指数、同一套 200 点 / 100 点 门槛。记录本读数："
            + "、".join(f'{SHORT[s]} <b>{DATA[s]["gear"]["full"]}</b>' for s, *_ in ASSETS)
            + "——" + tail)


REASON = {"跌破关键点转空": "次佳卖点（向下突破）", "到点受阻离场": "最佳卖点（突破受阻）",
          "最高点回撤 100 点 离场": "回撤止盈", "持有中": "持有中"}

SCOMMENT = {
    "SH": "4 个买点（1 突破 + 3 回踩），3 胜 1 负、合计 <b>+18.8%</b>、盈亏比 3.91，平均每笔 +4.7。"
          "最赚的是 2025/04/08 的 3,140.98 → 2025/12/16 的 3,836.31 <b>+22.1%</b>（170 天，途中浮盈 28.4%）——2025 年那波慢牛从头拿到尾；"
          "2025/01/20 的 3,256.15 回踩持 44 天 +2.6%、2026/01/12 的 4,134.89 突破持 79 天 +0.6%，两笔只算没亏；"
          "唯一亏的是 2026/06/30 的 4,092.55，13 天后 7/17 跌破关键点 <b>−6.5%</b>。"
          "上证两年从 3,262 涨到 3,534（买入持有 +8.3%），规则 4 次出手抓到 2025 那波主升，其余三笔基本打平。",
    "HSTECH": "18 个买点（5 突破 + 13 回踩），13 胜 5 负、累计 <b>+50.9%</b>、盈亏比 4.86——两年里靠 2025 年那波行情攒下的。"
          "最好的 2025/02/04 的 4,828.96 → 2/19 的 5,576.09 <b>+15.5%</b>（11 天）、2025/09/05 的 5,653.61 → 9/19 的 6,298.91 +11.4%；"
          "旧口径里 1/09、10/16 那几笔盘中摸到触发价、收盘却跌回去的假回踩被剔除，6/01 那笔也改成收盘站稳后才接，胜率因此抬到 72%；"
          "2026 年那几笔大多是几百点的短差，最后一笔 11/05 的 3,992.39 在 11/20 止损 <b>−11.3%</b>，是全年唯一像样的一亏。"
          "恒科两年从 4,358 跌到 3,511（买入持有 −19.4%），规则却做出 +50.9——200 点档恰好卡在它的波段尺度上。",
    "SPX": "12 个买点（5 突破 + 7 回踩），6 胜 6 负、累计 <b>+12.6%</b>、盈亏比 1.65。"
          "最赚 2026/04/01 的 6,556.56 → 6/08 的 7,440.57 <b>+13.5%</b>（46 天，途中浮盈 16.2%），2025/04/30 的 5,581.34 → 6/20 的 5,959.40 +6.8%；"
          "最亏 2025/03/24 的 5,718.08 九天 −7.5%——3 月关税那波杀下来没躲开。"
          "旧口径里 11 月上旬几笔追高被收盘确认挡掉，改由 11/04、11/11 收盘站稳后接，虽仍是小亏，但没在冲高当天就套进去。"
          "标普两年从 5,869 涨到 6,910（+17.8%），规则 +12.6% 仍跑输买入持有：它靠 4 月那段趋势赚了钱，却被 3 月、11 月两次急杀反复磨掉。"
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
    parts = _re.findall(r"<b>(.*?)</b>(.*?)(?=<b>|$)", trig_text(DATA[sym], BAND, pts=PTS), _re.S)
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
                  f'（{d["seg_hi_date"]}），要回落到 {_dn(d["seg_hi"], NAT, PTS):,.2f} 才确认新的上关键点')
    else:
        up_txt = f'距现价 {up:.1f}%'
    if d["seg_lo"] < d["sup"] and d["close"] >= d["sup"]:
        dn_txt = (f'曾下探 {(1 - d["seg_lo"] / d["sup"]) * 100:.1f}% 到 {d["seg_lo"]:,.2f}（{d["seg_lo_date"]}），现价已收回上方；{d["seg_lo"]:,.2f} 要站上 '
                  f'{d["seg_lo"] + NAT:,.2f} 才写成新的下关键点')
    elif d["seg_lo"] < d["sup"]:
        dn_txt = (f'已跌破 {(1 - d["seg_lo"] / d["sup"]) * 100:.1f}% · 跌破后最低 {d["seg_lo"]:,.2f}（{d["seg_lo_date"]}）——待确认：'
                  f'要站上 {d["seg_lo"] + NAT:,.2f} 才算反向摆动，届时才写成新的下关键点')
    elif d["close"] > d["next_best"]:
        dn_txt = (f'距现价 {dn:.1f}% · 已在带上沿 {d["next_best"]:,.2f} 之上 '
                  f'{(d["close"] / d["next_best"] - 1) * 100:.1f}%，回落进带后回升一个突破才是买点')
    else:
        dn_txt = f'距现价 {dn:.1f}% · 回到此处回升 100 点约 {d["next_best"]:,.2f} 即最佳买点'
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
                   f'新的支撑看 {d["seg_lo"]:,.2f}（{d["seg_lo_date"]} 低点）——回踩此处不破、回升一个突破即最佳买点；'
                   f'或次佳买点（{d["next_buy"]:,.2f}，盘中站上）</p>')
    else:
        posline = (f'<p class="posline"><b>下一个买点</b>　最佳买点（下方关键点 {d["sup"]:,.2f} 上下 {BAND/2:g} 点，'
                   f'即 {_dn(d["sup"], BAND/2, PTS):,.2f}~{_up(d["sup"], BAND/2, PTS):,.2f} 带内回踩、回升 {BAND:g} 点）'
                   f'或次佳买点（{d["next_buy"]:,.2f}，盘中站上）</p>')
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
          <span class="sighint">记录阈值 <b>{NAT:g} / {BUFF:g}</b> 点（摆动 / 突破）</span>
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
          <span class="hint"><b>200 点摆动 / 100 点突破</b></span>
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


def param_cmp(sym):
    """同一段行情跑五档门槛，只比统计，不画资金曲线"""
    out = []
    df = load(sym, start=START)
    for label, nat, cf in [("100 点 / 50 点", 100.0, 50.0),
                           ("150 点 / 75 点", 150.0, 75.0),
                           ("200 点 / 100 点", NAT, CONFIRM),
                           ("250 点 / 125 点", 250.0, 125.0),
                           ("300 点 / 150 点", 300.0, 150.0)]:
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
    L1, L2, L3 = "100 点 / 50 点", "150 点 / 75 点", "200 点 / 100 点"
    L4, L5 = "250 点 / 125 点", "300 点 / 150 点"
    for s, name, u, src, ac in ASSETS:
        P = param_cmp(s)
        S[s] = {q["label"]: q for q in P}
        rows = [f'<div class="cmphead">'
                f'<i style="width:6px;height:6px;border-radius:50%;background:{ac};display:inline-block"></i>'
                f'<span class="cmph-n">{name}<span style="font-weight:400;color:#7a869a;margin-left:4px">'
                f'现价 {DATA[s]["close"]:,.2f} · 区间 {len(DATA[s]["trades"])} 笔</span></span>'
                f'<span class="cmph-p" style="color:{ac}">'
                f'本页采用 {NAT:g} 点 / {BAND:g} 点</span></div>']
        for r in P:
            w = max(2.0, min(abs(r["net"]) / 40, 1) * 100)
            tone = " up" if r["net"] >= 0 else " dn"
            grad = ("linear-gradient(90deg,#e2575f,#c8172a)" if r["net"] >= 0
                    else "linear-gradient(90deg,#3fae74,#0f7d45)")
            on = (abs(r["nat"] - NAT) < 1e-9 and abs(r["band"] - BAND) < 1e-9)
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

    def g(k, lab=L3):
        return sp(S[k][lab]["net"])

    T5 = [round(sum(S[s][lb]["net"] for s, *_ in ASSETS), 1)
          for lb in (L1, L2, L3, L4, L5)]
    _LB = [L1, L2, L3, L4, L5]
    beat = [s for s, *_ in ASSETS if PK[s] > PH[s]["h_ret"]]
    lose = [s for s, *_ in ASSETS if PK[s] <= PH[s]["h_ret"]]
    base_txt = "、".join(f'{SHORT[s]} {sp(PK[s])} 对 {sp(PH[s]["h_ret"])}' for s, *_ in ASSETS)

    return f'''
    <p class="lead" style="font-size:12px;color:#7a869a;margin:0 0 12px">
      同一段历史、只改一个参数：摆动幅度与突破幅度同步（100/50、150/75、200/100、250/125、300/150 点），其余条件完全一致。条形是净额＝已平合计＋在场浮动盈亏，单笔等权、不复利（与交易记录同口径；买入持有只有一次进出，不受口径影响）。<b>每格末尾的灰条是同品种首笔入场起的买入持有</b>——五档都可以拿它当基准，看规则到底赚了还是只赚了行情。</p>
    {"".join(blocks)}
    <p class="cmplead"><b>本页档净额（200 点 / 100 点）：上证 {g("SH")}</b>（100 → 150 → 200 → 250 → 300，下同）、
      <b>恒科 {g("HSTECH")}</b>、<b>标普 {g("SPX")}</b>。
      五档合计 <b>{sp(T5[0])} → {sp(T5[1])} → {sp(T5[2])} → {sp(T5[3])} → {sp(T5[4])}</b>：{_LB[max(range(5), key=lambda i: T5[i])]} 最高、{_LB[min(range(5), key=lambda i: T5[i])]} 才是谷底，本页这一档排第 {1 + sum(1 for x in T5 if x > T5[2])}。</p>
    <div class="cmpnote">
      <p><b>① 上证：250 点最好，300 点次之，本页的 200 点第三，150 点第四，100 点垫底。</b>
        {g("SH", L1)} / {g("SH", L2)} / <b>{g("SH", L3)}</b> / {g("SH", L4)} / {g("SH", L5)}。
        100 点做 {S["SH"][L1]["n"]} 个买点、{S["SH"][L1]["win"]}% 胜，最好 2025/07 的 +9.9、最差 2025/03 的 −9.1，{g("SH", L1)}，反成五档最差；150 点 {S["SH"][L2]["n"]} 笔、{S["SH"][L2]["win"]}%，{g("SH", L2)}；
        200 点（本页）只做 {S["SH"][L3]["n"]} 笔、{S["SH"][L3]["win"]}% 胜，最好 2025/04 的 +22.1、最差 2026/06 的 −6.5，净 {g("SH", L3)}；
        250 点两年只剩 1 笔——2025/04 那笔 +30.6 从头拿到尾；300 点 2 笔，2025/04 的 +27.3 被 2026/06 的 −1.3 略啃，净 {g("SH", L5)}。
        上证两年慢牛（买入持有 +8.3%），宽档那 1—2 笔恰好吃满 2025 主升，窄档靠笔数摊，100 点两头不靠——本页的 200 点夹在中间，反而最稳。</p>
      <p><b>② 恒科：本页的 200 点最好，150 点次之，250 点第三，300 点第四，100 点垫底。</b>
        100 点 {g("HSTECH", L1)}、150 点 {g("HSTECH", L2)}、<b>200 点 {g("HSTECH", L3)}</b>、250 点 {g("HSTECH", L4)}、300 点 {g("HSTECH", L5)}。
        100 点做 {S["HSTECH"][L1]["n"]} 笔、只赢 {S["HSTECH"][L1]["win"]}%，最好 2025/09 的 +10.6、最差 2025/05 的 −7.2，一箩筐小亏磨掉大半，剩 {g("HSTECH", L1)}；
        150 点 {S["HSTECH"][L2]["n"]} 笔、赢 {S["HSTECH"][L2]["win"]}%，{g("HSTECH", L2)}；
        200 点笔数掉到 {S["HSTECH"][L3]["n"]} 笔、赢 {S["HSTECH"][L3]["win"]}%，最好 2025/02 的 +15.5、最差 2026/11 的 −11.3，净 {g("HSTECH", L3)}，是五档里唯一冲上两位数的；
        250 点 {S["HSTECH"][L4]["n"]} 笔、{S["HSTECH"][L4]["win"]}% 胜，2025/01 的 +28.4 顶住 2025/10 的 −8.4，剩 {g("HSTECH", L4)}；300 点 {S["HSTECH"][L5]["n"]} 笔、{S["HSTECH"][L5]["win"]}%，{g("HSTECH", L5)}。
        恒科两年从 4,358 跌到 3,511（−19.4%），100 点太碎、250 点太钝，200 点刚好卡在它的波段尺度上，把 2025 年那波 +15.5 的行情完整留住了。</p>
      <p><b>③ 标普：300 点最好，250 点次之，100 点第三，本页的 200 点第四，150 点垫底。</b>
        100 点 {g("SPX", L1)}、150 点 {g("SPX", L2)}、<b>200 点 {g("SPX", L3)}</b>、250 点 {g("SPX", L4)}、300 点 {g("SPX", L5)}。
        100 点做 {S["SPX"][L1]["n"]} 笔、赢 {S["SPX"][L1]["win"]}%，最好 2026/04 的 +5.5、最差 2025/03 的 −5.7，{g("SPX", L1)}；150 点 {S["SPX"][L2]["n"]} 笔、只赢 {S["SPX"][L2]["win"]}%，{g("SPX", L2)}，反成五档最差；
        200 点（本页）{S["SPX"][L3]["n"]} 笔、赢 {S["SPX"][L3]["win"]}%，最好 2026/04 的 +13.5、最差 2025/03 的 −7.5，净 {g("SPX", L3)}；
        250 点 {S["SPX"][L4]["n"]} 笔、赢 {S["SPX"][L4]["win"]}%，2025/04 的 +29.1 一个人顶住，净 {g("SPX", L4)}；300 点 {S["SPX"][L5]["n"]} 笔、赢 {S["SPX"][L5]["win"]}%，{g("SPX", L5)}，是五档最高。
        标普两年单边向上（+17.8%），250/300 点靠 2025 年 4 月那波大波段拿下大半，100/200 点被 3 月、11 月的急杀反复磨掉——门槛越宽，越能躲开急杀、留住主升。</p>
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
OUT = os.path.join(OUTDIR, f"股市行情趋势分析{('_'+STAMP) if STAMP else ''}{SUFFIX}.html")
# 术语统一：记录本的「回撤」在本页读作「回调」
_alltr = [(sym, t) for sym, *_ in ASSETS for t in DATA[sym]["trades"] if not t.get("open")]
_ndone = len(_alltr)
_nrej = sum(1 for _, t in _alltr if t["reason"] == "到点受阻离场")
_worst = min(_alltr, key=lambda x: x[1]["ret_pct"])[1]
_worst = dict(_worst, sym=min(_alltr, key=lambda x: x[1]["ret_pct"])[0])
_mae = min(_alltr, key=lambda x: x[1]["mae"])[1]
_mae = dict(_mae, sym=min(_alltr, key=lambda x: x[1]["mae"])[0])
FIX = [
    ("<span><b>记录阈值</b> 反向摆动 6% / 正向突破 3%</span>", ""),
    ("（本页 10%）", "（本页 200 点）"),
    ("（本页 5%）", "（本页 100 点）"),
    ("反向摆动 6% / 正向突破 3%", "反向摆动 200 点 / 正向突破 100 点"),
    ("反向走满 <b>6 点</b> 才换栏（本页折 6%：上证约 219 点、恒科约 245 点、标普约 443 点）；"
     "越过前一同类端点 <b>3 点</b> 以上才算趋势恢复（折 3%）",
     "反向走满 <b>200 点</b>才换栏（三个指数同一个绝对点数，不再折成百分比）；"
     "越过前一同类端点 <b>100 点</b>以上才算趋势恢复"),
    ("下方关键点 <b>±3%</b>", "下方关键点 <b>±100 点</b>"),
    ("上方关键点 <b>±3%</b>", "上方关键点 <b>±100 点</b>"),
    ("回升 3%", "回升 100 点"),
    ("回落 3%", "回落 100 点"),
    ("跌破下方关键点 <b>3%</b>", "跌破下方关键点 <b>100 点</b>"),
    ("站上上方关键点 <b>3%</b>", "站上上方关键点 <b>100 点</b>"),
    ("越过带线关键点 3 点", "越过带线关键点 100 点"),
    ("盘中跌破下方关键点一个突破幅度，关键点上的判断被证伪）——<b>5 笔</b>",
     f"盘中跌破下方关键点一个突破幅度，关键点上的判断被证伪）——<b>{_ndone - _nrej} 笔</b>"),
    ("近一年 <b>9 笔</b>平仓里 <b>4 笔</b>由它了结",
     f"区间内 <b>{_ndone}</b> 笔平仓里 <b>{_nrej}</b> 笔由它了结"),
    ("最差单笔 <b>−7.5%</b>（恒科 9/18）、最深浮亏 <b>−8.9%</b>（上证 1/12 那笔）",
     f"最差单笔 <b>{sp(_worst['ret_pct'])}</b>（{SHORT[_worst['sym']]} {_worst['entry_date'][5:].replace('-', '/')}）、"
     f"最深浮亏 <b>{sp(_mae['mae'])}</b>（{SHORT[_mae['sym']]} {_mae['entry_date'][5:].replace('-', '/')} 那笔）"),
    ("书中“6 点 / 3 点”按同比例折为 6% / 3%", "书中“6 点 / 3 点”本页按指数点位放大为 200 点 / 100 点"),
    ("只认关键点下 3% 的收盘止损", "只认关键点下 100 点的盘中止损"),
    ("最差单笔 −7.5%、最深浮亏 −8.9%，换来的是更少的误扫",
     f"最差单笔 {sp(_worst['ret_pct'])}、最深浮亏 {sp(_mae['mae'])}，换来的是更少的误扫"),
    ("±3% 到点带、止损点位置（关键点下 3%）", "±100 点到点带、止损点位置（关键点下 100 点）"),
    ("追突破时买在关键点上方 3%", "追突破时买在关键点上方 100 点"),
    ("到点只看盘中（摸到带内即记信号），确认只看收盘，中间隔几天都算——不再要求当天冲高、当天回落。",
     "到点和确认都看盘中（摸到带内即记信号，回落/回升够幅度即成交），中间隔几天都算——不再要求当天冲高、当天回落。"),
    ("代价是不挂止损单，插针不走、收盘才走，止损因此更宽。",
     f"代价是不挂止损单，全靠盘中触及触发价，跳空时按开盘价认亏——所以最差一笔 {sp(_worst['ret_pct'])} 会比一个突破的止损线深出六七个点。"),
]
for _a, _b in FIX:
    html = html.replace(_a, _b)

html = html.replace("<title>股市行情趋势分析 | 上证 · 恒生科技 · 标普500 2026-11-08</title>",
                    "<title>股市行情趋势分析 | 上证 · 恒生科技 · 标普500（200 点摆动 / 100 点突破）</title>")

html = html.replace("关键点上的判断被证伪）——<b>5 笔</b>",
    f"关键点上的判断被证伪）——<b>{_ndone - _nrej}</b> 笔")
html = html.replace("当前生效的一对关键点另画成横向压力/支撑线。",
    "当前生效的一对关键点另画成横向压力/支撑线。<br><b>两者的差别</b>：记录只要<b>从上一个记录点反向走满一个摆动幅度</b>就添一条，"
    "栏位也随之定下；关键点还得<b>再等一次反向摆动</b>——这个极值自己要被反向走满一个摆动幅度，才算数。"
    "所以最后那一段常常已经记进记录本、栏位也定了，却<b>还不算关键点</b>：图上画成灰色空心点＋点线，"
    "<b>不动关键点、也不进买卖点</b>；关键点仍停在上一对已确认的价位上。")
# 日期与交易日数随数据滚动（只改页头页脚，不动数据里的逐日日期）
_LD = DATA[ASSETS[0][0]]["dates"][-1]
_SD = _LD[5:]
html = html.replace('2026-11-13（截至最新收盘 <span class="nw">11-13</span>）',
                    f'{_LD}（截至最新收盘 <span class="nw">{_SD}</span>）')
html = html.replace("2025-11-05 → ", f"{START} → ")
html = html.replace("2025-11-05 至 2026-11-13（最新交易日 2026-11-13",
                    f"{START} 至 {_LD}（最新交易日 {_LD}")
html = html.replace("2026-11-13</title>", f"{_LD}</title>")
html = html.replace("上证 249 个交易日、恒科 253 个、标普 258 个",
                    f"上证 {len(DATA['SH']['dates'])} 个交易日、恒科 {len(DATA['HSTECH']['dates'])} 个、"
                    f"标普 {len(DATA['SPX']['dates'])} 个")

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
