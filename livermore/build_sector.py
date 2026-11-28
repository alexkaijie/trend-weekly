# -*- coding: utf-8 -*-
"""生成只做多版利弗莫尔行情记录报告（板块 · CS人工智/生物医药/中证军工 · 点数口径）"""
import json
import numpy as np
from engine import load, zigzag, classify, state, pending, _dn, _up, BUFF, NAT
import long as engine_long
from trig import trig_text

START = "2025-01-01"
RAW = False   # 指数：读 .json（新浪日线，指数无需复权）

# 本版口径：点数（指数点）。CS人工智 400 摆动 200 突破、生物 200/100、军工 600/300
PTS = True
PARAMS = {"AI": (400.0, 200.0), "BIO": (200.0, 100.0), "AERO": (600.0, 300.0)}
NAT, BUFF, CONFIRM, PAD, BAND = 400.0, 200.0, 200.0, 200.0, 200.0
CFG = dict(engine_long.CFG, near=BAND, rebound=BAND, pb_near=BAND)
ASSETS = [
    ("AI", "CS人工智", "点", "930713 · 中证人工智能主题指数", "#d92e3e"),
    ("BIO", "生物医药", "点", "399441.SZ · 生物科技 / 医药", "#12924e"),
    ("AERO", "中证军工", "点", "399967.SZ · 航空航天 / 军工", "#2f6fd0"),
]
COLS = ["次级回升", "自然回升", "上涨趋势", "下跌趋势", "自然回调", "次级回调"]

def why_txt(reason, band):
    if reason == "到点受阻离场":
        return f"冲到压力位附近没站住、回落 {band:g} 点"
    if reason == "跌破关键点转空":
        return f"盘中跌破支撑 {band:g} 点"
    if reason.startswith("最高点回撤"):
        return f"自最高点回落 {band:g} 点"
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
    sg, tr, keys, _ = engine_long.run(df, **dict(CFG, near=band, rebound=band, pb_near=band), shadow=shadow,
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
    "AI": dict(
        pts=[
            "400 点摆动、200 点突破，两年 <b>37 条记录</b>——从 2025/04 低点 2,747 一路涨到 2026/07/01 的 <b>7,808</b>（近三倍），",
            "7 月见顶后掉头向下，11/20 跌到 <b>4,250</b>，距高点 <b>−45.6%</b>，年内 −19.5%，一年多走完一整轮暴涨暴跌",
            "判定：<b>14 个买点</b>，全平 7 胜 7 负、合计 <b>+39.2%</b>，盈亏比 2.15；",
            "最好 2025/04/10 的 3,048 → 9/05 的 4,605（<b>+51.1%</b>，102 天），最差 9/25 的 5,427 → 10/13 的 4,910（<b>−9.5%</b>，6 天）",
        ],
        read="400 点摆动在 CS人工智指数现价 4,250 上约合 <b>9.4%</b>，记录本两年 <b>37 条</b>——这是三个板块里波动最猛的一个，一年内从 2,747 冲到 7,808 再腰斩回 4,250。"
             "14 笔全平 7 胜 7 负、合计 <b>+39.2%</b>、盈亏比 2.15：利润几乎全靠一笔——4/10 的 3,048 买在回调低点上方 200 点、持 102 天到 9/05 的 4,605（<b>+51.1%</b>），一笔顶住大半；"
             "11/06 的 5,167 → 2/04 的 5,506（+6.6%）、6/16 的 6,752 → 6/23 的 7,174（+6.2%）、2/07 的 3,348 → 3/13 的 3,532（+5.5%）紧随其后。"
             "9 月见顶后的追高单开始吃亏：9/25 的 5,427 六天 <b>−9.5%</b>（最差一笔）、8/27 的 5,895 持 25 天 −7.4%，破关键点都认了。"
             "同期买入持有 2/07 的 3,348 拿到现在 4,250 有 <b>+26.9%</b>——本页 400 点 +39.2% 跑赢 12 个点，靠的是暴涨段那一笔吃满、暴跌段破关键点躲开大半。",
    ),
    "BIO": dict(
        pts=[
            "200 点摆动、100 点突破，两年 <b>19 条记录</b>——2025/09/09 见顶 <b>2,624</b>，2026/06/09 探底 <b>1,748</b>（−33%），",
            "6 月那波反弹到 8 月的 2,330，随后又回落到 11/20 的 <b>1,864</b>，距高点 <b>−29.0%</b>，全年宽幅震荡",
            "判定：<b>5 个买点</b>，全部平仓 2 胜 3 负、合计 <b>−21.0%</b>；",
            "最好 7/23 的 2,274 → 9/19 的 2,491（<b>+9.6%</b>，42 天），最差 8/10 的 2,303 → 10/30 的 1,950（<b>−15.3%</b>，53 天）",
        ],
        read="200 点摆动在生物医药指数现价 1,864 上约合 <b>10.7%</b>，记录本两年只有 <b>19 条</b>——三个板块里最温和的一个，2025/09 冲到 2,624、2026/06 跌到 1,748，全年宽幅震荡。"
             "200 点门槛太宽，只做了 5 笔：2 胜 3 负、合计 <b>−21.0%</b>；"
             "两笔赚的是 7/23 的 2,274 持 42 天到 9/19 的 2,491（<b>+9.6%</b>）与 6/30 的 1,999 → 7/20 的 2,049（+2.5%），最差 8/10 的 2,303 扛 53 天 <b>−15.3%</b>——宽档把入场拖得太迟、止损又离得太远。"
             "旧口径 11/04 那笔 2,062 在 2,046 关键点已被跌破后复用，新规作废。"
             "同期买入持有 2/21 的 2,147 拿到现在 1,864 是 <b>−13.2%</b>——本页 200 点 −21.0% 仍跑输 8 个点：生物医药这种慢震荡不适合这么宽的阈值。",
    ),
    "AERO": dict(
        pts=[
            "600 点摆动、300 点突破，两年 <b>46 条记录</b>——2026/01/12 冲到 <b>16,938</b> 见顶，11/20 跌到 <b>9,033</b>（<b>−46.6%</b>），",
            "几乎腰斩；1 月那波主升里高点一路从 10,600 抬到 16,938，7 月后逐级下移",
            "判定：<b>14 个买点</b>，全平 5 胜 9 负、合计 <b>+5.2%</b>，盈亏比 1.16；",
            "最好 2025/09/30 的 12,365 → 2026/01/14 的 15,885（<b>+28.5%</b>，68 天），最差 11/05 的 10,337 → 11/18 的 9,514（<b>−8.0%</b>，9 天）",
        ],
        read="600 点摆动在中证军工现价 9,052 上约合 <b>6.6%</b>，记录本两年 <b>46 条</b>——2026/01 冲到 16,938 后一路跌回 9,033，距高点 <b>−46.6%</b>。"
             "14 笔全平 5 胜 9 负、合计 <b>+5.2%</b>、盈亏比 1.16：利润几乎全靠一笔——9/30 的 12,365 买在关键点上方 300 点、持 68 天到 1/14 的 15,885（<b>+28.5%</b>），吃到了 1 月主升的尾巴；"
             "其余 13 笔多是几天的短打，最差 11/05 的 10,337 九天 <b>−8.0%</b>，是见顶后最后一笔追高，破关键点才走。"
             "同期买入持有 1/17 的 10,145 拿到现在 9,052 是 <b>−10.8%</b>——本页 600 点 +5.2% 只跑赢 16 个点，远不如窄档 400 点的 +37.1%：这一档太宽，错过 3—5 月好几波中等反弹。",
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
          <div class="thr" title="反向摆动 {PARAMS[sym][0]:g} 点 / 正向突破 {PARAMS[sym][1]:g} 点">记录阈值 <b>{PARAMS[sym][0]:g} / {PARAMS[sym][1]:g}</b> 点</div>
        </div>
        <div class="badge {soft}"><span>{g["full"]}</span><em>距{turn} {abs(g["gap_pts"]):.2f} 点</em></div>
      </div>
      <div class="stats">
        <span>距区间高点 <b>{sp(d["from_hi"])}</b></span>
        <span>年内 <b class="{cls}">{d["ytd"]:+.1f}%</b></span>
        <span style="flex-basis:100%">做多 <b>{cnt} 笔</b>{hold} <b class="{"up" if totv >= 0 else "dn"}">{sp(totv)}</b></span>
      </div>
    </div>'''


NAMES = {"AI": "CS人工智", "BIO": "生物医药", "AERO": "中证军工"}
SHORT = {"AI": "算力", "BIO": "生物", "AERO": "军工"}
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
        parts.append(f'<span class="nw">{SHORT[s]} <b>{g["full"]}</b>（距{turn_label(g)} {abs(g["gap_pts"]):.2f} 点）</span>')
    return "、".join(parts)


def subline():
    trend, mid, swing = _split_gear()
    tail = []
    if mid:
        tail.append(f"{'、'.join(mid)} 在顺势的摆动档上，方向没变")
    if swing:
        tail.append(f"{'、'.join(swing)} 落在逆势的反向摆动栏，中期方向还没翻面")
    if not tail:
        tail.append("四只个股前后两段都相同，中期方向没翻面")
    return ("四只个股，各按自己的点数门槛（海油、紫金 4 点 / 2 点，阳光 6 点 / 3 点，中芯 8 点 / 4 点）。记录本读数："
            + "、".join(f'{SHORT[s]} <b>{DATA[s]["gear"]["full"]}</b>' for s, *_ in ASSETS)
            + "——" + "；".join(tail) + "。")


REASON = {"跌破关键点转空": "次佳卖点（向下突破）", "到点受阻离场": "最佳卖点（突破受阻）",
          "最高点回撤 3% 离场": "回撤止盈", "持有中": "持有中"}

SCOMMENT = {
    "AI": "14 个买点，全部平仓 7 胜 7 负、合计 <b>+31.9%</b>、盈亏比 1.77，平均 +2.3。"
           "利润几乎全靠一笔：4/10 的 3,048 → 9/05 的 4,605 <b>+51.1%</b>（102 天，最大一笔），买在回调低点上方 200 点、一路吃到 9 月反弹高点；"
           "其次 11/06 的 5,167 → 2/04 的 5,506 +6.6%、6/16 的 6,752 → 6/23 的 7,174 +6.2%、2/07 的 3,348 → 3/13 的 3,532 +5.5%。"
           "9 月见顶之后的追高单开始亏：10/26 的 5,088 → 11/02 的 4,554 <b>−10.5%</b>（最差一笔，5 天）、9/25 的 5,427 六天 −9.5%、8/27 的 5,895 持 25 天 −7.4%，都是跌破关键点才走、没扛成深套。"
           "CS人工智一年多从 2,747 冲到 7,808 再腰斩回 4,250，买入持有 2/07 的 3,348 到现在是 +26.9%——"
           "本页 400 点 +31.9% 跑赢 5 个点，靠的是暴涨段那一笔吃满、暴跌段破关键点躲开大半。",
    "BIO": "5 个买点，全部平仓 2 胜 3 负、合计 <b>−21.0%</b>、盈亏比 0.36，平均每笔 −4.2——三个板块里唯一亏钱的一档。"
            "两笔赚的：7/23 的 2,274 → 9/19 的 2,491 <b>+9.6%</b>（42 天，买在突破、一路拿到 9 月高点）、6/30 的 1,999 → 7/20 的 2,049 +2.5%（14 天）；"
            "三笔亏的：8/10 的 2,303 → 10/30 的 1,950 <b>−15.3%</b>（53 天）、3/27 的 2,034 持到 6/09 的 1,750 −14.0%、2/21 的 2,147 → 6/17 的 2,066 −3.8%——三笔都是宽档把入场拖到反弹尾部、止损又放得太远。"
            "旧口径 11/04 那笔 2,062 是在 2,046 关键点已被跌破后复用，新规作废，−9.6 的在场浮亏也一并退出。生物医药两年从 2,147 起步、冲到 2,624 又跌回 1,864，买入持有 <b>−13.2%</b>——本页 200 点 −21.0% 仍跑输 8 个点：窄档 100 点反而 +18.7，说明这只慢震荡的票不适合这么宽的阈值。",
    "AERO": "14 个买点，全部平仓 5 胜 9 负、合计 <b>+5.2%</b>、盈亏比 1.16，平均 +0.37——三个板块里最平淡的一档。"
            "利润全靠一笔：9/30 的 12,365 → 1/14 的 15,885 <b>+28.5%</b>（68 天），买在关键点上方 300 点、吃到了 1 月主升的尾巴；"
            "4/14 的 13,991 → 5/15 的 14,530 +3.9%、6/30 的 12,673 → 7/02 的 12,910 +1.9% 只是小赚。"
            "最差 11/05 的 10,337 → 11/18 的 9,514 <b>−8.0%</b>（9 天），是见顶后最后一笔追高，破关键点才认。"
            "中证军工 2026/01 冲到 16,938 后一路跌回 9,052、距高点 <b>−46.6%</b>，买入持有 <b>−10.8%</b>——本页 600 点 +5.2% 只跑赢 16 个点，"
            "远不如窄档 400 点的 +37.1%：这一档太宽，把 3—5 月那几波中等反弹全跳过了。",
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
    parts = _re.findall(r"<b>(.*?)</b>(.*?)(?=<b>|$)", trig_text(DATA[sym], DATA[sym]["band"], pts=True, unit="点"), _re.S)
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
        dn_txt = f'距现价 {dn:.1f}% · 回到此处回升 {d["band"]:g} 点约 {d["next_best"]:,.2f} 即最佳买点'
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
                   f'新的支撑看 {d["seg_lo"]:,.2f}（{d["seg_lo_date"]} 低点）——回踩此处不破、回升 {d["band"]:g} 点即最佳买点；'
                   f'或次佳买点（{d["next_buy"]:,.2f}，盘中站上即买）</p>')
    else:
        posline = (f'<p class="posline"><b>下一个买点</b>　最佳买点（下方关键点 {d["sup"]:,.2f} 上下 {d["band"]:g} 点，'
                   f'即 {_dn(d["sup"], d["band"], PTS):,.2f}~{_up(d["sup"], d["band"], PTS):,.2f} 带内回踩、回升 {d["band"]:g} 点）'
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
          <span class="sighint">记录阈值 <b>{d["nat"]:g} / {d["band"]:g}</b> 点（摆动 / 突破）</span>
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
          <span class="hint"><b>{d["nat"]:g} 点摆动 / {d["band"]:g} 点突破</b></span>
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


# 五档：本页口径居中，向左收窄两档、向右放宽两档（单位点）
TRIPLE = {"AI": [(200, 100), (300, 150), (400, 200), (500, 250), (600, 300)],
          "BIO": [(100, 50), (150, 75), (200, 100), (250, 125), (300, 150)],
          "AERO": [(400, 200), (500, 250), (600, 300), (700, 350), (800, 400)]}


def param_cmp(sym):
    """同一段行情跑五档门槛，只比统计，不画资金曲线"""
    out = []
    df = load(sym, start=START, raw=RAW)
    for nat, cf in TRIPLE[sym]:
        label = f"{nat:g} 点 / {cf:g} 点"
        cfg = dict(engine_long.CFG, near=cf, rebound=cf, pb_near=cf)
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
                f'本页采用 {DATA[s]["nat"]:g} 点 / {DATA[s]["band"]:g} 点</span></div>']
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
      同一段历史、只改一个参数：摆动幅度与突破幅度同步放大，其余条件完全一致。算力、生物、军工各按自己的本页档居中，向窄两档、向宽两档各比两档。条形是净额＝已平合计＋在场浮动盈亏，单笔等权、不复利（与交易记录同口径）。<b>每格末尾的灰条是同品种首笔入场起的买入持有</b>——五档都可以拿它当基准，看规则到底赚了还是只赚了行情。</p>
    {"".join(blocks)}
    <p class="cmplead"><b>净额：CS人工智 {g("AI")}</b>、<b>生物 {g("BIO")}</b>、<b>军工 {g("AERO")}</b>。</p>
    <div class="cmpnote">
      <p><b>① CS人工智：越窄越好，200 点最好，300 点次之，600 点第三，本页的 400 点第四，500 点垫底。</b>
        200 点 {g("AI", 0)}（{S["AI"][LB["AI"][0]]["n"]} 笔、{S["AI"][LB["AI"][0]]["win"]}%）、
        300 点 {g("AI", 1)}（{S["AI"][LB["AI"][1]]["n"]} 笔、{S["AI"][LB["AI"][1]]["win"]}%）、
        本页 400 点 <b>{g("AI", 2)}</b>（{S["AI"][LB["AI"][2]]["n"]} 笔、{S["AI"][LB["AI"][2]]["win"]}%）、
        500 点 {g("AI", 3)}（{S["AI"][LB["AI"][3]]["n"]} 笔、{S["AI"][LB["AI"][3]]["win"]}%）、
        600 点 {g("AI", 4)}（{S["AI"][LB["AI"][4]]["n"]} 笔、{S["AI"][LB["AI"][4]]["win"]}%）。
        CS人工智一年多从 2,747 冲到 7,808 再腰斩到 4,250，五档全赚：
        200 点 25 笔 +77.6 最高、300 点 17 笔 +40.1 次之——窄档笔数多、胜率也高，把暴涨段一次次回踩全接住了；
        本页 400 点 14 笔 +31.9 落到第四，靠 4/10 那笔 +51.1 撑住；600 点 5 笔 +32.8 反而高过它、也高过 500 点的 9 笔 +19.1——
        500 点这一档恰好卡在最尴尬的位置：既没像窄档那样接够回踩，又没像 600 点那样彻底只留大波段。
        买入持有 +26.9：除 500 点（+19.1）外四档都跑赢，本页 400 点赢 5 个点——这只票的主升段足够长，窄档反复回踩买、宽档只吃大波段，都能赚，唯独中间档两头不靠。</p>
      <p><b>② 生物：100 点最好，300 点次之，本页的 200 点第三，250 点第四，150 点垫底——五档四亏。</b>
        100 点 {g("BIO", 0)}（{S["BIO"][LB["BIO"][0]]["n"]} 笔、{S["BIO"][LB["BIO"][0]]["win"]}%）、
        150 点 {g("BIO", 1)}（{S["BIO"][LB["BIO"][1]]["n"]} 笔、{S["BIO"][LB["BIO"][1]]["win"]}%）、
        本页 200 点 <b>{g("BIO", 2)}</b>（{S["BIO"][LB["BIO"][2]]["n"]} 笔、{S["BIO"][LB["BIO"][2]]["win"]}%）、
        250 点 {g("BIO", 3)}（{S["BIO"][LB["BIO"][3]]["n"]} 笔、{S["BIO"][LB["BIO"][3]]["win"]}%）、
        300 点 {g("BIO", 4)}（{S["BIO"][LB["BIO"][4]]["n"]} 笔、{S["BIO"][LB["BIO"][4]]["win"]}%）。
        生物医药全年宽幅震荡、买入持有 −13.2%，五档里只有最窄的 100 点 +18.7 赚钱：
        100 点 12 笔靠笔数摊出正收益；150 点 12 笔 −40.4 垫底、本页 200 点 5 笔 −21.0、250 点 2 笔 −24.9、300 点 2 笔 −15.9——越宽做得越少、亏得越集中。
        本页 200 点只做 5 笔，两笔赚的 +9.6、+2.5 撑不住 8/10 的 −15.3、3/27 的 −14.0 与 2/21 的 −3.8，净 −21.0 跑输买入持有 8 个点。
        这只票最说明问题：不是门槛越宽越稳，慢震荡的票需要窄档反复短打，宽档把入场拖到反弹尾部、止损又放太远，一亏就是大的。</p>
      <p><b>③ 军工：400 点最好，700 点次之，500 点第三，800 点第四，本页的 600 点垫底。</b>
        400 点 {g("AERO", 0)}（{S["AERO"][LB["AERO"][0]]["n"]} 笔、{S["AERO"][LB["AERO"][0]]["win"]}%）、
        500 点 {g("AERO", 1)}（{S["AERO"][LB["AERO"][1]]["n"]} 笔、{S["AERO"][LB["AERO"][1]]["win"]}%）、
        本页 600 点 <b>{g("AERO", 2)}</b>（{S["AERO"][LB["AERO"][2]]["n"]} 笔、{S["AERO"][LB["AERO"][2]]["win"]}%）、
        700 点 {g("AERO", 3)}（{S["AERO"][LB["AERO"][3]]["n"]} 笔、{S["AERO"][LB["AERO"][3]]["win"]}%）、
        800 点 {g("AERO", 4)}（{S["AERO"][LB["AERO"][4]]["n"]} 笔、{S["AERO"][LB["AERO"][4]]["win"]}%）。
        军工 2026/01 冲到 16,938 后腰斩到 9,052、买入持有 −10.8%，五档全赚但差距有 32 个点：
        400 点 19 笔 +37.1 最高，700 点 9 笔 +32.8 次之——一个靠笔数、一个靠胜率（56%）；
        500 点 19 笔 +14.8、800 点 9 笔 +14.1 居中；本页 600 点 14 笔只有 +5.2，五档垫底。
        本页这一档盈亏比 1.16，全靠 9/30 那笔 +28.5 撑着，其余 13 笔几乎白做——
        600 点太宽，把 3—5 月那几波中等反弹全跳过了；对军工这种一年腰斩的板块，“破关键点就走”仍有效，但阈值卡错档，纪律也救不回收益。</p>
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
OUT = os.path.join(OUTDIR, f"板块行情趋势分析{('_'+STAMP) if STAMP else ''}{SUFFIX}.html")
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
     "反向走满 <b>10 点</b> 才换栏（本页折 10%：海油约 3.1 点、紫金约 2.8 点、中芯约 10.9 点）；"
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
    ("<h1>股市行情趋势分析</h1>", "<h1>板块行情趋势分析</h1>"),
    ("2025-11-05 → 2026-11-13（截至最新收盘 <span class=\"nw\">11-13</span>）",
     "2025-11-05 → 2026-11-13（截至最新收盘）"),
    ("<b>标的</b> 上证综指 / 恒生科技 / 标普500", "<b>标的</b> CS人工智 / 生物医药 / 中证军工"),
    ("<b>计价</b> 点（本币）", "<b>计价</b> 点（指数点位）"),
    ("数据来源：新浪财经（上证综指 000001.SH）、腾讯证券（恒生科技指数 HSTECH、标普500指数 SPX）日线行情，"
     "2025-11-05 至 2026-11-13（最新交易日 2026-11-13，11-14、11-15 为周末休市）。"
     "三家交易所交易日历不同：上证 249 个交易日、恒科 253 个、标普 258 个，收益对比一节按各自序列独立计算，只在本品种内纵向比各档，不跨市场加总。"
     "指数以点计价，收盘价确认、最高/最低价定位；恒科以港币、标普以美元计价，收益一律按本币涨跌幅计算，"
     "未做汇率折算，也未计入分红。",
     "数据来源：CS人工智（930713，中证人工智能主题指数，东方财富行情——新浪无此指数日线）、"
     "生物医药（399441.SZ，新浪财经）、中证军工（399967.SZ，新浪财经）三个指数的日线行情。"
     "三个指数用点位计价，收盘价确认、最高/最低价定位；同一套规则按各板块自己的点数门槛独立计算，收益按指数涨跌幅计，不跨板块加总。"
     "本页门槛：CS人工智 400/200 点、生物医药 200/100 点、中证军工 600/300 点（摆动/突破）——"
     "指数点位是编制机构公布的收盘位，不涉及个股的分红除权问题；但成分股调整、指数编制规则变化会带来跳空，"
     "这类缺口会被六栏记录本按真实波动计入。板块指数波动远大于宽基指数，阈值按各板块当前点位与波动单独选定，"
     "以便把日常噪音滤掉、只记录够分量的摆动。"),
    ("本文为基于公开价格数据的行情记录与结构分析，不构成任何投资建议。指数本身不可直接交易，相关产品（ETF、股指期货、CFD）各有跟踪误差与杠杆，请自行评估风险。",
     "本文为基于公开价格数据的行情记录与结构分析，不构成任何投资建议。行业/主题板块指数波动剧烈、集中度高，一年内出现 40% 以上回撤并不罕见，指数本身不可直接交易，相关 ETF 各有跟踪误差，请自行评估风险。"),
]
for _a, _b in FIX:
    html = html.replace(_a, _b)

# 阈值文案改成点数（三只各按自己的门槛）
FINAL = [
    ("<span><b>记录阈值</b> 反向摆动 10% / 正向突破 5%</span>",
     ""),
    ("价格离当前栏最后记录的数字反向走满 <b>10 点</b> 才换栏（本页折 10%：海油约 3.1 点、紫金约 2.8 点、中芯约 10.9 点）；"
     "越过前一同类端点 <b>5 点</b> 以上才算趋势恢复（折 5%）",
     "价格离当前栏最后记录的数字反向走满 <b>4 点</b>才换栏（海油、紫金；阳光 6 点；中芯 8 点）；"
     "越过前一同类端点 <b>2 点</b>以上才算趋势恢复（阳光 3 点；中芯 4 点）"),
    ("（本页 10%）", "（海油、紫金 4 点，阳光 6 点，中芯 8 点）"),
    ("（本页 5%）", "（海油、紫金 2 点，阳光 3 点，中芯 4 点）"),
    ("记录只要<b>从上一个记录点反向走满 10%</b>就添一条",
     "记录只要<b>从上一个记录点反向走满各自的摆动幅度（4 点 / 6 点 / 8 点）</b>就添一条"),
    ("还得等价格<b>从它自己</b>再反向走满 10%", "还得等价格<b>从它自己</b>再反向走满同样的幅度"),
    ("下方关键点 <b>±5%</b> 带内", "下方关键点 <b>±2 点</b> 带内（阳光 ±3 点、中芯 ±4 点）"),
    ("较这波低点<b>回升 5%</b>", "较这波低点<b>回升 2 点</b>（阳光 3 点、中芯 4 点）"),
    ("跌破下方关键点 <b>5%</b>", "跌破下方关键点 <b>2 点</b>（阳光 3 点、中芯 4 点）"),
    ("上方关键点 <b>±5%</b> 带内", "上方关键点 <b>±2 点</b> 带内（阳光 ±3 点、中芯 ±4 点）"),
    ("较这波高点<b>回落 5%</b>", "较这波高点<b>回落 2 点</b>（阳光 3 点、中芯 4 点）"),
    ("站上上方关键点 <b>5%</b>", "站上上方关键点 <b>2 点</b>（阳光 3 点、中芯 4 点）"),
    ("越过带线关键点 5 点", "越过带线关键点 2 点"),
    ("只认关键点下 5% 的盘中止损", "只认关键点下 2 点（阳光 3 点、中芯 4 点）的盘中止损"),
    ("±5% 到点带、止损点位置（关键点下 5%）", "±2 点到点带、止损点位置（关键点下 2 点；阳光 3 点、中芯 4 点）"),
    ("追突破时买在关键点上方 5%", "追突破时买在关键点上方 2 点"),
    ("盘中跌破下方关键点 5%，关键点上的判断被证伪",
     "盘中跌破下方关键点 2 点（阳光 3 点、中芯 4 点），关键点上的判断被证伪"),
    ("书中“6 点 / 3 点”本页放大为 10% / 5%",
     "书中“6 点 / 3 点”本页按价位取 4 点 / 2 点（阳光 6 点 / 3 点、中芯 8 点 / 4 点）"),
    ("反向摆动 10% / 正向突破 5%", "反向摆动 4 点 / 正向突破 2 点（阳光 6 / 3、中芯 8 / 4）"),
    ("价格反向走满 10% 才换栏，越过前一同类端点 5% 以上才改写栏位",
     "价格反向走满各自的摆动幅度（4 点 / 6 点 / 8 点）才换栏，越过前一同类端点（2 点 / 3 点 / 4 点）才改写栏位"),
]
for _a, _b in FINAL:
    html = html.replace(_a, _b)

html = html.replace("<title>股市行情趋势分析 | 上证 · 恒生科技 · 标普500 2026-11-08</title>",
                    "<title>板块行情趋势分析 | CS人工智 · 生物医药 · 中证军工</title>")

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
html = html.replace("2026-11-13</title>", f"{_LD}</title>")
html = html.replace(">股市行情趋势分析 | 上证 · 恒生科技 · 标普500",
                    ">板块行情趋势分析 | CS人工智 · 生物医药 · 中证军工")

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
