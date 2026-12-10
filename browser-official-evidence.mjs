import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {spawn} from 'node:child_process';
import {once} from 'node:events';
import assert from 'node:assert/strict';

const root=path.dirname(fileURLToPath(import.meta.url));
const outArg=process.argv[2];
if(!outArg)throw Error("Supply a new evidence directory.");
const out=path.resolve(outArg);
await fs.mkdir(out);
const profile=await fs.mkdtemp(path.join(os.tmpdir(),'a05-private-chrome-'));
const app=spawn(process.env.A05_PYTHON||'python3',['-B',path.join(root,'a05.py'),'workspace','--port','0'],{stdio:['ignore','pipe','inherit']});
const chrome=spawn(process.env.A05_CHROME||(process.platform==='darwin'?'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome':'chromium'),[
 '--headless=new','--disable-background-networking','--disable-component-update','--disable-sync','--no-first-run',
 '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1','--remote-debugging-address=127.0.0.1','--remote-debugging-port=0','--user-data-dir='+profile,'about:blank'
],{stdio:'ignore'});
const delay=t=>new Promise(r=>setTimeout(r,t));
let advertised='',err,socket;
app.stdout.on('data',v=>advertised+=v.toString());
for(const child of [app,chrome])child.on('error',e=>err=e);
async function until(f,description){
 for(let i=0;i<100;i++){
  if(err)throw err;
  const r=await f();
  if(r)return r;
  await delay(100);
 }
 throw Error(description);
}
try{
 const local=await until(()=>advertised.match(/http:\/\/127\.0\.0\.1:\d+\//)?.[0],"No application address.");
 const port=await until(async()=>{try{return Number((await fs.readFile(path.join(profile,'DevToolsActivePort'),'utf8')).split('\n')[0]);}catch{return 0;}},"Chrome unavailable.");
 const base='http://127.0.0.1:'+port, version=await(await fetch(base+'/json/version')).json();
 const tabs=await(await fetch(base+'/json/list')).json();
 socket=new WebSocket(tabs.find(t=>t.type==='page').webSocketDebuggerUrl);
 await once(socket,'open');
 const pending=new Map(),errors=[],externals=[];
 let seq=0;
 function rpc(method,params={}){
  return new Promise((resolve,reject)=>{
   const id=++seq,timer=setTimeout(()=>{pending.delete(id);reject(Error(method+" timeout"));},5000);
   pending.set(id,data=>{clearTimeout(timer);data.error?reject(Error(data.error.message)):resolve(data.result);});
   socket.send(JSON.stringify({id,method,params}));
  });
 }
 socket.onmessage=e=>{
  const x=JSON.parse(e.data),f=pending.get(x.id);if(f){pending.delete(x.id);f(x);}
  if(x.method==='Runtime.exceptionThrown')errors.push(x.params.exceptionDetails.text);
  if(x.method==='Network.requestWillBeSent'&&/^https?:/.test(x.params.request.url)&&!x.params.request.url.startsWith(local))externals.push(x.params.request.url);
 };
 async function js(expression){
  const r=await rpc('Runtime.evaluate',{expression,returnByValue:true});
  if(r.exceptionDetails)throw Error(r.exceptionDetails.text);
  return r.result.value;
 }
 const has=phrase=>until(()=>js('document.body?.innerText.includes('+JSON.stringify(phrase)+')'),"No rendered "+phrase);
 const navigate=url=>rpc('Page.navigate',{url:local+url});
 const snap=async name=>fs.writeFile(path.join(out,name),Buffer.from((await rpc('Page.captureScreenshot',{format:'png'})).data,'base64'),{flag:'wx'});
 async function space(selector){
  await js('document.querySelector('+JSON.stringify(selector)+').focus()');
  assert.equal(await js('document.activeElement===document.querySelector('+JSON.stringify(selector)+')'),true);
  for(const type of ['rawKeyDown','keyUp'])await rpc('Input.dispatchKeyEvent',{type,key:' ',code:'Space',windowsVirtualKeyCode:32});
 }
 for(const n of ['Page','Runtime','Network'])await rpc(n+'.enable');
 await rpc('Page.setDownloadBehavior',{behavior:'allow',downloadPath:out});
 await rpc('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:false});
 const t0=performance.now();
 await navigate('federal-register-demo');
 await has('Load real Federal Register metadata');
 const ready_ms=Math.round(performance.now()-t0);
 const width=await js('({viewport:innerWidth,body:document.documentElement.scrollWidth})');
 assert.equal(width.viewport,390);assert.equal(width.body,390);
 await js("document.querySelector('#metric').value='annual_pm25';document.querySelector('#scope').value='annual_final_2024';document.querySelector('input[name=attest]').checked=true");
 await space('button[value=html]');
 await has('Saved Federal Register metadata only');
 const metadataOnly=await js("document.querySelector('section').innerText");
 assert.match(metadataOnly,/abstain.*0 source versions/s);
 const gov=await js("[...document.querySelectorAll('a')].find(a=>a.href.includes('2024-02637')).href");
 assert.equal(gov,'https://www.govinfo.gov/content/pkg/FR-2024-03-06/pdf/2024-02637.pdf');
 await js("[...document.querySelectorAll('h2')].find(e=>e.textContent==='Catalog references, metadata only').scrollIntoView()");
 await snap('a05-real-catalog-narrow.png');
 await rpc('Emulation.setDeviceMetricsOverride',{width:1250,height:900,deviceScaleFactor:1,mobile:false});
 await navigate('epa-study');await has('Historical EPA');
 await space('button[value=html]');await has('one-coded-value-not-independent-verification');
 const evidence=await js("document.querySelector('#result').innerText");
 assert.match(evidence,/9 ug_per_m3/);assert.match(evidence,/1 cited publisher labels/);
 assert.match(evidence,/Different scope, not counted/);
 await js("document.querySelector('#result').scrollIntoView()");
 await snap('a05-real-citation-evidence.png');
 await js("document.querySelector('input[name=scope]').value='current_status'");
 await space('button[value=html]');await has('abstain-no-exact-scope-annotation');
 await js("document.querySelector('input[name=scope]').value='annual_final_2024'");
 await space('button[value=json]');
 const d=await until(async()=>{try{return JSON.parse(await fs.readFile(path.join(out,'A05-private-research-audit.json'),'utf8'));}catch{return null;}},"Audit not downloaded.");
 assert.equal(d.origin,'bundled-epa-govinfo-pinned-excerpts');
 assert.equal(d.in_scope[0].value,'9');
 assert.equal(d.out_of_scope.length,3);
 assert.deepEqual(errors,[]);assert.deepEqual(externals,[]);
 const receipt={browser:version.Browser,ready_ms,width,metadata_only_zero_votes:true,official_publication:gov,coded_value:d.in_scope[0],different_scope:d.out_of_scope.length,current_status_abstained:true,keyboard_space:true,model_executed:false,errors,externals};
 await fs.writeFile(path.join(out,'browser-receipt.json'),JSON.stringify(receipt,null,2)+'\n',{flag:'wx'});
 console.log(JSON.stringify(receipt,null,2));
}finally{
 socket?.close();
 for(const child of [app,chrome])if(child.pid&&child.exitCode===null&&child.signalCode===null){const close=once(child,'exit');child.kill('SIGTERM');await Promise.race([close,delay(3000)]);}
 if(chrome.exitCode!==null||chrome.signalCode!==null)await fs.rm(profile,{recursive:true,force:true,maxRetries:5,retryDelay:200});
}
