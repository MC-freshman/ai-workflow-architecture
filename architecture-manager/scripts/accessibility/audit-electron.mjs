import {spawn} from 'node:child_process';
import {readFileSync,writeFileSync,mkdirSync} from 'node:fs';
import {join,resolve} from 'node:path';
import {createRequire} from 'node:module';
import registry from '../../src/app/module-registry.json' with {type:'json'};

const require=createRequire(import.meta.url);
const electron=require('electron');
const args=process.argv.slice(2);
const outputIndex=args.indexOf('--output');
const out=resolve(outputIndex>=0?args[outputIndex+1]:join(process.cwd(),'runtime','accessibility'));
mkdirSync(out,{recursive:true});
const port=9413;
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const axeSource=readFileSync(join(process.cwd(),'node_modules','axe-core','axe.min.js'),'utf8');
const userData=join(process.cwd(),'runtime','electron-v8-p2');
const app=spawn(electron,['.',`--remote-debugging-port=${port}`,`--user-data-dir=${userData}`],{
  cwd:process.cwd(),env:{...process.env,ARCHITECTURE_MANAGER_WORKSPACE:resolve(process.cwd(),'..')},stdio:['ignore','pipe','pipe']
});
let logs='';app.stdout.on('data',d=>logs+=d);app.stderr.on('data',d=>logs+=d);let ws;
async function connect(){
  let target;
  for(let i=0;i<100;i++){
    try{const rows=await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();target=rows.find(row=>row.type==='page'&&row.url.startsWith('file:')&&row.webSocketDebuggerUrl);if(target)break;}catch{/* not ready */}
    await sleep(250);
  }
  if(!target)throw new Error('CDP_PAGE_NOT_FOUND');
  ws=new globalThis.WebSocket(target.webSocketDebuggerUrl);await new Promise((resolve,reject)=>{ws.onopen=resolve;ws.onerror=reject;});
  let id=0;const pending=new Map();
  ws.onmessage=event=>{const message=JSON.parse(event.data);if(message.id&&pending.has(message.id)){const pair=pending.get(message.id);pending.delete(message.id);if(message.error)pair.reject(new Error(message.error.message));else pair.resolve(message.result);}};
  return (method,params={})=>new Promise((resolve,reject)=>{const callId=++id;pending.set(callId,{resolve,reject});ws.send(JSON.stringify({id:callId,method,params}));});
}
try{
  const send=await connect();await send('Page.enable');await send('Runtime.enable');
  const evaluate=async expression=>{
    const result=await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});
    if(result.exceptionDetails)throw new Error(JSON.stringify(result.exceptionDetails));return result.result?.value;
  };
  let ready=false;
  for(let i=0;i<160;i++){
    ready=await evaluate(`Boolean(document.querySelector('.view-heading h2') && !document.body.innerText.includes('正在只读扫描工作区') && document.querySelectorAll('.nav-item:not([disabled])').length >= ${registry.views.length})`);
    if(ready)break;await sleep(250);
  }
  if(!ready)throw new Error('WORKSPACE_NOT_READY');
  await evaluate(axeSource);
  const reports=[];
  for(const view of registry.views){
    const clicked=await evaluate(`(()=>{const b=[...document.querySelectorAll('.nav-item')].find(x=>x.textContent.trim()===${JSON.stringify(view.label)});if(!b||b.disabled)return false;b.click();return true;})()`);
    if(!clicked)throw new Error(`NAV_NOT_AVAILABLE:${view.id}`);
    await sleep(view.id==='platform'?2000:1200);
    const raw=await evaluate(`axe.run(document,{runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21aa']}}).then(r=>JSON.stringify({violations:r.violations.map(v=>({id:v.id,impact:v.impact,help:v.help,helpUrl:v.helpUrl,nodes:v.nodes.map(n=>({target:n.target,html:n.html,failureSummary:n.failureSummary}))})),passes:r.passes.length,incomplete:r.incomplete.length}))`);
    const result=JSON.parse(raw);
    const row={view:view.id,label:view.label,...result,critical:result.violations.filter(v=>v.impact==='critical').length,serious:result.violations.filter(v=>v.impact==='serious').length};
    reports.push(row);console.log(`${view.id} critical=${row.critical} serious=${row.serious} violations=${result.violations.length}`);
  }
  const summary={schema:'ai-manager-axe/v1',axeVersion:await evaluate('axe.version'),views:reports.length,critical:reports.reduce((n,row)=>n+row.critical,0),serious:reports.reduce((n,row)=>n+row.serious,0),note:'Automated axe results only; manual keyboard/focus/label/contrast review is recorded separately.'};
  writeFileSync(join(out,'axe-report.json'),JSON.stringify({summary,reports},null,2));
  writeFileSync(join(out,'axe-summary.json'),JSON.stringify(summary,null,2));
  writeFileSync(join(out,'electron.log'),logs);
  console.log(JSON.stringify(summary));
  if(summary.critical>0)process.exitCode=1;
}catch(error){
  writeFileSync(join(out,'axe-error.json'),JSON.stringify({error:String(error?.message||error),logs},null,2));
  console.error(error);process.exitCode=1;
}finally{if(ws)ws.close();app.kill();await sleep(500);}
