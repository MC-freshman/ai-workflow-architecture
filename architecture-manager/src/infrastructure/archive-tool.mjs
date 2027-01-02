import {existsSync} from 'node:fs';
import {isAbsolute,join} from 'node:path';
import {runScopedProcess} from './process-scope.mjs';

// Windows' bsdtar understands drive-letter ZIP paths. GNU tar inherited from Git Bash
// treats the colon as a remote host, so a restore must not depend on PATH order.
export function archiveTool({platform=process.platform,systemRoot=process.env.SystemRoot}={}) {
  if(platform!=='win32') return 'tar';
  if(!systemRoot || !isAbsolute(systemRoot)) throw Error('GIT_BACKUP_ARCHIVE_TOOL_MISSING');
  const executable=join(systemRoot,'System32','tar.exe');
  if(!existsSync(executable)) throw Error('GIT_BACKUP_ARCHIVE_TOOL_MISSING');
  return executable;
}

// Extract a ZIP archive safely across platforms: Windows uses System32 bsdtar;
// POSIX uses Python zipfile because GNU tar cannot read ZIP archives.
export function extractZipArchive(zipPath,destination,{platform=process.platform,systemRoot=process.env.SystemRoot,run=runScopedProcess}={}) {
  if(platform==='win32') {
    return run(archiveTool({platform,systemRoot}),['-xf',zipPath,'-C',destination],{windowsHide:true,timeout:120000,stdio:['ignore','pipe','pipe']});
  }
  const pyCode=[
    'import os,stat,sys,zipfile',
    'src,dst=sys.argv[1],os.path.realpath(sys.argv[2])',
    'with zipfile.ZipFile(src,"r") as zf:',
    '  for info in zf.infolist():',
    '    mode=info.external_attr>>16',
    '    if stat.S_ISLNK(mode): raise RuntimeError("GIT_BACKUP_UNSUPPORTED_ENTRY")',
    '    target=os.path.realpath(os.path.join(dst,info.filename))',
    '    if os.path.commonpath([dst,target])!=dst: raise RuntimeError("GIT_BACKUP_DESTINATION_INVALID")',
    '  zf.extractall(dst)'
  ].join('\n');
  for(const py of ['python3','python']) {
    try {
      return run(py,['-B','-c',pyCode,zipPath,destination],{windowsHide:true,timeout:120000,stdio:['ignore','pipe','pipe']});
    } catch(error) {
      if(error?.code==='ENOENT') continue;
      throw error;
    }
  }
  throw Error('GIT_BACKUP_ARCHIVE_TOOL_MISSING');
}
