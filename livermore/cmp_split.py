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
              badge="条形＝净额 · 单笔等权 · 不复利"):
    cut = html.index('<p class="cmplead">')
    head, tail = html[:cut], html[cut:]

    lead = head[:head.index('<div class="cmp">')].strip()
    m = re.match(r'<p[^>]*>(.*?)</p>\s*$', lead, re.S)
    lead = (m.group(1).strip() if m else lead)
    blocks = ['<div class="cmp">' + p for p in head.split('<div class="cmp">')[1:]]
    assert len(blocks) == len(syms), (len(blocks), len(syms))

    pos = [m.start() for m in re.finditer(r'<p><b>[%s]' % CIRC, tail)]
    assert len(pos) >= len(syms), (len(pos), len(syms))
    paras = [tail[pos[i]:pos[i + 1]] for i in range(len(syms) - 1)]
    last = tail[pos[-1]:]
    j = last.index('</div>')
    paras.append(last[:j])
    foot = last[j:]                       # </div> + 口径 note

    per = []
    for i, s in enumerate(syms):
        para = re.sub(r'<b>[%s]\s*' % CIRC, '<b>', paras[i].strip(), count=1)
        note = '<div class="cmpnote">\n      ' + para + '\n    </div>'
        per.append(
            f'<div class="sigblock">\n'
            f'      <div class="sighead"><h3>{title}</h3>'
            f'<span class="posbadge">{badge}</span></div>\n'
            f'      {blocks[i]}\n'
            f'      {note}\n'
            f'    </div>')

    page = (tail[:pos[0]].strip() + '\n    ' + foot.strip())
    return per, page
