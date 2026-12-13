// Static sites load the toolchain only when C++ is selected. Retain a copy
// for replacement workers so an interrupted compile also works offline.
let compilerFiles=null, idleCompiler=null;
function compilerAssets(){
  if(!compilerFiles){
    const files=Object.entries(cpp.wasm);
    compilerFiles=Promise.all(files.map(async ([key,entry])=>{
      const response=await fetch(new URL(entry.file,document.baseURI));
      if(!response.ok)throw Error("Could not load "+entry.file+". Deploy the cpp folder alongside index.html.");
      const bytes=await new Response(response.body.pipeThrough(new DecompressionStream("gzip"))).arrayBuffer();
      return [key, key==="clang" || key==="lld" ? await WebAssembly.compile(bytes) : new Uint8Array(bytes)];
    })).then(Object.fromEntries).catch(error=>{compilerFiles=null;throw error;});
  }
  return compilerFiles;
}

function browserCompiler(){
  let compilerWorker=null,closed=false,waiting=false,finished=false,pause=false;
  const api={
    async postMessage(message){
      if(closed)return;
      if(message.type!=="start"){
        if(message.type==="resume")waiting=false;
        if(compilerWorker)compilerWorker.postMessage(message);
        else if(message.type==="pause")pause=true;
        return;
      }
      try{
        if(!compilerFiles){
          const size=Object.values(cpp.wasm).reduce((n,f)=>n+f.bytes,0);
          status("running","Loading C++ compiler ("+Math.ceil(size/1e6)+" MB)…");
        }
        const [url,assets]=await Promise.all([workerURL("wasm"),compilerAssets()]);
        if(closed)return;
        const fresh=!idleCompiler;
        compilerWorker=idleCompiler||new Worker(url);
        idleCompiler=null;
        status("running","Compiling C++…");
        guard(30000,session);
        compilerWorker.onmessage=event=>{
          if(closed)return;
          const msg=event.data;
          waiting=msg.type==="paused";
          finished=msg.type==="done" && msg.phase!=="engine";
          api.onmessage(event);
        };
        compilerWorker.onerror=err=>{if(!closed)api.onerror(err);};
        compilerWorker.postMessage({...message,points:[...points],assets:fresh?assets:undefined});
        if(pause)compilerWorker.postMessage({type:"pause"});
      }catch(error){if(!closed)api.onerror(error);}
    },
    terminate(){
      closed=true;
      if(!compilerWorker)return;
      if(waiting||finished){
        if(waiting)compilerWorker.postMessage({type:"cancel"});
        compilerWorker.onmessage=compilerWorker.onerror=null;
        idleCompiler=compilerWorker;
      }else compilerWorker.terminate();
    }
  };
  return api;
}
