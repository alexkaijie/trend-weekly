# -*- coding: utf-8 -*-
"""只做多版本：严格按何君译本《股票大作手操盘术》第九章记录法 + 第十章操盘动作

书里三件事 → 代码：
A. 行情怎么记（规则 1-6）：6 点换栏，六栏归类，3 点归位
B. 关键点怎么定（规则 4、8）：换栏即划线；趋势栏最后价格 + 反向栏极端价格 = 两个关键点
C. 到点怎么操盘（规则 9、10）：
   - 10a 越过带线关键点 3 点 → 记回趋势栏，顺势买进
   - 9a  回到关键点附近、没跌破、随后回升 3 点 → 试探买进
   - 10e/f 到关键点附近止步、反向 3 点 → 危险信号，不买（已持仓则离场）

只做多：卖点不作为开空信号，只作为多头的离场/不参与信号。
"""
import numpy as np
import pandas as pd

from engine import _dn, _up

NAT = 0.10          # 反向摆动 10% 换栏
BUFF = 0.05         # 越过同类端点 5% 改写趋势栏
CONFIRM = 0.05      # 越过关键点 5% 算突破
PAD = 0.05          # 止损放在关键点下方 5%
NEAR = 0.05         # “到达关键点上下 5%”的带宽
REBOUND = 0.05      # 到点后回升/掉头 5%
STOP_MAX = 0.10     # 书本：单笔亏损不超过 10%
INTRADAY = True     # 到点与确认一律看盘中（最高/最低价触及即成立，成交按触发价、跳空按开盘价）

# 10%/5% 口径：四点体系（最佳买/次佳买/最佳卖/次佳卖），带宽统一 ±5%
CFG = dict(rej_exit=True, near=0.05, rebound=0.05, pb_near=0.05, pb_any=True, stop_off=True)


def pivots(df, th=None, intra=True, pts=False):
    """书里的“换栏”：离最近端点反向走满一个幅度才确认一个新端点。
    与记录本共用同一套实现（engine.zigzag），避免两条口径漂移。
    返回 (端点日 index, H/L, 价格, 确认日 index)。"""
    import engine
    return engine.zigzag(df, NAT if th is None else th, intra, pts)


def run(df, rej_exit=False, trail_exit=False, near=None, rebound=None, pb_near=None, only=None,
        pb_any=False, pb_mid=False, trace=None, rej_cross=False, stop_off=False, shadow=None,
        nat=None, confirm=None, pad=None, buff=None, intra=None, pts=False, gap_max=None,
        phase=True):
    """rej_exit=True   持仓时也在上方关键点附近受阻 → 卖出
    trail_exit=True 从持仓期最高价回落 3% → 卖出（回撤止盈）
    near            卖出侧「到点」带宽（默认 1%）
    rebound         掉头/回升幅度（默认 3%）
    pb_near         买入侧「回到下方关键点」带宽（默认 1%）
    only            None / 'pb'（只用最佳买点）/ 'brk'（只用次佳买点）
    intra           True = 到点与确认都看盘中（成交按触发价、跳空按开盘）；False = 确认看收盘
    shadow          传入列表时，把持仓期间本可成立、但因满仓而未执行的买点记进来（不影响回测）"""
    nr = NEAR if near is None else near
    pn = NEAR if pb_near is None else pb_near
    rb = REBOUND if rebound is None else rebound
    na = NAT if nat is None else nat
    cf = CONFIRM if confirm is None else confirm
    pd_ = PAD if pad is None else pad
    bf = BUFF if buff is None else buff
    iv = INTRADAY if intra is None else intra
    import engine
    piv = pivots(df, na, iv, pts)
    # 同一根 K 线可能同时留下高、低两条记录（如海油 2026/03/04：冲 44.50、又砸到 39.07），
    # 两条的确认日不同（高 3/04、低 3/09）。按 (日期, 高低) 索引，避免低点记录把高点记录覆盖，
    # 导致还没确认的下关键点提前生效。
    recs = engine.classify(df, piv, bf, na, tail=False, pts=pts)
    rmap = {(r["idx"], r["kind"]): r for r in recs}
    # 逐日六栏状态：买点进带只认「自然回调 NRe」，卖点进带只认「自然回升 NR」。
    # 关键点确认后若价格直接暴涨/暴跌、从未进入对应自然栏，就不允许在这段里进带。
    # 取自 classify 的栏位记录，按 idx 排序展开；同一天以最后一条（换栏后的新栏）为准。
    col_at = [None] * len(df)
    if recs:
        _last = {}
        for _r in recs:
            _last[_r["idx"]] = _r["col"]
        _idxs = sorted(_last)
        for _k, _s in enumerate(_idxs):
            _e = _idxs[_k + 1] if _k + 1 < len(_idxs) else len(df)
            for _t in range(_s, _e):
                col_at[_t] = _last[_s]
    # 换栏口径（全端点）：从每一个已确认端点反向走满一个摆动幅度就换栏，不必等这个
    # 极值自己再被反向确认。zigzag 的确认日（p[3]）正是反向走满那天——从那天起换到
    # 反向第一档栏：高点是自然回调 NRe，低点是自然回升 NR。关键点仍由 classify 的
    # 已确认端点决定，不动。逐端点展开而非只补最后一段，避免历史买点随新数据回溯消失。
    if piv:
        for _pi, _p in enumerate(piv):
            _pconf = _p[3]
            if _pconf is None:
                continue
            _nxt = piv[_pi + 1][0] if _pi + 1 < len(piv) else len(df)
            _to = "NRe" if _p[1] == "H" else "NR"
            for _t in range(_pconf, min(_nxt, len(df))):
                col_at[_t] = _to
    ptr = 0
    key_h = key_l = None
    key_h_i = key_l_i = None
    used_h = used_l = None            # 已用过的关键点（同一关键点只做一次）
    trend = None
    hs, ls = [], []                   # 已确认的高点 / 低点序列
    pos = 0
    entry = None
    stop = None
    armed_h = armed_l = False          # 盘中已到过关键点带
    dead_h = dead_l = False            # 突破/破位后的冷却：要回到关键点内侧才重新武装
    high_ref = low_ref = None          # 到点之后的极点
    high_ref_i = low_ref_i = None
    pb_band_col = rej_band_col = None  # 本轮进带时所处的六栏（诊断用）
    signals, trades, notes = [], [], []
    shadow_seen = set()

    o = df.open.values; h = df.high.values; l = df.low.values; c = df.close.values
    dates = [x.strftime("%Y-%m-%d") for x in df.date]
    n = len(df)

    def buy_fill(trig, i):
        """盘中买入的成交价：跳空高开已越过触发价 → 按开盘价，否则按触发价"""
        return float(o[i]) if o[i] >= trig else float(trig)

    def sell_fill(trig, i):
        """盘中卖出的成交价：跳空低开已跌破触发价 → 按开盘价，否则按触发价"""
        return float(o[i]) if o[i] <= trig else float(trig)

    def open_long(i, price, key, key_i, kind, st):
        nonlocal pos, entry, stop, armed_h, high_ref, high_ref_i, dead_h
        pos = 1
        armed_h, high_ref, high_ref_i = False, None, None
        stop = float(st)
        entry = dict(i=i, price=float(price), date=dates[i], key=float(key),
                     key_date=dates[key_i], init=float(st), kind=kind)
        signals.append(dict(i=i, date=dates[i], price=round(float(price), 2),
                            key=round(float(key), 2), key_date=dates[key_i],
                            stop=round(float(st), 2), kind=kind, trend=trend,
                            band_col=(pb_band_col if kind == "pb" else None)))

    for i in range(n):
        # 1) 吸收已确认的关键点（确认日才生效，避免未来函数）
        while ptr < len(piv) and piv[ptr][3] <= i:
            pidx, kind, price, _ = piv[ptr]
            r = rmap.get((pidx, kind))
            if r:
                # 规则 8：上方关键点 = 上涨趋势栏最后价 / 自然回升栏极点；
                #        下方关键点 = 下跌趋势栏最后价 / 自然回调栏极点
                if r["key_h"] and (key_h is None or abs(r["key_h"] - key_h) > 1e-9):
                    key_h, key_h_i = r["key_h"], pidx
                    hs.append(r["key_h"])
                    armed_h, high_ref, high_ref_i, dead_h = False, None, None, False
                if r["key_l"] and (key_l is None or abs(r["key_l"] - key_l) > 1e-9):
                    key_l, key_l_i = r["key_l"], pidx
                    ls.append(r["key_l"])
                    armed_l, low_ref, low_ref_i, dead_l = False, None, None, False
                    if pos == 1 and entry:
                        up = max(_dn(key_l, pd_, pts), entry["price"] * (1 - STOP_MAX))
                        if up > stop:
                            stop = up
                trend = r["trend"]
            ptr += 1

        # 2) 趋势状态：越过上方关键点 5% → 上升；跌破下方关键点 5% → 下降
        #    （intra：用盘中最高/最低价判定；否则用收盘价）
        upv, dnv = (h[i], l[i]) if iv else (c[i], c[i])
        trig_h = _up(key_h, cf, pts) if key_h else None
        if key_h and upv > _up(key_h, cf, pts):
            trend = "up"
        if key_l and dnv < _dn(key_l, cf, pts):
            trend = "down"

        # 3) 到点状态（信号）：摸到关键点带就算“到达”，此后一直跟踪这波极点，
        #    直到反向走满一个幅度才确认——intra 看盘中，否则看收盘
        # 最佳卖点的进带判定与买点同样按对称带处理：带宽与买点同值（pn = 一个突破），
        # 且必须发生在「自然回升 NR」栏（确认关键点后等价格真正反弹到压力带才算进带）。
        # 高点落在 [关键点-带宽, 关键点+带宽] 内即算进带，擦上下沿都算——
        # 低于关键点（下沿到关键点）和高于关键点（关键点到上沿）两段都算进带；
        # 冲出上沿=突破成功（作废，仍用一个突破 cf），跌出下沿=本轮作废，等重新进带。
        _res_floor = _dn(key_h, pn, pts) if key_h is not None else None
        _res_ceil = _up(key_h, pn, pts) if key_h is not None else None
        # 跳空跌出下沿当天若已回落满一个突破，先固化受阻卖点信号再作废本轮，
        # 避免"作废优先"吞掉当天本已达标的最佳卖点（如原油 2026/11/02）。
        rej_sig = None
        if key_h is not None:
            if armed_h:
                if (high_ref is None or h[i] > high_ref) and _res_floor <= h[i] <= _res_ceil:
                    high_ref, high_ref_i = float(h[i]), i
                if upv > _up(key_h, cf, pts):
                    armed_h, high_ref, high_ref_i, dead_h = False, None, None, True   # 站上 → 突破成功
                elif h[i] < _res_floor:
                    if high_ref is not None and high_ref_i is not None and high_ref_i < i \
                            and dnv <= _dn(high_ref, rb, pts) and c[i] <= _dn(high_ref, rb, pts):
                        rej_sig = dict(key=key_h, key_i=key_h_i, p=float(high_ref), pi=high_ref_i)
                    armed_h, high_ref, high_ref_i = False, None, None                  # 跌出带下沿 → 本轮作废，等重新进带
            elif not dead_h and (not phase or col_at[i] == "NR") and _res_floor <= h[i] <= _res_ceil:
                armed_h, high_ref, high_ref_i = True, float(h[i]), i                   # 首次/新关键点后进入自然回升栏、回到带内，开始计
                rej_band_col = col_at[i]
            if dead_h and dnv <= key_h:
                dead_h = False                                                        # 跌回关键点下方，重新等下一次到点

        # 进带判定：带宽 pb_near = 一个突破，带 = 关键点上下各带宽（严格对称）。
        # 且必须发生在「自然回调 NRe」栏（确认关键点后等价格真正回踩到支撑带才算进带）。
        # 低点落在 [关键点-带宽, 关键点+带宽] 内即算进带，擦上下沿都算——
        # 低于关键点（下沿到关键点）和高于关键点（关键点到上沿）两段都算进带。
        # 跌出下沿（超过一个突破）则本轮作废，等重新进带。
        _entry_floor = _dn(key_l, pn, pts) if key_l is not None else None
        _entry_ceiling = _up(key_l, pn, pts) if key_l is not None else None
        if key_l is not None:
            if armed_l:
                if (low_ref is None or l[i] < low_ref) and _entry_floor <= l[i] <= _entry_ceiling:
                    low_ref, low_ref_i = float(l[i]), i
                if dnv < _dn(key_l, cf, pts):
                    armed_l, low_ref, low_ref_i = False, None, None                    # 跌破 → 这一轮回踩作废
                    dead_l = True                                                     # 关键点被有效跌破 → 作废，等新关键点
                elif l[i] < _entry_floor:
                    armed_l, low_ref, low_ref_i = False, None, None                    # 跌出带下沿 → 本轮作废，等重新进带
            elif not dead_l and (not phase or col_at[i] == "NRe") and _entry_floor <= l[i] <= _entry_ceiling:
                armed_l, low_ref, low_ref_i = True, float(l[i]), i                     # 首次/新关键点后进入自然回调栏、回到带内，开始计
                pb_band_col = col_at[i]

        # 回踩买点的“新鲜度”：必须先进带，且回升发生在进带之后（low_ref_i < i），
        # 并从这波带内低点涨满一个突破幅度、站回关键点。达标当天即消费这轮 armed，
        # 避免一次进带被无限期挂着、隔几个月还拿旧低点当回踩买点。
        _rise = False
        if key_l is not None and low_ref is not None:
            _rise = (upv >= key_l and upv >= _up(low_ref, rb, pts)) if iv else \
                    (c[i] >= key_l and c[i] >= _up(low_ref, rb, pts))
        # 收盘确认：盘中摸到触发价不算数，收盘必须也站在触发价之上，
        # 杜绝「盘中冲高触及、收盘却跌回触发价下方」的假突破（如黄金 2026/03/20）。
        _pb_trig = max(key_l, _up(low_ref, rb, pts)) if (key_l is not None and low_ref is not None) else None
        _close_ok = bool(_pb_trig is not None and c[i] >= _pb_trig)
        pb_ready = bool(armed_l and low_ref and key_l is not None and
                        low_ref_i is not None and low_ref_i < i and _rise and _close_ok)

        if trace is not None:
            trace.append(dict(date=dates[i], close=round(float(c[i]), 2), col=col_at[i],
                              key_h=key_h, key_l=key_l, trend=trend, pos=pos,
                              armed_h=armed_h, high_ref=high_ref,
                              armed_l=armed_l, low_ref=low_ref,
                              inband=bool(armed_l), held=bool(key_l is not None and c[i] >= key_l)))

        # 回踩一旦达标，立即把这轮触发价/关键点固化成信号并消费 armed 状态。
        # 之后无论空仓买入还是持仓登记「在场」，都只用这份信号；平仓后不再复用旧低点。
        pb_sig = None
        if pb_ready:
            pb_sig = dict(trig=max(key_l, _up(low_ref, rb, pts)), key=key_l, key_i=key_l_i)
            armed_l, low_ref, low_ref_i = False, None, None

        if pos == 0:
            # A. 次佳买点（向上突破）：站上上方关键点一个突破幅度
            if only != "pb" and key_h and key_l and upv > trig_h and key_h != used_h:
                px = buy_fill(trig_h, i) if iv else float(c[i])
                st = max(_dn(key_l, pd_, pts), px * (1 - STOP_MAX))
                used_h = key_h
                open_long(i, px, key_h, key_h_i, "brk", st)
                continue

            # B. 最佳买点（回踩支撑）：先进带，随后从这波低点回升一个突破幅度并站回关键点。
            #    信号已在第 3 步固化为 pb_sig（并已消费 armed）；进带日 < 今日、回升满 rb。
            if only != "brk" and pb_sig and pb_sig["key"] != used_l and \
                    (trend == "up" or pb_any or (pb_mid and trend is None)):
                trig_l = pb_sig["trig"]
                px = buy_fill(trig_l, i) if iv else float(c[i])
                # 追高放弃：开盘就比触发价高出「一个突破幅度」以上（如海油 2026/03/09
                # 一字 +10% 开在 44.54，触发价只有 41.07），等于买在当日最高点，
                # 这轮回踩作废，不追。
                if gap_max is not None and px > _up(trig_l, gap_max, pts):
                    used_l = pb_sig["key"]
                    continue
                # 只看盘中：盘中摸到「低点 + 一个回升幅度」即成立，不按成交价作废
                used_l = pb_sig["key"]
                open_long(i, px, pb_sig["key"], pb_sig["key_i"], "pb",
                          max(_dn(pb_sig["key"], pd_, pts), px * (1 - STOP_MAX)))
                continue

            # C. 到点受阻（危险信号）：到过上方关键点带，其后回落一个幅度。
            #    当日跌出下沿但已达标固化在 rej_sig 的，同样算受阻。
            _rh = high_ref if (armed_h and high_ref) else (rej_sig["p"] if rej_sig else None)
            _rhi = high_ref_i if (armed_h and high_ref) else (rej_sig["pi"] if rej_sig else None)
            if key_h and _rh and dnv <= _dn(_rh, rb, pts) and c[i] <= _dn(_rh, rb, pts) \
                    and (not iv or (_rhi is not None and _rhi < i)):
                if not notes or notes[-1].get("ci") != key_h_i:
                    notes.append(dict(i=_rhi, ci=key_h_i, k="rej", date=dates[_rhi],
                                      key=round(float(key_h), 2), key_date=dates[key_h_i],
                                      p=round(float(_rh), 2), band_col=rej_band_col))
                continue
            continue

        # 4) 持仓：只做多，离场只看两个卖点（不设硬止损时 hit 恒为假）
        #    持仓期间若再触发买点，不出新仓，只登记为「在场」提示
        if shadow is not None:
            cand = []
            if only != "pb" and key_h and key_l and upv > trig_h and key_h != used_h:
                cand.append(("brk", key_h, key_h_i, trig_h))
            if only != "brk" and pb_sig and pb_sig["key"] != used_l and \
                    (trend == "up" or pb_any or (pb_mid and trend is None)):
                cand.append(("pb", pb_sig["key"], pb_sig["key_i"], pb_sig["trig"]))
            for kd, kp, ki, trig in cand:
                tag = (kd, round(float(kp), 2))
                if tag in shadow_seen:
                    continue
                shadow_seen.add(tag)
                shadow.append(dict(i=i, date=dates[i],
                                   price=round(float(buy_fill(trig, i) if iv else c[i]), 2),
                                   key=round(float(kp), 2), key_date=dates[ki], kind=kd,
                                   entry_date=entry["date"], held=i - entry["i"]))
        hit = (not stop_off) and l[i] <= stop
        broke = key_l is not None and dnv < _dn(key_l, cf, pts)
        _rej_p = high_ref if (armed_h and high_ref) else (rej_sig["p"] if rej_sig else None)
        _rej_pi = high_ref_i if (armed_h and high_ref) else (rej_sig["pi"] if rej_sig else None)
        rej = bool(rej_exit and key_h is not None and _rej_p
                   and dnv <= _dn(_rej_p, rb, pts) and c[i] <= _dn(_rej_p, rb, pts)
                   and (not iv or (_rej_pi is not None and _rej_pi < i)))

        trail = False
        if trail_exit and entry is not None:
            pk = float(h[entry["i"]:i + 1].max())
            trail = c[i] <= _dn(pk, rb, pts)

        if hit or broke or rej or trail:
            if hit:
                fill = min(o[i], stop)
                reason, xkey, xkey_i = ("移动止损离场" if fill > entry["price"] else "止损"), key_l, key_l_i
            elif broke:
                fill = sell_fill(_dn(key_l, cf, pts), i) if iv else float(c[i])
                reason, xkey, xkey_i = "跌破关键点转空", key_l, key_l_i
            elif rej:
                fill = sell_fill(_dn(_rej_p, rb, pts), i) if iv else float(c[i])
                reason, xkey, xkey_i = "到点受阻离场", key_h, key_h_i
            else:
                fill, reason, xkey, xkey_i = float(c[i]), "最高点回撤 3% 离场", key_h, key_h_i
            tr = _close(df, entry, i, fill, reason, h, l, xkey,
                        dates[xkey_i] if xkey_i is not None else None)
            trades.append(tr)
            pos, stop, entry = 0, None, None

    if pos == 1:
        tr = _close(df, entry, n - 1, float(c[-1]), "持有中", h, l)
        tr["open"] = True
        tr["stop_now"] = round(float(stop), 2)
        trades.append(tr)

    for t in trades:
        t["ret_pct"] = round((t["exit"] / t["entry"] - 1) * 100, 2)
    return signals, trades, dict(key_h=key_h, key_l=key_l), notes


def _close(df, entry, i, price, reason, h, l, xkey=None, xkey_date=None):
    a, b = entry["i"], i
    return dict(i=int(i), entry=float(entry["price"]), entry_date=entry["date"], exit=float(price),
                exit_date=df.date.iloc[i].strftime("%Y-%m-%d"), reason=reason, dir=1,
                days=i - entry["i"],
                mfe=round(float((h[a:b + 1].max() / entry["price"] - 1) * 100), 2),
                mae=round(float((l[a:b + 1].min() / entry["price"] - 1) * 100), 2),
                stop=round(float(entry["init"]), 2), key=float(entry["key"]),
                xkey=(round(float(xkey), 2) if xkey else None),
                xkey_date=xkey_date,
                kind=entry["kind"])


def stats(trades):
    done = [t for t in trades if not t.get("open")]
    if not done:
        return dict(n=0, win=0, avg=0, pf=0, ratio=None, tot=0, best=0, worst=0, avg_win=0, avg_loss=0)
    wins = [t for t in done if t["ret_pct"] > 0]
    losses = [t for t in done if t["ret_pct"] <= 0]
    gp = sum(t["ret_pct"] for t in wins)
    gl = -sum(t["ret_pct"] for t in losses)
    # 标准盈亏比 = 平均每笔盈利 / 平均每笔亏损（用原始值算，避免先 round 再相除的误差）
    ratio = round((gp / len(wins)) / (gl / len(losses)), 1) if (wins and gl > 0) else None
    return dict(n=len(done), win=round(len(wins) / len(done) * 100),
                avg=round(sum(t["ret_pct"] for t in done) / len(done), 2),
                pf=round(gp / gl, 2) if gl else None,
                ratio=ratio,
                tot=round(sum(t["ret_pct"] for t in done), 1),
                best=round(max(t["ret_pct"] for t in done), 1),
                worst=round(min(t["ret_pct"] for t in done), 1),
                avg_win=round(gp / len(wins), 1) if wins else 0,
                avg_loss=round(gl / len(losses), 1) if losses else 0)


if __name__ == "__main__":
    import engine
    for sym in ["CL", "SI", "GC"]:
        df = engine.load(sym, start="2025-11-05")
        sg, tr, keys, nt = run(df)
        print("=" * 78, sym, len(sg), "买点", keys)
        for s in sg:
            print(f"  {s['date']} {s['kind']} @{s['price']:9.2f} 关键点{s['key']:9.2f} 止损{s['stop']:9.2f} {s['trend']}")
        for t in tr:
            tag = "持" if t.get("open") else "平"
            print(f"    {tag} {t['entry_date']}→{t['exit_date']} {t['entry']:9.2f}→{t['exit']:9.2f} "
                  f"{t['ret_pct']:+7.2f}% {t['days']:3d}天 {t['reason']}")
        print("  统计:", stats(tr))
