# -*- coding: utf-8 -*-
"""到点带文案：全部由当前关键点现算，避免硬编码价格跟引擎脱节。"""


from decimal import Decimal, ROUND_HALF_UP

from engine import _dn, _up


def _n(x):
    q = Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{q:,}"


def _p(x):
    """带符号百分比，负号用 U+2212"""
    return f"{x:+.1f}%".replace("-", "\u2212")


def trig_text(d, band, pts=False, unit="点"):
    """四类买卖点，返回带 <b> 标签的 HTML 串。

    pts=True 时 band 是绝对点数（如 100 点），False 时是比例（如 0.04）。
    """
    sup, res, c = d["sup"], d["res"], d["close"]
    b = float(band) if pts else int(round(band * 100))
    span = f"{b:,.0f} {unit}" if pts else f"{b}%"
    # 回踩进带带宽 = 突破的一半；回升/突破/止损仍用一个突破 band
    in_band = band / 2 if pts else band * 0.5
    lo, hi = _dn(sup, in_band, pts), _up(sup, in_band, pts)
    stop_l = _dn(sup, band, pts)
    # 卖点进带带宽同样取突破的一半，与买点带宽一致；突破/回落仍用一个突破 band
    rlo, rhi = _dn(res, in_band, pts), _up(res, in_band, pts)
    nb = _up(res, band, pts)
    p = d.get("pend")

    if c > hi:
        pos = f"现价 {_n(c)} 高出带上沿 {(c / hi - 1) * 100:.1f}%，得先回落进带"
    elif c < lo:
        pos = f"现价 {_n(c)} 已在带下沿之下 {(1 - c / lo) * 100:.1f}%，要站回 {_n(sup)} 再按回踩算"
    else:
        pos = f"现价 {_n(c)} 就在带内"

    # 带内最低点：若未确认段是更低的新低，回踩的这波低点以它为准
    low_ref = p["price"] if (p and p["kind"] == "L" and p["price"] < sup) else sup
    trig_l = max(sup, _up(low_ref, band, pts))
    if low_ref < sup:
        if _up(low_ref, band, pts) > sup:
            buy = (f"回到 {_n(sup)} 上下半个突破[{_n(lo)}~{_n(hi)}]带内，这波最低 {_n(low_ref)}、"
                   f"较它回升一个突破（{_n(trig_l)}）即买——{pos}，等盘中摸到 {_n(trig_l)} 才算数。")
        else:
            buy = (f"回到 {_n(sup)} 上下半个突破[{_n(lo)}~{_n(hi)}]带内，这波最低 {_n(low_ref)}；"
                   f"触发价取「最低＋一个突破」与「关键点」里更高的那个，所以得先站回 {_n(sup)}"
                   f"（从这波最低起算要回升 {_n(sup - low_ref)}）才买——{pos}。")
    else:
        buy = (f"回到 {_n(sup)} 上下半个突破[{_n(lo)}~{_n(hi)}]带内、"
               f"较这波低点回升一个突破（{_n(trig_l)}）即买——{pos}，需收盘站稳 {_n(trig_l)} 才算数。")

    if pts:
        nb_txt = f"{_n(res)}＋一个突破"
        lo_txt = f"{_n(sup)}−一个突破"
    else:
        nb_txt = f"{_n(res)}×{1 + band:.2f}"
        lo_txt = f"{_n(sup)}×{1 - band:.2f}"

    parts = [
        f"<b>最佳买点（回踩支撑）</b>：{buy}",
        f"<b>次佳买点（向上突破）</b>：盘中站上 {_n(nb)}（{nb_txt}）"
        + ("，现价已在其上，这一档已经用过。" if c > nb else "。"),
        f"<b>最佳卖点（突破受阻）</b>：持仓中价格再到 {_n(res)} 上下半个突破[{_n(rlo)}~{_n(rhi)}]受阻、"
        f"自这波最高点回落一个突破、收盘站稳触发价即卖（不再要求在下跌趋势中）；盘中站上 {_n(nb)} 就算突破、继续持有，这条受阻卖点不再适用。",
        f"<b>次佳卖点（向下突破）</b>：盘中跌破 {_n(stop_l)}（{lo_txt}）即止损。",
    ]

    return "".join(parts)
