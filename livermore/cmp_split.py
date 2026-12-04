"""把「收益对比」整段按品种拆开，让每个品种的条形块与点评回到自己的品类页签。

输入是各 build_*.py 里 cmp_block() 产出的整段 HTML：
    <p class="lead">…五档说明…</p>
    <div class="cmp">…</div> ×3（按 ASSETS 顺序）
    <p class="cmplead">…三品种合计…</p>
    <div class="cmpnote"><p>①…</p><p>②…</p><p>③…</p><p>④…</p><p>⑤…</p></div>
    <p class="note">口径…</p>

输出：
    per[i]  —— 第 i 个品种的 <div class="sigblock"> 片段（标题＋五档条形＋该品种点评）
    tail    —— 页面级收尾（合计 lead、④ 结论、⑤ 基准、口径），不再重复条形
"""

import re

CIRC = "①②③④⑤⑥"


def split_cmp(html, syms, title="收益对比",
              badge=""):
    cut = html.index('<p class="cmplead">')
    head, tail = html[:cut], html[cut:]

    lead = head[:head.index('<div class="cmp">')].strip()
    m = re.match(r'<p[^>]*>(.*?)</p>\s*$', lead, re.S)
    lead = (m.group(1).strip() if m else lead)
    blocks = ['<div class="cmp">' + p for p in head.split('<div class="cmp">')[1:]]
    assert len(blocks) == len(syms), (len(blocks), len(syms))

    # 点评段落已移除：按「口径 note」拆分出页面级收尾，品种块不再带点评。
    pos = [m.start() for m in re.finditer(r'<p class="note">口径', tail)]
    if pos:
        foot = tail[pos[0]:]                       # 口径 note
        lead_tail = tail[:pos[0]].strip()          # cmplead（合计说明）
    else:
        foot = ''
        lead_tail = tail.strip()

    per = []
    for i, s in enumerate(syms):
        per.append(
            f'<div class="sigblock">\n'
            f'      <div class="sighead"><h3>{title}</h3>'
            + (f'<span class="posbadge">{badge}</span>' if badge else '')
            + '</div>'
            f'      {blocks[i]}\n'
            f'    </div>')

    page = (lead_tail + ('\n    ' + foot.strip() if foot else ''))
    return per, page
