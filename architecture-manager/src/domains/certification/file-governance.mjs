import {createHash,randomUUID} from 'node:crypto';
import {existsSync,lstatSync,readdirSync,readlinkSync,readFileSync,openSync,readSync,closeSync,mkdirSync,copyFileSync,writeFileSync,renameSync,rmSync} from 'node:fs';
import {resolve,relative,isAbsolute,join,dirname} from 'node:path';
import {inspectBytes} from '../git/sensitive.mjs';

const SCHEMA='architecture-manager-file-governance/v1';
const slash=value=>value.split('\\').join('/');
function contained(root,candidate){const rel=relative(resolve(root),resolve(candidate));return rel===''||(!isAbsolute(rel)&&rel!=='..'&&!rel.startsWith('..'+requireSeparator()));}
function requireSeparator(){return process.platform==='win32'?'\\':'/';}
function inside(root,name){const path=resolve(root,name);if(!contained(root,path))throw new Error('FILE_GOVERNANCE_PATH_ESCAPE');return path;}
function relativePath(root,path){return slash(relative(root,path));}
function hashFile(path){const hash=createHash('sha256'),fd=openSync(path,'r'),buffer=Buffer.allocUnsafe(1024*1024);try{let bytes;do{bytes=readSync(fd,buffer,0,buffer.length,null);if(bytes)hash.update(buffer.subarray(0,bytes));}while(bytes);}finally{closeSync(fd);}return hash.digest('hex');}
function hashBytes(value){return createHash('sha256').update(value).digest('hex');}
function categoriesFor(path){const lower=path.toLowerCase(),parts=lower.split('/'),categories=[];if(lower.endsWith('.pyc'))categories.push('rebuildable-bytecode');if(parts.some(part=>['__pycache__','node_modules','.venv','venv'].includes(part)))categories.push('rebuildable-runtime');if(lower.startsWith('inbox/backup/'))categories.push('backup');if(lower.includes('restore-drill'))categories.push('restore-drill-artifact');return categories;}
function walk(workspaceRoot,scanRoots){
  const root=resolve(workspaceRoot),entries=[],missingRoots=[];
  const visit=(path)=>{
    const stat=lstatSync(path),name=relativePath(root,path);
    if(stat.isSymbolicLink()){
      const target=readlinkSync(path),resolvedTarget=resolve(dirname(path),target),insideWorkspace=contained(root,resolvedTarget),broken=!existsSync(path);
      entries.push({kind:'link',path:name,size:stat.size,target,targetAbsolute:isAbsolute(target),targetInsideWorkspace:insideWorkspace,broken,boundaryViolation:!insideWorkspace,categories:['link-requires-platform-owner']});return;
    }
    if(stat.isDirectory()){for(const child of readdirSync(path))visit(join(path,child));return;}
    if(stat.isFile())entries.push({kind:'file',path:name,size:stat.size,categories:categoriesFor(name)});
  };
  for(const scanRoot of scanRoots){const path=inside(root,scanRoot);if(!existsSync(path)){missingRoots.push(slash(scanRoot));continue;}visit(path);}
  return {root,entries,missingRoots};
}
export function inspectFileGovernance({workspaceRoot,scanRoots=['inbox/backup']}={}){
  if(!workspaceRoot||!Array.isArray(scanRoots)||!scanRoots.length)throw new Error('FILE_GOVERNANCE_SCOPE_REQUIRED');
  const {root,entries,missingRoots}=walk(workspaceRoot,scanRoots),files=entries.filter(row=>row.kind==='file'),bySize=new Map();
  for(const row of files){if(!bySize.has(row.size))bySize.set(row.size,[]);bySize.get(row.size).push(row);}
  const duplicates=[];
  for(const group of bySize.values()){
    if(group.length<2)continue;const byHash=new Map();
    for(const row of group){row.sha256=hashFile(join(root,row.path));if(!byHash.has(row.sha256))byHash.set(row.sha256,[]);byHash.get(row.sha256).push(row);}
    for(const [sha256,rows] of byHash){if(rows.length<2)continue;rows.sort((a,b)=>a.path.localeCompare(b.path));for(const row of rows)row.duplicateGroup=sha256;duplicates.push({sha256,size:rows[0].size,files:rows.map(row=>row.path)});}
  }
  const summary={
    regularFiles:files.length,bytes:files.reduce((sum,row)=>sum+row.size,0),links:entries.filter(row=>row.kind==='link').length,
    brokenLinks:entries.filter(row=>row.kind==='link'&&row.broken).length,boundaryViolations:entries.filter(row=>row.boundaryViolation).length,
    duplicateGroups:duplicates.length,duplicateBytes:duplicates.reduce((sum,row)=>sum+row.size*(row.files.length-1),0),
    pycFiles:files.filter(row=>row.categories.includes('rebuildable-bytecode')).length,
    rebuildableFiles:files.filter(row=>row.categories.some(value=>value.startsWith('rebuildable-'))).length,missingRoots:missingRoots.length
  };
  return {schema:SCHEMA,mode:'report-only',workspaceRoot:root,scanRoots:scanRoots.map(slash),missingRoots,summary,entries,duplicates};
}
export function buildRetentionDryRun(inventory,{keepDuplicateCopies=1}={}){
  if(inventory?.schema!==SCHEMA||inventory.mode!=='report-only')throw new Error('FILE_GOVERNANCE_INVENTORY_INVALID');
  if(!Number.isInteger(keepDuplicateCopies)||keepDuplicateCopies<1)throw new Error('FILE_GOVERNANCE_RETENTION_INVALID');
  const duplicateCandidates=[];
  for(const group of inventory.duplicates){const retained=group.files.slice(0,keepDuplicateCopies);for(const path of group.files.slice(keepDuplicateCopies))duplicateCandidates.push({path,bytes:group.size,sha256:group.sha256,reason:'duplicate-content',retained,authorizationRequired:true});}
  const reviewCandidates=inventory.entries.filter(row=>row.categories?.some(value=>value!=='backup')).map(row=>({path:row.path,bytes:row.size||0,reason:row.kind==='link'?'link-requires-platform-owner':row.categories.find(value=>value!=='backup'),authorizationRequired:true}));
  return {schema:SCHEMA,dryRun:true,deletePerformed:false,keepDuplicateCopies,duplicateCandidates,reviewCandidates,potentialDuplicateBytes:duplicateCandidates.reduce((sum,row)=>sum+row.bytes,0),note:'Candidates only; no prune, clean, unlink or delete is performed.'};
}
function sourceFiles(sourceRoot){
  const {entries}=walk(sourceRoot,['.']);
  return {
    files:entries.filter(row=>row.kind==='file').sort((a,b)=>a.path.localeCompare(b.path)),
    links:entries.filter(row=>row.kind==='link').sort((a,b)=>a.path.localeCompare(b.path))
  };
}
function checkSensitive(root,files){
  const findings=[];
  for(const row of files){const buffer=row.size<=10*1024*1024?readFileSync(join(root,row.path)):Buffer.alloc(0);findings.push(...inspectBytes(row.path,buffer));}
  return findings;
}
function ordinaryFiles(root){return sourceFiles(root).files.map(row=>row.path).sort();}
function parseSums(text){const rows=[];for(const line of text.split(/\r?\n/).filter(Boolean)){const match=/^([0-9a-f]{64})  (.+)$/.exec(line);if(!match)throw new Error('FILE_GOVERNANCE_HASH_INVALID');rows.push({sha256:match[1],path:match[2]});}return rows;}
export function createContentAddressedSnapshot({sourceRoot,destinationRoot,sensitivePolicy='reject'}={}){
  if(!sourceRoot||!destinationRoot)throw new Error('FILE_GOVERNANCE_SNAPSHOT_SCOPE_REQUIRED');
  if(!['reject','exclude'].includes(sensitivePolicy))throw new Error('FILE_GOVERNANCE_SENSITIVE_POLICY_INVALID');
  const source=resolve(sourceRoot),destination=resolve(destinationRoot);
  if(!existsSync(source)||!lstatSync(source).isDirectory()||lstatSync(source).isSymbolicLink())throw new Error('FILE_GOVERNANCE_SOURCE_INVALID');
  if(contained(source,destination))throw new Error('FILE_GOVERNANCE_DESTINATION_NESTED');
  if(existsSync(destination))throw new Error('FILE_GOVERNANCE_DESTINATION_EXISTS');
  const {files:allFiles,links}=sourceFiles(source),sensitiveFindings=checkSensitive(source,allFiles);
  const secrets=[...new Map(sensitiveFindings.filter(row=>row.kind==='possible-secret').map(row=>[row.path,row])).values()].sort((a,b)=>a.path.localeCompare(b.path));
  if(secrets.length && sensitivePolicy==='reject')throw new Error('FILE_GOVERNANCE_SENSITIVE_CONTENT');
  const excludedSensitive=sensitivePolicy==='exclude'?secrets:[];
  const files=allFiles.filter(row=>!excludedSensitive.some(excluded=>excluded.path===row.path));
  const excludedLinks=links.map(row=>({path:row.path,target:row.target,targetAbsolute:row.targetAbsolute,broken:row.broken,boundaryViolation:row.boundaryViolation,reason:'link-requires-platform-owner'})),temp=destination+'.tmp-'+process.pid+'-'+randomUUID();let completed=false;
  try{
    mkdirSync(temp,{recursive:true});const manifestFiles=[],objects=new Map();
    for(const row of files){
      const input=inside(source,row.path),sha256=hashFile(input),objectName='objects/'+sha256;
      if(!objects.has(sha256)){const output=inside(temp,objectName);mkdirSync(dirname(output),{recursive:true});copyFileSync(input,output);if(hashFile(output)!==sha256)throw new Error('FILE_GOVERNANCE_HASH_MISMATCH');objects.set(sha256,row.size);}
      manifestFiles.push({path:row.path,size:row.size,sha256,object:objectName});
    }
    const manifest={schema:SCHEMA,kind:'content-addressed-snapshot',createdAt:new Date().toISOString(),sourceRoot:source,fileCount:files.length,objectCount:objects.size,logicalBytes:files.reduce((sum,row)=>sum+row.size,0),storedBytes:[...objects.values()].reduce((sum,value)=>sum+value,0),sensitivePolicy,privateNotForPublication:true,sensitiveFindings,excludedSensitive,excludedLinks,files:manifestFiles};
    writeFileSync(join(temp,'MANIFEST.json'),JSON.stringify(manifest,null,2)+'\n');
    const sums=ordinaryFiles(temp).filter(name=>name!=='SHA256SUMS').map(name=>`${hashFile(join(temp,name))}  ${name}`).join('\n')+'\n';writeFileSync(join(temp,'SHA256SUMS'),sums);
    renameSync(temp,destination);completed=true;
    return {schema:SCHEMA,atomic:true,fileCount:files.length,objectCount:objects.size,files:manifestFiles,excludedLinks,excludedSensitive,sensitivePolicy,manifestSha256:hashFile(join(destination,'MANIFEST.json')),sumsSha256:hashBytes(sums)};
  }finally{if(!completed)rmSync(temp,{recursive:true,force:true});}
}
export function restoreContentAddressedSnapshot({snapshotRoot,destinationRoot}={}){
  if(!snapshotRoot||!destinationRoot)throw new Error('FILE_GOVERNANCE_RESTORE_SCOPE_REQUIRED');
  const snapshot=resolve(snapshotRoot),destination=resolve(destinationRoot);
  if(!existsSync(snapshot)||!lstatSync(snapshot).isDirectory()||lstatSync(snapshot).isSymbolicLink())throw new Error('FILE_GOVERNANCE_SNAPSHOT_INVALID');
  if(existsSync(destination))throw new Error('FILE_GOVERNANCE_DESTINATION_EXISTS');
  const listed=parseSums(readFileSync(join(snapshot,'SHA256SUMS'),'utf8')),actual=ordinaryFiles(snapshot).filter(name=>name!=='SHA256SUMS');
  if(JSON.stringify(listed.map(row=>row.path).sort())!==JSON.stringify(actual))throw new Error('FILE_GOVERNANCE_FILE_SET_MISMATCH');
  for(const row of listed){if(hashFile(inside(snapshot,row.path))!==row.sha256)throw new Error('FILE_GOVERNANCE_HASH_MISMATCH');}
  const manifest=JSON.parse(readFileSync(join(snapshot,'MANIFEST.json'),'utf8'));
  if(manifest.schema!==SCHEMA||manifest.kind!=='content-addressed-snapshot'||!Array.isArray(manifest.files))throw new Error('FILE_GOVERNANCE_MANIFEST_INVALID');
  const referenced=[...new Set(manifest.files.map(row=>row.object))].sort(),objects=actual.filter(name=>name.startsWith('objects/')).sort();
  if(JSON.stringify(referenced)!==JSON.stringify(objects))throw new Error('FILE_GOVERNANCE_FILE_SET_MISMATCH');
  const temp=destination+'.tmp-'+process.pid+'-'+randomUUID();let completed=false;
  try{
    mkdirSync(temp,{recursive:true});
    for(const row of manifest.files){
      if(!row.path||row.object!=='objects/'+row.sha256)throw new Error('FILE_GOVERNANCE_MANIFEST_INVALID');
      const input=inside(snapshot,row.object),output=inside(temp,row.path);if(hashFile(input)!==row.sha256)throw new Error('FILE_GOVERNANCE_HASH_MISMATCH');
      mkdirSync(dirname(output),{recursive:true});copyFileSync(input,output);if(hashFile(output)!==row.sha256)throw new Error('FILE_GOVERNANCE_HASH_MISMATCH');
    }
    renameSync(temp,destination);completed=true;return {schema:SCHEMA,atomic:true,fileCount:manifest.files.length,mismatches:0,manifestSha256:hashFile(join(snapshot,'MANIFEST.json'))};
  }finally{if(!completed)rmSync(temp,{recursive:true,force:true});}
}
