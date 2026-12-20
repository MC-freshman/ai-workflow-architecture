import {relative,resolve,isAbsolute,sep} from 'node:path';
import {targetPath} from './paths.mjs';

// Private paths are resolved against the chosen workspace, never process.cwd().
export function platformPath(root,id,value) {
  if(typeof value!=='string' || !value.trim())throw Error('PLATFORM_CONFIGURATION_PATH_MISMATCH');
  const directory=targetPath(root,id),absolute=resolve(root,value),own=relative(directory,absolute);
  if(!own || own==='..' || own.startsWith('..'+sep) || isAbsolute(own))throw Error('PLATFORM_CONFIGURATION_PATH_MISMATCH');
  return targetPath(root,relative(resolve(root),absolute));
}

// Normalize only the path-bearing gateway fields at the boundary where a new file is planned.
// A host-local tool requires its own confirmed selection. Never serialize that selection here.
export function portableGateway(root,id,input,local={}) {
  const config=structuredClone(input);
  const portable=(path,key,section,leaf)=>{
    if(typeof path!=='string' || !path || path.trim()!==path || /[\0\r\n<>$%{}]/.test(path) ||
       path.startsWith('~') || path.split(/[\\/]/).includes('..')) throw Error('INVALID_REQUEST:'+key);
    const absolute=resolve(root,path);
    const rel=relative(resolve(root),absolute).replaceAll('\\','/');
    if(!rel || rel==='..' || rel.startsWith('../') || isAbsolute(rel)) {
      if(section && section!=='tools' && local[section]?.[leaf]===absolute) return null;
      throw Error('TRANSACTION_CONFIRMATION_REQUIRED:machine-local.'+key);
    }
    if(rel.split('/')[0]!==id && !['tool','agent','software','share'].includes(rel.split('/')[0])) {
      throw Error('PLATFORM_CONFIGURATION_PATH_MISMATCH:'+key);
    }
    targetPath(root,rel);
    return rel;
  };
  for(const key of ['softwareRoot','lockRoot','evidenceRoot','credentialWorkspace','sessionRoot','softwareRuntimeRoot']) {
    if(config[key]!=null) config[key]=portable(config[key],key);
  }
  for(const key of ['artifactRoots','projectWriteRoots']) {
    if(config[key]!=null) {
      if(!Array.isArray(config[key])) throw Error('INVALID_REQUEST:'+key);
      config[key]=config[key].map(path=>portable(path,key));
    }
  }
  for(const key of ['bodies','interpreters','interpreterAliases','tools']) {
    if(!Object.hasOwn(config,key)) continue;
    const map=config[key];
    if(!map || typeof map!=='object' || Array.isArray(map)) throw Error('INVALID_REQUEST:'+key);
    for(const [leaf,value] of Object.entries(map)) {
      if(key==='tools' && typeof value!=='string') continue;
      const rel=portable(value,key+'.'+leaf,key,leaf);
      if(rel===null) delete map[leaf]; else map[leaf]=rel;
    }
  }
  for(const key of ['credentialProvider','sessionLaunch','sessionLiveness','sessionTerminate']) {
    const command=config[key];
    if(!Array.isArray(command)) continue;
    for(const index of [0,2,4]) {
      const part=command[index];
      if(typeof part==='string' && part && !part.startsWith('-')) command[index]=portable(part,key+'['+index+']');
    }
  }
  return config;
}
