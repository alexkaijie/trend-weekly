# -*- coding: utf-8 -*-
"""抓取三只持仓个股日线（上海银行 / 申能股份 / 中国海油），写入 ./data/*.json

与 fetch_stk.py 共用同一套新浪接口与复权逻辑，只是标的换成持仓。
"""
import json
import os
import sys

import livek
from fetch_stk import kline, factors, adjust, DATA, AS_OF

JOBS = [
    ("SHB", "上海银行", "sh601229"),
    ("SN",  "申能股份", "sh600642"),
    ("CNOOC", "中国海油", "sh600938"),
]


def main():
    os.makedirs(DATA, exist_ok=True)
    for sym, name, code in JOBS:
        try:
            raw = kline(code)
            raw.sort(key=lambda x: x["date"])
            # 当日补全：历史日 K 还没出今天那根时，用新浪实时接口补一根（不复权，与 raw 同口径）
            try:
                raw, _ = livek.merge(raw, livek.sina_a(code))
            except Exception:
                pass
            if AS_OF:
                raw = [r for r in raw if r["date"] <= AS_OF]
            raw_out = [dict(date=r["date"], open=r["open"], high=r["high"],
                            low=r["low"], close=r["close"], volume=r["volume"])
                       for r in raw]
            json.dump(raw_out, open(os.path.join(DATA, f"{sym}.raw.json"), "w", encoding="utf-8"),
                      ensure_ascii=False)
            rows = adjust(raw_out, factors(code))
            json.dump(rows, open(os.path.join(DATA, f"{sym}.json"), "w", encoding="utf-8"),
                      ensure_ascii=False)
            print(f"{sym:<5}{name:<6}{code:<10}{len(rows):>6} 条  "
                  f"{rows[0]['date']} ~ {rows[-1]['date']}  最新 {rows[-1]['close']:.2f}")
        except Exception as e:
            print(f"{sym:<5}{name:<6}{code:<10} 失败：{e}")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
