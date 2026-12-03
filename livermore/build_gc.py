# -*- coding: utf-8 -*-
"""黄金 · 白银 · 原油报告：绝对点位口径（只做多）"""
import json
import numpy as np
from engine import load, zigzag, classify, state, pending, _up, _dn
import long as engine_long
from trig import trig_text

START = "2025-01-01"
PTS = True                    # 一律按绝对点位加减，不再用百分比

# 本版：每个品种单独一套点位门槛（反向摆动 / 突破确认与带宽，单位：美元）
PARAMS = {
    "GC": dict(nat=400.0, band=200.0),
    "SI": dict(nat=6.0, band=3.0),
    "CL": dict(nat=8.0, band=4.0),
}
NAT, BUFF = 400.0, 200.0      # 兼容旧引用，仅作缺省


def pset(sym):
    q = PARAMS[sym]
    return q["nat"], q["band"]


def CFG_OF(sym):
    return dict(engine_long.CFG, near=PARAMS[sym]["band"], rebound=PARAMS[sym]["band"],
                pb_near=PARAMS[sym]["band"]/2)
ASSETS = [
    ("GC", "COMEX 黄金", "美元/盎司", "COMEX GC 连续合约", "#a67c2e"),
    ("SI", "COMEX 白银", "美元/盎司", "COMEX SI 连续合约", "#8b9ab4"),
    ("CL", "WTI 原油", "美元/桶", "NYMEX CL 连续合约", "#d92e3e"),
]
COLS = ["次级回升", "自然回升", "上涨趋势", "下跌趋势", "自然回调", "次级回调"]


def nz(v, fmt="+.1f"):
    """负号统一用 U+2212，避免与 ASCII 连字符混排"""
    return f"{v:{fmt}}%".replace("-", "\u2212")

WHY = {"到点受阻离场": "冲到压力位附近没站住、回落一个突破幅度",
       "跌破关键点转空": "盘中跌破支撑一个突破幅度",
       "最高点回撤 5% 离场": "自最高点回撤一个突破幅度"}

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


def gear(df, recs, nat=None, buff=None, pts=True):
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
                key_h=cur["key_h"], key_l=cur["key_l"])


def build(sym):
    NAT, BUFF = pset(sym)
    BAND = BUFF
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
        gear=gear(df, recs, NAT, BUFF, pts=PTS),
        pend=_pend,
    )
    shadow = []
    sg, tr, keys, _ = engine_long.run(df, **CFG_OF(sym), shadow=shadow,
                                       nat=NAT, confirm=BUFF, pad=BUFF, buff=BUFF, pts=PTS)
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
    # 下一道门槛统一从页面显示的那一对关键点推出，避免与 keybar 的数字打架
    d["next_buy"] = round(_up(d["res"], BAND, PTS), 2) if d["res"] else None
    d["next_best"] = round(_up(d["sup"], BAND, PTS), 2) if d["sup"] else None
    d["next_sell"] = None
    d["pos"] = tr[-1]["dir"] if (tr and tr[-1].get("open")) else 0

    after = df[df.date > st["prev_low_date"]]
    if len(after):
        jl = int(np.argmin(after.low.values))
        d["seg_lo"] = round(float(after.low.iloc[jl]), 2)
        d["seg_lo_date"] = str(after.date.iloc[jl].date())[5:].replace("-", "/")
    else:
        d["seg_lo"], d["seg_lo_date"] = d["lo"], d["lo_date"]
    _afth = df[df.date > st["prev_high_date"]]
    if len(_afth):
        _jh = int(np.argmax(_afth.high.values))
        d["seg_hi"] = round(float(_afth.high.iloc[_jh]), 2)
        d["seg_hi_date"] = str(_afth.date.iloc[_jh].date())[5:].replace("-", "/")
    else:
        d["seg_hi"], d["seg_hi_date"] = d["hi"], d["hi_date"]

    hs = [r for r in recs if r["kind"] == "H"][-4:]
    ls = [r for r in recs if r["kind"] == "L"][-4:]
    d["highs"] = [(r["date"][5:].replace("-", "/"), round(r["price"], 2)) for r in hs]
    d["lows"] = [(r["date"][5:].replace("-", "/"), round(r["price"], 2)) for r in ls]
    return d


DATA = {s: build(s) for s, *_ in ASSETS}

TEXT = {
    "GC": dict(
        pts=[
            "400 美元一档、突破 200，全年 <b>10 笔</b>记录，趋势栏只留三条：1/29 冲上 <b>5,626.80</b>（全年最高）按 5(a) 转上涨；2/02 的 <b>4,423.20</b> 退回自然回调；"
            "3/23 的 <b>4,128.50</b> 按 5(b) 翻空，6/30 的 3,955.40 延续，11/20 的 <b>3,502.90</b> 记一条待确认的新低",
            "1/29 的 5,626.80 是全年头：前一段的自然回升是 4,398.00，它高过 4,398.00＋200＝4,598.00 一个突破、按 5(a) 逆转——<b>这一下就是全年最高</b>。"
            "可它没站住：2/02 直落 4,423.20，低过 5,626.80−400＝5,226.80，记自然回调；2/04 的 5,113.90 是第一次回升；"
            "3/02 的 5,434.10 把自然回升的最高点抬到 5,434.10，仍差 192.70 没够到 1/29 的高点",
            "3/23 的 <b>4,128.50</b> 低过 2/02 自然回调 4,423.20−200＝4,223.20，按 5(b) 翻回下跌；4/17 的 4,917.70 是第一次回升、把上关键点抬到 4,917.70；"
            "6/30 的 3,955.40 低过 4,128.50、按延续记进下跌趋势栏，自己也成了现在的下关键点；8/25 的 4,755.00 只够记自然回升"
            "（6/30 延续时自然栏被重置，它成了新的上关键点）；11/20 的 <b>3,502.90</b> 低过 3,955.40−200＝3,755.40，续记下跌趋势栏（待确认）",
            "判定：<b>2 个买点</b>（1 突破 + 1 回踩），<b>两笔都已平仓</b>，一赚一亏合计 <b>+9.5%</b>——"
            "12/12 站上 4,200.70 以 <b>4,309.20</b> 买入，33 天后 1/30 的 <b>5,410.40</b> 到点离场 <b>+25.6%</b>；"
            "3/24 在 <b>4,449.90</b> 接回，一路持到 11/18 的 3,735.70 才跌破关键点转空，<b>−16.1%</b>（170 天）；"
            "读数 <b>下跌趋势·下跌趋势</b>：上关键点 <b>4,755.00</b>（8/25 自然回升最高点）、下 <b>3,955.40</b>（6/30 下跌趋势栏最低点）——现价 3,538.50 已在下关键点之下，但还没从自己回升 400 美元（3,902.90），只能算待确认；距 1/29 高点 <b>−37.1%</b>",
        ],
    ),
    "SI": dict(
        pts=[
            "6 美元一档、突破 3 美元，一年 <b>40 笔记录</b>——12/29 的 <b>82.67</b> 按 5(a) 翻上涨，1/29 冲到 <b>121.78</b>，11/20 又跌到 <b>41.09</b>。"
            "6 美元在 120 附近只占 5%、在 41 已占 15%：同一把尺子，上半年嫌细、下半年嫌粗",
            "1 月是连续创新高：1/15 的 93.70、1/26 的 117.70、1/29 的 <b>121.78</b>。12/29 那天表上是两条：开盘冲到 <b>82.67</b>（记上涨趋势），随后杀到 <b>70.22</b>（记自然回调）——"
            "<b>顺序就是盘面的顺序</b>，先高后低。1/29 见顶后，2/02 一根砸到 <b>71.20</b>（<b>−41.5%</b>），因为 1/29 刚确认过延续、摆动名额被重置，"
            "这一跌只算“第一次回调”、记自然回调；真正的翻空在 2/06：<b>63.90</b> 低过 71.20−3＝68.20，按 5(b) 转下跌趋势",
            "2/25 的 <b>91.98</b> 高过 2/11 的自然回升 86.12＋3＝89.12、按 5(a) 记回上涨趋势，3/02 的 97.30 延续；"
            "3/03 的 78.06 记自然回调、3/04 的 87.07 记自然回升，3/09 回落到 <b>79.64</b> 没跌破 78.06、只记次级回调，3/10 的 90.39 又抬回自然回升；"
            "3/19 的 <b>65.55</b> 低过 78.06−3＝75.06、按 5(b) 翻回下跌、3/23 的 61.21 延续，"
            "4/17 的 <b>83.83</b> 再翻上去、5/13 的 90.11 延续，6/11 的 61.59 又翻下来——一年在趋势栏之间来回五次。"
            "此后一路下台阶：6/26 的 56.13、7/17 的 55.00；8/28 反弹到 <b>72.05</b> 只够记一条自然回升，"
            "11/20 探到 <b>41.09</b> 又低过 55.00、按延续记进下跌趋势栏，距 1/29 高点 <b>−66.3%</b>",
            "判定：<b>15 个买点</b>（8 回踩 + 7 突破），6 胜 9 负、<b>累计 −9.2%</b>、盈亏比 0.88——"
            "最赚的是 11/12 的 51.12 → 12/30 的 71.61 <b>+40.1%</b>（33 天，途中浮盈一度 61.7%）；"
            "最亏 8/19 的 66.73 → 10/30 的 52.00 <b>−22.1%</b>（52 天），另有 6/12 的 67.47 八天 <b>−13.2</b>、1/28 的 112.20 两天 −12.0、3/06 的 83.56 八天 −10.2。"
            "一笔 +40.1 抵掉其余十四笔合计 −49.3，末了仍差 9.2 个点",
        ],
    ),
    "CL": dict(
        pts=[
            "6 美元一档、突破 3 美元，一年 <b>51 条记录</b>——12/16 的 <b>54.89</b> 是表里第一条（下跌趋势延续，也是全年最低）；"
            "3/09 冲到 <b>119.48</b>（全年最高），3/10 一天砸回 <b>75.64</b>，回吐 43.84 美元、−36.7%",
            "54.89 之后并没有接着跌：12/16 见底后一路小步往上磨，两个多月只从 55 爬到 68，每次回撤都不到 6 美元，表上一条记录也没有——直到 3/02 一天引爆。转折在 3/02，一天记两条——先冲上 <b>75.33</b>（自然回升，高过 54.89＋6＝60.89），"
            "盘中又杀回 <b>69.20</b>（自然回调）；3/05 的 <b>82.16</b> 高过 75.33＋6＝81.33、低点 74.97 又抬在 69.20 之上，按 5(a) 记上涨趋势，3/09 直接跳到 <b>119.48</b>。"
            "从这一条起，下关键点脱离了 54.89",
            "3/10 的 75.64 记自然回调之后，价格就在 75—119 之间来回：3/16 的 99.95、3/19 的 100.48、3/31 的 106.86、4/07 的 <b>117.63</b> 一次次把反弹抬上去，"
            "3/18 的 91.45、3/23 的 84.37、4/17 的 80.56 又一次次把回落按下去——<b>51 条记录里有 29 条挤在 3/16—6/03 这段箱体里</b>，每隔三四天就是一次 6 美元以上的反向摆动。"
            "这三个月趋势栏一次没换：反弹始终没越过 119.48＋6＝125.48，回落始终没跌破 75.64−6＝69.64，来回记的全是自然与次级那四栏，上涨趋势一直挂着；"
            "箱体后段越收越窄，5/18 的 105.21、6/03 的 97.00 是最后两次上摸",
            "7/02 的 <b>67.04</b> 跌破 69.64，按 5(b) 翻回下跌，自己也成了新的下关键点（比 54.89 高 12.15）；7/23 的 93.50 记自然回升、7/28 的 77.78 记自然回调、8/05 的 74.24 再下一阶，"
            "9/15 的 <b>106.75</b> 高过 93.50＋6＝99.50、低点又远在 74.24 之上，按 5(a) 再翻上涨、上关键点抬到 106.75；10/06 的 86.86 记自然回调，"
            "11/20 的 <b>80.78</b> 低过 86.86−6＝80.86（只差 0.08 美元），按 5(b) 翻回下跌（待确认）。"
            "读数 <b>下跌趋势·下跌趋势</b>：上关键点 <b>106.75</b>（9/15 上涨趋势最高点）、下 <b>86.86</b>（10/06 自然回调最低点）——"
            "这条翻空要等它从 80.78 回升 6 美元到 86.78 才算确认，在那之前只能记“待确认”；现价 83.60，距 3/09 高点 <b>−30.0%</b>",
            "判定：6 美元一档全年给出 <b>6 个买点</b>（3 突破 + 3 回踩），4 胜 2 负、合计 <b>+15.6%</b>："
            "1/09 的 58.89 回踩买进、四天后在 59.20 到点受阻只落 <b>+0.5%</b>；"
            "1/29 站上 61.18 以 <b>64.18</b> 突破买入，24 天后 3/04 的 <b>74.80</b> 到点离场 <b>+16.6%</b>——6 美元档的全部利润都出自这一笔；"
            "3/06 再以 <b>85.16</b> 追进，3/09 盘中浮盈一度 <b>+40.3%</b>，3/10 一天砸回 83.00、倒亏 <b>−2.5%</b>；"
            "6/19 的 75.83 回踩两天就在 72.64 跌破关键点 <b>−4.2%</b>；9/09 的 96.50 突破持 33 天、10/26 在 100.92 离场 +4.6%；10/27 的 101.25 四天 +0.7%",
        ],
    ),
}

SCOMMENT = {
    "GC": "4 个买点（2 突破 + 2 回踩），3 胜 1 负、合计 <b>+40.7%</b>、盈亏比 6.12，平均每笔 +10.2。"
          "最赚的是 2025/03/18 的 3,009.90 → 2025/11/14 的 4,050 <b>+34.6%</b>（172 天，途中浮盈 46.1%）——2025 年那波主升从头吃到尾；"
          "2026/01/12 站上 4,598 突破再进，21 天后 2/02 在 4,909 到点离场 <b>+6.8%</b>（原口径能持到 1/30 的 5,410，因 1/29 那根高点开盘等于前收、先后无法证实而顺延确认，少赚一截）。"
          "两笔回踩：6/15 的 4,246 持 55 天 <b>+7.3%</b>、11/05 的 4,079 九天后跌破关键点 <b>−7.9%</b>。"
          "3/24 那笔曾因 3/23 低点 4,128.5 当天创低、当天用自身高点确认而被记成买点；新规下无效开盘日不当天确认，4,128.5 顺延到 3/25 才成立，3/24 那笔随之消失。"
          "两笔大的 +41.4 加 6/15 的 +7.3、抵掉 11/05 的 −7.9 剩 40.7：400/200 两年只做 4 次，钱几乎全是那两笔趋势单赚的。",
    "SI": "12 个买点（8 突破 + 4 回踩），7 胜 5 负、合计 <b>+56.1%</b>、盈亏比 2.24，平均每笔 +4.7。"
          "最赚的是 2025/03/27 的 34.20 → 2025/10/22 的 48.15 <b>+40.8%</b>（148 天，途中浮盈 57.2%），2025/11/28 的 56.77 → 2026/01/08 的 77.97 又吃一段 <b>+37.4%</b>（原口径 12/30 就到点，因 12/29 那根高点开盘等于前收而顺延到次日确认，多拿半个月）。"
          "2026 年 1 月冲顶路上，1/12 +8.3、1/22 +3.3 两笔接力；1/26 回踩已在场、次日回升达标，旧口径拖到 1/28 追到 112.20 两天亏 12.0 的接刀，新规不再重复。"
          "此后银价从 121.78 一路下台阶到 41，规则在 60—90 之间反复接刀，四笔回踩里 3/06 −10.2 最亏，5/06 +4.4、7/21 +0.5、8/04 +6.8 是正的；2/09、6/12 两笔旧口径的回踩因当天创极值、开盘又等于前收、先后无法证实，新规顺延确认后不再成立。"
          "8/19 的 66.73 → 10/30 的 52.00 <b>−22.1%</b>（52 天）最亏。"
          "两笔大的 +78.2 抵掉其余十笔的 −22.1，剩 56.1：6 美元在 121 的银价上只占 5%、在 41 已占 15%，越往上越松，越往下越被反复打脸。",
    "CL": "8 美元一档两年给出 5 个买点（3 回踩 + 2 突破），4 胜 1 负、合计 <b>+60.7%</b>、盈亏比 11.63，平均每笔 +12.1。"
          "三笔回踩：2025/04/17 的 62.29 持 42 天 <b>+12.4%</b>、2026/07/13 的 74.77 持 39 天 <b>+19.2%</b>、2026/11/12 的 87.88 四天后跌破关键点 <b>−5.7%</b>；"
          "两笔突破里最赚的是 2026/03/06 的 83.39 → 2026/04/08 的 110.32 <b>+32.3%</b>（22 天）——3 月那波从 75.64 一路冲到 119.48，8 美元档用 79.39 这个前高做关键点、突破买进后持到 110.32 到点受阻，主升段几乎吃满；"
          "另一笔 2026/09/10 的 97.50 持 33 天只落 <b>+2.5%</b>。"
          "旧的 6/3 档在 3/16—6/03 那段箱体里来回打脸、全年只有 −28.1%；放宽到 8 美元后，箱体里几十次来回全被过滤，5 次出手 4 次获利——门槛宽一档，反而避开了所有磨止损的追高单。",
}



def card(sym, name, unit):
    on = " on" if sym == ASSETS[0][0] else ""
    d = DATA[sym]
    t = TEXT[sym]
    _op = next((q for q in d["trades"] if q.get("open")), None)
    totv = d["stat"]["tot"] + (_op["ret_pct"] if _op else 0.0)
    up = d["d1"] >= 0
    cls = "up" if up else "dn"
    hold = "<i>·在场 1</i>" if d.get("pos") == 1 else ""
    g = d["gear"]
    soft = "b-soft-up" if g["parent"] == "上升趋势" else "b-soft-dn"
    turn = turn_label(g)
    return f'''
    <div class="card{on}" data-t="{sym}" role="button" tabindex="0" aria-pressed="{'true' if on else 'false'}"
         onclick="showTab('{sym}')" onkeydown="if(event.key==='Enter'||event.key===' '){{event.preventDefault();showTab('{sym}')}}">
      <div class="card-top">
        <div>
          <div class="cname">{name}<span class="unit">{unit}</span></div>
          <div class="price">{d["close"]:,.2f}
            <span class="chg {cls}">{nz(d["d1"], "+.2f")}</span>
          </div>
          <div class="thr" title="反向摆动 {PARAMS[sym]["nat"]:g} 美元 / 正向突破 {PARAMS[sym]["band"]:g} 美元">记录阈值 <b>{PARAMS[sym]["nat"]:g} / {PARAMS[sym]["band"]:g}</b> 美元</div>
        </div>
        <div class="badge {soft}"><span>{g["full"]}</span><em>距{turn} {abs(g["gap"]):.1f}%</em></div>
      </div>
      <div class="stats">
        <span>距区间高点 <b>{nz(d["from_hi"])}</b></span>
        <span>年内 <b class="{cls}">{nz(d["ytd"])}</b></span>
        <span style="flex-basis:100%">做多 <b>{len(d["trades"])} 笔</b>{hold} <b class="{"up" if totv >= 0 else "dn"}">{nz(totv)}</b></span>
      </div>
    </div>'''


NAMES = {"GC": "COMEX 黄金", "SI": "COMEX 白银", "CL": "WTI 原油"}
SHORT = {"GC": "黄金", "SI": "白银", "CL": "原油"}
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
      <p class="gnote">标签前段＝记录本里最新一个趋势栏的方向，后段＝当前摆动档；当前档本身就是趋势栏时两段相同——「下降趋势·下降趋势」＝趋势向下、眼下就停在下降趋势栏，「下降趋势·自然回升」＝趋势向下、眼下记在自然回升栏。
        价格反向走满一个「转向幅度」才换栏，越过前一同类端点一个「突破幅度」以上才改写栏位——摆动栏改写叫「回栏」，趋势栏被反方向击穿叫「转空／转升」。
        {gear_where()}</p>
    </div>'''


def _split_gear():
    trend, swing = [], []
    for s, *_ in ASSETS:
        g = DATA[s]["gear"]
        (trend if g["name"] == g["parent"] else swing).append(SHORT[s])
    return trend, swing


def gear_where():
    trend, swing = _split_gear()
    if not swing:
        lead = "、".join(trend) + "都还停在趋势栏本身，中期方向没被反向摆动改写"
    elif not trend:
        lead = "、".join(swing) + "都落在反向摆动栏，中期方向还没翻面"
    else:
        lead = ("、".join(trend) + "都还停在趋势栏本身，"
                + "、".join(swing) + "落在反向摆动栏，中期方向都还没翻面")
    return f"{lead}，读作 {gear_now()}。"


def gear_now():
    return "、".join(
        f'<span class="nw">{SHORT[s]} <b>{DATA[s]["gear"]["full"]}</b>'
        f'（距{turn_label(DATA[s]["gear"])} {abs(DATA[s]["gear"]["gap"]):.1f}%）</span>'
        for s, *_ in ASSETS)


def subline():
    gs = [(SHORT[s], DATA[s]["gear"]) for s, *_ in ASSETS]
    tot = " / ".join(nz(DATA[s]["stat"]["tot"]) for s, *_ in ASSETS)
    cnt = "、".join(f'{SHORT[s]} {len(DATA[s]["trades"])} 笔' for s, *_ in ASSETS)
    return ("黄金 400/200、白银 6/3、原油 8/4（美元）：" + cnt + "，已平 "
            + str(sum(DATA[s]["stat"]["n"] for s, *_ in ASSETS)) + " 笔，合计 "
            + tot + "——记录本读数："
            + "、".join(f'{n} <b>{g["full"]}</b>' for n, g in gs)
            + "。三只都在 11/18 跌破上一轮低点：3,744.60 破 3,955.40、44.98 破 55.00、82.38 破 87.13，"
              "按 6(e) 直接入下降趋势栏，同一天整齐地停在同一栏里。"
              "同一套「盘中摸到就算」的口径，差异只剩各自的美元点位。")


REASON = {"跌破关键点转空": "次佳卖点（向下突破）", "到点受阻离场": "最佳卖点（突破受阻）",
          "最高点回撤 3% 离场": "回撤止盈", "最高点回撤 5% 离场": "回撤止盈", "持有中": "持有中"}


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
    parts = _re.findall(r"<b>(.*?)</b>(.*?)(?=<b>|$)",
                         trig_text(DATA[sym], PARAMS[sym]["band"], pts=True, unit="美元"), _re.S)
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
                  f'（{d["seg_hi_date"]}），要回落到 {_dn(d["seg_hi"], PARAMS[sym]["nat"], PTS):,.2f} 才确认新的上关键点')
    else:
        up_txt = f'距现价 {up:.1f}%'
    if d["seg_lo"] < d["sup"] and d["close"] >= d["sup"]:
        dn_txt = (f'曾下探 {(1 - d["seg_lo"] / d["sup"]) * 100:.1f}% 到 {d["seg_lo"]:,.2f}（{d["seg_lo_date"]}），现价已收回上方；{d["seg_lo"]:,.2f} 要站上 '
                  f'{d["seg_lo"] + PARAMS[sym]["nat"]:,.2f} 才写成新的下关键点')
    elif d["seg_lo"] < d["sup"]:
        dn_txt = (f'已跌破 {(1 - d["seg_lo"] / d["sup"]) * 100:.1f}% · 跌破后最低 {d["seg_lo"]:,.2f}（{d["seg_lo_date"]}），'
                  f'要站上 {_up(d["seg_lo"], PARAMS[sym]["nat"], PTS):,.2f} 才确认新的下关键点')
    elif d["close"] > d["next_best"]:
        dn_txt = (f'距现价 {dn:.1f}% · 已在带上沿 {d["next_best"]:,.2f} 之上 '
                  f'{(d["close"] / d["next_best"] - 1) * 100:.1f}%，回落进带后回升 {PARAMS[sym]["band"]:g} 美元 才是买点')
    else:
        dn_txt = (f'距现价 {dn:.1f}% · 回到此处回升 {PARAMS[sym]["band"]:g} 美元 '
                  f'约 {d["next_best"]:,.2f} 即最佳买点')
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
        postxt = f"持多 {op['days']} 天 · {nz(op['ret_pct'])}"
    else:
        postxt = "空仓"
    ratio = st["pf"] if st["pf"] else "—"
    tot_cls = "up" if st["tot"] > 0 else "dn"
    if op:
        xk = _dn(d["sup"], PARAMS[sym]["band"], PTS)
        gap = (xk / d["close"] - 1) * 100
        rc = "up" if op["ret_pct"] >= 0 else "dn"
        posline = (f'<p class="posline on"><b>当前持仓</b>　{op["entry_date"][5:].replace("-", "/")} 以 '
                   f'<b>{op["entry"]:,.2f}</b> 买入　现价 {d["close"]:,.2f}（<b class="{rc}">{nz(op["ret_pct"])}</b>）'
                   f'　止损点 <b>{xk:,.2f}</b>（距现价 {nz(gap)}）　区间最高浮盈 <b>{op["mfe"]:+.1f}%</b></p>')
    elif d["close"] < d["sup"]:
        posline = (f'<p class="posline"><b>下一个买点</b>　先站回 {d["sup"]:,.2f}'
                   f'（现价还在其下 {(1 - d["close"] / d["sup"]) * 100:.1f}%），再按回踩买点算；'
                   f'或次佳买点（{d["next_buy"]:,.2f}，盘中站上）</p>')
    else:
        _b = PARAMS[sym]["band"]
        posline = (f'<p class="posline"><b>下一个买点</b>　最佳买点（{d["sup"]:,.2f} 上下 {_b/2:g} 美元 回踩、回升 {_b:g} 美元）'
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
            pc = nz(t["ret_pct"], "+.2f") + '<i class="fltag">浮</i>'
            xk = "—"
            rc = '<span class="holdtag">关注离场</span>'
        else:
            ex = t["exit_date"][2:].replace("-", "/")
            exv = f"{t['exit']:,.2f}"
            pc = nz(t['ret_pct'], "+.2f")
            xk = "—" if not t.get("xkey") else f"{t['xkey']:,.2f}"
            rc = REASON.get(t["reason"], t["reason"])
        rows.append(f'''<tr{rowcls}>
            <td><span class="dir {kc}">{kn}</span></td>
            <td class="dt">{t["entry_date"][2:].replace("-", "/")}</td>
            <td class="num">{t["entry"]:,.2f}</td>
            <td class="num dim">{t["key"]:,.2f}</td>
            <td class="num dim">{_dn(d["sup"], PARAMS[sym]["band"], PTS) if t.get("open") else t["stop"]:,.2f}</td>
            <td class="dt">{ex}</td>
            <td class="num">{exv}</td>
            <td class="num dim">{xk}</td>
            <td class="rc {"best" if t.get("reason") == "到点受阻离场" else "sec"}">{rc}</td>
            <td class="num {"up" if up else "dn"}"><b>{pc}</b></td></tr>''')
    return f'''
      <div class="sigblock">
        <div class="sighead"><h3>交易记录</h3>
          <span class="posbadge{' on' if pos == 1 else ''}">{postxt}</span>
          <span class="sighint">记录阈值 <b>{PARAMS[sym]["nat"]:g} / {PARAMS[sym]["band"]:g}</b> 美元（摆动 / 突破）</span>
        </div>
        {posline}
        <div class="sigstat">
          <div><em>已平仓</em><b>{st["n"]} 笔</b></div>
          <div><em>胜率</em><b>{st["win"]}%</b></div>
          <div><em>盈亏比</em><b>{ratio}</b></div>
          <div><em>累计</em><b class="{tot_cls}">{nz(st["tot"])}</b></div>
          <div><em>最大单笔</em><b class="{"up" if st["best"] >= 0 else "dn"}">{nz(st["best"])}</b></div>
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
    return f'''
    <div class="panel" id="p-{sym}"{' style="display:block"' if first else ""}>
      <h2 class="panel-h">行情趋势</h2>
      <div class="chart-head">
        <div class="ch-l"><span class="dot" style="background:{accent}"></span>{name}
          <span class="ch-sub">{src} · {unit}</span></div>
        <div class="ch-r">
          <span class="hint"><b>{PARAMS[sym]["nat"]:g} / {PARAMS[sym]["band"]:g} 美元</b></span>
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
          <p class="note">▲ 高点　▼ 低点　日期由新到旧　单位：{unit}　点击任一行可在图上定位　<b>浅色数字</b>＝已入册、但没越过趋势栏极值（或还没被反向确认），未定为关键点　<b>一栏两条</b>＝进栏的初始值＋这一段的最终极值（同向再创新极值只就地更新最终值，不另起一条）　<b>同一天两条</b>＝原栏先收尾、新栏再接棒</p>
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


# 五档点位：本页档居中，左右各两档（黄金步长 100/50，白银与原油步长 2/1）
TIERS = {"GC": [(200, 100), (300, 150), (400, 200), (500, 250), (600, 300)],
         "SI": [(2, 1), (4, 2), (6, 3), (8, 4), (10, 5)],
         "CL": [(2, 1), (4, 2), (6, 3), (8, 4), (10, 5)]}


def param_cmp(sym):
    out = []
    df = load(sym, start=START)
    for nat, cf in TIERS[sym]:
        label = f"{nat:g} / {cf:g} 美元"
        cfg = dict(engine_long.CFG, near=cf, rebound=cf, pb_near=cf/2)
        sg, tr, k, _ = engine_long.run(df, **cfg, nat=nat, confirm=cf, pad=cf, buff=cf, pts=True)
        st = engine_long.stats(tr)
        op = next((t for t in tr if t.get("open")), None)
        out.append(dict(label=label, n=len(sg), done=st["n"], win=st["win"], tot=st["tot"],
                        op=op, net=st["tot"] + (op["ret_pct"] if op else 0), nat=nat, band=cf))
    return out


def cmp_block():
    blocks, S = [], []
    for sym, name, unit, src, ac in ASSETS:
        d = DATA[sym]
        P = param_cmp(sym)
        pn = PARAMS[sym]
        rows = [f'<div class="cmphead">'
                f'<i style="width:6px;height:6px;border-radius:50%;background:{ac};display:inline-block"></i>'
                f'<span class="cmph-n">{name}<span style="font-weight:400;color:#7a869a;margin-left:4px">'
                f'现价 {d["close"]:,.2f} · 区间 {len(d["trades"])} 笔</span></span>'
                f'<span class="cmph-p" style="color:{ac}">'
                f'本页采用 {pn["nat"]:g} / {pn["band"]:g} 美元</span></div>']
        for r in P:
            w = max(2.0, min(abs(r["net"]) / 80, 1) * 100)
            tone = " up" if r["net"] >= 0 else " dn"
            op = r["op"]
            opline = (f'在场 {nz(op["ret_pct"])}' if op else "已平仓")
            on = (abs(r["nat"] - pn["nat"]) < 1e-9 and abs(r["band"] - pn["band"]) < 1e-9)
            mark = ' style="background:#fffdf3"' if on else ""
            tag = ('<span style="font-size:10px;font-weight:700;color:#8a6d1f;background:#f6e8bf;'
                   'border-radius:3px;padding:1px 5px;margin-left:6px">本页</span>' if on else "")
            em = (f'{r["n"]} 买点 · 已平 {r["done"]} · 胜率 {r["win"]}%' if r["done"]
                  else f'{r["n"]} 买点 · 持有中')
            rows.append(
                f'<div class="cmprow"{mark}><div class="cmn">{r["label"]}{tag}'
                f'<em>{em}</em></div>'
                f'<div class="cbars"><div class="cbar"><span class="cbl">净额</span>'
                f'<div class="ct"><i class="cf" style="width:{w:.1f}%;'
                f'background:{"linear-gradient(90deg,#e2575f,#c8172a)" if r["net"] >= 0 else "linear-gradient(90deg,#3fae74,#0f7d45)"}'
                f'"></i></div>'
                f'<b class="cv{tone}">{nz(r["net"])}</b><span class="cd">{opline}</span></div>'
                f'</div></div>')
        hv = (d["close"] / d["ohlc"][0][1] - 1) * 100
        hd = _mdd([q[1] / d["ohlc"][0][1] for q in d["ohlc"]])
        hw = max(2.0, min(abs(hv) / 80, 1) * 100)
        htone = " up" if hv >= 0 else " dn"
        rows.append(
            f'<div class="cmprow" style="border-top:1px dashed #dde4ee"><div class="cmn">买入持有'
            f'<em>全期不动 · {d["dates"][0].replace("-", "/")} 收盘买入</em></div>'
            f'<div class="cbars"><div class="cbar"><span class="cbl">同期不动</span>'
            f'<div class="ct"><i class="cf" style="width:{hw:.1f}%;'
            f'background:linear-gradient(90deg,#c3ccd9,#93a1b4)"></i></div>'
            f'<b class="cv{htone}">{nz(hv)}</b><span class="cd">回撤 {abs(hd):.1f}%</span></div>'
            f'</div></div>')
        blocks.append(f'<div class="cmp">{"".join(rows)}</div>')
        S.append(dict(sym=sym, name=name, P=P,
                      hold=(d["close"] / d["ohlc"][0][1] - 1) * 100,
                      hold_dd=_mdd([q[1] / d["ohlc"][0][1] for q in d["ohlc"]]),
                      pick=next(q for q in P if abs(q["nat"] - pn["nat"]) < 1e-9)))

    gcx, six, clx = S[0], S[1], S[2]

    def r5(x):
        return " → ".join(nz(q["net"]) for q in x["P"])

    def T(i):
        return round(sum(round(x["P"][i]["net"], 1) for x in S), 1)

    def dlt(i, jx):
        return round(jx["P"][i]["net"] - jx["P"][2]["net"], 1)

    mix = round(sum(round(x["pick"]["net"], 1) for x in S), 1)

    return f'''
    <p class="lead" style="font-size:12px;color:#7a869a;margin:0 0 12px">
      同一段历史、只改一个门槛：摆动与突破同步放大。黄金比 200/100、300/150、400/200、500/250、600/300（美元/盎司）；白银比 2/1、4/2、6/3、8/4、10/5，原油比 2/1、4/2、6/3、8/4、10/5（美元）。其余条件完全一致。条形是净额＝已平合计＋在场浮动盈亏，单笔等权、不复利（与交易记录同口径；买入持有只有一次进出，不受口径影响）。<b>每格末尾的灰条是同品种首日收盘起的买入持有</b>——五档都可以拿它当基准，看规则到底赚了还是只赚了行情。</p>
    {"".join(blocks)}
    <p class="cmplead"><b>同一段行情，五档门槛（净额）：</b>
      黄金 {r5(gcx)}、
      白银 {r5(six)}、
      原油 {r5(clx)}。
      <b>本页三格：</b>
      黄金 400/200 <b>{nz(gcx["pick"]["net"])}</b>、白银 6/3 <b>{nz(six["pick"]["net"])}</b>、原油 6/3 <b>{nz(clx["pick"]["net"])}</b>，
      三者合计 <b>{nz(mix)}</b>；另外四档全线分别是 {nz(T(0))}、{nz(T(1))}、{nz(T(3))}、{nz(T(4))}。
      同期买入持有（各格末尾灰条）分别为黄金 {nz(gcx["hold"])}、白银 {nz(six["hold"])}、原油 {nz(clx["hold"])}。
      <span style="color:#7a869a;font-weight:400">（条形与文字都是净额＝已平合计＋在场浮动盈亏；灰条是全期不动、按首日收盘买入，可当基准看）</span></p>
    <div class="cmpnote">
      <p><b>① 黄金：500/250 最好，600/300 次之，本页的 400/200 第三，300/150 第四，200/100 垫底。</b>
        200/100 {nz(gcx["P"][0]["net"])}（{gcx["P"][0]["n"]} 个买点、{gcx["P"][0]["win"]}% 胜）、
        300/150 {nz(gcx["P"][1]["net"])}（{gcx["P"][1]["n"]} 个、{gcx["P"][1]["win"]}%）、400/200 <b>{nz(gcx["P"][2]["net"])}</b>（{gcx["P"][2]["n"]} 个、{gcx["P"][2]["win"]}%）、
        500/250 <b>{nz(gcx["P"][3]["net"])}</b>（{gcx["P"][3]["n"]} 个、{gcx["P"][3]["win"]}%）、600/300 {nz(gcx["P"][4]["net"])}（{gcx["P"][4]["n"]} 个、{gcx["P"][4]["win"]}%）。
        200 美元在 2,600—5,600 的金价上只有 3.6—7.7%：两年拆出 13 笔、只赢 6 笔，最好 2025/01 的 +19.7、最差 2026/01 的 −7.7，靠笔数摊出 +16.9，五档最差；
        300/150 砍到 4 笔、赢 3 笔，2025/11 的 +18.4 顶住 2026/06 那笔 −10.1，剩 +35.6；
        400/200 的 4 笔：2025/03 的 +34.6 与 2026/01 的 +6.8 顶住，6/15 那笔 +7.3，只 11/05 一笔 −7.9，净 +40.7；
        500/250、600/300 两年各只剩 1 笔——都买在 2025 年 3—4 月那波主升的起点，一路拿到年底，一个 +57.5、一个 +53.7。
        门槛越宽笔数越少：宽档那 1 笔吃满 2025 主升，窄档靠 13 笔才摊出 +16.9，本页的 400/200 恰好落在中间，不最宽也不最窄。</p>
      <p><b>② 白银：2/1 最好，4/2 次之，本页的 6/3 第三，10/5 第四，8/4 垫底。</b>
        2/1 <b>{nz(six["P"][0]["net"])}</b>（{six["P"][0]["n"]} 个买点、{six["P"][0]["win"]}% 胜）、
        4/2 {nz(six["P"][1]["net"])}（{six["P"][1]["n"]} 个、{six["P"][1]["win"]}%）、6/3 {nz(six["P"][2]["net"])}（{six["P"][2]["n"]} 个、{six["P"][2]["win"]}%）、
        8/4 {nz(six["P"][3]["net"])}（{six["P"][3]["n"]} 个、{six["P"][3]["win"]}%）、10/5 {nz(six["P"][4]["net"])}（{six["P"][4]["n"]} 个、{six["P"][4]["win"]}%）。
        2/1 做了 25 笔、赢 12 笔，最好 2025/11 的 +26.5、最差 2026/02 的 −14.2——笔数最多，靠频繁的小波段攒出 +68.9；
        4/2 砍到 13 笔、赢 5 笔，2025/11 的 +38.2 顶着 2026/03 的 −14.0，净 +58.0；
        6/3 只剩 12 笔、赢 7 笔，2025/03 的 +40.8 最亮，只 2026/08 一笔 −22.1 咬掉一块，净 +56.1；
        8/4 只做 7 笔、赢 3 笔，2025/12 的 +35.0 被 2026/05 的 −23.4 压回去，剩 +28.9，成五档最差；
        10/5 剩 5 笔、赢 2 笔，可 2025/08 那笔 +80.4 一个人顶住，末了 +42.7。
        白银两年从 27.55 涨到 121.78 又跌回 41，2 美元在 41 是 4.9%、在 120 只有 1.7%——越往上越松，窄档靠笔数吃满 2025 主升，宽档只剩运气。</p>
      <p><b>③ 原油：4/2 最好，2/1 次之，本页的 8/4 第三，10/5 第四，6/3 垫底——五档里唯一亏钱的一格。</b>
        2/1 <b>{nz(clx["P"][0]["net"])}</b>（{clx["P"][0]["n"]} 个买点、{clx["P"][0]["win"]}%）、
        4/2 {nz(clx["P"][1]["net"])}（{clx["P"][1]["n"]} 个、{clx["P"][1]["win"]}%）、
        6/3 {nz(clx["P"][2]["net"])}（{clx["P"][2]["n"]} 个、{clx["P"][2]["win"]}%）、
        本页 8/4 {nz(clx["P"][3]["net"])}（{clx["P"][3]["n"]} 个、{clx["P"][3]["win"]}%）、
        10/5 {nz(clx["P"][4]["net"])}（{clx["P"][4]["n"]} 个、{clx["P"][4]["win"]}%）。
        4/2 做了 16 笔、赢 8 笔，2026/03 那笔 +61.1 一个人顶住，最亏 2025/06 的 −13.3，净 +84.0，五档最高；
        2/1 砍到 23 笔、赢 13 笔，最好 2025/05 的 +19.8、最亏 2025/10 的 −4.5，靠频繁的小波段攒出 +64.6；
        本页 8/4 只剩 5 笔、赢 4 笔，2026/03 的 +32.3 顶住 2026/11 的 −5.7，净 +60.7，胜率五档最高；
        10/5 剩 5 笔、赢 3 笔，2026/03 的 +30.7 被 2026/04 的 −17.4 咬掉一块，净 +23.0；
        6/3 只剩 6 笔、只赢 1 笔，最好 2025/05 的 +3.7 顶不住 2025/01 的 −10.5，净 −28.1，五档唯一负值。
        原油这两年来回震荡、又逢 2026 年 3 月那波急涨急跌——窄档按日线顺延确认后避开了几笔追高，4/2 恰好吃到那波大波段，6/3 却全在磨止损。
        原油两年在 54.67—119.48 之间来回，8 美元在 73 美元上占 11.0%、在 119 只有 6.7%——本页这档够宽，3/16—6/03 箱体里那些三两天的来回全被滤掉，只留下 2025/04、2026/03、2026/07 那几段够分量的摆动，5 笔里赢 4 笔；窄两档能靠笔数摊，宽档能吃到主升，8/4 两头都占了一点。</p>
    </div>
    <p class="note">口径：净额＝已平合计＋在场浮动盈亏（条形与文字同口径）；买入不动＝按 {DATA["GC"]["dates"][0]} 收盘持到 {DATA["GC"]["dates"][-1]} 收盘。
      五档各自成套、单位都是美元：黄金 200/100、300/150、400/200、500/250、600/300，白银 2/1、4/2、6/3、8/4、10/5，原油 2/1、4/2、6/3、8/4、10/5；
      每一档里「摆动幅度 / 突破幅度」两个数同时用于换栏、突破确认、回踩带宽、回升与回落幅度、止损缓冲（例：400/200 档＝摆动 400、其余四个门槛都是 200）。
      其余条件（只做多、单笔等额、不复利、盘中触发价成交、跳空按开盘价）完全一致。
      <b>记录本（六栏）与买卖点同口径：换栏也看盘中，摸到即成立，不再等收盘。</b></p>'''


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
from assets import TPL_COMM as TPL, ECHARTS as ec

HERE = os.path.dirname(os.path.abspath(__file__))
_alltr = [(sym, t) for sym, *_ in ASSETS for t in DATA[sym]["trades"] if not t.get("open")]
_ndone = len(_alltr)
_nrej = sum(1 for _, t in _alltr if t["reason"] == "到点受阻离场")
_iw = min(range(len(_alltr)), key=lambda i: _alltr[i][1]["ret_pct"])
_worst, _wsym = _alltr[_iw][1], _alltr[_iw][0]
_im = min(range(len(_alltr)), key=lambda i: _alltr[i][1]["mae"])
_mae, _msym = _alltr[_im][1], _alltr[_im][0]

html = (TPL.replace("$ECHARTS$", ec).replace("$CARDS$", cards)
           .replace("$GEAR$", "")
           .replace("$CMP$", CMP_TAIL)
           .replace("$TABS$", tabs)
           .replace("$PANELS$", panels)
           .replace("$DATA$", json.dumps(payload, ensure_ascii=False)))

# 页脚最差单笔 / 最深浮亏按当前数据回填
_alltr = [(sym, t) for sym, *_ in ASSETS for t in DATA[sym]["trades"]]
_w = min(_alltr, key=lambda x: x[1]["ret_pct"])[1]
_m = min(_alltr, key=lambda x: x[1]["mae"])[1]
html = html.replace("最差单笔 −12.2%、最深浮亏 −19.1%",
                    f"最差单笔 {sp(_w['ret_pct'])}、最深浮亏 {sp(_m['mae'])}")

# 三品种口径的页头与规则说明
html = (html
    .replace("<title>商品行情趋势分析 | 原油 · 白银 · 黄金 2026-11-13</title>",
             "<title>商品行情趋势分析 | 黄金 · 白银 · 原油（黄金 400/200、白银 6/3、原油 8/4）</title>")
    .replace("<h1>商品行情趋势分析</h1>", "<h1>商品行情趋势分析</h1>")
    .replace("<b>标的</b> NYMEX CL / COMEX SI / COMEX GC",
             "<b>标的</b> COMEX GC / COMEX SI / NYMEX CL（黄金 · 白银 · 原油）")
    .replace("<span><b>记录阈值</b> 反向摆动 6% / 正向突破 3%</span>", "")
    .replace("价格离当前栏最后记录的数字反向走满 <b>6 点</b> 才换栏（本页折 6%：原油约 5.4、白银约 3.2、黄金约 248 美元）；"
             "越过前一同类端点 <b>3 点</b> 以上才算趋势恢复（折 3%）",
             "价格离当前栏最后记录的数字反向走满一个<b>转向幅度</b>才换栏，<b>盘中摸到即算、不等收盘</b>；"
             "越过前一同类端点一个<b>突破幅度</b>以上才算趋势恢复")
    .replace("书中“6 点 / 3 点”按同比例折为 6% / 3%",
             "书中“6 点 / 3 点”本身就是<b>绝对点位</b>；本页按品种放大为 <b>400/200、6/3、8/4</b>（美元），同页附五档点位对照")
    .replace("<b>本版不按 10% 硬性截断，只认关键点下 3% 的收盘止损</b>，代价是最差单笔 −12.2%、最深浮亏 −19.1%",
             f"<b>本版不按固定百分比硬性截断，只认关键点下一个突破幅度的盘中止损</b>，代价是最差单笔 <b>{nz(_worst['ret_pct'])}</b>（{SHORT[_wsym]} {_worst['entry_date'][5:].replace('-', '/')}）、持仓最深浮亏 <b>{nz(_mae['mae'])}</b>（{SHORT[_msym]} {_mae['entry_date'][5:].replace('-', '/')}）")
    .replace("最佳/次佳的排序、±3% 到点带、止损点位置（关键点下 3%）为本页设定",
             "最佳/次佳的排序、到点带宽度（±一个突破幅度）、止损点位置（关键点下一个突破幅度）为本页设定")
    .replace("下方关键点 <b>±3%</b> 带内", "下方关键点带内")
    .replace("上方关键点 <b>±3%</b> 带内", "上方关键点带内")
    .replace("较这波低点<b>回升 3%</b>", "较这波低点<b>回升一个突破幅度</b>")
    .replace("较这波高点<b>回落 3%</b>", "较这波高点<b>回落一个突破幅度</b>")
    .replace("跌破下方关键点 <b>3%</b>", "跌破下方关键点一个突破幅度")
    .replace("站上上方关键点 <b>3%</b>", "站上上方关键点一个突破幅度")
    .replace("书里“越过带线关键点 3 点，记回上涨趋势栏”", "书里“越过带线关键点 3 点，记回上涨趋势栏”")
    .replace("价格较这波高点<b>回落 3%</b>", "价格较这波高点<b>回落一个突破幅度</b>")
    .replace("近一年 <b>32 笔</b>平仓里 <b>26 笔</b>由它了结", f"区间内 <b>{_ndone}</b> 笔平仓里 <b>{_nrej}</b> 笔由它了结")
    .replace("（＝次佳卖点·向下突破：盘中跌破下方关键点一个突破幅度，关键点上的判断被证伪）——<b>6 笔</b>",
             f"（＝次佳卖点·向下突破：盘中跌破下方关键点一个突破幅度，关键点上的判断被证伪）——<b>{_ndone - _nrej}</b> 笔")
    .replace("追突破时买在关键点上方一个突破，止损自然拉宽——所以最差单笔 <b>−12.2%</b>（原油 6/01）、持仓最深浮亏 <b>−19.1%</b>（白银）会超出书里 10% 的上限",
             f"追突破时买在关键点上方一个突破幅度，止损自然拉宽——所以最差单笔 <b>{nz(_worst['ret_pct'])}</b>（{SHORT[_wsym]} {_worst['entry_date'][5:].replace('-', '/')}）、持仓最深浮亏 <b>{nz(_mae['mae'])}</b>（{SHORT[_msym]} {_mae['entry_date'][5:].replace('-', '/')}）会超出书里 10% 的上限")
    .replace("——合计从原来挂硬止损单、当天确认的 <b>+79.1%</b> 变成 <b>+135.5%</b>。", "。")
    .replace("；个别极值（如白银 2026-01-30 的 74.00）为当日实际成交区间低点", "")
    .replace("（＝次佳卖点·向下突破：收盘跌破下方关键点 3%，关键点上的判断被证伪）——<b>6 笔</b>",
             "（＝次佳卖点·向下突破：盘中跌破下方关键点一个突破幅度，关键点上的判断被证伪）——<b>10 笔</b>")
    .replace("到点只看盘中（摸到带内即记信号），确认只看收盘，中间隔几天都算——不再要求当天冲高、当天回落。",
             "到点和确认都看盘中（摸到带内即记信号，回落/回升够幅度即成交），中间隔几天都算——不再要求当天冲高、当天回落。")
    .replace("<em>累计</em>", "<em>已平合计</em>")
    .replace("boot('CL');", "boot('GC');")
    .replace("grid-template-columns:150px 1fr", "grid-template-columns:186px 1fr")
    .replace("h1{font-size:27px}", "h1{font-size:22px;letter-spacing:-.3px}")
    .replace(".cards{display:grid;grid-template-columns:repeat(3,1fr);gap:16px}",
             ".cards{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px}"))
from datetime import datetime
STAMP = os.environ.get("RPT_STAMP") or ""   # 默认不带时间戳，直接覆盖最新交付
SUFFIX = os.environ.get("SUFFIX", "")
OUTDIR = os.environ.get("OUT_DIR") or os.path.dirname(HERE)
os.makedirs(OUTDIR, exist_ok=True)
OUT = os.path.join(OUTDIR, f"商品行情趋势分析{('_'+STAMP) if STAMP else ''}{SUFFIX}.html")
# 术语统一：记录本的「回撤」在本页读作「回调」
html = html.replace("<b>摆动幅度</b>", "<b>转向幅度</b>")
html = html.replace("关键点上的判断被证伪）——<b>6 笔</b>",
    f"关键点上的判断被证伪）——<b>{_ndone - _nrej}</b> 笔")
html = html.replace("当前生效的一对关键点另画成横向压力/支撑线。",
    "当前生效的一对关键点另画成横向压力/支撑线。<br><b>两者的差别</b>：记录只要<b>从上一个记录点反向走满一个转向幅度</b>就添一条，"
    "栏位也随之定下；关键点还得<b>再等一次反向摆动</b>——这个极值自己要被反向走满一个转向幅度，才算数。"
    "所以最后那一段常常已经记进记录本、栏位也定了，却<b>还不算关键点</b>：图上画成灰色空心点＋点线，"
    "<b>不动关键点、也不进买卖点</b>；关键点仍停在上一对已确认的价位上。")
# 日期随数据滚动到最新交易日（只改页头与页脚，不动数据里的逐日日期）
_LD = DATA[ASSETS[0][0]]["dates"][-1]
_SD = _LD[5:]
html = html.replace('2026-11-13（截至最新收盘 <span class="nw">11-13</span>）',
                    f'{_LD}（截至最新收盘 <span class="nw">{_SD}</span>）')
html = html.replace("2025-11-05 → ", f"{START} → ")
html = html.replace("2025-11-05 至 2026-11-13（最新交易日 2026-11-13",
                    f"{START} 至 {_LD}（最新交易日 {_LD}")
html = html.replace("2026-11-13</title>", f"{_LD}</title>")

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
