// Minimal production routing seam. It routes only the operations that have a
// registered adapter contract; everything else continues through the baseline API.
// A detached module or a missing adapter fails closed instead of silently falling back.
export const DEFAULT_ROUTES = Object.freeze({
  readRegistryBaseline: 'domain-resources'
});

// Derive every operation -> module route from the two declarations we already own:
// operations.json (method -> channel) and module-registry.json (module -> channels).
// A method without a module channel simply stays on the baseline API.
export function buildRoutes({ operations = {}, modules = [] } = {}) {
  const channelModule = new Map();
  for (const module of modules) {
    for (const channel of module.channels || []) channelModule.set(channel, module.id);
  }
  const routes = {};
  for (const [method, declaration] of Object.entries(operations)) {
    const owner = channelModule.get(declaration?.channel);
    if (owner) routes[method] = owner;
  }
  return routes;
}

function coded(code, message) {
  return Object.assign(new Error(code + ': ' + message), { code });
}

export function createModuleDispatcher({ modules = [], adapters = {}, routes = DEFAULT_ROUTES } = {}) {
  const byId = new Map(modules.map((module) => [module.id, module]));

  function moduleFor(method) {
    const id = routes[method];
    if (!id) return null;
    const module = byId.get(id);
    if (!module) throw coded('MODULE_NOT_FOUND', id);
    return module;
  }

  function resolve(method) {
    const module = moduleFor(method);
    if (!module) return null;
    if (module.enabled === false) throw coded('MODULE_DETACHED', module.id);
    if (!module.replacement) return null;
    const adapter = adapters[module.replacement];
    if (!adapter) throw coded('ADAPTER_MISSING', module.replacement);
    return (...args) => {
      if (typeof adapter.invoke !== 'function') throw coded('CONTRACT_VIOLATION', module.replacement);
      return adapter.invoke(method, args);
    };
  }

  return { resolve, moduleFor };
}
