import fs from 'node:fs';
import {targetPath} from '../../core/paths.mjs';
import {runtimeFile} from '../../core/runtime-path.mjs';
import {sha256} from '../../core/hash.mjs';

export function providerTemplateStatus(root,id) {
  const files=['platform_provider.py'].map(name=>{
    const path=`${id}/bridge/manager-providers/${name}`,file=targetPath(root,path),expectedSha256=sha256(fs.readFileSync(runtimeFile(name)));
    const installedSha256=fs.existsSync(file)?sha256(fs.readFileSync(file)):null;
    return {path,expectedSha256,installedSha256,current:expectedSha256===installedSha256};
  });
  return {current:files.every(row=>row.current),files};
}
