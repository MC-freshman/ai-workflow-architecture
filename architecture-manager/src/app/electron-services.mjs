// Electron-only facade over domain implementations. Keeps src/electron free of direct
// domain imports while preserving the stable api.mjs export surface.
export { buildMachineLocalPlan } from '../domains/platforms/machine-local.mjs';
export { refreshPlatformInventory } from '../domains/resources/inventory.mjs';
export { cancelAllOnboardingChecks } from '../domains/onboarding/onboarding-state.mjs';
export { isValidSpanId, isValidTraceId, createTraceScope, traceIdFor } from '../domains/audit/trace.mjs';
export { TraceExporter } from '../domains/audit/trace-exporter.mjs';
