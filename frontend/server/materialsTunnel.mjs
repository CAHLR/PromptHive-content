// Local Vite server only. Never imported by browser code.
import {spawn} from 'node:child_process';
import net from 'node:net';
import {delimiter} from 'node:path';

function listening(port) {
  return new Promise(resolve => {
    const socket=net.createConnection({host:'127.0.0.1',port});
    const finish=value=>{socket.destroy();resolve(value);};
    socket.once('connect',()=>finish(true));socket.once('error',()=>finish(false));
    socket.setTimeout(750,()=>finish(false));
  });
}

export function createMaterialsTunnel({instance,region,profile,pluginDir,port=8082}, {
  spawnChild=spawn, probe=listening, schedule=setTimeout, cancel=clearTimeout,
  kill=child=>{try{process.kill(-child.pid,'SIGTERM');}catch{/* Already stopped. */}},
  warn=message=>console.warn(message), processEnv=process.env,
}={}) {
  if(!/^i-(?:[a-f0-9]{8}|[a-f0-9]{17})$/.test(instance)||!/^us-west-[12]$/.test(region))throw new Error('Configure a valid Course Materials SSM instance and US-west region.');
  let child=null,timer=null,stopped=false;
  function retry(){if(!stopped){timer=schedule(()=>{timer=null;void start();},5000);timer?.unref?.();}}
  async function start(){
    if(stopped||child)return;
    if(await probe(port)){if(!stopped){warn('Course Materials tunnel: local port is occupied; not replacing its listener.');retry();}return;}
    if(stopped)return;
    try{
      child=spawnChild('aws',['ssm','start-session','--target',instance,'--document-name','AWS-StartPortForwardingSession',
        '--parameters',JSON.stringify({portNumber:['8082'],localPortNumber:[String(port)]}),
        '--region',region,...(profile?['--profile',profile]:[])],
      {detached:true,stdio:['ignore','ignore','pipe'],env:{...processEnv,...(pluginDir?{PATH:pluginDir+delimiter+(processEnv.PATH||'')}:{})}});
      const current=child;
      current.stderr?.on('data',()=>{}); // Never forward raw CLI responses/tokens to the browser.
      const ended=()=>{if(child!==current)return;child=null;kill(current);if(!stopped){warn('Course Materials tunnel disconnected; retrying. Check AWS login and the Session Manager plugin if this persists.');retry();}};
      current.once('error',ended);current.once('close',ended);
    }catch{child=null;warn('Course Materials tunnel could not start; check AWS CLI and profile configuration.');retry();}
  }
  return {start,get running(){return Boolean(child);},stop(){stopped=true;if(timer)cancel(timer);if(child){const current=child;child=null;kill(current);}}};
}

export function courseMaterialsProxyError(_error,_request,response,httpsGateway=false){
  if(response.writableEnded)return;
  if(!response.headersSent)response.writeHead(503,{'Content-Type':'application/json','Cache-Control':'no-store'});
  response.end(JSON.stringify({error:httpsGateway
    ? 'PromptHive HTTPS API connection is unavailable. Check your network connection and contact the deployment maintainer if it persists.'
    : 'Course Materials connection is unavailable. Check the local SSM tunnel and AWS login, then retry.'}));
}

export function materialsTunnelPlugin(env){
  return {name:'prompthive-materials-tunnel',configureServer(server){
    if(!env.PROMPTHIVE_MATERIALS_SSM_INSTANCE)return;
    const tunnel=createMaterialsTunnel({instance:env.PROMPTHIVE_MATERIALS_SSM_INSTANCE,region:env.PROMPTHIVE_MATERIALS_SSM_REGION||'us-west-1',profile:env.AWS_PROFILE,pluginDir:env.PROMPTHIVE_SSM_PLUGIN_DIR});
    server.middlewares.use((request,response,next)=>{
      if(request.url?.startsWith('/api/course-materials/')&&!tunnel.running)return courseMaterialsProxyError(null,request,response);
      next();
    });
    server.httpServer?.once('close',()=>tunnel.stop());
    void tunnel.start();
  }};
}
