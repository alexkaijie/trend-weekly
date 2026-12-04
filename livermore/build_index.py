# -*- coding: utf-8 -*-
"""把五份报告合并成一个单页首页（顶部导航切换，图表按需初始化）。

用法：python3 build_index.py
输出：/workspace/index.html（唯一文件）；发布入口 /root/.site_publish/index.html 是其硬链接
"""
import re, json, os

SRC = os.environ.get("SRC_DIR") or ("/root/.src_reports" if os.path.isdir("/root/.src_reports") else "/workspace")
# 重建流程：先 OUT_DIR=/root/.src_reports python3 build_*.py 生成五份单页，
# 再运行本脚本合并成 /workspace/index.html（工作区只留这一个文件）
OUT = [os.environ.get("OUT_HTML") or "/workspace/index.html"]
# 发布入口必须是 index.html：用硬链接指向同一份数据，不额外占用磁盘
# （GitHub Actions 等无沙箱环境可设 PUB_HTML="" 跳过）
PUB = os.environ.get("PUB_HTML", "/root/.site_publish/index.html")

# desc 只存单位后缀，数量在 main() 里按各板块实际品种数动态生成，避免写死-digit 造成菜单数量失真
FILES = [
    ("shb", "股市", "股市行情趋势分析.html", "个指数"),
    ("sector", "板块", "板块行情趋势分析.html", "个板块指数"),
    ("goods", "商品", "商品行情趋势分析.html", "个商品"),
    ("stk", "个股", "个股行情趋势分析.html", "个品种"),
    ("hold", "持仓", "持仓行情趋势分析.html", "只持仓"),
]

# 合并页每个品类只保留一句数据来源，删去冗长口径说明与免责声明
FOOTERS = {
    "shb": "数据来源：新浪财经（上证综指 000001.SH）、腾讯证券（恒生科技指数 HSTECH、标普500指数 SPX）日线行情",
    "sector": "数据来源：人工智能（930713）、生物科技（930743）、新能源（399808）、机器人（H30590）中证指数官网日线行情",
    "goods": "数据来源：新浪财经外盘期货日线行情（NYMEX CL、COMEX SI、COMEX GC 连续合约）",
    "stk": "数据来源：新浪财经（紫金矿业 601899.SH、兴业银锡 000426.SZ、宁德时代 300750.SZ、阳光电源 300274.SZ、中芯国际 688981.SH、寒武纪 688256.SH、宇树科技 688836.SH、恒瑞医药 600276.SH）日线行情",
    "hold": "数据来源：新浪财经（上海银行 601229.SH、申能股份 600642.SH、中国海油 600938.SH）日线行情",
}


def parse_call(expr):
    m = re.match(r"^(\w+)\((.*)\)$", expr.strip())
    if not m:
        return None
    fn, raw = m.group(1), m.group(2).strip()
    if raw == "this":
        return (fn, None)
    args = []
    for a in [x.strip() for x in raw.split(",")]:
        if re.fullmatch(r"'[^']*'", a):
            args.append(a[1:-1])
        elif re.fullmatch(r"-?\d+", a):
            args.append(int(a))
        elif re.fullmatch(r"-?\d+\.\d+", a):
            args.append(float(a))
        else:
            return None
    return (fn, args)


def conv_events(html):
    # onclick -> data-act / data-arg / data-key
    def repl_click(m):
        val = m.group(1)
        got = parse_call(val)
        if not got:
            return m.group(0)
        fn, args = got
        out = 'data-act="%s" data-key="1"' % fn
        if args is not None:
            out += " data-arg='%s'" % json.dumps(args, ensure_ascii=False).replace("'", "&#39;")
        return out

    html = re.sub(r'onclick="([^"]*)"', repl_click, html)

    # 键盘事件已在委托里处理，直接移除
    html = re.sub(r'\s*onkeydown="[^"]*"', "", html)
    return html


def wrap_js(js, key):
    """把报告脚本包成惰性工厂：第一次切到该页时才执行，保证容器已有尺寸。"""
    js = js.replace("document.querySelectorAll(", "root.querySelectorAll(")
    js = js.replace("document.querySelector(", "root.querySelector(")
    js = js.replace("document.getElementById(", "root.querySelector('#'+")

    # 不可见时不要把图表 resize 成 0
    js = js.replace(
        "Object.keys(charts).forEach(function (k) { charts[k].resize(); });",
        "Object.keys(charts).forEach(function (k) { if (root.offsetParent !== null) charts[k].resize(); });",
    )
    js = js.replace(
        "Object.keys(charts).forEach(k => charts[k].resize());",
        "Object.keys(charts).forEach(function (k) { if (root.offsetParent !== null) charts[k].resize(); });",
    )
    # 切品种后滚动定位：让出一/二级导航的高度（一级 50 + 二级约 62）
    js = js.replace("p.getBoundingClientRect().top - 12", "p.getBoundingClientRect().top - 116")

    head = (
        "window.__FACT['%s'] = function () {\n"
        "  var root = document.getElementById('pane-%s');\n" % (key, key)
    )
    tail = (
        "\n  return {showTab: showTab, focusPivot: focusPivot, toggleK: toggleK,"
        " toggleVals: toggleVals, resizeAll: function () {"
        " Object.keys(charts).forEach(function (k) { try { charts[k].resize(); } catch (e) {} }); }};\n"
        "};\n"
    )
    return head + js + tail


def main():
    styles, panes, echarts = [], [], None
    asofs = {}   # 每个 pane 的数据截止日，下沉到卡片显示
    descs = {}   # 每个 pane 的导航数量文案（按实际品种数动态生成）

    for key, name, fname, desc in FILES:
        s = open(os.path.join(SRC, fname), encoding="utf-8").read()

        st = re.search(r"<style>(.*?)</style>", s, re.S).group(1)
        styles.append((key, st))

        i = s.index('<div class="wrap">')
        j = s.index("<script>", i)
        body = s[i:j].rstrip()

        # 数据更新时间：优先取 meta 里"截至最新收盘"的日期，否则取数据区间末尾
        mnw = re.search(r'截至最新收盘\s*<span class="nw">([^<]*)</span>', body)
        mrange = re.search(r'<b>数据</b>\s*\d{4}-\d{2}-\d{2}\s*→\s*(\d{4}-\d{2}-\d{2})', body)
        asof = (mnw.group(1).strip() if mnw else '') or (mrange.group(1)[5:] if mrange else '')
        asofs[key] = asof

        # 按品种代码提取各自的数据截止日（JS DATA 里每个品种 dates 数组末项）。
        # 同一 pane 内各市场收盘时点不同（如标普500 比上证晚一天），
        # 因此「数据至」必须跟随品种自身，不能整组套用同一个日期。
        per_asof = {}
        for _mm in re.finditer(r'"([A-Z0-9]+)":\s*\{"sym":\s*"[^"]+",\s*"dates":\s*\[(.*?)\]', s, re.S):
            _ds = re.findall(r'"(\d{4}-\d{2}-\d{2})"', _mm.group(2))
            if _ds:
                per_asof[_mm.group(1)] = _ds[-1][5:]

        # 删除一级/二级导航之间的认知头部：<h1> + 标语 + meta 说明行
        body = re.sub(
            r'\s*<h1>.*?</h1>\s*<p class="tagline">.*?</p>\s*<div class="meta">.*?</div>',
            '\n', body, count=1, flags=re.S)

        # 数据更新时间下沉：每张卡片按自身品种(data-t)的数据截止日注入"数据至 MM-DD"
        card_pat = re.compile(
            r'(<div class="card[^>]*data-t="([A-Z0-9]+)"[^>]*>.*?<div class="cname">[^<]*(?:<span class="unit">[^<]*</span>)?</div>)',
            re.S)
        def _inject_asof(m):
            code = m.group(2)
            d = per_asof.get(code) or asof
            if not d:
                return m.group(1)
            return m.group(1) + '<span class="asof">数据至 <b>%s</b></span>' % d
        if per_asof or asof:
            body = card_pat.sub(_inject_asof, body)
        # 页脚精简：每个品类只留一句数据来源
        body = re.sub(r"<footer>.*?</footer>",
                      "<footer>" + FOOTERS.get(key, "") + "</footer>",
                      body, count=1, flags=re.S)

        # 导航数量文案：按本板块实际品种数动态生成，杜绝菜单写死数量
        desc = ("%d %s" % (len(per_asof), desc)) if per_asof else desc
        descs[key] = desc
        panes.append((key, name, desc, conv_events(body)))

        k2 = s.rfind("<script>")
        js = s[k2 + 8: s.index("</script>", k2)]
        panes[-1] = panes[-1] + (wrap_js(js, key),)

        if key == "stk":
            k = s.find("<script>")
            echarts = s[k + 8: s.index("</script>", k)]

    # 以多数派样式为基准，商品页的差异用作用域覆盖
    base = styles[0][1]
    extra = """
  @media(min-width:961px){ #pane-goods .cmprow{grid-template-columns:186px 1fr} }
  @media(max-width:640px){ #pane-goods h1{font-size:22px;letter-spacing:-.3px} }
"""
    nav_css = """
  /* ---- 顶部导航（nv- 前缀，避免与报告样式冲突） ---- */
  body{padding-top:0}
  #nav{position:fixed;top:0;left:0;right:0;z-index:99;background:rgba(255,255,255,.95);
       -webkit-backdrop-filter:saturate(180%) blur(12px);backdrop-filter:saturate(180%) blur(12px);
       border-bottom:1px solid var(--line)}
  #nav .nv-in{max-width:1200px;margin:0 auto;height:50px;padding:0 20px;display:flex;align-items:center;gap:16px}
  #nav .nv-brand{font-size:13.5px;font-weight:700;letter-spacing:.02em;color:var(--txt);white-space:nowrap}
  #nav .nv-tabs{display:flex;flex-wrap:nowrap;gap:4px;overflow-x:auto;-webkit-overflow-scrolling:touch;
                scrollbar-width:none;flex:1 1 auto;min-width:0;margin:0;padding:0;position:static}
  #nav .nv-tabs::-webkit-scrollbar{display:none}
  #nav .nv-tab{flex:0 0 auto;display:inline-flex;align-items:baseline;gap:5px;appearance:none;
               border:1px solid transparent;background:transparent;color:var(--muted);
               font-size:14px;line-height:1.2;font-family:inherit;padding:7px 12px;border-radius:8px;
               cursor:pointer;transition:background .15s,color .15s,border-color .15s;white-space:nowrap}
  #nav .nv-tab:hover{background:var(--soft);color:var(--txt)}
  #nav .nv-tab.on{background:#f2f5fb;border-color:#dfe6f2;color:#1f4f9c;font-weight:600}
  #nav .nv-tab small{font-size:11px;color:var(--dim);font-weight:400}
  #nav .nv-tab.on small{color:#5c7bb0}
  .pane{display:none}
  .pane.on{display:block}
  /* ---- 二级导航：品种切换，吸顶到一级导航下方 ---- */
  .subnav{position:sticky;top:50px;z-index:90;background:rgba(255,255,255,.96);
          -webkit-backdrop-filter:saturate(180%) blur(12px);backdrop-filter:saturate(180%) blur(12px);
          border-bottom:1px solid var(--line2)}
  .subnav-in{max-width:1200px;margin:0 auto;padding:7px 20px;display:flex;gap:6px;
             overflow-x:auto;scrollbar-width:none;-webkit-overflow-scrolling:touch}
  .subnav-in::-webkit-scrollbar{display:none}
  .subtab{flex:0 0 auto;appearance:none;border:1px solid transparent;background:var(--soft);
          color:var(--muted);font-size:12.5px;font-family:inherit;padding:6px 13px;border-radius:7px;
          cursor:pointer;white-space:nowrap;transition:background .15s,color .15s,border-color .15s;
          -webkit-tap-highlight-color:transparent}
  .subtab:hover{background:#eef2f9;color:var(--txt)}
  .subtab.on{background:#fdfaf3;border-color:#d6bd8a;color:#8a6420;font-weight:600}
  /* 二级菜单趋势箭头：上涨红色↑、下跌绿色↓ */
  .subtab .arr{font-size:12px;line-height:1;vertical-align:-1px;margin-left:4px;font-weight:700}
  .subtab .arr.up{color:var(--red)}
  .subtab .arr.dn{color:var(--green)}
  /* 下沉进品种内容的大卡片：作为该品种概览，不再是切换器 */
  .panel>.card{margin:0 0 8px}
  /* 一级/二级导航之间的认知头部已移除：收紧顶部留白、去掉首个 section 残留的 52px 上边距 */
  #pane-stk .wrap, #pane-sector .wrap, #pane-goods .wrap, #pane-shb .wrap, #pane-hold .wrap{padding-top:6px}
  .pane .wrap > section:first-child{margin-top:0}
  /* 二级导航抵消 wrap 左右内边距，与一级导航内容左边缘对齐 */
  .subnav{margin-left:-28px;margin-right:-28px}
  .subnav-in{padding-left:20px;padding-right:20px}
  /* 数据更新时间：下沉到每张卡片，置于卡片名称行右侧 */
  .card .asof{font-size:10.5px;color:var(--dim);font-weight:400;letter-spacing:0;white-space:nowrap}
  .card .asof b{color:var(--muted);font-weight:600;font-variant-numeric:tabular-nums}
  /* 当前趋势 badge 常驻卡片右上角（窄屏媒体查询会把 card-top 改单列，这里覆盖回来） */
  @media(max-width:960px){
    .panel>.card .card-top{grid-template-columns:minmax(0,1fr) auto;gap:6px 8px}
    .panel>.card .badge{align-self:start;white-space:nowrap;text-align:right;
                         font-size:clamp(9px,2.6vw,11px);padding:3px 8px;line-height:1.5}
    .panel>.card .badge span{display:block;white-space:nowrap}
    .panel>.card .badge em{display:block;font-size:clamp(8px,2.3vw,10px);white-space:nowrap;margin-left:0}
  }
  [id^="chart-"]{scroll-margin-top:118px}
  /* 报告内旧的品种切换条已由二级导航取代 */
  .tabs{display:none}
  @media(max-width:640px){
    #nav .nv-in{height:46px;padding:0 12px;gap:8px}
    #nav .nv-brand{display:none}
    #nav .nv-tab{padding:6px 10px;font-size:13px}
    #nav .nv-tabs{-webkit-mask-image:linear-gradient(90deg,#000 0,#000 calc(100% - 22px),transparent 100%);
                  mask-image:linear-gradient(90deg,#000 0,#000 calc(100% - 22px),transparent 100%)}
    .subnav{top:46px;margin-left:-16px;margin-right:-16px}
    .subnav-in{padding:6px 12px;gap:5px;
               -webkit-mask-image:linear-gradient(90deg,#000 0,#000 calc(100% - 20px),transparent 100%);
               mask-image:linear-gradient(90deg,#000 0,#000 calc(100% - 20px),transparent 100%)}
    .subtab{font-size:12px;padding:5px 11px}
    #pane-stk .wrap, #pane-sector .wrap, #pane-goods .wrap, #pane-shb .wrap, #pane-hold .wrap{padding-top:6px}
  }
"""
    nav_html = ['<nav id="nav"><div class="nv-in"><span class="nv-brand">行情趋势分析</span><div class="nv-tabs">']
    for idx, (key, name, fname, unit) in enumerate(FILES):
        on = " on" if idx == 0 else ""
        nav_html.append(
            '<button class="nv-tab%s" data-k="%s" type="button">%s<small>%s</small></button>'
            % (on, key, name, descs.get(key, unit))
        )
    nav_html.append("</div></div></nav>")

    pane_html = []
    for idx, (key, name, desc, body, js) in enumerate(panes):
        on = " on" if idx == 0 else ""
        pane_html.append('<section class="pane%s" id="pane-%s" data-name="%s" data-asof="%s">\n%s\n</section>'
                         % (on, key, name, asofs.get(key, ""), body))

    script_js = []
    for (key, name, desc, body, js) in panes:
        script_js.append(js)

    shell = """(function () {
  var FACT = window.__FACT, API = {}, CUR = null;
  var panes = Array.prototype.slice.call(document.querySelectorAll('.pane'));
  var tabs  = Array.prototype.slice.call(document.querySelectorAll('#nav .nv-tab'));

  function ensure(k) {
    if (API[k]) return API[k];
    if (!FACT[k]) return null;
    API[k] = FACT[k]();
    return API[k];
  }

  // 二级导航：在每个 pane 生成品种 tab，并把大卡片下沉到各自品种内容顶部
  function buildSubnav() {
    panes.forEach(function (pane) {
      var k = pane.id.slice(5);
      var cards = pane.querySelectorAll('.cards .card[data-t]');
      if (!cards.length) return;
      var bar = document.createElement('div');
      bar.className = 'subnav';
      var inner = document.createElement('div');
      inner.className = 'subnav-in';
      Array.prototype.slice.call(cards).forEach(function (card) {
        var sym = card.dataset.t;
        var nm = card.querySelector('.cname');
        var b = document.createElement('button');
        b.type = 'button';
        b.className = 'subtab' + (card.classList.contains('on') ? ' on' : '');
        b.dataset.act = 'showTab';
        b.dataset.key = '1';
        b.dataset.arg = JSON.stringify([sym]);
        b.dataset.t = sym;
        // 只取标的名称，剔除卡片名称里的单位（.unit，如 美元/盎司、元）
        if (nm) {
          var label = nm.cloneNode(true);
          var unit = label.querySelector('.unit');
          if (unit) unit.remove();
          b.textContent = label.textContent.trim() || sym;
        } else {
          b.textContent = sym;
        }
        // 趋势箭头：读取卡片 badge 的当前趋势，上涨红↑、下跌绿↓
        var badge = card.querySelector('.badge span');
        var trend = badge ? badge.textContent.trim() : '';
        if (trend.indexOf('上涨趋势') >= 0) {
          var a = document.createElement('span');
          a.className = 'arr up'; a.textContent = '↑';
          a.title = trend; b.appendChild(a);
        } else if (trend.indexOf('下跌趋势') >= 0) {
          var d = document.createElement('span');
          d.className = 'arr dn'; d.textContent = '↓';
          d.title = trend; b.appendChild(d);
        }
        inner.appendChild(b);
        // 卡片下沉到对应品种 panel 顶部
        var panel = pane.querySelector('#p-' + sym);
        if (panel && card.parentNode !== panel) panel.insertBefore(card, panel.firstChild);
      });
      bar.appendChild(inner);
      var box = pane.querySelector('.cards');
      if (box) box.parentNode.insertBefore(bar, box);
    });
  }
  buildSubnav();

  function show(k, push) {
    var pane = document.getElementById('pane-' + k);
    if (!pane) return;
    panes.forEach(function (p) { p.classList.toggle('on', p === pane); });
    tabs.forEach(function (t) { t.classList.toggle('on', t.dataset.k === k); });
    CUR = k;
    var api = ensure(k);
    setTimeout(function () { if (api) api.resizeAll(); }, 60);
    setTimeout(function () { if (api) api.resizeAll(); }, 320);
    if (push && location.hash !== '#' + k) {
      try { history.replaceState(null, '', '#' + k); } catch (e) { location.hash = k; }
    }
    try { window.scrollTo({top: 0, behavior: 'auto'}); } catch (e) { window.scrollTo(0, 0); }
  }

  function run(el) {
    var pane = el.closest('.pane');
    if (!pane) return;
    var k = pane.id.slice(5);
    var api = ensure(k);
    if (!api) return;
    var act = el.dataset.act;
    var args = [];
    if (el.dataset.arg) { try { args = JSON.parse(el.dataset.arg); } catch (e) { args = []; } }
    if (act === 'showTab') {
      api.showTab(args[0]);
      pane.querySelectorAll('.subnav .subtab').forEach(function (b) {
        b.classList.toggle('on', b.dataset.t === args[0]);
      });
      var sb = pane.querySelector('.subnav-in');
      var act2 = pane.querySelector('.subnav .subtab.on');
      if (sb && act2 && sb.scrollWidth > sb.clientWidth) {
        try { act2.scrollIntoView({block: 'nearest', inline: 'center', behavior: 'smooth'}); } catch (e) {}
      }
    }
    else if (act === 'focusPivot') api.focusPivot(args[0], args[1]);
    else if (act === 'toggleK') api.toggleK(el);
    else if (act === 'toggleVals') api.toggleVals(el);
  }

  document.addEventListener('click', function (e) {
    var t = e.target.closest('#nav [data-k]');
    if (t) { show(t.dataset.k, true); return; }
    var el = e.target.closest('[data-act]');
    if (el) { e.preventDefault(); run(el); }
  });

  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    var el = e.target.closest('[data-act][data-key]');
    if (!el) return;
    e.preventDefault();
    run(el);
  });

  window.addEventListener('hashchange', function () {
    var k = (location.hash || '').replace('#', '');
    if (k && k !== CUR && document.getElementById('pane-' + k)) show(k, false);
  });

  window.addEventListener('resize', function () {
    var api = API[CUR];
    if (api) setTimeout(api.resizeAll, 120);
  });

  var start = (location.hash || '').replace('#', '');
  var ok = panes.some(function (p) { return p.id === 'pane-' + start; });
  show(ok ? start : panes[0].id.slice(5), false);
})();
"""

    doc = []
    doc.append("<!DOCTYPE html>")
    doc.append('<html lang="zh-CN">')
    doc.append("<head>")
    doc.append('<meta charset="utf-8">')
    doc.append('<meta name="viewport" content="width=device-width, initial-scale=1">')
    doc.append("<title>行情趋势分析 · 股市 / 板块 / 商品 / 个股 / 持仓</title>")
    doc.append("<style>" + base + extra + nav_css + "</style>")
    doc.append("</head>")
    doc.append("<body>")
    doc.append("".join(nav_html))
    doc.append("".join(pane_html))
    doc.append("<script>" + echarts + "</script>")
    doc.append("<script>window.__FACT = {};</script>")
    doc.append("<script>" + "\n".join(script_js) + "</script>")
    doc.append("<script>" + shell + "</script>")
    doc.append("</body>")
    doc.append("</html>")

    html = "\n".join(doc)
    for p in OUT:
        with open(p, "w", encoding="utf-8") as f:
            f.write(html)
    if PUB:
        os.makedirs(os.path.dirname(PUB), exist_ok=True)
        if os.path.exists(PUB):
            os.remove(PUB)
        try:
            os.link(OUT[0], PUB)
        except OSError:
            import shutil
            shutil.copy2(OUT[0], PUB)
        print("written", len(html), "bytes ->", OUT, "+ hardlink", PUB)
    else:
        print("written", len(html), "bytes ->", OUT)


if __name__ == "__main__":
    main()
