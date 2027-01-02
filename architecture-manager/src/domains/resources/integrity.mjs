import {existsSync,lstatSync,readFileSync} from 'node:fs';
import {join} from 'node:path';
import {safeRelative} from '../../core/paths.mjs';
import {sha256} from '../../core/hash.mjs';
import {releaseFiles} from '../../core/release-files.mjs';

export { releaseFiles } from '../../core/release-files.mjs';

export function verifyFrozenDirectory(directory,{hashFile=path=>sha256(readFileSync(path))}={}) {
  if(!existsSync(directory) || !existsSync(join(directory,'SHA256SUMS'))) throw Error('TARGET_VERSION_NOT_FROZEN');
  if(lstatSync(directory).isSymbolicLink()) throw Error('RELEASE_SYMBOLIC_LINK');
  const sums=readFileSync(join(directory,'SHA256SUMS'),'utf8');
  const entries=new Map(),aliases=new Set();
  for(const line of sums.split(/\r?\n/).filter(line=>line.trim())) {
    const match=/^([A-Fa-f0-9]{64})\s+\*?(.+)$/.exec(line);
    if(!match) throw Error('RELEASE_CHECKSUM_FORMAT');
    const name=match[2].replaceAll('\\','/'),normalized=safeRelative(name),alias=normalized.toLowerCase();
    if(normalized!==name || alias==='sha256sums' || aliases.has(alias)) throw Error('RELEASE_CHECKSUM_DUPLICATE');
    aliases.add(alias);entries.set(name,match[1].toLowerCase());
  }
  const actual=releaseFiles(directory).filter(name=>name!=='SHA256SUMS');
  if(!entries.size || JSON.stringify([...entries.keys()].sort())!==JSON.stringify(actual)) throw Error('RELEASE_FILE_SET_MISMATCH');
  // The complete tree has now rejected junctions/links, traversal and extra
  // files. Resolve the release root once instead of walking every ancestor of
  // every sealed file again (thousands of filesystem calls for skill bundles).
  for(const [name,expected] of entries) if(hashFile(join(directory,name))!==expected) throw Error('RELEASE_HASH_MISMATCH');
  return {directory,sumsSha256:sha256(sums),files:entries};
}
