// Certification selection entry point. All selection decisions are implemented in this domain.
import {certificationSnapshot} from './fingerprints.mjs';
import {legacyCoverage} from './evidence.mjs';
import {selectCertification} from './selection.mjs';
export function patchCertificationSelection(proof,root,id,config,{representative=null}={}) {
  try {
    const snapshot=certificationSnapshot(root,id,config);
    const baseline=legacyCoverage(root,id,{firstCertification:proof},snapshot);
    if(!baseline) return null;
    const selection=selectCertification(snapshot,baseline,{mode:'quick',representative});
    return selection.kind==='full'?null:selection.only;
  } catch {return null;}
}
