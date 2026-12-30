import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';

const css=readFileSync(join(process.cwd(),'src/renderer/styles/tokens.css'),'utf8');
const root=css.match(/:root\s*\{([\s\S]*?)\n\}/)[1];
const colors=Object.fromEntries([...root.matchAll(/--([\w-]+):\s*(#[0-9a-fA-F]{6})\s*;/g)].map(m=>[m[1],m[2]]));
const darkBlock=css.match(/body\.dark\s*\{([\s\S]*?)\n\}/)[1];
const darkColors=Object.fromEntries([...darkBlock.matchAll(/--([\w-]+):\s*(#[0-9a-fA-F]{6})\s*;/g)].map(m=>[m[1],m[2]]));
function luminance(hex){
  const channels=[1,3,5].map(index=>parseInt(hex.slice(index,index+2),16)/255).map(value=>value<=0.04045?value/12.92:((value+0.055)/1.055)**2.4);
  return 0.2126*channels[0]+0.7152*channels[1]+0.0722*channels[2];
}
function contrast(a,b){const x=luminance(a),y=luminance(b);return (Math.max(x,y)+0.05)/(Math.min(x,y)+0.05);}

test('light semantic text colors meet WCAG AA normal-text contrast',()=>{
  for(const [foreground,background] of [['good','good-bg'],['warn','warn-bg'],['bad','bad-bg'],['text','panel'],['muted','panel'],['accent','panel'],['ink-on-accent','accent']]){
    assert.ok(contrast(colors[foreground],colors[background])>=4.5,`${foreground}/${background}: ${contrast(colors[foreground],colors[background]).toFixed(3)}`);
  }
});

// 深色（Codex）断言：--text-faint 与任何 placeholder 配对有意不入表（faint/bg ≈3.2:1，
// 只用于占位/禁用/装饰）；被断言的 token 在 body.dark 里一律是 6 位 hex。
test('dark semantic text colors meet WCAG AA normal-text contrast',()=>{
  for(const [foreground,background] of [['text','bg'],['text-muted','bg'],['text','surface'],['text-muted','surface'],['text','surface-input'],['accent','bg'],['success','bg'],['warning','bg'],['danger','bg'],['bg','accent']]){
    assert.ok(darkColors[foreground],`missing 6-digit hex token in body.dark: --${foreground}`);
    assert.ok(darkColors[background],`missing 6-digit hex token in body.dark: --${background}`);
    assert.ok(contrast(darkColors[foreground],darkColors[background])>=4.5,`${foreground}/${background}: ${contrast(darkColors[foreground],darkColors[background]).toFixed(3)}`);
  }
});

/* ── 主题感知解析（终审 I-2）──────────────────────────────────────────
   body.dark 里五个 --graph-status-*-bg / -ink 全是 var(--…) 引用，而上面的 darkColors 只认
   6 位十六进制：旧版「双主题」守卫在深色分支里 fg/bg 都是 undefined，被 `continue` 整条跳过，
   测试名写着 both themes 却只断言了浅色。这里按 CSS 级联把 body.dark 覆盖叠到 :root 上，
   再沿 var() 链代换到最终色值；解析不出来就是红，不再静默跳过。                    */
const declarations=block=>Object.fromEntries(
  [...block.replace(/\/\*[\s\S]*?\*\//g,'').matchAll(/--([\w-]+):\s*([^;]+);/g)].map(m=>[m[1],m[2].trim()])
);
const rootDecls=declarations(root);
const THEME_DECLS={light:rootDecls,dark:{...rootDecls,...declarations(darkBlock)}};

function parseColor(value){
  if(typeof value!=='string')return null;
  const six=value.match(/^#([0-9a-fA-F]{6})$/);
  if(six)return {r:parseInt(six[1].slice(0,2),16),g:parseInt(six[1].slice(2,4),16),b:parseInt(six[1].slice(4,6),16),a:1};
  const three=value.match(/^#([0-9a-fA-F]{3})$/);
  if(three){const [r,g,b]=[...three[1]].map(c=>parseInt(c+c,16));return {r,g,b,a:1};}
  const rgb=value.match(/^rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*(?:[,/]\s*([\d.]+)\s*)?\)$/);
  if(rgb)return {r:Number(rgb[1]),g:Number(rgb[2]),b:Number(rgb[3]),a:rgb[4]===undefined?1:Number(rgb[4])};
  return null;
}
// var(--x) 沿同一主题表代换；成环或缺失返回 null，由断言报红。
function resolveTokenName(theme,name,seen=new Set()){
  if(seen.has(name))return null;
  seen.add(name);
  const raw=THEME_DECLS[theme][name];
  if(typeof raw!=='string')return null;
  const ref=raw.match(/^var\(\s*--([\w-]+)\s*\)$/);
  return ref?resolveTokenName(theme,ref[1],seen):name;
}
function resolveToken(theme,name){
  const final=resolveTokenName(theme,name);
  return final?parseColor(THEME_DECLS[theme][final]):null;
}
// 半透明底按合成色算：图状态徽标是 ReactFlow 节点，垫在画布底色 --bg 上
// （styles/components.css:886 `body.dark .react-flow__background { background-color: var(--bg) }`）。
function resolvePainted(theme,name){
  const value=resolveToken(theme,name);
  if(!value)return null;
  if(value.a>=1)return value;
  const backdrop=resolveToken(theme,'bg');
  if(!backdrop)return null;
  const a=value.a;
  return {r:value.r*a+backdrop.r*(1-a),g:value.g*a+backdrop.g*(1-a),b:value.b*a+backdrop.b*(1-a),a:1};
}
function relativeLuminance({r,g,b}){
  const channels=[r,g,b].map(value=>value/255).map(value=>value<=0.04045?value/12.92:((value+0.055)/1.055)**2.4);
  return 0.2126*channels[0]+0.7152*channels[1]+0.0722*channels[2];
}
function contrastRgb(a,b){const x=relativeLuminance(a),y=relativeLuminance(b);return (Math.max(x,y)+0.05)/(Math.min(x,y)+0.05);}
const describe=({r,g,b})=>`rgb(${r.toFixed(1)}, ${g.toFixed(1)}, ${b.toFixed(1)})`;

// 图状态徽标（评审 d-0002 回归守卫）：skipped 的 ink 曾指向 --text-faint，
// 深色下 2.79:1（HEAD 是 6.60:1）。这里断言五个状态的 ink/bg 配对都 >= 4.5:1。
// --text-faint 一类「只做装饰」的 token 不参与配对，避免再次被拿去画真实节点文字。
test('sync panel status text and selected shell rows meet WCAG AA in both themes',()=>{
  const pairs=[['good','panel'],['warn','panel'],['bad','panel'],['muted','panel'],['text','nav-active-fill']];
  for(const theme of ['light','dark']){
    for(const [foreground,background] of pairs){
      const fg=resolvePainted(theme,foreground);
      const bg=resolvePainted(theme,background);
      assert.ok(fg,`${theme}: --${foreground} 未解析到色值`);
      assert.ok(bg,`${theme}: --${background} 未解析到色值`);
      const ratio=contrastRgb(fg,bg);
      assert.ok(ratio>=4.5,`${theme} ${foreground}/${background}: ${ratio.toFixed(3)}`);
    }
  }
});

test('graph status badges meet WCAG AA normal-text contrast in both themes',()=>{
  const states=['completed','active','pending','failed','skipped'];
  for(const theme of ['light','dark']){
    for(const state of states){
      const inkToken=`graph-status-${state}-ink`;
      const bgToken=`graph-status-${state}-bg`;
      const fg=resolvePainted(theme,inkToken);
      const bg=resolvePainted(theme,bgToken);
      // 五个状态在两个主题下都必须真被断言：解析不出来是红，不是 continue。
      assert.ok(fg,`${theme}: --${inkToken} 未解析到色值`);
      assert.ok(bg,`${theme}: --${bgToken} 未解析到色值`);
      // d-0002 的回归本体：--text-faint 只做占位/装饰，不得再拿去画节点文字。
      assert.notEqual(resolveTokenName(theme,inkToken),'text-faint',`${theme} --${inkToken} 不得落到 --text-faint`);
      const ratio=contrastRgb(fg,bg);
      assert.ok(ratio>=4.5,`${theme} graph-status-${state}: ${ratio.toFixed(3)} (${describe(fg)} on ${describe(bg)})`);
    }
  }
});

// D-202 ② (D202-02 / D202-03 / D202-04 / D202-05 / D202-12):
// body.dark 结构规则与组件级对比度自动守卫（禁裸 hex、校验 hover/pill.bad/danger/status-dot）。
test('body.dark rules and key component states keep structural hygiene and WCAG AA contrast (D-202)',()=>{
  const componentsCss=readFileSync(join(process.cwd(),'src/renderer/styles/components.css'),'utf8');
  const effectsCss=readFileSync(join(process.cwd(),'src/renderer/styles/effects.css'),'utf8');
  const darkRules=[...componentsCss.matchAll(/^(body\.dark[^{]+)\{([^}]+)\}/gm)];
  assert.ok(darkRules.length>=15,`expected body.dark override rules, got ${darkRules.length}`);
  for(const [,sel,body] of darkRules){
    const cleaned=body.replace(/\/\*[\s\S]*?\*\//g,'');
    assert.ok(!/#[0-9a-fA-F]{3,8}\b/.test(cleaned),`bare hex color inside dark rule ${sel.trim()}: ${cleaned}`);
  }
  // D202-03: .small-button.primary-small:hover must keep --ink-on-accent on --accent in both themes
  assert.match(componentsCss,/\.small-button\.primary-small:hover:not\(:disabled\)\s*\{[^}]*color:\s*var\(--ink-on-accent\)[^}]*background:\s*var\(--accent\)/);
  assert.match(componentsCss,/body\.dark\s+\.small-button\.primary-small:hover:not\(:disabled\)\s*\{[^}]*color:\s*var\(--ink-on-accent\)[^}]*background:\s*var\(--accent\)[^}]*box-shadow:\s*none/);
  for(const theme of ['light','dark']){
    const ratio=contrastRgb(resolvePainted(theme,'ink-on-accent'),resolvePainted(theme,'accent'));
    assert.ok(ratio>=4.5,`${theme} .small-button.primary-small:hover: ${ratio.toFixed(3)}`);
  }
  // D202-04: global .pill.bad rules exist and meet WCAG AA in both themes
  assert.match(componentsCss,/^\.pill\.bad\s*\{[^}]*color:\s*var\(--bad\)[^}]*background:\s*var\(--bad-bg\)/m);
  assert.match(componentsCss,/^body\.dark\s+\.pill\.bad\s*\{[^}]*color:\s*var\(--bad\)[^}]*background:\s*var\(--bg\)/m);
  assert.ok(contrastRgb(resolvePainted('light','bad'),resolvePainted('light','bad-bg'))>=4.5);
  assert.ok(contrastRgb(resolvePainted('dark','bad'),resolvePainted('dark','bg'))>=4.5);
  // D202-05: dark .status-dot disables am-breathe green glow
  assert.match(effectsCss,/body\.dark\s+\.status-dot\s*\{[^}]*animation:\s*none[^}]*box-shadow:\s*none/);
  // D202-12: dark danger-button & scan-result.warning keep --bad on --bg >= 4.5:1
  assert.match(componentsCss,/body\.dark\s+\.danger-button:not\(:disabled\)\s*\{[^}]*color:\s*var\(--bad\)[^}]*background:\s*var\(--bg\)/);
  assert.match(componentsCss,/body\.dark\s+\.scan-result\.warning\s*\{[^}]*background:\s*var\(--bg\)/);
});
