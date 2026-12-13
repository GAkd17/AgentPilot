import {Parser, Language} from "web-tree-sitter";
import {WASI, WASIProcExit, File, OpenFile, ConsoleStdout} from "@bjorn3/browser_wasi_shim";
import {compile, files} from "./compiler.js";

let tools, parser, run;
const suspendable=typeof WebAssembly.Suspending==="function" && typeof WebAssembly.promising==="function";
const encoder=new TextEncoder(), decoder=new TextDecoder();
// Chrome's JSON.stringify rejects 64-bit bounds like LLONG_MIN. Keep the
// decimal digits in the display and do all comparisons in the original type.
self.cppScalar=(_key,value)=>typeof value==="bigint"?String(value):value;

async function initializeCompiler(assets) {
  const {clang,lld,sysroot,pch,grammar}=assets;
  tools={clang,lld,sysroot:files(sysroot),pch,header:atlasHeader};
  await Parser.init({wasmBinary:assets.parser,locateFile:name=>name});
  parser=new Parser();
  parser.setLanguage(await Language.load(grammar));
  globalThis.brython({debug:0,indexeddb:false});
  globalThis.__BRYTHON__.runPythonSource(atlasRunner+"\n"+cppBridge,{id:"cpp_debug",indexeddb:false});
}

// web-tree-sitter reports UTF-16 indices. The probe
// generator edits UTF-8 bytes, including when comments contain Chinese text.
function syntax(source) {
  if(source.length>48000)throw Error("Use a smaller source file.");
  const offsets=new Uint32Array(source.length+1);
  let index=0, bytes=0, count=0;
  for(const char of source){
    index+=char.length;
    bytes+=char.charCodeAt(0)<128?1:encoder.encode(char).length;
    offsets[index]=bytes;
  }
  function visit(node){
    if(++count>25000)throw Error("Use a smaller source file.");
    const children=[];
    for(const [i,child] of node.children.entries()){
      const field=node.fieldNameForChild(i);
      if(child.isNamed || field)children.push([field,child.isNamed,visit(child)]);
    }
    return [node.type,offsets[node.startIndex],offsets[node.endIndex],
      node.startPosition.row,node.endPosition.row,children];
  }
  const tree=parser.parse(source);
  try{
    globalThis.syntaxError=tree.rootNode.hasError;
    globalThis.syntaxTree=JSON.stringify(visit(tree.rootNode));
  }finally{tree.delete();}
}

const cancelled=Symbol(), limit=Symbol();
function fail(error){
  if(error===cancelled)return;
  console.error(error);
  postMessage({type:"done",status:"error",phase:"engine",message:String(error.message||error).slice(0,350)});
}

async function execute(state,module) {
  const batch=[];
  let instance, stdout="",stderr="",total=0,steps=0;
  function flush(){
    if(batch.length){postMessage({type:"frames",frames:batch.splice(0)});}
  }
  function consume(size) {
    total+=size;
    if(total>8*1024*1024)throw limit;
  }
  const write=err=>new ConsoleStdout(data=>{
    consume(data.byteLength);
    if(err)stderr=(stderr+decoder.decode(data)).slice(0,1500);
    else stdout=(stdout+decoder.decode(data)).slice(0,2500);
  });
  const wasi=new WASI(["solution"],[],[new OpenFile(new File([])),write(false),write(true)]);
  function observe(ptr,size) {
    consume(size>>>0);
    const event=decoder.decode(new Uint8Array(instance.exports.memory.buffer,ptr>>>0,size>>>0));
    const payload=self.observeCpp(event,stdout);
    if(!payload)return;
    const f=JSON.parse(payload);
    batch.push(f);steps++;
    if(batch.length>=24)flush();
    if(!suspendable)return;
    const {mode,at,line}=state.command;
    const before=f.kind==="before";
    const hit=before && state.points.has(f.line) && mode!=="restore" && mode!=="finish";
    const step=mode==="into" && before || mode==="over" && f.depth<=state.depth ||
      mode==="out" && before && f.depth<state.depth || mode==="restore" && steps>=at ||
      mode==="focus" && state.focus!=null && f.depth<=state.focus;
    if(mode==="focus" && f.line===line && state.focus==null)state.focus=f.depth;
    if(!hit && !step && !state.pause){
      // Let pause and breakpoint edits reach a long-running WASM invocation.
      if(steps%24===0)return new Promise(resolve=>setTimeout(resolve,0));
      return;
    }
    flush();
    postMessage({type:"paused",reason:hit?"breakpoint":step?"step":"pause"});
    state.depth=f.depth;
    state.focus=null;
    state.pause=false;
    return new Promise((resolve,reject)=>{state.resume=resolve;state.cancel=()=>reject(cancelled);});
  }
  const event=suspendable?new WebAssembly.Suspending(observe):observe;
  instance=await WebAssembly.instantiate(module,{wasi_snapshot_preview1:wasi.wasiImport,atlas:{event}});
  wasi.initialize(instance);
  let code=0;
  try{
    if(suspendable)await WebAssembly.promising(instance.exports._start)();
    else instance.exports._start();
  }catch(error){
    if(error===cancelled)throw error;
    if(error===limit)code=124;
    else if(error instanceof WASIProcExit)code=error.code;
    else if(error instanceof WebAssembly.RuntimeError){
      code=1;
      stderr ||= "Runtime error: "+error.message;
    }else throw error;
  }
  flush();
  postMessage(JSON.parse(self.finishCpp(code,code?stderr||stdout:stdout)));
}

// Reuse compilation only for identical instrumented source AND arguments.
// A new instance recreates C++ globals, heap, stack and debugger state.
const recent=new Map();
async function start(request) {
  const state=run={command:request.command,depth:Infinity,points:new Set(request.points)};
  if(!tools)await initializeCompiler(request.assets);
  syntax(request.source);
  const unit=JSON.parse(self.prepareCpp(JSON.stringify({
    problem:request.problem,source:request.source,raw:request.raw,target:request.target
  })));
  self.syntaxTree=null;
  for(const message of unit.messages){
    if(message.type==="bindings")state.points=new Set([...state.points].map(i=>message.bindings[i]||i));
    postMessage(message);
  }
  if(!unit.source)return;
  let module=recent.get(unit.source);
  try{
    if(!module){
      module=await WebAssembly.compile(await compile(tools,unit.source));
      if(recent.size>=4)recent.delete(recent.keys().next().value);
      recent.set(unit.source,module);
    }
  }catch(error){
    postMessage(JSON.parse(self.finishCpp(1,String(error.message||error))));
    return;
  }
  postMessage({type:"ready",recorded:!suspendable});
  await new Promise(resolve=>setTimeout(resolve,0));
  await execute(state,module);
}

self.onmessage=({data})=>{
  if(data.type==="start")start(data).catch(fail);
  else if(data.type==="points")run.points=new Set(data.points);
  else if(data.type==="pause")run.pause=true;
  else if(data.type==="resume" && run.resume){
    run.command=data.command;
    const resume=run.resume;
    run.resume=run.cancel=null;
    resume();
  }else if(data.type==="cancel")run.cancel?.();
};
