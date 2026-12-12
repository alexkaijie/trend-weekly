// 把指定 HTML 文件里的 <script> 块用 Babel 转译为 ES5（目标 Safari 9）。
// 用法: node es5ify.js <html文件路径>
// 依赖: @babel/core, @babel/preset-env（构建环境按需安装）
const fs = require('fs');
const babel = require('@babel/core');

const file = process.argv[2];
if (!file) { console.error('usage: node es5ify.js <file.html>'); process.exit(1); }
let html = fs.readFileSync(file, 'utf8');

const re = /<script([^>]*)>([\s\S]*?)<\/script>/g;
let changed = 0;
html = html.replace(re, (m, attrs, code) => {
  // 无 src 的内联脚本才处理；空脚本跳过
  if (/\bsrc\s*=/.test(attrs) || !code.trim()) return m;
  // 已是纯 ES5 的块跳过（用简单检测：无 const/let/箭头）
  if (!/\b(const|let)\s/.test(code) && !/=>/.test(code)) return m;
  try {
    const out = babel.transformSync(code, {
      presets: [['@babel/preset-env', { targets: { safari: '9' }, modules: false }]],
      compact: false, comments: true
    });
    changed++;
    return '<script' + attrs + '>' + out.code + '</script>';
  } catch (e) {
    console.error('BABEL skip block:', e.message.slice(0, 120));
    return m;
  }
});
fs.writeFileSync(file, html, 'utf8');
console.log('es5ify: transpiled', changed, 'script blocks ->', file);
