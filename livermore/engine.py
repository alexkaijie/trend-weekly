"""利弗莫尔六栏行情记录引擎 v3

按何君译本第九章《规则说明》规则 4/5/6 实现六栏状态机：
  4(a) 上涨趋势栏回落约6点 → 自然回调栏，上涨趋势栏最后数字标红线（=上方关键点）
  4(b) 自然回调栏回升约6点 → 自然回升/上涨趋势栏，自然回调栏最后数字标红线（=下方关键点）
  4(c) 下跌趋势栏回升约6点 → 自然回升栏，下跌趋势栏最后数字标绿线（=下方关键点）
  4(d) 自然回升栏回落约6点 → 自然回调/下跌趋势栏，自然回升栏最后数字标绿线（=上方关键点）
  5(a) 上涨趋势中，高过上涨趋势栏最高点才算延续（记上涨趋势栏）；
       回调低过自然回调栏最低点减一个突破幅度，算趋势逆转（记下跌趋势栏）
  5(b) 下跌趋势中，低过下跌趋势栏最低点才算延续（记下跌趋势栏）；
       回升高过自然回升栏最高点加一个突破幅度，算趋势逆转（记上涨趋势栏）
       ——延续严（必须创新极值）、逆转宽（越过自然栏极点 ± 一个突破幅度），两者不对称
  6(e) 开始记自然回调栏时低于下跌趋势栏最后数字 → 下跌趋势栏
  6(f) 开始记自然回升栏时高于上涨趋势栏最后价格 → 上涨趋势栏
  6(g) 自然回调中回升6点但未过自然回升栏最后价 → 次级回升栏
  6(h) 自然回升中回落6点但未低于自然回调栏最后价 → 次级回调栏

规则 8：换栏时，趋势栏最后记录的价格成为关键点；一段回升/回落结束后，
相反栏目的极端价格成为另一个关键点。本引擎把它落成两条滚动的 key_h / key_l。
"""
import json
import os
import pandas as pd

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")

NAT = 0.06
BUFF = 0.03

def _dn(ref, th, pts=False):
    """阈值下沿：比例口径 ref×(1−th)，点数口径 ref−th"""
    return ref - th if pts else ref * (1 - th)


def _up(ref, th, pts=False):
    """阈值上沿：比例口径 ref×(1+th)，点数口径 ref+th"""
    return ref + th if pts else ref * (1 + th)


COL = {"UT": "上涨趋势", "DT": "下跌趋势", "NR": "自然回升",
       "NRe": "自然回调", "SR": "次级回升", "SRe": "次级回调"}
TREND = {"UT": "up", "NRe": "up", "SR": "up", "DT": "down", "NR": "down", "SRe": "down"}


def load(sym, start="2025-11-05", raw=False):
    """raw=True 时读 {sym}.raw.json —— 交易所原始价，不做前复权。"""
    fn = f"{sym}.raw.json" if raw else f"{sym}.json"
    df = pd.DataFrame(json.load(open(os.path.join(DATA, fn), encoding="utf-8")))
    for c in ["open", "high", "low", "close"]:
        df[c] = df[c].astype(float)
    df["date"] = pd.to_datetime(df["date"])
    return df[df["date"] >= start].reset_index(drop=True)


def _open_valid(df):
    """逐条判断开盘价是否可信。

    商品连续合约的 open 常被填成前一日收盘（隔夜跳空被抹平），或干脆落在
    [low, high] 之外——这类 open 不能拿来推断日内先后，只能退回用收盘价。
    """
    prev = df.close.shift(1)
    bad = ((df.open - prev).abs() < 1e-9) | (df.open < df.low - 1e-9) | (df.open > df.high + 1e-9)
    bad = bad.copy()
    if len(bad):
        bad.iloc[0] = (df.open.iloc[0] < df.low.iloc[0] - 1e-9) or (df.open.iloc[0] > df.high.iloc[0] + 1e-9)
    return (~bad).values


def _first_high(o, h, l, c, valid_open=True):
    """同一根日线里，最高价与最低价谁先出现。

    开盘贴着一端（区间位置 ≥85% 或 ≤15%）时，开盘即那一端，证据最强；
    否则看收盘落点：收盘贴低点说明尾盘杀跌、低点在后；收盘贴高点说明尾盘拉高、高点在后。
    开盘价不可信（等于前收、或落在区间外）时只信收盘。
    """
    if h <= l:
        return True
    if not valid_open:
        # 没有可信的开盘价：只能看收盘落在哪一端。
        # 收盘明显偏下（尾盘杀跌）＝低点在后；明显偏上（尾盘拉高）＝高点在后；
        # 落在中段时收盘说明不了先后，按冲高回落处理（先高后低）。
        pos = (c - l) / (h - l)
        if pos >= 0.65:
            return False
        return True
    dh_o, dl_o = h - o, o - l
    dh_c, dl_c = h - c, c - l
    a = dh_o <= dl_o          # 开盘靠近高点
    b = dh_c >= dl_c          # 收盘靠近低点
    if a == b:
        return a
    return dh_o < dl_o        # 两条证据打架时只信开盘


def zigzag(df, th=NAT, intra=True, pts=False):
    """端点（pivot）识别：离最近端点反向走满 th 即确认一个端点。

    intra=True  —— 用盘中最高/最低价确认（与买卖点同口径：摸到即成立）
    intra=False —— 用收盘价确认（旧口径）
    端点价格本身始终取该日的盘中极值（high / low），与书里“记在纸带上的价格”一致。

    一根日线内部也有先后：若本日先冲高、再杀低，本日的低点就不能拿本日自己的高点
    去“确认回升”——那段回升在本日根本没发生过，得等后面的交易日再确认。
    """
    OV = _open_valid(df)
    h_i = l_i = 0
    direction = 0
    piv = []
    H = df.high.values
    L = df.low.values
    O = df.open.values
    C = df.close.values
    for i in range(1, len(df)):
        c = C[i]
        fh = _first_high(O[i], H[i], L[i], c, bool(OV[i]))     # 本日高点是否先于低点
        if direction == 0:
            if H[i] > H[h_i]:
                h_i = i
            if L[i] < L[l_i]:
                l_i = i
            dn = (L[i] if intra else c) <= _dn(H[h_i], th, pts)
            up = (H[i] if intra else c) >= _up(L[l_i], th, pts)
            if dn and up:                       # 本日两边都走满：先到的那端才是先成立的端点
                if fh:
                    piv.append((h_i, "H", float(H[h_i]), i))
                    direction, l_i = -1, i
                else:
                    piv.append((l_i, "L", float(L[l_i]), i))
                    direction, h_i = 1, i
            elif dn:
                piv.append((h_i, "H", float(H[h_i]), i))
                direction, l_i = -1, i
            elif up:
                piv.append((l_i, "L", float(L[l_i]), i))
                direction, h_i = 1, i
        elif direction == 1:
            if H[i] > H[h_i]:
                h_i = i
            if (L[i] if intra else c) <= _dn(H[h_i], th, pts):
                # 当天创的新高要靠当天自身的低点确认，前提是能可靠判定“高在前、低在后”。
                # 开盘无效（=前收或越出当日区间）时先后只能靠收盘位置猜，不足以证实，
                # 这种日子不当天确认，顺延到后续交易日再确认。
                if h_i == i and (not OV[i] or not fh):
                    continue
                piv.append((h_i, "H", float(H[h_i]), i))
                direction, l_i = -1, i
        else:
            if L[i] < L[l_i]:
                l_i = i
            if (H[i] if intra else c) >= _up(L[l_i], th, pts):
                if l_i == i and (not OV[i] or fh):
                    continue                    # 当天创新低且开盘无效/高点在前 → 顺延确认
                piv.append((l_i, "L", float(L[l_i]), i))
                direction, h_i = 1, i
    # —— 不入册的“未确认段” ——
    # 最后一个端点之后，价格即使已经反向走满 th，只要还没从这一段极值再反向走满 th，
    # 这个极值就只是“正在形成”，不能写成关键点：关键点必须由“反向走满摆动幅度”确认。
    # 未确认段的信息（极值、确认价、还差多少）单独取用，见 pending()。
    return piv


def tail_point(df, piv, th=NAT, intra=True, pts=False):
    """最后一个已确认端点之后，价格已经反向走满 th、但自身还没被反向确认的极值。

    记录本口径是“走够就记”：走满一个摆动幅度就添一条，所以这个极值要记进去；
    关键点口径是“反向确认才算”：从它自己再走满 th 才能写成关键点。
    返回 (idx, kind, price) 或 None（没走够 = 连记录都不添）。
    """
    if not piv:
        return None
    i0, k0, p0, c0 = piv[-1]
    n = len(df)
    if c0 > n - 1:
        return None
    H, L, C = df.high.values, df.low.values, df.close.values
    if k0 == "H":
        j = int(min(range(c0, n), key=lambda x: L[x]))
        if (L[j] if intra else C[j]) <= _dn(H[i0], th, pts):
            return (j, "L", float(L[j]))
    else:
        j = int(max(range(c0, n), key=lambda x: H[x]))
        if (H[j] if intra else C[j]) >= _up(L[i0], th, pts):
            return (j, "H", float(H[j]))
    return None


def pending(df, piv=None, th=NAT, intra=True, recs=None, pts=False):
    """尚未确认为关键点的那一段。返回 None 表示没有。

    两种情形：
    A. 已走满摆动幅度、已记入记录本（recs 末条 conf=False）——栏位已定，只是关键点未定；
    B. 连摆动幅度都没走满——记录本里还没有它，仅作提示。
    """
    piv = zigzag(df, th, intra, pts) if piv is None else piv
    if not piv:
        return None
    H, L, C = df.high.values, df.low.values, df.close.values
    OV = _open_valid(df)
    n = len(df)
    if recs and len(recs) >= 1 and not recs[-1].get("conf", True):
        r = recs[-1]
        j, kind, ext = r["idx"], r["kind"], float(r["price"])
        prev = recs[-2] if len(recs) > 1 else None
        base = float(prev["price"]) if prev else ext
        bi = prev["idx"] if prev else j
        o, hh, ll = df.open.values[j], H[j], L[j]
        first_h = _first_high(o, hh, ll, df.close.values[j], bool(OV[j]))   # 当天先到高点＝低点在尾盘，之后只剩收盘
        def _after(i):
            """极值之后真正出现过的高/低价：极值在最后一天时，按日内先后取另一端或收盘。"""
            if i + 1 < n:
                return float(H[i + 1:].max()), float(L[i + 1:].min())
            return (float(C[i]), float(C[i])) if first_h else (float(H[i]), float(L[i]))
        if kind == "L":
            trig = round(_up(ext, th, pts), 4)
            now = _after(j)[0]
            return dict(kind="L", idx=j, date=r["date"], price=ext, trig=trig, now=now,
                        now_last=(j + 1 >= n),
                        gap=(trig / now - 1) * 100 if now else None,
                        base=base, base_date=prev["date"] if prev else r["date"], base_idx=bi,
                        drop=(ext / base - 1) * 100, label=r["label"], logged=True)
        trig = round(_dn(ext, th, pts), 4)
        now = _after(j)[1]
        return dict(kind="H", idx=j, date=r["date"], price=ext, trig=trig, now=now,
                    now_last=(j + 1 >= n),
                    gap=(trig / now - 1) * 100 if now else None,
                    base=base, base_date=prev["date"] if prev else r["date"], base_idx=bi,
                    rise=(ext / base - 1) * 100, label=r["label"], logged=True)
    i0, k0, p0, c0 = piv[-1]
    if c0 >= n - 1:
        return None
    s = min(i0 + 1, n - 1)

    def _now(j, first_is_high):
        """极值之后真正出现过的高/低价：极值在最后一天时，按日内先后取另一端或收盘。"""
        if j + 1 < n:
            return (float(H[j + 1:].max()), float(L[j + 1:].min()))
        o, hh, ll = df.open.values[j], H[j], L[j]
        fh = _first_high(o, hh, ll, df.close.values[j], bool(OV[j]))
        return (float(df.close.values[j]), float(df.close.values[j])) if fh \
            else (float(H[j]), float(L[j]))

    if k0 == "H":
        j = int(min(range(s, n), key=lambda x: L[x]))
        ext = float(L[j])
        trig = round(_up(ext, th, pts), 4)
        now = _now(j, True)[0]
        return dict(kind="L", idx=j, date=df.date.iloc[j].strftime("%Y-%m-%d"), price=ext,
                    trig=trig, now=now, now_last=(j + 1 >= n),
                    gap=(trig / now - 1) * 100 if now else None,
                    base=float(p0), base_date=df.date.iloc[i0].strftime("%Y-%m-%d"), base_idx=i0,
                    drop=(ext / p0 - 1) * 100, label="", logged=False)
    j = int(max(range(s, n), key=lambda x: H[x]))
    ext = float(H[j])
    trig = round(_dn(ext, th, pts), 4)
    now = _now(j, False)[1]
    return dict(kind="H", idx=j, date=df.date.iloc[j].strftime("%Y-%m-%d"), price=ext,
                trig=trig, now=now, now_last=(j + 1 >= n),
                gap=(trig / now - 1) * 100 if now else None,
                base=float(p0), base_date=df.date.iloc[i0].strftime("%Y-%m-%d"), base_idx=i0,
                rise=(ext / p0 - 1) * 100, label="", logged=False)


def classify(df, piv=None, buff=None, th=None, tail=True, pts=False):
    """返回逐条记录；每条带 col（栏位）、label、trend、key_h、key_l、conf

    入册时机：**从这一档的极值反向走满一个摆动幅度**的那一刻落一条。
    一栏位一段最多两条：**进栏那一条（初始值）＋ 这一段的最终极值那一条**。
      · 行情在该栏位继续发展、又创同向新极值时，不新开一条，只把「最终值」那一格就地更新；
      · 反向走满幅度换栏时，先把原栏位这一段的**真实极值**（含非端点交易日，并按日内先后截断）
        补进原栏，再记新栏的初始值；若这一段自始至终没有越过初始值，就只有初始值一条。

    用户口径（四条）：
      ① 上涨趋势中，回升必须高过「本段上涨趋势栏的最高点」才算延续，记上涨趋势栏；
      ② 上涨趋势中，回调低过「自然回调栏最低点 − 一个突破幅度」＝趋势逆转，记下跌趋势栏；
      ③ 下跌趋势中，回调必须低过「本段下跌趋势栏的最低点」才算延续，记下跌趋势栏；
      ④ 下跌趋势中，回升高过「自然回升栏最高点 + 一个突破幅度」＝趋势逆转，记上涨趋势栏。
    趋势栏按“段”计：逆转进栏时把该栏重置为当次价格，此后只有创新极值才算延续，
    而逆转只看自然栏的极值——延续严、逆转宽，这是两套门槛。
    """
    bf = BUFF if buff is None else buff
    th = NAT if th is None else th
    piv = piv or zigzag(df, th, pts=pts)
    if not piv:
        return []
    OV = _open_valid(df)
    i0, k0, p0, _c = piv[0]
    cur = "UT" if k0 == "H" else "DT"
    v = {k: None for k in ("UT", "DT", "NR", "NRe", "SR", "SRe")}
    kk = {"UT": None, "DT": None, "NR": None, "NRe": None}
    # 趋势栏按“段”计：栏内极值只从这一段进栏之后算，起点之前的历史极值只当关键点，不当段内极值
    kk["UT"] = float(df.high.iloc[:i0 + 1].max())
    kk["DT"] = float(df.low.iloc[:i0 + 1].min())
    v[cur] = p0
    trend_side = "up" if k0 == "H" else "down"   # 最近一次记入的趋势栏方向（不是当前栏的涨跌）
    last_h = last_l = None            # 最近一个已确认的高点 / 低点（不论记在哪一栏）
    key_h = kk["UT"]          # 上方关键点：上涨趋势栏最后价 / 自然回升栏极点
    key_l = kk["DT"]          # 下方关键点：下跌趋势栏最后价 / 自然回调栏极点
    recs = []
    lastp = {k: None for k in ("UT", "DT", "NR", "NRe", "SR", "SRe")}

    def add(idx, kind, price, why, conf=True, kh=None, kl=None, fill=False, col=None):
        c = col or cur
        recs.append(dict(date=df.date.iloc[idx].strftime("%Y-%m-%d"), idx=idx, kind=kind,
                         price=float(price), col=c, label=COL[c], trend=TREND[c],
                         key=float(price),
                         key_h=float(key_h if kh is None else kh),
                         key_l=float(key_l if kl is None else kl),
                         conf=conf, fill=fill, why=why))
        lastp[c] = float(price)
        return len(recs) - 1

    add(i0, k0, p0, "起点")
    # 一栏位一段最多两条：进栏那一条（初始值）＋ 这一段的最终极值那一条。
    seg_start = i0            # 本段从哪一根开始
    seg_ext = float(p0)       # 本段已经走到的极值（随行情发展就地更新）
    seg_final = None          # 「最终值」那一格在 recs 里的下标；None＝这一段还没记最终值

    pivs = list(piv[1:])
    # tail_point 找到的极值只是“走满一个摆动”、自身还没被反向确认，按新口径不入册；
    # 它由 pending() 作为“正在形成的极值”单独输出，不进记录本、不当关键点。
    if tail:
        t = tail_point(df, piv, th, pts=pts)
        if t:
            pivs.append((t[0], t[1], t[2], None))     # 确认索引 None = 未确认

    UP_COLS = ("UT", "NR", "SR")

    # 同一交易日若同时出现 H 与 L：按日内实际先后排（先到的那一端在前）。
    # 否则会出现「先跌到当天低点、再从低点回升到当天早盘高点」这种当天根本没发生过的路径。
    def _rank(t):
        idx, kind = t[0], t[1]
        o, h, l = df.open.iloc[idx], df.high.iloc[idx], df.low.iloc[idx]
        first_h = _first_high(o, h, l, df.close.iloc[idx], bool(OV[idx]))
        return (idx, 0 if (kind == "H") == first_h else 1)
    pivs.sort(key=_rank)

    for idx, kind, p, cidx in pivs:
        conf = cidx is not None
        kh0, kl0 = key_h, key_l
        cur0 = cur                            # 这一根之前记在哪一栏
        side = trend_side                     # 这一根之前处在哪一个趋势栏
        if kind == "H":
            if side == "up" and v["UT"] is not None and p > v["UT"]:
                # ① 高于本段上涨趋势栏的最高点才算延续（只在上涨趋势中成立）
                cur = "UT"; v["UT"] = p; key_h = p; trend_side = "up"
                # 趋势确认（延续）后摆动重置：下一次回调重新算“第一次回调”，下一次回升重新算“第一次回升”
                v["NR"] = v["SR"] = v["NRe"] = v["SRe"] = None
                why = "高过上涨趋势栏最高点→延续"
            elif side == "down" and v["NR"] is not None and p > _up(v["NR"], bf, pts):
                # ④ 下跌趋势中，高过自然回升栏最高点＋一个突破＝逆转（上涨趋势中同样的幅度只记自然回升）
                cur = "UT"; v["UT"] = p; v["DT"] = None; trend_side = "up"
                v["NR"] = v["SR"] = v["NRe"] = v["SRe"] = None
                key_h = p
                # 下关键点不换成逆转前那条自然回调的低点：那是上一轮下跌里的回调，
                # 要等确认上涨之后出现第一次自然回调，才把下关键点移过去。
                why = "高过自然回升最高点＋一个突破→趋势逆转，记上涨趋势栏(5a)"
            elif v["NR"] is not None and p > v["NR"]:
                cur = "NR"; v["NR"] = p
                if side == "down":
                    key_h = p            # 下跌趋势中：自然回升最高点＝上关键点
                why = "高过前一段自然回升最高点、仍未创新高→仍记自然回升，最高点上移"
            elif v["NR"] is None:
                cur = "NR"; v["NR"] = p
                if side == "down":
                    key_h = p            # 同上；上涨趋势里第一次回升不动上关键点
                why = "第一次回升→自然回升(4b/4c)"
            else:
                # 反向已经走满一个摆动幅度（zigzag 只在这种时候给端点），就必须换栏记一条。
                # 不能因为“没越过前一段次级回升的高点”就吞掉它——那会在原地把两段并成一段，
                # 结果是换栏收尾时把新栏的价又记回旧栏，出现同一天同价两条。
                cur = "SR"; v["SR"] = p
                why = "回升落在自然回升区间→次级回升(6g)"
        else:
            if side == "down" and v["DT"] is not None and p < v["DT"]:
                # ③ 低于本段下跌趋势栏的最低点才算延续（只在下跌趋势中成立）
                cur = "DT"; v["DT"] = p; key_l = p; trend_side = "down"
                # 同上：趋势确认后摆动重置
                v["NR"] = v["SR"] = v["NRe"] = v["SRe"] = None
                why = "低过下跌趋势栏最低点→延续"
            elif side == "up" and v["NRe"] is not None and p < _dn(v["NRe"], bf, pts):
                # ② 低过自然回调栏最低点−一个突破＝逆转
                cur = "DT"; v["DT"] = p; v["UT"] = None; trend_side = "down"
                v["NRe"] = v["SRe"] = v["NR"] = v["SR"] = None
                key_l = p
                # 上关键点同理不换成逆转前的自然回升高点：那是上一轮上涨里的反弹，
                # 要等确认下跌后出现第一次自然回升，才把上关键点移过去。
                why = "低过自然回调最低点−一个突破→趋势逆转，记下跌趋势栏(5b)"
            elif v["NRe"] is not None and p < v["NRe"]:
                cur = "NRe"; v["NRe"] = p
                if side == "up":
                    key_l = p            # 上涨趋势中：自然回调最低点＝下关键点
                why = "低过前一段自然回调最低点、仍未创新低→仍记自然回调，最低点下移"
            elif v["NRe"] is None:
                cur = "NRe"; v["NRe"] = p
                if side == "up":
                    key_l = p
                why = "第一次回调→自然回调(4a/4d)"
            else:
                # 同上：跌满一个摆动幅度就换栏记，不按“有没有跌破前一段低点”去重。
                cur = "SRe"; v["SRe"] = p
                why = "回调落在自然回调区间→次级回调(6h)"

        if kind == "H":
            last_h = p
        else:
            last_l = p

        if cur == cur0:
            # —— 同一栏位继续发展：一栏最多两条，这里只就地更新「最终值」那一格
            up0 = cur in UP_COLS
            if (p > seg_ext + 1e-9) if up0 else (p < seg_ext - 1e-9):
                seg_ext = float(p)
                if seg_final is None:
                    seg_final = add(idx, kind, p, why, conf)
                else:
                    r = recs[seg_final]
                    r.update(date=df.date.iloc[idx].strftime("%Y-%m-%d"), idx=idx, kind=kind,
                             price=float(p), key=float(p), conf=conf, why=why,
                             key_h=float(key_h), key_l=float(key_l))
                    lastp[cur] = float(p)
            continue

        # —— 换栏：先把原栏位这一段的最终值补上，再记新栏的初始值。
        # 最终值取这一段真实的极值（可能出现在非端点的那一天），不是换栏那个价本身。
        up0 = cur0 in UP_COLS
        # 换栏那一天的另一个极值若出现在换栏端点之后，就不能算进上一栏（按日内先后截断）
        _o, _h, _l = df.open.iloc[idx], df.high.iloc[idx], df.low.iloc[idx]
        piv_first = (kind == "H") == _first_high(_o, _h, _l, df.close.iloc[idx], bool(OV[idx]))
        hi_eff = idx - 1 if (piv_first and kind != ("H" if up0 else "L")) else idx
        hs = df.high.values[seg_start:hi_eff + 1] if hi_eff >= seg_start else []
        ls = df.low.values[seg_start:hi_eff + 1] if hi_eff >= seg_start else []
        ext = (float(hs.max()) if up0 else float(ls.min())) if len(hs) else None
        if ext is not None and ((ext > seg_ext + 1e-9) if up0 else (ext < seg_ext - 1e-9)):
            j = seg_start + int(hs.argmax() if up0 else ls.argmin())
            if seg_final is None:
                add(j, ("H" if up0 else "L"), ext,
                    "换栏前在原栏位补记该段最终极值", True, kh0, kl0,
                    fill=True, col=cur0)
                seg_final = len(recs) - 1
            else:
                r = recs[seg_final]
                r.update(date=df.date.iloc[j].strftime("%Y-%m-%d"), idx=j,
                         kind=("H" if up0 else "L"), price=ext, key=ext,
                         key_h=float(kh0), key_l=float(kl0))
                lastp[cur0] = ext
        # 新栏的初始值（进栏那一条）
        if conf:
            add(idx, kind, p, why, True)
        else:
            # 还没被反向走满的尾点：它自己就是刚创出的极值，不能拿来当关键点
            # （关键点要等反向确认）。保留上一对已确认的价位，记录里照实写价格。
            kh = kh0 if (key_h is not None and abs(key_h - p) < 1e-9) else key_h
            kl = kl0 if (key_l is not None and abs(key_l - p) < 1e-9) else key_l
            add(idx, kind, p, why, False, kh, kl)
        seg_start = idx
        seg_ext = float(p)
        seg_final = None
    return recs


def state(df, recs):
    last = df.iloc[-1]
    r = recs[-1]
    highs = [x for x in recs if x["kind"] == "H"]
    lows = [x for x in recs if x["kind"] == "L"]
    ext = r["key_h"] if r["trend"] == "up" else r["key_l"]
    hi = [x for x in recs if x["kind"] == "H" and abs(x["price"] - r["key_h"]) < 1e-6]
    lo = [x for x in recs if x["kind"] == "L" and abs(x["price"] - r["key_l"]) < 1e-6]
    return dict(trend=r["trend"], close=float(last.close), ext=ext,
                ext_date=r["date"], draw=(float(last.close) / ext - 1) * 100 if ext else 0,
                key_h=r["key_h"], key_l=r["key_l"], last=r,
                prev_high=r["key_h"], prev_low=r["key_l"],
                prev_high_date=hi[-1]["date"] if hi else r["date"],
                prev_low_date=lo[-1]["date"] if lo else r["date"])


if __name__ == "__main__":
    for sym in ["CL", "SI", "GC"]:
        df = load(sym, start="2024-05-05")
        recs = [r for r in classify(df) if r["date"] >= "2025-11-05"]
        print("=" * 100, sym, len(recs))
        for r in recs[-12:]:
            print(f"{r['date']} {r['kind']} {r['price']:9.2f} {r['label']:<5} "
                  f"上{r['key_h'] or 0:9.2f} 下{r['key_l'] or 0:9.2f}  {r['why']}")
        print("最后一笔:", recs[-1]["label"], recs[-1]["trend"], recs[-1]["key_h"], recs[-1]["key_l"])
