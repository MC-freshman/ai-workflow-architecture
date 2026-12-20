import {execFile} from 'node:child_process';
import {promisify} from 'node:util';
import {existsSync,realpathSync,statSync,accessSync,constants} from 'node:fs';
import {delimiter,isAbsolute,join,resolve} from 'node:path';
import {readOnboardingConfig} from '../onboarding/onboarding-config.mjs';
import {detectRuntime} from '../onboarding/onboarding-runtime.mjs';
import {targetPath} from '../../core/paths.mjs';
import {inside} from '../../core/json.mjs';
import {readMachineLocal,resolveMachineTool} from './machine-local.mjs';
const run=promisify(execFile);

export function pythonCandidates(snapshot,fields={},env=process.env) {
  const normalize=value=>{
    if(typeof value!=='string' || !value) return null;
    if(isAbsolute(value)) return resolve(value);
    try { return targetPath(snapshot.workspaceRoot || '.',value); } catch { return null; }
  };
  const values=[fields.pythonExecutable,snapshot.fields.pythonExecutable,...Object.values(snapshot.registeredInterpreterAliases || {})].map(normalize);
  const directories=(env.PATH ?? env.Path ?? '').split(delimiter)
    .map(folder=>folder.replace(/^"|"$/g,'')).filter(isAbsolute);
  for(const directory of directories) for(const name of process.platform==='win32'?['python.exe','python3.exe']:['python3','python']) {
    try {
      const candidate=join(directory,name);
      if(snapshot.workspaceRoot && inside(snapshot.workspaceRoot,candidate)) continue;
      if(!statSync(candidate).isFile() || (snapshot.workspaceRoot && inside(snapshot.workspaceRoot,realpathSync(candidate)))) continue;
      accessSync(candidate,constants.X_OK);
      values.push(candidate);
    } catch { /* Skip unusable PATH candidates. */ }
  }
  return [...new Set(values.filter(value=>typeof value==='string' && value && existsSync(value)))];
}

export async function discoverOnboardingRuntime({workspaceRoot,platformId,fields={},backendFields={}}, {probe=detectRuntime,guestRun=run}={}) {
  const snapshot=readOnboardingConfig({workspaceRoot,platformId});
  snapshot.workspaceRoot=workspaceRoot;
  const local=readMachineLocal(workspaceRoot,platformId);
  const wslExecutable=resolveMachineTool({root:workspaceRoot,id:platformId,key:'wslExecutable',local:backendFields.wslExecutable?{wslExecutable:backendFields.wslExecutable}:local})?.path;
  const declared=fields.pythonExecutable || snapshot.fields.pythonExecutable;
  const preferred=declared && resolveMachineTool({root:workspaceRoot,id:platformId,key:'interpreters[.py]',
    local:fields.pythonExecutable ? (inside(workspaceRoot,resolve(workspaceRoot,declared))?{}:{interpreters:{'.py':declared}}) : local,
    bundled:declared});
  const fixed=preferred && preferred.kind!=='auto-detected' ? preferred : null;
  const attempts=[];
  let selected=null;
  for(const path of fixed?[fixed.path]:pythonCandidates(snapshot,fields)) {
    let result;
    try { result=await probe({pythonExecutable:path,wslExecutable}); }
    catch (error) {
      if(fixed) throw error;
      attempts.push({path,version:null,compatible:false,reason:'无法启动解释器'});
      continue;
    }
    const version=result.python?.version;
    attempts.push({path,version:version || null,compatible:Boolean(version && (version[0]>3 || version[0]===3 && version[1]>=10))});
    if(attempts.at(-1).compatible){selected=result;break;}
  }
  if(fixed && !selected)throw Error('CAPABILITY_UNAVAILABLE:interpreters[.py]:'+fixed.kind);
  selected ||= await probe({wslExecutable});
  const candidates=[...new Set([backendFields.distro,snapshot.backendFields?.distro,...selected.distributions || []].filter(Boolean))];
  let backend=null;
  const guestAttempts=[];
  if(selected.wslExecutable)for(const distro of candidates){
    const interpreter=backendFields.guestInterpreter || snapshot.backendFields?.guestInterpreter || '/usr/bin/python3';
    if(!/^\/[A-Za-z0-9_./-]+$/.test(interpreter))throw Error('RUNTIME_BACKEND_REQUIRED');
    try {
      const response=await guestRun(selected.wslExecutable,['-d',distro,'--',interpreter,'-c','import json,sys;print(json.dumps(list(sys.version_info[:3])))'],{encoding:'utf8',windowsHide:true,shell:false,timeout:15000,maxBuffer:65536});
      const version=JSON.parse(response.stdout.trim());
      const compatible=version[0]===3 && version[1]===10;
      guestAttempts.push({distro,version,compatible});
      if(compatible){backend={wslExecutable:selected.wslExecutable,distro,guestInterpreter:interpreter,sharedReadOnlyBinds:backendFields.sharedReadOnlyBinds ?? snapshot.backendFields?.sharedReadOnlyBinds ?? [],pathMap:backendFields.pathMap ?? snapshot.backendFields?.pathMap ?? []};break;}
    } catch {guestAttempts.push({distro,compatible:false,reason:'无法运行隔离解释器'});}
  }
  return {schema:'architecture-manager-runtime-discovery/v1',platformId,pythonExecutable:attempts.find(value=>value.compatible)?.path || null,backendFields:backend,attempts,guestAttempts,issues:[...(!attempts.some(value=>value.compatible)?['需要安装 Python 3.10 或更新版本；现有解释器未达环境准备要求。']:[]),...(!backend?['需要已安装且能运行 Python 3.10 的 WSL 隔离环境；没有借用其他平台环境。']:[])],writePerformed:false};
}
