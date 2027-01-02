import {lstatSync,readdirSync} from 'node:fs';
import {join} from 'node:path';

export function releaseFiles(directory,prefix='') {
  return readdirSync(directory,{withFileTypes:true}).flatMap(entry=>{
    const name=prefix+entry.name;
    if(entry.isSymbolicLink() || lstatSync(join(directory,entry.name)).isSymbolicLink()) throw Error('RELEASE_SYMBOLIC_LINK');
    return entry.isDirectory()?releaseFiles(join(directory,entry.name),name+'/'):[name];
  }).sort();
}
