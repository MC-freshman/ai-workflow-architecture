import declarations from '../core/operations.json' with { type: 'json' };
const operationsByChannel = new Map(Object.entries(declarations.operations).map(([method, declaration]) =>
  [declaration.channel, {method, declaration}]));
export function operationRegistrar(ipcMain,{dispatch=null,guard=null,onGuardFailure=()=>{}}={}) {
  const registered = new Set();
  const guardFn = typeof guard === 'function' ? guard : guard && typeof guard.check === 'function' ? guard.check.bind(guard) : null;
  if (guard && !guardFn) throw new Error('IPC_GUARD_INVALID');
  return (channel, handler) => {
    if (!operationsByChannel.has(channel) || registered.has(channel)) throw new Error('IPC_OPERATION_UNDECLARED:'+channel);
    registered.add(channel);
    const {method, declaration} = operationsByChannel.get(channel);
    return ipcMain.handle(channel,(event,...args)=>{
      if (guardFn) {
        const verdict = guardFn(event, channel);
        if (!verdict?.ok) {
          onGuardFailure({channel, code: verdict?.code || 'SENDER_GUARD_DENIED'});
          throw new Error('IPC_SENDER_REJECTED');
        }
      }
      return dispatch?dispatch({method,declaration,event,args,handler}):handler(event,...args);
    });
  };
}
