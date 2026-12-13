// The suspended interpreter lives in this worker until the next debugger command.
let execution, sourceLines, walls, original, activeFrame, outcomeName, cursor, moduleStarted;
let problem, batch, entryKey, entryName, inputLabel, target, pendingLookup, observer;
let breakpoints, command, originDepth, focusDepth, pauseRequested, pumping;
let lineInfo, scopes, indices, scopeIds, nextId, frames, total, stdout, accesses, recent;
const branchBodies = new Map();

// Called by the two loop compiler hooks installed in build.py. Resuming enters
// the continuation block exactly once, before evaluating the next iteration.
Sk.atlasLoopHook = function(compiler, node, emit) {
  if (!Sk.debugging || !compiler.u.canSuspend) return;
  const block = compiler.newBlock("before iteration");
  const location = [JSON.stringify(compiler.filename), node.lineno, node.col_offset].join(",");
  emit("if (Sk.breakpoints("+location+")) {",
    "var $susp=$saveSuspension({data:{type:'Sk.delay'},resume:function(){}}, "+location+");",
    "$susp.$blk="+block+";$susp.optional=true;return $susp;}");
  compiler._jump(block); compiler.setBlock(block); compiler.u.doesSuspend=true;
};

function compact(value, depth = 0) {
  if (value === Sk.builtin.none.none$) return null;
  if (value instanceof Sk.builtin.bool) return !!value.v;
  if (value instanceof Sk.builtin.str) return value.v.length > 160 ? value.v.slice(0, 159) + "…" : value.v;
  if (value instanceof Sk.builtin.int_ || value instanceof Sk.builtin.float_) {
    return typeof value.v === "number" && Number.isFinite(value.v) ? value.v : String(value.v);
  }
  if (depth < 2 && (value instanceof Sk.builtin.list || value instanceof Sk.builtin.tuple)) {
    const items = value.v.slice(0, 18).map(v => compact(v, depth + 1));
    if (items.length < value.v.length) items.push("…");
    return items;
  }
  if (depth < 2 && value instanceof Sk.builtin.dict) {
    const obj = Object.create(null);
    // Stop after a small sample, even for very large dictionaries.
    const it = value.tp$iter();
    for (let i = 0; i < 9; i++) {
      const key = it.tp$iternext();
      if (key === undefined) break;
      if (i === 8) { obj["…"] = "…"; break; }
      if (key instanceof Sk.builtin.str || key instanceof Sk.builtin.int_) obj[String(key.v).slice(0, 40)] = compact(value.mp$subscript(key), depth + 1);
    }
    return obj;
  }
  if (depth < 2 && value instanceof Sk.builtin.set) {
    const items = [], it = value.tp$iter();
    for (let i = 0; i < 12; i++) {
      const key = it.tp$iternext();
      if (key === undefined) break;
      items.push(compact(key, depth + 1));
    }
    return items;
  }
  if (depth < 2 && value?.$d instanceof Sk.builtin.dict) {
    return {type:value.tp$name || "object", fields:compact(value.$d,depth+1)};
  }
  return "<" + (value?.tp$name || "object") + ">";
}

function inspectTree(tree) {
  lineInfo = new Map(); indices = []; scopes = new Map();
  let compatible = true;
  function visit(node, scope) {
    if (!node || !node._astname) return;
    const kind = node._astname;
    if ((kind==="If" || kind==="While") && node.body[0]?.lineno>node.lineno &&
        /^\s*(?:if|elif|while)\b.*:\s*(?:#.*)?$/.test(sourceLines[node.lineno-1])) {
      branchBodies.set(node.lineno,[node.body[0].lineno,node.orelse?.[0]?.lineno]);
    }
    if (node.lineno && !scopes.has(node.lineno)) scopes.set(node.lineno, scope);
    if (kind === "FunctionDef" || kind === "ClassDef") {
      if (kind==="ClassDef" && node.body.some(stmt=>stmt._astname!=="FunctionDef" && !(stmt._astname==="Expr" && stmt.value?._astname==="Str"))) compatible=false;
      for (const stmt of node.body) visit(stmt, node.name.v);
      return;
    }
    if (kind === "Import" || kind === "ImportFrom") {
      const imports=kind === "Import" ? node.names.map(n=>n.name.v) : [node.module?.v];
      if (!imports.every(name=>["js","py"].some(ext=>Object.hasOwn(Sk.builtinFiles.files,"src/lib/"+name+"."+ext)))) compatible=false;
    }
    if (["AsyncFunctionDef","Await"].includes(kind)) compatible=false;
    if (kind === "Subscript" && node.value._astname === "Name") {
      const key = node.slice?.value;
      if (key?._astname === "Name") {
        const access = {base:node.value.id.v, label:key.id.v};
        if (!lineInfo.has(node.lineno)) lineInfo.set(node.lineno, []);
        lineInfo.get(node.lineno).push(access);
      }
    }
    for (const child of Object.values(node)) {
      if (Array.isArray(child)) child.forEach(v => visit(v, scope));
      else if (child?._astname) visit(child, scope);
    }
  }
  visit(tree, "<module>");
  return compatible;
}

function locals(frame) {
  const values=Object.assign(Object.create(null),frame?.$loc,frame?.$cell,frame?.$tmps);
  if(batch)for(const key of Object.keys(values))if(key.endsWith("_$rw$")){
    values[Sk.unfixReserved(key)]=values[key];delete values[key];
  }
  return values;
}

let wallReadNumber, otherBases, wallReadTail, measurement, priceDifference, subtraction;
function installMeasurements(prefix) {
  if (!prefix) return;
  Sk.builtins[prefix+"tick__"]=new Sk.builtin.func(fn=>Sk.ffi.remapToPy(
    fn===Sk.builtins.min || fn===Sk.builtins.max ? [wallReadNumber,otherBases] : null));
  Sk.builtins[prefix+"base__"]=new Sk.builtin.func(value=>{
    if(value!==walls)otherBases++;
    return value;
  });
  if(observer){observer.install(prefix);return;}
  if(problem===121){
    Sk.builtins[prefix+"start__"]=new Sk.builtin.func(()=>Sk.ffi.remapToPy([wallReadNumber,otherBases]));
    Sk.builtins[prefix+"difference__"]=new Sk.builtin.func((line,start,result)=>{
      if(wallReadNumber===start.v[0].v+2 && otherBases===start.v[1].v && result.ob$type===Sk.builtin.int_){
        const [sell,buy]=wallReadTail;
        if(Number.isSafeInteger(sell[1]) && Number.isSafeInteger(buy[1]) && sell[1]-buy[1]===result.v){
          priceDifference={line:line.v,buy,sell,profit:result.v};subtraction=null;
        }
      }
      return result;
    });
    Sk.builtins[prefix+"subtract__"]=new Sk.builtin.func((line,left,right)=>{
      const value=Sk.abstr.numberBinOp(left,right,"Sub");
      if(left.ob$type===Sk.builtin.int_ && right.ob$type===Sk.builtin.int_){
        subtraction={line:line.v,left:compact(left),right:compact(right),result:compact(value)};
        priceDifference=null;
      }
      return value;
    });
    return;
  }
  Sk.builtins[prefix+"level__"]=new Sk.builtin.func((start,value)=>{
    const pair = start!==Sk.builtin.none.none$ && wallReadNumber-start.v[0].v===2 && otherBases===start.v[1].v && wallReadTail.length===2 &&
      wallReadTail[0][0]!==wallReadTail[1][0] && wallReadTail.every(r=>Number.isFinite(r[1])) ?
      Sk.ffi.remapToPy(wallReadTail) : Sk.builtin.none.none$;
    return new Sk.builtin.tuple([value,pair]);
  });
  Sk.builtins[prefix+"mul__"]=new Sk.builtin.func((line,expression,heightFirst,left,right)=>{
    const [height,pair]=(heightFirst.v?left:right).v, width=heightFirst.v?right:left;
    const value=Sk.abstr.numberBinOp(heightFirst.v?height:width,heightFirst.v?width:height,"Mult");
    if (pair!==Sk.builtin.none.none$ && (width.ob$type===Sk.builtin.int_ || width.ob$type===Sk.builtin.float_) &&
        Number.isFinite(width.v) && Math.abs(width.v)<=Number.MAX_SAFE_INTEGER) {
      const factors=heightFirst.v?[height.v,width.v]:[width.v,height.v];
      measurement={line:line.v,expression:expression.v,width:width.v,walls:Sk.ffi.remapToJs(pair),factors,result:compact(value)};
    }
    return value;
  });
}

function recordAccess(key, mode) {
  if (!activeFrame || !(key instanceof Sk.builtin.int_)) return;
  const idx = key.v;
  if (!Number.isSafeInteger(idx)) return;
  const values = locals(activeFrame);
  const candidates = lineInfo.get(activeFrame.$lineno) || [];
  const match = candidates.find(c => values[c.base] === walls && values[c.label]?.v === idx);
  if (match && !indices.some(p=>p.base===match.base && p.label===match.label)) indices.push(match);
  const base = match?.base || Object.keys(values).find(k => !k.startsWith("$") && !k.startsWith("__") && values[k] === walls) || inputLabel;
  if (accesses.length >= 36) accesses.shift();
  const at = idx < 0 ? idx+walls.v.length : idx;
  const value=mode==="read" && at>=0 && at<walls.v.length ? compact(walls.v[at]) : null;
  if (mode==="read") { wallReadNumber++; wallReadTail=wallReadTail.concat([[at,value]]).slice(-2); }
  const access=[base,idx,match?.label || "",mode,true,value];
  if(problem!==11)access.push(at);
  accesses.push(access);
}

function observeInput() {
  const getItem = walls.mp$subscript, setItem = walls.mp$ass_subscript, iterator = walls.tp$iter;
  walls.mp$subscript = function(key, ...rest) {
    recordAccess(key,"read"); return getItem.call(this,key,...rest);
  };
  walls.mp$ass_subscript = function(key,...rest) {
    recordAccess(key,"write"); return setItem.call(this,key,...rest);
  };
  walls.tp$iter = function(...args) {
    const it = iterator.apply(this,args), advance = it.tp$iternext;
    let i = 0;
    it.tp$iternext = function(...rest) {
      const value = advance.apply(this,rest);
      if (value !== undefined) recordAccess(new Sk.builtin.int_(i++),"read");
      return value;
    };
    return it;
  };
}

function observeMembership(){
  const compare=Sk.misceval.richCompareBool;
  Sk.misceval.richCompareBool=function(key,table,op,...rest){
    const result=compare.call(this,key,table,op,...rest);
    if((op!=="In" && op!=="NotIn") || table?.ob$type!==Sk.builtin.dict ||
       ![Sk.builtin.int_,Sk.builtin.str].includes(key?.ob$type))return result;
    return Sk.misceval.chain(result,flag=>{
      const test=typeof flag==="boolean"?flag:Sk.misceval.isTrue(flag);
      pendingLookup={table,key:compact(key),found:op==="In"?test:!test};
      return flag;
    });
  };
}

function mappingSnapshot(table){
  const entries=[],it=table.tp$iter();
  for(let i=0;i<8;i++){
    const key=it.tp$iternext();
    if(key===undefined)break;
    if([Sk.builtin.int_,Sk.builtin.str,Sk.builtin.bool].includes(key.ob$type))entries.push([compact(key),compact(table.mp$subscript(key))]);
  }
  return {size:table.sq$length(),entries};
}

function snapshot(frame, stack) {
  const vals = locals(frame), vars = Object.create(null), pointers = Object.create(null), sequences=Object.create(null);
  for (const [k,v] of Object.entries(vals)) {
    if (k.startsWith("$") || k.startsWith("__") || k === "self" || v === undefined || typeof v?.tp$call === "function" || v instanceof Sk.builtin.module) continue;
    if (Object.keys(vars).length >= 32) break;
    vars[k] = compact(v);
    if (v!==walls && (v instanceof Sk.builtin.list || v instanceof Sk.builtin.tuple) && v.v.length>18) {
      const n=v.v.length, count=Math.min(n,30), bars=[];
      for(let s=0;s<count;s++){const i=Math.round(s*(n-1)/(count-1)),v0=v.v[i];if(v0 instanceof Sk.builtin.int_ || v0 instanceof Sk.builtin.float_)bars.push([i,compact(v0)]);}
      sequences[k]={n,bars};
    }
  }
  for (const {base,label} of indices) {
    if (vals[base] === walls && vals[label] instanceof Sk.builtin.int_ && Number.isSafeInteger(vals[label].v)) pointers[label] = vals[label].v;
  }
  if (accesses.some(r => r[3] === "read")) {
    recent = recent.concat(accesses.filter(r => r[3] === "read")).slice(-2);
  }
  const n = walls.v.length, selected = new Set();
  if (n <= 36 || problem===75 && n<=300) for (let i = 0; i < n; i++) selected.add(i);
  else for (let i = 0; i < 30; i++) selected.add(Math.round(i*(n-1)/29));
  for (const idx of [...recent.map(r=>r[1]),...Object.values(pointers)]) if (idx>=-n && idx<n) selected.add((idx+n)%n);
  if(problem!==11)for(const r of accesses){
    const i=r[6]??(r[1]<0?n+r[1]:r[1]);
    if(i>=0 && i<n)selected.add(i);
  }
  for (const [i] of measurement?.walls||[]) if(i>=0 && i<n)selected.add(i);
  if(priceDifference)for(const [i] of [priceDifference.buy,priceDifference.sell])if(i>=0 && i<n)selected.add(i);
  const indexValues=batch?Object.keys(vars).filter(k=>vals[k]?.ob$type===Sk.builtin.int_).map(k=>vals[k].v).filter(Number.isSafeInteger):[];
  for(const i of indexValues)if(i>=0 && i<n)selected.add(i);
  const bars = [...selected].sort((a,b)=>a-b).map(i=>[i,compact(walls.v[i])]);
  const id = frame.$loc;
  if (!scopeIds.has(id)) scopeIds.set(id,++nextId);
  const inputNames=Object.keys(vars).filter(k=>vals[k]===walls);
  const f = {line:frame.$lineno, fn:scopes.get(frame.$lineno)||"<module>", depth:stack.length, fid:scopeIds.get(id), vars,inputNames,
    reads:accesses, pair:recent.slice(), pointers, sequences, bars, n, stdout, kind:"before"};
  if(branchBodies.has(f.line)) f.branchBody=branchBodies.get(f.line);
  if(observer)observer.flush(f);
  if(batch){
    f.types=Object.fromEntries(Object.keys(vars).map(k=>[k,vals[k].tp$name]));
    f.listIds=Object.fromEntries(Object.keys(vars).filter(k=>vals[k].ob$type===Sk.builtin.list).map(k=>[k,observer.identity(vals[k])]));
    f.sizes=Object.fromEntries(Object.keys(vars).filter(k=>["list","tuple","set","frozenset","dict"].includes(f.types[k])).map(k=>[k,vals[k].sq$length()]));
    for(const [name,sample] of Object.entries(sequences)){
      const data=vals[name].v,at=new Map(sample.bars);
      const stores=(f.operations||[]).filter(op=>op.kind==="write" && op.id!=null && op.id===f.listIds[name]).map(op=>op.index);
      for(const i of [...indexValues,...stores])if(i>=0 && i<data.length)at.set(i,compact(data[i]));
      sample.bars=[...at].sort((a,b)=>a[0]-b[0]);
    }
  }
  if(problem===1 || batch){
    f.maps=Object.create(null);
    for(const key of Object.keys(vars)){
      const value=vals[key];
      if(value?.ob$type!==Sk.builtin.dict)continue;
      f.maps[key]=mappingSnapshot(value);
      if(pendingLookup?.table===value)f.lookup={name:key,key:pendingLookup.key,found:pendingLookup.found};
    }
    pendingLookup=null;
  }
  if (measurement) { f.measurement=measurement; measurement=null; }
  if(priceDifference){f.priceDifference=priceDifference;priceDifference=null;}
  if(subtraction){f.subtraction=subtraction;subtraction=null;}
  accesses = [];
  return f;
}

function sendFrames() {
  if (frames.length) { postMessage({type:"frames", frames}); frames = []; }
}

function finish(status, extra) {
  sendFrames();
  postMessage({type:"done",status,stdout,...extra});
  execution = null; pumping = false;
}

function bestContainer(input) {
  let a=0,b=input.length-1,expected=0,optimal=[a,b];
  while (a<b) {
    const area=(b-a)*Math.min(input[a],input[b]);
    if(area>expected){expected=area;optimal=[a,b];}
    if(input[a]<=input[b])a++;else b--;
  }
  return {expected,optimal};
}

function terminal() {
  const mod = execution.$d, hasAnswer = Object.hasOwn(mod,outcomeName);
  const values = mod[outcomeName], actual = hasAnswer ? compact(values) : null;
  if (cursor) {
    const frame = cursor.fn === "<module>" ? {...activeFrame,$loc:mod} : activeFrame;
    const finalFrame = snapshot(frame,Array(cursor.depth));
    finalFrame.fid = cursor.fid;
    finalFrame.kind = "end"; frames.push(finalFrame);
  } else {
    const f=snapshot({$lineno:0,$loc:mod},[mod]);f.kind="end";frames.push(f);
  }
  if(problem!==11){
    const extra={actual,returnType:values?.tp$name};
    if(batch)extra.entry=mod[entryKey]?.v??"result";
    if(problem===1){
      extra.indexPair=!!(values && (values instanceof Sk.builtin.list || values instanceof Sk.builtin.tuple) &&
        values.v.length===2 && values.v.every(v=>v.ob$type===Sk.builtin.int_));
    }else if((problem===739 || problem===238) && (values?.ob$type===Sk.builtin.list || values?.ob$type===Sk.builtin.tuple)){
      extra.outputLength=values.v.length;
      const items=values.v.length===original.length?values.v:values.v.slice(0,18);
      extra.outputValues=items.map(v=>compact(v));extra.nonInteger=items.findIndex(v=>v?.ob$type!==Sk.builtin.int_);
      extra.outputId=values.ob$type===Sk.builtin.list?observer.identity(values):null;
      if(extra.nonInteger>=0)extra.nonIntegerType=items[extra.nonInteger].tp$name;
    }else if(problem===283 || problem===75){
      if(problem===75)extra.outputId=observer.identity(walls);
      extra.finalLength=walls.v.length;
      const items=walls.v.length===original.length?walls.v:walls.v.slice(0,18);
      extra.finalValues=items.map(v=>compact(v));
      extra.nonInteger=items.findIndex(v=>v?.ob$type!==Sk.builtin.int_);
      if(extra.nonInteger>=0)extra.nonIntegerType=items[extra.nonInteger]?.tp$name??"non-integer";
    }
    finish(hasAnswer || problem===283 || problem===75?"submitted":"finished",extra);return;
  }
  const {expected,optimal}=bestContainer(original);
  const correct = hasAnswer && values instanceof Sk.builtin.int_ && !(values instanceof Sk.builtin.bool) && actual === expected;
  finish(hasAnswer ? (correct ? "pass":"wrong") : "finished",{expected,actual,optimal,returnType:values?.tp$name});
}

function fail(e) {
  const trace = e.traceback || [], loc = [...trace].find(t => t.filename === "solution.py" && t.lineno <= sourceLines.length);
  const line = loc?.lineno || cursor?.line || 0;
  if (activeFrame && cursor) {
    const f = snapshot(activeFrame,Array(cursor.depth)); f.kind = "error"; f.line = line; frames.push(f);
  }
  const name = e.tp$name || e.name || "Error";
  const message = e.args?.v?.[0]?.v ?? e.message ?? String(e);
  finish("error",{line,message:name+": "+String(message).slice(0,180)});
}

function pump(first = false) {
  if (!execution || !pumping) return;
  const deadline = performance.now() + 10;
  try {
    for (;;) {
      if (!first) execution = execution.resume();
      first = false;
      if (!execution?.$isSuspension) { terminal(); return; }
      const stack = [];
      for (let s=execution; s; s=s.child) if (s.$filename === "solution.py" && s.$lineno<=sourceLines.length) stack.push(s);
      const frame = stack.at(-1), type = execution.data?.type;
      if (frame && (type === "Sk.debug" || type === "Sk.delay")) {
        if (!moduleStarted) {
          stack[0].$loc[inputLabel]=walls;
          if(target!==null && target!==undefined)stack[0].$loc[batch?.targetName??"target"]=new Sk.builtin.int_(target);
          moduleStarted=true;
        }
        // The first loop entry already has a normal statement breakpoint.
        const duplicate = type === "Sk.delay" && cursor?.hook === "Sk.debug" && frame.$lineno === cursor.line && scopeIds.get(frame.$loc) === cursor.fid;
        if (!duplicate) {
          cursor = snapshot(frame,stack); activeFrame = frame;
          cursor.hook = type;
          if (++total > 1200) { finish("limit",{line:cursor.line,message:"1,200 execution steps reached"}); return; }
          frames.push(cursor);
          const isBreakpoint = breakpoints.has(cursor.line) && !["restore","finish"].includes(command.mode);
          const guided=command.mode==="widthExample" && cursor.measurement?.walls.every(([i])=>command.walls.includes(i));
          const stop = guided || pauseRequested || isBreakpoint || command.mode === "into" || command.mode === "over" && cursor.depth <= originDepth ||
            command.mode === "out" && cursor.depth < originDepth || command.mode === "focus" && focusDepth!==null && cursor.depth<=focusDepth ||
            command.mode === "restore" && total >= command.at;
          if (command.mode === "focus" && focusDepth===null && cursor.line === command.line) focusDepth=cursor.depth;
          if (stop) {
            pumping = false; sendFrames();
            postMessage({type:"paused",reason:isBreakpoint?"breakpoint":guided?"measured":pauseRequested?"pause":"step"}); return;
          }
        }
      }
      if (performance.now() >= deadline) { sendFrames(); setTimeout(pump,0); return; }
    }
  } catch (err) { fail(err); }
}

function start(data) {
  problem=data.problem??11;batch=batchContracts[problem];entryName=batch?.method??({1:"twoSum",11:"maxArea",35:"searchInsert",121:"maxProfit",283:"moveZeroes",739:"dailyTemperatures"})[problem];
  inputLabel=batch?.argument??({11:"height",121:"prices",739:"temperatures"})[problem]??"nums";target=data.target;pendingLookup=null;
  observer=batch || problem===35 || problem===739?stepObserver():null;
  original=data.raw; sourceLines=data.source.split("\n"); accesses=[]; recent=[]; frames=[]; stdout="";
  wallReadNumber=0; otherBases=0; wallReadTail=[]; measurement=null;priceDifference=null;subtraction=null;
  total=0; nextId=0; scopeIds=new WeakMap(); cursor=null; activeFrame=null; moduleStarted=false;
  Sk.configure({__future__:Sk.python3, debugging:true, output:s=>{stdout+=s.slice(0,Math.max(0,2500-stdout.length));},
    read:path=>{if (Object.hasOwn(Sk.builtinFiles.files,path)) return Sk.builtinFiles.files[path]; throw Error("Module file unavailable");},
    breakpoints:(file,line)=>file==="solution.py" && line<=sourceLines.length});
  // Features with different semantics in Skulpt use the bundled Python 3.13 runner.
  try {
    const parsed=Sk.parse("solution.py",data.source);
    if (!inspectTree(Sk.astFromParse(parsed.cst,"solution.py",parsed.flags))) { postMessage({type:"compat"}); return; }
    const code=Sk.compile(data.source,"solution.py","exec",true).code;
    if(data.prepared && data.prepared!==data.source)Sk.compile(data.prepared,"solution.py","exec",true);
    const executable=new Set([...code.matchAll(/Sk\.breakpoints\(['"]solution\.py['"],(\d+),/g)].map(m=>Number(m[1])));
    // A method definition in a class has no suspension in Skulpt's class builder.
    // Bind a gutter click on its declaration to the method's first executable line.
    const bindings={};
    for(let i=0;i<sourceLines.length;i++)if(/^\s*def\s/.test(sourceLines[i]) && !executable.has(i+1)){
      const indent=sourceLines[i].search(/\S/);
      for(let j=i+1;j<sourceLines.length;j++){
        const text=sourceLines[j];if(!text.trim()||text.trimStart().startsWith("#"))continue;
        if(text.search(/\S/)<=indent)break;
        if(executable.has(j+1)){bindings[i+1]=j+1;break;}
      }
    }
    data.points=data.points.map(p=>bindings[p]||p);
    postMessage({type:"bindings",bindings});
  } catch { postMessage({type:"compat"}); return; }
  walls=Sk.ffi.remapToPy(original);
  let prefix="__atlas_";
  while (data.source.includes(prefix)) prefix="_"+prefix;
  outcomeName=prefix+"result__"; const inputName=prefix+"input__";
  Sk.builtins[inputName]=walls;
  const args=target!==null && target!==undefined?inputName+", "+String(target):inputName;
  entryKey=prefix+"entry__";
  const driver=["if 'Solution' in globals():","    "+entryKey+" = '"+entryName+"'","    "+outcomeName+" = Solution()."+entryName+"("+args+")",
    "elif callable(globals().get('"+entryName+"')):","    "+entryKey+" = '"+entryName+"'","    "+outcomeName+" = "+entryName+"("+args+")",
    "elif callable(globals().get('solve')):","    "+entryKey+" = 'solve'","    "+outcomeName+" = solve("+args+")",
    "elif 'result' in globals():","    "+outcomeName+" = result"].join("\n");
  installMeasurements(data.measurePrefix);
  observeInput();
  if(problem===1)observeMembership();
  try {
    execution=Sk.importMainWithBody("solution",false,(data.prepared??data.source)+"\n"+driver,true);
    command=data.command;
    if(command.mode==="widthExample")command.walls=bestContainer(original).optimal;
    breakpoints=new Set(data.points); originDepth=Infinity; focusDepth=null; pauseRequested=false; pumping=true;
    if (!execution?.$isSuspension) terminal(); else pump(true);
  } catch(e) { fail(e); }
}

onmessage = ({data}) => {
  if (data.type === "start") { start(data); return; }
  if (data.type === "points") { breakpoints = new Set(data.points); return; }
  if (data.type === "pause") { pauseRequested = true; return; }
  if (data.type === "resume" && execution?.$isSuspension && !pumping) {
    command=data.command; originDepth=cursor?.depth ?? Infinity; pauseRequested=false; pumping=true; pump();
  }
};
