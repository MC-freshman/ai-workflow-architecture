import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';

const css=readFileSync(join(process.cwd(),'src/renderer/styles/tokens.css'),'utf8');
const root=css.match(/:root\s*\{([\s\S]*?)\n\}/)[1];
const colors=Object.fromEntries([...root.matchAll(/--([\w-]+):\s*(#[0-9a-fA-F]{6})\s*;/g)].map(m=>[m[1],m[2]]));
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
