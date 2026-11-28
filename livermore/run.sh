#!/usr/bin/env bash
# 行情趋势分析：抓数据 → 生成五份 HTML（商品 / 股市 / 个股 / 板块 / 持仓）
# 用法: ./run.sh            输出到上一级目录（默认 /workspace）
#       OUT_DIR=/tmp ./run.sh
set -uo pipefail
cd "$(dirname "$0")"

OUT_DIR="${OUT_DIR:-$(cd .. && pwd)}"
export OUT_DIR

if ! python3 -c "import pandas, numpy" >/dev/null 2>&1; then
  echo "[setup] 安装依赖 pandas / numpy"
  pip3 install -q pandas numpy >/dev/null 2>&1 \
    || pip3 install -q --break-system-packages pandas numpy >/dev/null 2>&1
fi

fail=0
echo "[1/3] 抓取行情数据（指数 / 商品 / 个股 / 板块）"
python3 fetch_data.py   || fail=$((fail+1))
python3 fetch_stk.py    || fail=$((fail+1))
python3 fetch_sector.py || fail=$((fail+1))

echo "[2/3] 生成 商品行情趋势分析"
python3 build_gc.py || fail=$((fail+1))

echo "[3/3] 生成 股市 / 个股 / 板块 / 持仓 四份"
python3 build4.py       || fail=$((fail+1))
python3 build_stk.py    || fail=$((fail+1))
python3 build_sector.py || fail=$((fail+1))
python3 build_shb.py    || fail=$((fail+1))

echo
echo "输出目录: $OUT_DIR"
ls -lh "$OUT_DIR"/商品行情趋势分析.html "$OUT_DIR"/股市行情趋势分析.html \
       "$OUT_DIR"/个股行情趋势分析.html "$OUT_DIR"/板块行情趋势分析.html \
       "$OUT_DIR"/持仓行情趋势分析.html 2>/dev/null
if [ "$fail" -ne 0 ]; then
  echo "[错误] 有 $fail 个步骤失败，请检查上面的日志"
  exit 1
fi
echo "[完成] 五份报告已生成（固定文件名，直接覆盖最新版）"
