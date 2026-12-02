// Production adapter container. Only adapters that implement a real contract are
// registered here; an empty override keeps every module on its baseline implementation.
// Third-party adapters must be local, pinned and validated before being added.
import { readRegistryBaseline } from '../domains/intake/releases.mjs';

function unsupported(method) {
  return Object.assign(new Error('ADAPTER_METHOD_UNSUPPORTED:' + method), { code: 'ADAPTER_METHOD_UNSUPPORTED' });
}

export const productionAdapters = Object.freeze({
  'domain-resources-alt': Object.freeze({
    activate: () => {},
    deactivate: () => {},
    health: () => ({ ok: true, code: 'domain-resources-alt' }),
    dispose: () => {},
    invoke: (method, args) => {
      if (method !== 'readRegistryBaseline') throw unsupported(method);
      return readRegistryBaseline(...args);
    }
  })
});
