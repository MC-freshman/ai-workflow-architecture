import {accessSync, constants, existsSync, realpathSync, statSync} from 'node:fs';
import {delimiter, isAbsolute, join, resolve} from 'node:path';
import {randomUUID} from 'node:crypto';
import {inside, readJson, stableJson} from '../../core/json.mjs';
import {targetPath} from '../../core/paths.mjs';
import {isRegisteredPlatform, validPlatformId} from '../../core/platforms.mjs';
import {sha256File} from '../../core/hash.mjs';
import {plannedFiles, applyGeneratedFiles, verifyFiles} from '../../transactions/onboarding-files.mjs';

const schema='ai-machine-local/v1';
const maps=new Set(['interpreters','interpreterAliases','bodies']);
const scalar=new Set(['clientExecutable','wslExecutable']);
const object=value=>value!==null && typeof value==='object' && !Array.isArray(value);
const fail=key=>{ throw Error('INVALID_REQUEST:machine-local.'+key); };
function location(root,id) {
  if(!validPlatformId(id) || id==='qoder-cn') fail('platform');
  return targetPath(root,`${id}/runtime/machine-local.json`);
}
function external(root,value,key) {
  if(typeof value!=='string' || !isAbsolute(value) || value.trim()!==value ||
     /[\0\r\n<>$%{}]/.test(value) || value.split(/[\\/]/).includes('..')) fail(key);
  const absolute=resolve(value);
  if(inside(root,absolute) || (existsSync(absolute) && inside(realpathSync(root), realpathSync(absolute)))) fail(key);
  return absolute;
}
function validate(root,id,doc) {
  if(!object(doc) || doc.schema!==schema || doc.platform!==id) fail('identity');
  for(const [section,value] of Object.entries(doc)) {
    if(section==='schema' || section==='platform') continue;
    if(scalar.has(section)) external(root,value,section);
    else {
      if(!maps.has(section) || !object(value)) fail(section);
      for(const [leaf,path] of Object.entries(value)) {
        if(!/^[A-Za-z0-9_.-]{1,120}$/.test(leaf) || ['__proto__','prototype','constructor','.','..'].includes(leaf)) fail(section);
        external(root,path,section+'.'+leaf);
      }
    }
  }
  return doc;
}

export function readMachineLocal(root,id) {
  const path=location(root,id);
  if(!existsSync(path)) return {schema,platform:id};
  let doc;
  try { doc=readJson(path); } catch { fail('json'); }
  return validate(root,id,doc);
}

function inspect(path,key,kind) {
  try {
    const stat=statSync(path);
    if(!stat.isFile()) throw Error();
    if(!key.startsWith('bodies.') && !key.startsWith('bodies[')) {
      accessSync(path,constants.X_OK);
      if(process.platform==='win32' && !/\.(exe|com|bat|cmd)$/i.test(path)) throw Error();
    }
    return {kind,path,sha256:sha256File(path)};
  } catch { throw Error(`CAPABILITY_UNAVAILABLE:${key}:${kind}`); }
}

// A declared source is decisive, even when it is damaged. Only PATH candidates may be skipped.
export function resolveMachineTool({root,id,key,local=readMachineLocal(root,id),bundled,env=process.env}) {
  const python=key==='interpreters[.py]';
  if(!python && !scalar.has(key)) fail(key);
  const explicit=python ? local.interpreters?.['.py'] : local[key];
  if(explicit!==undefined) return inspect(external(root,explicit,key),key,'explicit');
  if(bundled!==undefined && bundled!==null && bundled!=='') {
    if(typeof bundled!=='string') fail(key);
    const path=resolve(root,bundled);
    if(!inside(resolve(root,id),path) || !inside(targetPath(root,id),realpathOrSelf(path))) fail(key);
    if(existsSync(path)) return inspect(path,key,'bundled');
  }
  if(key==='clientExecutable') return null;
  const names=python ? (process.platform==='win32'?['python.exe','python3.exe']:['python3','python']) : ['wsl.exe'];
  const dirs=(env.PATH ?? env.Path ?? '').split(delimiter).filter(isAbsolute);
  if(!python && env.SystemRoot) dirs.unshift(join(env.SystemRoot,'System32'));
  for(const dir of dirs) for(const name of names) {
    const candidate=join(dir,name);
    if(!existsSync(candidate) || inside(root,realpathOrSelf(candidate))) continue;
    try { return inspect(candidate,key,'auto-detected'); } catch { /* Continue only for automatic candidates. */ }
  }
  return null;
}
function realpathOrSelf(path) {
  try { return realpathSync(path); } catch { return path; }
}

export function buildMachineLocalPlan({workspaceRoot,platformId,section,leaf=null,value,now=new Date().toISOString()}) {
  const root=resolve(workspaceRoot);
  if(!isRegisteredPlatform(platformId,root) || !existsSync(targetPath(root,`${platformId}/bridge.json`))) fail('platform');
  if(maps.has(section) ? typeof leaf!=='string' || !leaf : !scalar.has(section) || leaf!==null) fail('key');
  const key=leaf===null?section:section+'['+leaf+']';
  const current=readMachineLocal(root,platformId);
  const selected=external(root,value,key);
  const next={...current,[section]:leaf===null?selected:{...current[section],[leaf]:selected}};
  validate(root,platformId,next);
  const resolvedFrom=inspect(selected,key,'explicit');
  const path=`${platformId}/runtime/machine-local.json`;
  const files=plannedFiles(root,[{path,content:JSON.stringify(next,null,2)+'\n'}]);
  const target={platformId,section,leaf,value:selected};
  return {schema:'architecture-manager-plan/v1',kind:'platform-machine-local',planId:'machine-local-'+randomUUID(),
    workspaceRoot:root,generatedAt:now,applyMode:'confirmation-required',writePerformed:false,target,
    steps:[{operation:'set-machine-local',target:path,configKey:key,resolvedFrom,oldSha256:files[0].beforeSha256,newSha256:files[0].newSha256}],
    payload:{files,resolvedFrom},verification:['核对当前平台、单个覆写键、目标字节和原文件摘要','确认后只写本机覆写并回读']};
}

export function applyMachineLocal(plan,{confirmed=false,...options}={}) {
  if(confirmed!==true) throw Error('TRANSACTION_CONFIRMATION_REQUIRED');
  const rebuild=()=>{
    const {platformId,section,leaf,value}=plan.target;
    const next=buildMachineLocalPlan({workspaceRoot:plan.workspaceRoot,platformId,section,leaf,value,now:plan.generatedAt});
    if(stableJson(plan.steps)!==stableJson(next.steps) || stableJson(plan.target)!==stableJson(next.target)) throw Error('INTEGRATION_BASELINE_MISMATCH');
    return next;
  };
  return applyGeneratedFiles(plan,rebuild,options);
}

export function verifyMachineLocal(plan) {
  const {platformId,section,leaf,value}=plan.target;
  const local=readMachineLocal(plan.workspaceRoot,platformId);
  const path=leaf===null ? local[section] : local[section]?.[leaf];
  const result=verifyFiles(plan);
  if(!result.ok || path!==value) return {...result,ok:false};
  const resolvedFrom=inspect(path,leaf===null?section:section+'['+leaf+']','explicit');
  return {...result,ok:stableJson(resolvedFrom)===stableJson(plan.payload.resolvedFrom),resolvedFrom};
}
