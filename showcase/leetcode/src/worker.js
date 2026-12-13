// Runs in an isolated Web Worker with a fresh Python module namespace for each submission.
// On an isolated origin the UI wakes this worker directly. The Python stack is
// still inside its before-line trace callback, including during a long pause.
function liveTracer(gate,structured) {
  const control = new Int32Array(gate);
  let batch = [], focusDepth = null, depth = Infinity, steps = 0, anchor = null;
  function flush() {
    if (batch.length) { postMessage({type:"frames",frames:batch}); batch=[]; }
  }
  return payload => {
    const m=JSON.parse(payload);
    if (m.type !== "frames") { flush(); postMessage(m); return; }
    for (const f of m.frames) {
      batch.push(f); steps++;
      const mode=Atomics.load(control,1),target=Atomics.load(control,2);
      const endStep=structured && mode===2 && f.kind==="end" && f.fid===anchor?.fid && anchor?.kind==="before";
      if(f.kind!=="before" && !endStep)continue;
      if(mode===2 && f.line===anchor?.line && f.depth>depth)continue;
      const atPoint=!endStep && mode!==5 && mode!==6 && f.line>0 && 4+f.line<control.length && Atomics.load(control,4+f.line)===1;
      const requested=Atomics.load(control,3)===1;
      const stop=requested || atPoint || mode===1 || mode===2 && f.depth<=depth || mode===3 && f.depth<depth ||
        mode===4 && focusDepth!==null && f.depth<=focusDepth || mode===5 && steps>=target;
      if(mode===4 && focusDepth===null && f.line===target)focusDepth=f.depth;
      if (stop) {
        const sequence=Atomics.load(control,0);
        flush();postMessage({type:"paused",reason:atPoint?"breakpoint":requested?"pause":"step"});
        Atomics.wait(control,0,sequence);
        depth=f.depth;anchor=f;
      } else if (batch.length>=24) flush();
    }
  };
}
// Initialize only the bundled interpreter and debugger. A worker accepts one
// submission and is discarded, including when an edit interrupts execution.
function initialize() {
  globalThis.brython({debug: 0, indexeddb: false});
  // A resumed generator can dispatch a trace event while its library caller has no local hook.
  const runtime = globalThis.__BRYTHON__;
  for (const event of ["trace_line", "trace_return", "trace_exception"]) {
    const dispatch = runtime[event];
    runtime[event] = (...args) => {
      const frame = runtime.frame_obj?.frame;
      if (frame && frame.$f_trace === undefined && typeof runtime.tracefunc === "function") {
        frame.$f_trace = runtime.tracefunc(frame, "call", runtime.builtins.None);
      }
      if (typeof frame?.$f_trace !== "function") return runtime.builtins.None;
      return dispatch(...args);
    };
  }
  const launch = [
    "from browser import self as _host",
    "from javascript import JSON as _js_json",
    "def _emit(msg):",
    "    _host.sendTrace(_js_json.stringify(msg))",
    "def _launch(prepare):",
    "    request = json.loads(str(_host.traceRequest))",
    "    if prepare:",
    "        source = request['source']",
    "        try:",
    "            prepared, prefix = measure_source(source, request['problem'])",
    "        except SyntaxError as exc:",
    "            _emit(dict(type='done',status='error',phase='parse',line=exc.lineno,column=exc.offset,message=type(exc).__name__+': '+str(exc)[:170]))",
    "            return",
    "        except Exception:",
    "            prepared, prefix = source, ''",
    "        _emit(dict(type='prepared',source=prepared,prefix=prefix))",
    "    else:",
    "        run_submission(request['raw'], request['source'], _emit, debug=True, suspend=request['suspend'], problem=request['problem'], target=request['target'])",
    "_host.runAtlas = _launch",
  ].join("\n");
  runtime.runPythonSource(atlasRunner+"\n"+launch,{id:"algorithm_studio",indexeddb:false});
}

globalThis.onmessage = ({data}) => {
  try {
    globalThis.sendTrace = data.gate ? liveTracer(data.gate,data.structured) : payload=>postMessage(JSON.parse(payload));
    globalThis.traceRequest = JSON.stringify({raw: data.raw, source: data.source, problem:data.problem??11,target:data.target??null,suspend:!!data.gate});
    if (!globalThis.runAtlas) initialize();
    if (data.type === "warm") return;
    postMessage({type:"ready"});
    globalThis.runAtlas(data.type === "prepare");
  } catch (error) {
    postMessage({type: "done", status: "engine", message: String(error.message || error).slice(0, 350)});
  }
};
