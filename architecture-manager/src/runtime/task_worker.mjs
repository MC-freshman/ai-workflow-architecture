import {parentPort,workerData} from 'node:worker_threads';
import {existsSync} from 'node:fs';

// This worker file ships asarUnpack'ed, so a static '../app/*' import resolves inside
// app.asar.unpacked and dies in a packaged build (2026-11-16 regression, ERR_MODULE_NOT_FOUND
// on workspace:scan). The main process therefore hands in asar-internal URLs, exactly like
// apiModule/scopeModule; the same shape is what the working 0.8.14 worker used.
const {method,args,apiModule,scopeModule,registryModule,operationsModule,adaptersModule,dispatcherModule,context}=workerData;
const cancellations=new Set();
let cancelLegacy=()=>{};
parentPort.on('message',message=>{if(message?.kind==='cancel') {for(const cancel of cancellations) cancel();cancelLegacy();}});
const progress=update=>parentPort.postMessage({kind:'progress',update});
const registerCancel=cancel=>{if(cancel) {cancellations.add(cancel);if(existsSync(context.cancelPath)) cancel();}};
try {
  const api=await import(apiModule),{withProcessScope,processScopeCancelled}=await import(scopeModule);
  if(!registryModule||!operationsModule||!adaptersModule||!dispatcherModule) throw Error('TASK_WORKER_APP_MODULE_URL_MISSING');
  const [{default:registry},{default:operations},{productionAdapters},{buildRoutes,createModuleDispatcher}]=await Promise.all([
    import(registryModule,{with:{type:'json'}}),import(operationsModule,{with:{type:'json'}}),import(adaptersModule),import(dispatcherModule)]);
  if(!Object.hasOwn(api,method) || typeof api[method]!=='function') throw Error('IPC_OPERATION_UNDECLARED');
  const dispatcher=createModuleDispatcher({modules:registry.modules,adapters:productionAdapters,
    routes:buildRoutes({operations:operations.operations,modules:registry.modules})});
  const routed=dispatcher.resolve(method);
  const parameters=[...args];
  const input=parameters[0];
  const globalUpdate=method==='applyPlan' && input?.plan?.kind==='platform-global-update';
  const target=input?.platformId || input?.plan?.target?.platformId;
  if(target && method!=='startRun') cancelLegacy=()=>api.cancelOnboarding({workspaceRoot:input.workspaceRoot || input.plan.workspaceRoot,platformId:target});
  if(globalUpdate)cancelLegacy=()=>api.cancelGlobalUpdate({workspaceRoot:input.plan.workspaceRoot});
  if(method==='applyPlan') parameters[0]={...parameters[0],onProgress:update=>{
    if(!globalUpdate && context.mode!=='provider-session' && processScopeCancelled(context)) throw Error('TASK_CANCELLED');
    progress(update);
  }};
  if(method==='runPlatformCheck') parameters[0]={...parameters[0],onProgress:progress,registerCancel};
  if(method==='startRun') parameters.push({onProgress:progress,registerCancel});
  if(['executeOnboardingChecks','executePostAlignmentChecks','probeOnboardingCapabilities','probeOnboardingClient','probeNativeClient','probeNativeClientWithAi'].includes(method)) parameters.push({onProgress:progress,registerCancel});
  if(method==='buildSoftwareRecipePlan') parameters.push({});
  if(method==='healthSoftware') parameters.push({onProgress:progress,registerCancel});
  if(method==='scanExternalBody') parameters.push({onProgress:progress});
  const deferCancellation=method==='applyPlan' && ['git-commit','git-branch','git-tag','git-rollback'].includes(input?.plan?.kind);
  const result=await withProcessScope({...context,deferCancellation,onProgress:progress},()=>routed?routed(...parameters):api[method](...parameters));
  if(processScopeCancelled(context) && context.phase==='query') throw Error('TASK_CANCELLED');
  parentPort.postMessage({kind:'result',result,stoppedAfterCompletion:processScopeCancelled(context)});
} catch(error) {
  parentPort.postMessage({kind:'error',error:{name:error.name || 'Error',code:error.code || null,message:error.message,checkpointPath:error.checkpointPath || null,recovery:error.recovery || null,issues:error.issues || null}});
} finally {parentPort.close();}
