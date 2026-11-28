# 行情趋势分析 · 每日更新

一套基于「六栏记录法」的行情跟踪报告：抓取指数、板块、商品、个股与持仓的日线，按六栏状态分类、标注关键点与买卖点，最终合并成一个可交互的单页网站。

## 在线访问

交易日每天两次由 GitHub Actions 自动更新并部署到 GitHub Pages：

| 时间（北京时间） | 覆盖市场 |
|---|---|
| 17:00 | A 股（15:00 收盘）、港股（16:00 收盘）、板块指数 |
| 07:00（次日） | 美股、商品（美盘收盘后） |

休市日或无新数据时不提交、不重复部署。

- 入口：https://alexkaijie.github.io/trend-weekly/

## 覆盖品种

| 类别 | 品种 |
|---|---|
| 股市 | 上证指数、恒生科技、标普 500 |
| 板块 | CS 人工智能、生物医药、中证军工 |
| 商品 | 黄金、白银、原油 |
| 个股 | 中国海油、紫金矿业、宁德时代、阳光电源、中芯国际、寒武纪 |
| 持仓 | 上海银行、申能股份、比亚迪 |

## 目录结构

```
.
├── dist/index.html                 # 生成物（每次运行覆盖），Pages 部署目录
├── livermore/
│   ├── update.sh                   # 一键流程：抓取 → 生成五份单页 → 合并
│   ├── fetch_*.py                  # 行情抓取（新浪财经 / 中证指数官网）
│   ├── engine.py / long.py         # 六栏分类、关键点、买卖点引擎
│   ├── build_*.py                  # 五份报告 + 合并首页的构建脚本
│   ├── assets.py                   # 页面模板与内联 ECharts
│   └── data/*.json                 # 日线快照（每次更新后提交回仓库）
└── .github/workflows/weekly-update.yml
```

## 本地运行

```bash
cd livermore
OUT_DIR=/tmp/build OUT_HTML=/tmp/dist/index.html SKIP_PUBLISH=1 bash update.sh
```

生成结果在 `/tmp/dist/index.html`，直接用浏览器打开即可。

## 说明

- 数据来源为公开行情接口，仅作趋势记录与复盘使用，不构成投资建议。
- 抓取失败时沿用仓库中的上一版快照，不会中断整条流程。
- 站点已禁止搜索引擎收录（`robots.txt` + `noindex`）。
