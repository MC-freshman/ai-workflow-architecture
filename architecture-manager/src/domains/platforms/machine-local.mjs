import {randomUUID} from 'node:crypto';
import {existsSync} from 'node:fs';
import {resolve} from 'node:path';
import {stableJson} from '../../core/json.mjs';
import {targetPath} from '../../core/paths.mjs';
import {isRegisteredPlatform} from '../../core/platforms.mjs';
import {readMachineLocal,resolveMachineTool,inspectMachineTool as inspect,externalMachinePath as external,validateMachineLocal as validate,MACHINE_LOCAL_MAP_SECTIONS as maps,MACHINE_LOCAL_SCALAR_FIELDS as scalar,failMachineLocal as fail} from '../../core/machine-tool.mjs';
import {plannedFiles, applyGeneratedFiles, verifyFiles} from '../../transactions/onboarding-files.mjs';

export { readMachineLocal, resolveMachineTool } from '../../core/machine-tool.mjs';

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
