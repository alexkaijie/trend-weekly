#!/usr/bin/env bash
# 每周六 08:00 全量更新：抓最新行情 → 生成五份单页 → 合并成 index.html → 发布到线上
# 手动执行：/workspace/livermore/update.sh
#
# 容错策略：
#   · 抓取失败 → 沿用本地旧快照（fetch 脚本自身会保留旧文件），继续生成与发布
#   · 生成失败 → 中止，不发布半成品（exit 2/3）
#   · 发布失败 → 本地页面已更新，但线上未同步（exit 5），日志里给出原因
#
# 日志：/workspace/livermore/logs/update-YYYYMMDD.log（保留最近 8 份）
# 结束时会打印 RESULT: OK / OK_LOCAL_ONLY / FAIL:<步骤>，便于自动化任务判断
set -uo pipefail
cd "$(dirname "$0")"

LOG_DIR="$(pwd)/logs"
mkdir -p "$LOG_DIR"
LOG="$LOG_DIR/update-$(date '+%Y%m%d').log"
exec > >(tee -a "$LOG") 2>&1

export OUT_DIR="${OUT_DIR:-/root/.src_reports}"
mkdir -p "$OUT_DIR"

echo "===== $(date '+%Y-%m-%d %H:%M:%S') 开始更新 ====="
echo "host=$(hostname) pwd=$(pwd) node=$(command -v node || echo none) py=$(command -v python3 || echo none)"
echo "RUNTIME_ID=${AGENTOS_RUNTIME_ID:-<未设置>}"

warn=0
# 分市场抓取：SECTIONS=cn|hk|sector|us|all（默认 all）
# 商品 24 小时交易，若每次都抓会让盘中价反复触发重建，故只在美股收盘后那次抓
SECTIONS="${SECTIONS:-all}"
case "$SECTIONS" in
  cn)     run_data=1; data_only="SH";           run_stk=1; run_hold=1; run_sector=1 ;;
  hk)     run_data=1; data_only="HSTECH";       run_stk=0; run_hold=0; run_sector=0 ;;
  sector) run_data=0; data_only="";             run_stk=0; run_hold=0; run_sector=1 ;;
  us)     run_data=1; data_only="SPX,GC,SI,CL"; run_stk=0; run_hold=0; run_sector=0 ;;
  cnall)  run_data=1; data_only="SH,HSTECH";    run_stk=1; run_hold=1; run_sector=1 ;;
  *)      run_data=1; data_only="";             run_stk=1; run_hold=1; run_sector=1 ;;
esac
echo "[抓取范围] SECTIONS=$SECTIONS data=$run_data/${data_only:-全部} stk=$run_stk hold=$run_hold sector=$run_sector"

echo "[1/3] 抓取行情数据"
if [ "$run_data" = "1" ]; then
  if [ -n "$data_only" ]; then
    ONLY="$data_only" python3 fetch_data.py || { warn=1; echo "  ! 指数/商品抓取有失败项"; }
  else
    python3 fetch_data.py || { warn=1; echo "  ! 指数/商品抓取有失败项"; }
  fi
fi
[ "$run_stk" = "1" ]    && { python3 fetch_stk.py    || { warn=1; echo "  ! 个股抓取有失败项"; }; }
[ "$run_hold" = "1" ]   && { python3 fetch_hold.py   || { warn=1; echo "  ! 持仓抓取有失败项"; }; }
[ "$run_sector" = "1" ] && { python3 fetch_sector.py || { warn=1; echo "  ! 板块抓取有失败项"; }; }
true

echo "[2/3] 生成五份单页"
python3 build_gc.py     || { echo "RESULT: FAIL:build_gc"; exit 2; }
python3 build4.py       || { echo "RESULT: FAIL:build4"; exit 2; }
python3 build_stk.py    || { echo "RESULT: FAIL:build_stk"; exit 2; }
python3 build_sector.py || { echo "RESULT: FAIL:build_sector"; exit 2; }
python3 build_shb.py    || { echo "RESULT: FAIL:build_shb"; exit 2; }

echo "[3/3] 合并首页并发布"
export SRC_DIR="${SRC_DIR:-$OUT_DIR}"
if [ "${SKIP_PUBLISH:-0}" = "1" ]; then export PUB_HTML=""; fi
python3 build_index.py  || { echo "RESULT: FAIL:build_index"; exit 3; }

if [ "${SKIP_PUBLISH:-0}" = "1" ]; then
  echo "已跳过发布（SKIP_PUBLISH=1）"
  echo "===== $(date '+%Y-%m-%d %H:%M:%S') 更新完成（抓取告警: $warn，仅本地）====="
  echo "RESULT: OK_LOCAL_ONLY"
  echo "LOG: $LOG"
  exit 0
fi

pub_rc=0
./publish.sh || pub_rc=$?
if [ $pub_rc -ne 0 ]; then
  echo "  × 发布失败（退出码 $pub_rc）——本地页面已更新，线上仍是上一版"
  echo "===== $(date '+%Y-%m-%d %H:%M:%S') 更新结束（抓取告警: $warn，发布失败）====="
  echo "RESULT: OK_LOCAL_ONLY"
  echo "LOG: $LOG"
  exit 5
fi

# 只保留最近 8 份日志
ls -1t "$LOG_DIR"/update-*.log 2>/dev/null | tail -n +9 | xargs -r rm -f

echo "===== $(date '+%Y-%m-%d %H:%M:%S') 更新完成（抓取告警: $warn）====="
echo "RESULT: OK"
echo "LOG: $LOG"
exit 0
