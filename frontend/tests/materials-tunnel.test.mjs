import test from 'node:test';
import assert from 'node:assert/strict';
import {EventEmitter} from 'node:events';
import {createMaterialsTunnel,courseMaterialsProxyError} from '../server/materialsTunnel.mjs';
const config={instance:'i-02705a5ecb344aa10',region:'us-west-1',profile:'test-profile',pluginDir:'/test/plugin'};
function fixture(occupied=false){
  const spawned=[],timers=[],killed=[];
  const tunnel=createMaterialsTunnel(config,{probe:async()=>occupied,spawnChild:(...args)=>{const child=new EventEmitter();child.stderr=new EventEmitter();spawned.push({args,child});return child;},schedule:fn=>{timers.push(fn);return 1},cancel:()=>{},kill:child=>killed.push(child),warn:()=>{},processEnv:{PATH:'/test/bin'}});
  return {tunnel,spawned,timers,killed};
}
test('SSM tunnel is scoped to the configured instance/profile and local port',async()=>{
  const f=fixture();await f.tunnel.start();const [command,args,options]=f.spawned[0].args;
  assert.equal(command,'aws');assert.ok(args.includes(config.instance));assert.ok(args.includes('AWS-StartPortForwardingSession'));assert.ok(args.includes('test-profile'));
  assert.deepEqual(JSON.parse(args[args.indexOf('--parameters')+1]),{portNumber:['8082'],localPortNumber:['8082']});
  assert.equal(options.env.PATH,'/test/plugin:/test/bin');assert.equal(options.detached,true);f.tunnel.stop();
});
test('disconnect schedules one retry and shutdown stops the complete child group',async()=>{
  const f=fixture();await f.tunnel.start();const first=f.spawned[0].child;
  first.emit('error',new Error('test'));first.emit('close',1);
  assert.equal(f.tunnel.running,false);assert.equal(f.timers.length,1);
  f.timers[0]();await new Promise(resolve=>setImmediate(resolve));
  assert.equal(f.spawned.length,2);f.tunnel.stop();assert.equal(f.killed.length,2);
  f.spawned[1].child.emit('close',0);assert.equal(f.timers.length,1);
});
test('an existing local listener is not replaced or treated as the managed tunnel',async()=>{
  const f=fixture(true);await f.tunnel.start();assert.equal(f.spawned.length,0);assert.equal(f.tunnel.running,false);assert.equal(f.timers.length,1);f.tunnel.stop();
});
test('unavailable upstream returns actionable JSON 503 rather than a blank 500',()=>{
  let status,body;courseMaterialsProxyError(null,null,{writeHead:s=>status=s,end:b=>body=b});
  assert.equal(status,503);assert.match(JSON.parse(body).error,/SSM tunnel/);
});
test('invalid tunnel targets fail before any command runs',()=>{
  assert.throws(()=>createMaterialsTunnel({...config,instance:'i-x; arbitrary command'}));
});

test('HTTPS mode reports an API connection problem without requesting laptop AWS or SSM setup',()=>{
  let status,body;
  courseMaterialsProxyError(null,null,{writeHead:s=>status=s,end:b=>body=b},true);
  assert.equal(status,503);
  assert.match(JSON.parse(body).error,/HTTPS API/);
  assert.doesNotMatch(JSON.parse(body).error,/SSM|AWS login/);
});
