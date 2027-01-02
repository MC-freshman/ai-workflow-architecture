// Platform-neutral host tool resolution. Pure fs/path reads only; domain plans call this.
import {accessSync, constants, existsSync, realpathSync, statSync} from 'node:fs';
import {delimiter, isAbsolute, join, resolve} from 'node:path';
import {inside, readJson} from './json.mjs';
import {targetPath} from './paths.mjs';
import {validPlatformId} from './platforms.mjs';
import {sha256File} from './hash.mjs';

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

export function platformPython(workspaceRoot,platformId) {
  if(typeof platformId!=='string' || !/^[a-z][a-z0-9-]{1,30}$/.test(platformId)) throw Error('PLATFORM_CONFIGURATION_REQUIRED');
  const bridgeFile=targetPath(workspaceRoot,`${platformId}/bridge.json`);
  const bridge=existsSync(bridgeFile)?readJson(bridgeFile):{};
  for(const relative of [`${platformId}/bridge/runner-config.json`,`${platformId}/bridge/${platformId}-config.json`]) {
    const file=targetPath(workspaceRoot,relative);
    if(!existsSync(file)) continue;
    const config=readJson(file);
    if(config.platform!==platformId) throw Error('PLATFORM_CONFIG_ID_MISMATCH');
    const resolvedFrom=resolveMachineTool({root:workspaceRoot,id:platformId,key:'interpreters[.py]',
      bundled:config.interpreters?.['.py'] ?? bridge.runner?.python});
    if(resolvedFrom) return {python:resolvedFrom.path,configPath:file,config,resolvedFrom};
  }
  throw Error('RUNTIME_PYTHON_REQUIRED');
}

export const MACHINE_LOCAL_MAP_SECTIONS = maps;
export const MACHINE_LOCAL_SCALAR_FIELDS = scalar;
export { external as externalMachinePath, inspect as inspectMachineTool, validate as validateMachineLocal, fail as failMachineLocal };
