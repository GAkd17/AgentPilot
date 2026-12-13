  const areaRoles={h:"Water height",area:"Computed area",best:"Best so far"};
  const pointerRoles={lo:"Left index",hi:"Right index",...areaRoles};
  const cppWallRoles={u:"Left index",v:"Right index",...areaRoles};
  const exampleRoles={two:pointerRoles,wrong:pointerRoles,brute:{a:"Left index",b:"Right index",...areaRoles},bounds:{end:"Index to read"}};
  let runRoles=null;
  const input=get("input"),editor=get("code"),example=get("example");
  const cpp=JSON.parse(get("cpp").textContent),runtimePicker=get("runtime");
  const cppOption=runtimePicker.querySelector('[value="cpp"]');
  let runtime="python";
  if(location.protocol==="file:"){
    delete cpp.programs;
    cppOption.disabled=true;
    cppOption.title=runtimePicker.title="To load WebAssembly, serve this folder over HTTP or HTTPS.";
  }else cppOption.title=cpp.compiler;
  const draftKey=id=>runtime==="cpp"?"cpp-"+id:id;
  let lesson=lessons[11],runTarget=null;
  const targetField=get("target");
  const presetFor=source=>Object.keys(lesson.programs).find(key=>lesson.programs[key].code===source.trimEnd());
  function nameSource(kind){
    currentExample=kind;
    if(kind==="custom"){get("custom").hidden=false;get("custom").disabled=false;}
    example.value=kind;
  }
  let frames=[], previous=[], scopesSeen=new Map(), pos=-1, outcome=null, lastValid=null, raw=[];
  let inputMax=1;
  let problemLanguage="en";
  let lines=[], gutter=[], selectedLine=0, points=new Set(), bindings={}, currentExample="two", drafts=new Map();
  let session=0, worker=null, gate=null, mode="starting", recorded=false, frontierPaused=false, initialCommand=null;
  let saveOnStop=false, pausePending=false;
  let timeout=0, editTimer=0, saveTimer=0, pendingEdit=0, tabEscape=false, pasteUndo=null, pasteRedo=null, witness=null;
  const urls=new Map();
  function fmt(value,limit=70){
    if(value && typeof value==="object" && Number.isInteger(value.node) && own(value,"value"))return "#"+value.node+" ("+fmt(value.value,18)+")";
    const s=value===undefined?"—":value===null?(runtime==="cpp"?"nullptr":"None"):typeof value==="string"?JSON.stringify(value):typeof value==="boolean"&&runtime==="python"?(value?"True":"False"):typeof value==="object"?JSON.stringify(value):String(value);
    return s.length>limit?s.slice(0,limit-1)+"…":s;
  }
  function parseInput(){
    const parsed=JSON.parse(input.value);
    if(lesson.structured){
      if(lesson.fields.length===1 && (parsed===null || Array.isArray(parsed) || typeof parsed!=="object")){
        return {[lesson.fields[0]]:parsed};
      }
      if(!parsed || lesson.fields.some(key=>!own(parsed,key)))throw Error("Enter JSON with "+lesson.fields.join(", ")+".");
      return parsed;
    }
    const a=Array.isArray(parsed)?parsed:parsed?.[lesson.argument];
    if(lesson.id!==11 && !Array.isArray(parsed) && Array.isArray(a)){
      const key=lesson.targetName??"target";
      if(lesson.target!==undefined && Object.hasOwn(parsed,key))targetField.value=String(parsed[key]);
      input.value=JSON.stringify(a);
    }
    const [min,max,low,high]=lesson.bounds;
    if(!Array.isArray(a)||a.length<min||a.length>max||!a.every(v=>Number.isInteger(v)&&v>=low&&v<=high)){
      if(lesson.id===11)throw Error("Enter 2–100,000 integer heights between 0 and 10,000.");
      throw Error("Enter "+min+"–"+max.toLocaleString("en-US")+" integers from "+low+" to "+high+".");
    }
    if(lesson.id===35 && a.some((v,i)=>i>0 && a[i-1]>=v))throw Error("Enter distinct values in increasing order.");
    if(lesson.target!==undefined){
      const target=Number(targetField.value);
      const [minTarget,maxTarget]=lesson.targetBounds??[low,high];
      if(!targetField.value.trim()||!Number.isInteger(target)||target<minTarget||target>maxTarget)
          throw Object.assign(Error("Enter an integer target between "+minTarget.toLocaleString("en-US")+" and "+maxTarget.toLocaleString("en-US")+"."),{field:targetField});
      runTarget=target;
    }
    return a;
  }
  function emptyFrame(raw=[]){
    if(!Array.isArray(raw))raw=[];
    const ids=raw.length<=34?raw.map((_,i)=>i):Array.from({length:30},(_,i)=>Math.round((raw.length-1)*i/29));
    return {line:0,fn:"",vars:{},target:runTarget,n:raw.length,bars:ids.map(i=>[i,raw[i]]),inputMax,reads:[],pair:[]};
  }
  function highlight(line, fault=false) {
    get("syntax").querySelector(".aa-evaluated")?.classList.remove("aa-evaluated");
    gutter[selectedLine-1]?.classList.remove("current");selectedLine=line||0;
    const block=get("highlight");block.hidden=!selectedLine;block.classList.toggle("fault",fault);gutter[line-1]?.classList.add("current");
    if(selectedLine && (document.activeElement!==editor || initialCommand?.mode!=="focus")){
      const y=(line-1)*rowHeight()+8;
      if(y<editor.scrollTop||y+rowHeight()>editor.scrollTop+editor.clientHeight)editor.scrollTop=Math.max(0,y-editor.clientHeight*.37);
    }
    sync();
  }
  const rowHeight=()=>parseFloat(getComputedStyle(root).getPropertyValue("--row"))||23;
  function sync(){
    const x=editor.scrollLeft,y=editor.scrollTop;
    get("syntax").style.transform="translate("+(-x)+"px,"+(-y)+"px)";
    get("gutter").style.transform="translateY("+(-y)+"px)";
    get("highlight").style.top=(8+(selectedLine-1)*rowHeight()-y)+"px";
  }
  const eligible=line=>!!line?.trim() && !(runtime==="cpp"?/^\s*(#|\/\/|\/\*|\*\/|[{}];?\s*$)/:/^\s*(#|else\s*:|finally\s*:)/).test(line);
  function paintPoint(line){
    const b=gutter[line-1];if(!b)return;
    const target=bindings[line]||line;
    const label=(points.has(target)?"Remove":"Set")+" breakpoint on line "+target;
    b.setAttribute("aria-label",label);b.title=label;b.setAttribute("aria-pressed",String(points.has(line)));
  }
  function togglePoint(line){
    line=bindings[line]||line;
    if(!eligible(lines[line-1]))return;
    if(points.has(line))points.delete(line);else points.add(line);
    paintPoint(line);for(const [from,to] of Object.entries(bindings))if(to===line)paintPoint(+from);
    if(gate)Atomics.store(gate,4+line,Number(points.has(line)));
    else if(worker&&!recorded)worker.postMessage({type:"points",points:[...points]});
    save();
  }
  get("gutter").addEventListener("click",e=>{const btn=e.target.closest("button");if(btn)togglePoint(+btn.dataset.line);});
  function editPaint(){
    lines=editor.value.split("\n");gutter=[];
    const syntax=get("syntax"),nums=get("gutter");syntax.replaceChildren();nums.replaceChildren();
    const tokens=runtime==="cpp"?
      /(\/\/.*|#.*|\/\*.*?\*\/|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|\b(?:class|struct|public|private|protected|using|namespace|int|bool|char|long|unsigned|size_t|double|float|void|auto|const|static|constexpr|template|typename|new|delete|return|if|else|while|for|do|switch|case|default|try|catch|throw|break|continue|true|false|nullptr)\b|\b\d+(?:\.\d+)?\b)/g:
      /(#[^\n]*|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|\b(?:class|def|return|if|elif|else|while|for|in|not|and|or|is|import|from|as|try|except|finally|raise|break|continue|pass|yield|lambda|nonlocal|global|True|False|None)\b|\b\d+(?:\.\d+)?\b)/g;
    lines.forEach((line,i)=>{
      const b=document.createElement("button");b.type="button";b.dataset.line=i+1;b.textContent=i+1;
      b.disabled=!eligible(line);gutter.push(b);paintPoint(i+1);nums.append(b);
      const row=document.createElement("span");syntax.append(row);let end=0;
      for(const m of line.matchAll(tokens)){
        row.append(document.createTextNode(line.slice(end,m.index)));
        const el=document.createElement("span"),v=m[0];el.className=v[0]==="#"||v[0]==="/"?"comment":/^[\d"']/.test(v)?"lit":"kw";
        el.textContent=v;row.append(el);end=m.index+v.length;
      }
      row.append(document.createTextNode(line.slice(end)));
      if(i<lines.length-1)syntax.append(document.createTextNode("\n"));
    });
    sync();
  }
  function add(fs) {
    for(const f of fs){
      f.inputMax=inputMax;
      if(lesson.structured)f.originalInput=raw;
      f.roles=f.fn==="maxArea" && lesson.id===11?runRoles:null;
      if(lesson.id!==11){
        const before=frames.at(-1)??emptyFrame(raw);
        f.beforeArray={n:before.n,bars:before.bars,line:before.line};
        f.target=runTarget;
      }
      const prior=scopesSeen.get(f.fid)??-1, old=frames[prior];
      if(old?.branchBody && old.kind==="before" && f.kind==="before" && f.line!==old.line){
        const [body,other]=old.branchBody;
        if(f.line===body)f.condition=true;
        else if(f.line===other || lines[f.line-1]?.search(/\S/)<=lines[old.line-1].search(/\S/))f.condition=false;
      }
      if(lesson.batch)rememberBatch(f,old);
      if(lesson.id===35 || lesson.id===739)rememberStep(f,old);
      if(lesson.id===1)f.priorMaps=old?.maps;
      if(f.roles?.best && old){
        if(old.vars.best===f.vars.best)f.bestOrigin=old.bestOrigin;
        if(!f.bestOrigin && /^best = max\(best, area\);?$/.test(lines[old.line-1]?.trim()) && f.vars.area===f.vars.best){
          const pair=containerPair(wallsRead(f));
          if(pair && pair.width*pair.height===f.vars.best)f.bestOrigin={at:frames.length,left:pair.left,right:pair.right};
        }
      }
      if(lesson.id===283 && old){
        // Rebinding a parameter changes that local name's referent, while the judge retains the original list.
        f.rebound=[...(old.inputNames||[]),old.rebound].find(k=>k && !(f.inputNames||[]).includes(k) && Array.isArray(f.vars[k]));
      }
      previous.push(prior);scopesSeen.set(f.fid,frames.length);frames.push(f);
    }
  }
  function controls(){
    const busy=mode==="running",disabled=["invalid","editing","starting"].includes(mode);
    get("vars").inert=busy||disabled;
    trailList.inert=busy||disabled;
    updateCheckTools();
    operationSelect.disabled=busy || disabled || mode==="done";
    get("go").disabled=disabled;get("go").dataset.running=String(busy);
    get("go-label").textContent=busy?"Pause":"Continue";get("go").title=busy?"Pause execution (F5)":"Continue (F5)";get("go").setAttribute("aria-label",get("go").title);
    const canStep=(mode==="paused"||mode==="history")&&pos>=0;
    get("over").disabled=get("into").disabled=!canStep;get("out").disabled=!canStep || (frames[pos]?.depth||1)<=1 && frames[pos]?.fn==="<module>";
    get("back").disabled=disabled||busy||pos<1; get("restart").disabled=disabled;
    const origin=get("vars").querySelector(".aa-origin");
    if(origin)origin.disabled=disabled||busy;
    const trace=get("trace"),visible=!disabled && !busy && frames[pos]?.line>0;
    trace.disabled=!visible || frames.length<2;
    trace.max=visible?frames.length:1;trace.value=visible?pos+1:1;
    get("step-count").textContent=visible?(pos+1)+" / "+frames.length:"—";
    trace.setAttribute("aria-valuetext",visible?"Step "+(pos+1)+" of "+frames.length:"No current execution");
    if(!visible){get("path").textContent="";get("effects").textContent="";}
  }
  function status(type,msg){
    const o=get("verdict");o.dataset.status=type;o.textContent=msg;controls();
    if(type!=="running")scheduleInterpreter();
  }
  function noError(){
    get("error").hidden=true;get("error").textContent="";
    for(const field of [editor,input,targetField]){field.removeAttribute("aria-invalid");field.removeAttribute("aria-errormessage");}
  }
  function showError(message,line,column){
    const box=get("error");box.hidden=false;
    if(!Number.isInteger(line) || line<1 || line>lines.length){box.textContent=message;return;}
    const jump=document.createElement("button");jump.type="button";jump.textContent=message;
    jump.title="Go to line "+line;
    jump.addEventListener("click",()=>{
      const prefix=lines.slice(0,line-1).join("\n");
      const within=Array.from(lines[line-1]).slice(0,Math.max(0,(column||1)-1)).join("").length;
      const offset=prefix.length+(line>1?1:0)+within;
      editor.focus();editor.setSelectionRange(offset,offset);
      editor.scrollTop=Math.max(0,(line-1)*rowHeight()-editor.clientHeight/3);
      sync();
    });
    box.replaceChildren(jump);
  }
  const watch=get("watch");
  watch.addEventListener("change",()=>{
    const f=frames[pos];if(!f)return;
    widthWatch=watch.value?{fid:f.fid,name:watch.value}:null;
    setModel(f,false);
  });
  function variables(f,old) {
    const box=get("vars");box.replaceChildren();const vals=f.vars||{},prev=old?.vars||{};
    const scope=get("scope");scope.textContent=f.fn==="<module>"?"module":f.fn||"";scope.title=scope.textContent;
    const scalars=Object.keys(vals).filter(k=>Number.isFinite(vals[k]));
    watch.replaceChildren(new Option("Watch width",""),...scalars.map(k=>new Option(k,k)));
    watch.value=widthWatch?.fid===f.fid?widthWatch?.name||"":"";
    watch.hidden=lesson.id!==11 || !model?.pair || model.local || !scalars.length;
    watch.disabled=mode==="invalid"||mode==="editing";
    const roleOrder=Object.keys(f.roles||{});
    const keys=[...new Set([...roleOrder,...Object.keys(vals)])].filter(k=>Object.hasOwn(vals,k));
    for(const name of keys){
      const value=vals[name], inputArray=(f.inputNames||[]).includes(name);
      const role=inputArray?(lesson.id===11?"Wall heights":f.grid?"Input grid":typeof value==="string"?"Input string":"Input array"):f.roles?.[name]??(Object.hasOwn(f.pointers||{},name)?(lesson.id===11?"Wall index":"Index"):"");
      const row=document.createElement("div"),term=document.createElement("dt"),definition=document.createElement("dd");
      row.className="aa-var";row.dataset.variable=name;
      const follow=document.createElement("button");
      follow.type="button";follow.dataset.follow=name;
      follow.textContent=role||name;follow.title="Show changes to "+name;
      follow.setAttribute("aria-label",follow.title);
      follow.setAttribute("aria-pressed","false");
      follow.addEventListener("click",()=>followVariable(f,name));
      term.append(follow);
      if(!role)term.className="aa-name";
      const canPlot=Object.hasOwn(f.maps||{},name) || Array.isArray(value) &&
        (lesson.batch?["list","tuple","deque","set","frozenset"].includes(f.types?.[name]):value.some(Number.isFinite)||f.sequences?.[name]?.bars.length);
      const expression=document.createElement(canPlot?"button":"span");
      expression.className="aa-expression";
      if(role){
        const symbol=document.createElement("span");symbol.className="aa-name";symbol.textContent=name;
        expression.append(symbol,document.createTextNode(" = "));
      }else expression.append("= ");
      const current=document.createElement("span");current.className="aa-val";
      current.textContent=Array.isArray(value)?"["+value.map(v=>v==="…"?"…":fmt(v,40)).join(", ")+"]":fmt(value,155);
      if(f.maps?.[name]){
        const table=f.maps[name],pairs=table.entries.map(([k,v])=>fmt(k,25)+": "+fmt(v,35));
        if(pairs.length<table.size)pairs.push("…");
        current.textContent="{"+pairs.join(", ")+"}";
      }
      if(old && Object.hasOwn(prev,name) && prev[name]!==value &&
         [value,prev[name]].every(v=>v===null || typeof v!=="object" && fmt(v).length<=12)){
        const before=document.createElement("span");before.className="aa-from";
        before.textContent=fmt(prev[name])+" → ";
        expression.append(before);
      }
      expression.append(current);
      if(canPlot){
        expression.type="button";expression.setAttribute("aria-label","Plot "+name);
        expression.setAttribute("aria-pressed",String(pickVariable===name||!pickVariable&&inputArray));
        expression.title="Plot "+name;
        expression.addEventListener("click",()=>{pickVariable=pickVariable===name?null:name;setModel(f,false);variables(f,old);});
      }
      if(old && JSON.stringify(prev[name])!==JSON.stringify(value)){
        row.classList.add("aa-change");
        if(Object.hasOwn(prev,name))row.title="Previous value: "+fmt(prev[name],110);
      }
      definition.append(expression);
      if(name==="best" && f.bestOrigin && f===frames[pos] && f.bestOrigin.at<pos){
        const origin=f.bestOrigin,pair=containerPair(wallsRead(f));
        if(pair?.left!==origin.left || pair?.right!==origin.right){
          const revisit=document.createElement("button");revisit.type="button";revisit.className="aa-origin";
          revisit.textContent="Walls "+origin.left+" and "+origin.right;
          revisit.setAttribute("aria-label","Go to the step that saved "+value+" at walls "+origin.left+" and "+origin.right);
          revisit.addEventListener("click",()=>paused(origin.at,"step",true));definition.append(" ",revisit);
        }
      }
      row.append(term,definition);box.append(row);
    }
    paintHistory();
  }
  function stepFacts(f,old){
    const prev=f.kind==="error"?null:frames[pos-1],line="L"+f.line;
    get("path").textContent=prev && prev.line!==f.line?"L"+prev.line+" → "+line:line;
    const reads=(f.reads||[]).filter(r=>r[4] && r[3]==="read" && r.length>5 && r[5]!==null);
    const facts=reads.length?["Read "+reads.slice(0,2).map(r=>"["+r[1]+"] = "+fmt(r[5],25)).join(", ")]:[];
    if(reads.length>2)facts.push("…");
    if(old){
      const changed=Object.entries(f.vars).filter(([k,v])=>(v===null || typeof v!=="object") && old.vars[k]!==v);
      for(const [k,v] of changed.slice(0,2)){
        const previous=Object.hasOwn(old.vars,k)?fmt(old.vars[k],20)+" → ":"";
        facts.push(k+" = "+previous+fmt(v,25));
      }
    }
    if(typeof f.condition==="boolean" && old){
      const expression=lines[old.line-1].trim();
      facts.unshift(expression+" → "+fmt(f.condition));
    }
    const sourceLine=prev?.kind==="before"?prev.line:f.line;
    get("effects").textContent=facts.length?facts.join(", "):lines[sourceLine-1]?.trim()||"";
  }
  function display(i,animate=true,review=null) {
    pos=clamp(i,0,frames.length-1);const frame=frames[pos];if(!frame)return;
    const f=review?{...frame,answer:null,review}:frame.answer && mode!=="done"?{...frame,answer:null}:frame;
    const old=frames[previous[pos]];lastValid={f,old};
    if(pickVariable&&!Array.isArray(f.vars?.[pickVariable])&&!Object.hasOwn(f.maps||{},pickVariable))pickVariable=null;
    get("stale").hidden=true;highlight(f.line,f.kind==="error" || f.kind==="exception");setModel(f,animate);variables(f,old);stepFacts(f,old);
    const plottedLine=model.activity?.line??model.comparison?.line??model.difference?.line??model.subtraction?.line;
    if(plottedLine)get("syntax").children[plottedLine-1]?.classList.add("aa-evaluated");
    get("stdout").textContent=f.stdout||"";get("console").hidden=!f.stdout;
  }
  function paused(i,why,history=false,persist=saveOnStop,review=null) {
    mode=history?"history":"paused";noError();get("witness").hidden=true;display(i,true,review);
    if(review && !review.history && (outcome || review.check)){get("witness").hidden=false;get("note").textContent=review.check?checkMessage(frames[i].check):outcome.feedback;get("locate").hidden=true;}
    const marker=recorded?"Recorded run. ":"";
    const label=why==="breakpoint"?"Breakpoint":why==="trace"?"Trace":history?"Previous step":"Paused";
    const f=frames[pos];
    let message=label+" at line "+f.line;
    if(review?.check)message="First failed check after line "+f.check.line;
    else if(lesson.structured && f.kind==="end")message="Executed line "+f.line+". End of "+f.fn;
    else if(why==="measured" || lesson.batch && why==="step" && !history && f.kind==="before" && f.afterLine){
      message="Executed line "+(f.measurement?.line??f.afterLine)+". Next line "+f.line;
    }
    status("paused",marker+message);
    if(persist)save();
  }
  function finished(persist=saveOnStop){
    mode="done";const m=outcome;if(frames.length)display(frames.length-1);
    const marker=recorded?"Recorded run. ":"";
    let message=m.message||"Stopped";
    if(lesson.id!==11 && ["pass","wrong"].includes(m.status)){
      if(lesson.id===283 || lesson.id===75)message=m.status==="pass"?"Input array matches. Passed this input":"Input array differs from the expected output";
      else if((lesson.id===121 || lesson.id===35) && m.status==="wrong"){
        const typed=m.returnType!=="int";
        message="Returned "+fmt(m.actual)+(typed?" ("+m.returnType+")":"")+". Expected "+m.expected+(typed?" (int)":"");
      }
      else message="Returned "+fmt(m.actual)+(m.status==="pass"?". Passed this input":". Wrong answer");
    }else if(m.status==="pass")message="Returned "+fmt(m.actual)+". Passed this input";
    else if(m.status==="wrong"){
      const typed=m.returnType && m.returnType!=="int";
      const actual=fmt(m.actual,36)+(typed?" ("+m.returnType+")":"");
      message="Returned "+actual+". Expected "+m.expected+(typed?" (int)":"");
    }else if(m.status==="finished")message="Finished";
    else if(m.status==="error")message="Exception"+(m.line?" at line "+m.line:"");
    const skipped=initialCommand?.mode==="focus" && ["pass","wrong","finished"].includes(m.status) && !frames.some(f=>f.kind==="before"&&f.line===initialCommand.line);
    status(m.status,marker+message+(skipped?". Skipped line "+initialCommand.line:""));
    get("stdout").textContent=m.stdout||"";get("console").hidden=!m.stdout;
    if(m.status==="error"){showError(m.message,m.line);highlight(m.line,true);}
    if(witness){
      get("witness").hidden=false;get("note").textContent=witness.text;
      const locate=get("locate");locate.hidden=!witness.read;
      if(witness.read)locate.textContent=witness.action || (witness.read.line?"Revisit width on line "+witness.read.line:"Revisit reads "+witness.read.left+" and "+witness.read.right);
    }
    if(m.status==="error" || witness)get("inspector").scrollTop=0;
    if(persist)save();
  }
  function findWitness() {
    if(lesson.batch && outcome)return batchWitness(outcome,frames);
    if(outcome?.status!=="wrong")return null;
    if(lesson.id===35 || lesson.id===739)return operationWitness(lesson.id,outcome,raw,runTarget,frames);
    if(lesson.id===121){
      const index=frames.findLastIndex(f=>{
        const d=f.priceDifference;
        return d && d.buy[0]>=d.sell[0] && d.profit===outcome.actual &&
          raw[d.buy[0]]===d.buy[1] && raw[d.sell[0]]===d.sell[1];
      });
      return {text:outcome.feedback,read:index>=0?{i:index}:null,action:"Revisit subtraction"};
    }
    if(lesson.id!==11){
      let index=-1;
      if(lesson.id===283 && outcome.mismatch>=0){
        const slot=outcome.mismatch;
        index=frames.findLastIndex(f=>f.beforeArray && new Map(f.bars).has(slot) &&
          new Map(f.beforeArray.bars).has(slot) && new Map(f.bars).get(slot)!==new Map(f.beforeArray.bars).get(slot));
      }else if(lesson.id===1 && outcome.indexPair && outcome.actual[0]===outcome.actual[1]){
        const slot=outcome.actual[0];
        index=frames.findLastIndex(f=>f.lookup?.found && f.maps?.[f.lookup.name]?.entries.some(([k,v])=>k===f.lookup.key && v===slot));
      }
      return {text:outcome.feedback,read:index>=0?{i:index}:null,action:lesson.id===1?"Revisit lookup":"Revisit change"};
    }
    let read=null, discrepancy=null;
    for(const [i,f] of frames.entries()){
      const m=f.measurement;
      if(m && f.n===raw.length && m.walls.every(([j,h])=>raw[j]===h && f.bars.some(([i,v])=>i===j && v===h))){
        const [left,right]=m.walls.map(r=>r[0]).sort((a,b)=>a-b);
        const area=(right-left)*Math.min(raw[left],raw[right]);
        if(m.width!==right-left && (!discrepancy || area>discrepancy.area))discrepancy={i,left,right,area,line:m.line};
      }
      if(f.n!==raw.length || !f.reads.some(r=>r[4] && r[3]==="read" && Number.isFinite(r[5])))continue;
      if(f.pair.some(r=>!Number.isFinite(r[5])))continue;
      const hits=wallsRead(f),pair=containerPair(hits);
      if(!pair || hits.some(h=>h.read!==raw[h.i]))continue;
      const area=pair.width*pair.height;
      if(!read || area>read.area)read={i,left:pair.left,right:pair.right,area};
    }
    const [a,b]=read?.area===outcome.expected?[read.left,read.right]:outcome.optimal;
    const text="On the input, walls "+a+" and "+b+" hold "+(b-a)+" × "+Math.min(raw[a],raw[b])+" = "+outcome.expected+".";
    return {read:discrepancy||read,text};
  }
  function invalid(message,line=0,kind="engine",column=0,invalidField=null){
    mode="invalid";get("witness").hidden=true;
    const old=lastValid,stale=get("stale");
    stale.hidden=false;stale.textContent=old?"Last valid run":kind==="input"?"No valid input":"Input only";
    // A failed compile has no trace of its own. Keep the whole previous scene,
    // including any relationships computed from earlier stops in that run.
    if(!old){
      const frame=emptyFrame(kind==="input"?[]:raw);
      if(lesson.structured && kind==="parse" && raw)frame.originalInput=raw;
      setModel(frame,false);variables({vars:{}},null);
    }
    get("console").hidden=true;showError(message,line,column);
    get("inspector").scrollTop=0;
    const field=kind==="parse"?editor:kind==="input"?(invalidField||input):null;
    if(field){field.setAttribute("aria-invalid","true");field.setAttribute("aria-errormessage","atlas-error");}
    const label=kind==="parse"?(runtime==="cpp"?"Compile error":"Syntax error"):kind==="input"?"Check input":"Execution error";
    highlight(line,true);status("error",label+(line?" at line "+line:""));
  }
  function dispose(){clearTimeout(timeout);if(worker)worker.terminate();worker=null;gate=null;}
  function guard(ms,token){
    clearTimeout(timeout);timeout=setTimeout(()=>{
      if(token!==session || !worker)return;
      dispose();outcome={status:"limit",message:"Execution time limit reached"};finished();
    },ms);
  }
  const savedLessons=new Map(), programDrafts=new Map();
  function snapshotDraft(){
    const key=presetFor(editor.value)||"custom",restoring=mode==="running" && initialCommand?.mode==="restore";
    return {problem:lesson.id,runtime,example:key,code:editor.value,input:input.value,target:targetField.value,
      custom:key==="custom"?undefined:drafts.get("custom"),...(lesson.batch?{check:checkRule}:{}),points:[...points],
      step:["history","paused"].includes(mode)?pos:restoring?initialCommand.at-1:-1,
      finished:mode==="done" || mode==="running" && initialCommand?.mode==="finish"};
  }
  function remember(){
    const draft=snapshotDraft();savedLessons.set(draftKey(lesson.id),draft);
    try{localStorage.setItem("algorithm-atlas-"+draftKey(lesson.id),JSON.stringify({...draft,problemLanguage}));}catch{}
  }
  function save(){
    clearTimeout(saveTimer);
    remember();
    try{
      localStorage.setItem("algorithm-atlas-active",String(lesson.id));
      localStorage.setItem("algorithm-atlas-runtime",runtime);
    }catch{}
  }
  async function workerURL(kind){
    if(urls.has(kind))return urls.get(kind);
    const build=(async()=>{
      const blocks=kind==="wasm"?["compat","wasm"]:[kind];
      const lib=(await Promise.all(blocks.map(key=>get("app").unpack(get(key).textContent)))).join("\n;\n");
      const prefix=kind!=="live"?"Object.defineProperty(navigator,'userLanguage',{value:'en-US'});globalThis.__BRYTHON__={brython_path:'https://cdn.jsdelivr.net/npm/brython@3.13.2/'};\n":"";
      return URL.createObjectURL(new Blob([prefix,lib],{type:"text/javascript"}));
    })();
    urls.set(kind,build);try{return await build;}catch(e){urls.delete(kind);throw e;}
  }
  // Prepare at most one pristine Python worker while the reader is idle.
  // The spare never receives an input or source until it becomes the active run.
  let spare=null, warmTimer=0;
  function releaseInterpreter(){
    clearTimeout(warmTimer);warmTimer=0;
    spare?.terminate();spare=null;
  }
  function scheduleInterpreter(){
    if(spare || warmTimer || runtime!=="python" || !urls.has("compat"))return;
    warmTimer=setTimeout(async ()=>{
      try {
        const url=await workerURL("compat");
        if(runtime!=="python" || spare || mode==="running")return;
        const clean=new Worker(url);
        spare=clean;
        clean.onerror=clean.onmessage=()=>{if(spare===clean)releaseInterpreter();};
        clean.postMessage({type:"warm"});
      }catch{} // The foreground run reports any initialization error.
      finally{warmTimer=0;}
    },180);
  }
  function takeInterpreter(kind,url){
    if(kind==="live" || !spare)return new Worker(url);
    const clean=spare;spare=null;
    return clean;
  }
  function nextKnown(cmd,start){
    const anchor=frames[start],depth=anchor?.depth??Infinity;let focusDepth=null;
    for(let i=start+1;i<frames.length;i++){
      const f=frames[i];
      if(lesson.structured && cmd.mode==="over" && f.kind==="end" && f.fid===anchor?.fid && anchor.kind==="before")return {i,why:"step"};
      if(f.kind!=="before")continue;
      if(cmd.mode==="over" && f.line===anchor?.line && f.depth>depth)continue;
      if(cmd.mode==="widthExample" && f.measurement && f.measurement.width!==Math.abs(f.measurement.walls[0][0]-f.measurement.walls[1][0]) && f.measurement.result===outcome?.actual)return {i,why:"measured"};
      if(points.has(f.line)&&!["restore","finish"].includes(cmd.mode))return {i,why:"breakpoint"};
      if(cmd.mode==="into"||cmd.mode==="over"&&f.depth<=depth||cmd.mode==="out"&&f.depth<depth||cmd.mode==="restore"&&i+1>=cmd.at||
        cmd.mode==="focus"&&focusDepth!==null&&f.depth<=focusDepth)return {i,why:"step"};
      if(cmd.mode==="focus"&&focusDepth===null&&f.line===cmd.line)focusDepth=f.depth;
    }
    return null;
  }
  function move(cmd) {
    saveOnStop=true;
    noError();get("witness").hidden=true;
    if(mode==="done"){start(cmd.mode==="continue"?cmd:{mode:"into"});return;}
    const next=nextKnown(cmd,pos);
    if(next){paused(next.i,next.why,next.i<frames.length-1&&!recorded);save();return;}
    if(outcome){finished();save();return;}
    if(!worker||!frontierPaused)return;
    if(pos<frames.length-1){
      display(frames.length-1);if(cmd.mode!=="continue"){paused(pos,"step");return;}
    }
    frontierPaused=false;mode="running";status("running","Running…");guard(9000,session);
    if(gate){gateCommand(cmd);Atomics.add(gate,0,1);Atomics.notify(gate,0);}
    else worker.postMessage({type:"resume",command:cmd});
  }
  function gateCommand(cmd){
    Atomics.store(gate,1,["continue","into","over","out","focus","restore","finish"].indexOf(cmd.mode));
    Atomics.store(gate,2,cmd.line||cmd.at||0);Atomics.store(gate,3,0);
  }
  let plan=null;
  async function connect(kind,token,cmd){
    try{
      // Coalesce immediate picker changes before loading Clang.
      if(kind==="cpp")await new Promise(resolve=>setTimeout(resolve,35));
      const url=kind==="cpp"?null:await workerURL(kind==="prepare"?"compat":kind);if(token!==session)return;
      const w=kind==="cpp"?browserCompiler():takeInterpreter(kind,url);worker=w;guard(kind==="cpp"?120000:14000,token);
      w.onmessage=({data:m})=>{
        if(token!==session||worker!==w)return;
        if(kind==="prepare" && m.type==="done" && m.phase!=="parse"){dispose();connect("live",token,cmd);return;}
        if(m.type==="prepared"){
          plan={problem:lesson.id,source:editor.value,prepared:m.source,measurePrefix:m.prefix};
          dispose();connect("live",token,cmd);return;
        }
        if(m.type==="bindings"){
          bindings=m.bindings;points=new Set([...points].map(p=>bindings[p]||p));
          gutter.forEach((_,i)=>paintPoint(i+1));return;
        }
        if(m.type==="compat"){dispose();connect("compat",token,cmd);return;}
        if(m.type==="ready"){
          if(kind==="cpp"){
            recorded=!!m.recorded;
            if(recorded && pausePending)initialCommand={mode:"into"};
            status("running","Running…");
          }
          guard(9000,token);return;
        }
        if(m.type==="reference"){batchRef=m.reference;setupCheckTools();return;}
        if(m.type==="frames"){add(m.frames);return;}
        if(m.type==="paused"){
          clearTimeout(timeout);frontierPaused=true;paused(frames.length-1,m.reason);return;
        }
        if(m.type!=="done")return;
        if(m.status==="input"){dispose();invalid(m.message,0,"input");return;}
        dispose();frontierPaused=false;outcome=evaluateLesson(lesson.id,raw,runTarget,m);
        if(lesson.id!==11 && m.status==="submitted" && frames.length){
          const last=frames.at(-1);last.answer=outcome;
          if(lesson.id===121)last.originalPrices=raw;
          if(lesson.id===35 || lesson.id===739)last.originalInput=raw;
          if(lesson.batch){if(!lesson.structured)last.originalInput=raw;last.batchRef=batchRef;}
        }
        if(!frames.length && ["error","engine"].includes(m.status)){invalid(m.message,m.line||0,m.phase,m.column);return;}
        if((kind==="compat"||kind==="cpp") && frames.length && m.status==="error"){
          const fault=frames.findLast(f=>f.kind==="exception" && f.line===m.line && (!m.fid || f.fid===m.fid))??frames.at(-1);
          add([{...fault,kind:"error",line:m.line||fault.line,reads:m.faultReads??fault.reads}]);
        }
        witness=findWitness();
        if(recorded && frames.length){
          // A module/function return snapshot is not an executable source stop.
          const next=nextKnown(initialCommand,-1);
          if(next){paused(next.i,next.why);return;}
        }
        finished();
      };
      w.onerror=e=>{if(token===session&&worker===w){dispose();invalid(e.message||"The runtime could not start.");}};
      if(kind==="compat"){
        if(globalThis.crossOriginIsolated && typeof SharedArrayBuffer==="function"){
          gate=new Int32Array(new SharedArrayBuffer(4*(5+lines.length)));gateCommand(cmd);
          for(const line of points)Atomics.store(gate,4+line,1);
          if(pausePending)Atomics.store(gate,3,1);
        }else {recorded=true;if(pausePending)initialCommand={mode:"into"};}
      }
      if(kind==="prepare"){w.postMessage({type:"prepare",problem:lesson.id,source:editor.value});return;}
      const prepared=plan?.problem===lesson.id && plan.source===editor.value?plan:null;
      const request={raw,source:editor.value,problem:lesson.id,target:runTarget,structured:lesson.structured};
      if(kind==="cpp"){w.postMessage({...request,type:"start",command:cmd});return;}
      w.postMessage(kind==="live"?{...prepared,...request,type:"start",points:[...points],command:cmd}:
        {...request,gate:gate?.buffer});
      if(pausePending && kind==="live")w.postMessage({type:"pause"});
    }catch(e){if(token===session){dispose();invalid(e.message);}}
  }
  function start(cmd={mode:"continue"},persist=true){
    closeHistory();
    const preset=presetFor(editor.value);
    runRoles=lesson.id===11 && preset?(runtime==="cpp"?cppWallRoles:exampleRoles[preset]):null;
    saveOnStop=persist;pausePending=false;
    clearTimeout(editTimer);const token=++session;dispose();frontierPaused=false;recorded=false;bindings={};
    widthWatch=null;frames=[];previous=[];scopesSeen.clear();pos=-1;outcome=null;witness=null;noError();get("witness").hidden=true;get("note").textContent="";get("console").hidden=true;
    runTarget=null;
    firstMismatch=-1;
    const owner=lesson.id+"\n"+editor.value;
    if(checkOwner!==owner){checkOwner=owner;checkRule=lesson.programs[preset]?.check??null;}
    try{
      raw=parseInput();
      batchRef=lesson.batch && !lesson.structured?batchReferences[lesson.id](raw,runTarget):null;
      if(!lesson.structured)setupCheckTools();
    }catch(e){invalid(e instanceof SyntaxError?(lesson.structured?"Enter valid JSON.":"Enter a valid JSON array."):e.message,0,"input",0,e.field);return;}
    // Every stop uses the same input scale, even when a tall wall is outside its sample.
    inputMax=lesson.structured?1:raw.reduce((high,h)=>Math.max(high,h),1);
    if(!lastValid){setModel(emptyFrame(raw),false);variables({vars:{}},null);}
    mode="running";initialCommand=cmd;status("running",runtime==="cpp"?"Compiling and running…":"Running…");
    if(runtime==="cpp"){connect("cpp",token,cmd);return;}
    if(lesson.structured){connect("compat",token,cmd);return;}
    const operator=lesson.id===11?"*":lesson.id===121?"-":null;
    const prepare=(lesson.batch || lesson.id===35 || lesson.id===739 || operator && editor.value.includes(operator)) &&
      (plan?.source!==editor.value || plan.problem!==lesson.id);
    connect(prepare?"prepare":"live",token,cmd);
  }
  function go() {
    if(mode==="running"){
      pausePending=true;status("running","Pausing…");
      if(gate)Atomics.store(gate,3,1);
      else if(recorded){initialCommand={mode:"into"};}
      else if(worker)worker.postMessage({type:"pause"});
    } else move({mode:"continue"});
  }
  get("go").addEventListener("click",go);get("restart").addEventListener("click",()=>start({mode:"into"}));
  for(const action of ["over","into","out"])get(action).addEventListener("click",()=>move({mode:action}));
  get("back").addEventListener("click",()=>{if(pos>0){paused(pos-1,"step",true);save();}});
  get("locate").addEventListener("click",()=>{
    if(!witness?.read)return;
    pickVariable=null;paused(witness.read.i,"step",true,true,witness.read.check?{check:true}:witness.read.op?{op:witness.read.op}:null);
  });
  get("trace").addEventListener("input",()=>{
    const i=Number(get("trace").value)-1;
    if(i===frames.length-1 && outcome)finished(false);else paused(i,"trace",true,false);
  });
  get("trace").addEventListener("change",save);
  get("expand").addEventListener("click",()=>{
    const btn=get("expand"),box=get("inspector"),expanded=btn.getAttribute("aria-expanded")!=="true";
    if(expanded)box.style.setProperty("--open-height",Math.min(196,box.scrollHeight)+"px");
    btn.setAttribute("aria-expanded",String(expanded));btn.textContent=expanded?"Collapse":"Expand";
    box.classList.toggle("expanded",expanded);
  });
  new ResizeObserver(()=>{
    if(!selectedLine || document.activeElement===editor)return;
    const y=(selectedLine-1)*rowHeight()+8;
    if(y<editor.scrollTop || y+rowHeight()>editor.scrollTop+editor.clientHeight){
      editor.scrollTop=Math.max(0,y-editor.clientHeight*.4);
      sync();
    }
  }).observe(editor);
  const sizeInspector=new ResizeObserver(()=>{
    const box=get("inspector");
    get("expand").hidden=!box.classList.contains("expanded") && box.scrollHeight<=box.clientHeight+1;
  });
  for(const el of [get("inspector"),...get("inspector").children])sizeInspector.observe(el);
  function updatePoints(old,next){
    let head=0,tail=0;
    while(head<Math.min(old.length,next.length)&&old[head]===next[head])head++;
    while(tail<Math.min(old.length,next.length)-head&&old[old.length-1-tail]===next[next.length-1-tail])tail++;
    const delta=next.length-old.length,mapped=new Set();
    const move=line=>line<=head?line:line>old.length-tail?line+delta:old.length-head-tail===1&&next.length-head-tail===1?line:0;
    for(const p of points){
      const line=move(p);
      if(line>0&&eligible(next[line-1]))mapped.add(line);
    }
    if(checkRule?.custom && checkOwner===lesson.id+"\n"+old.join("\n") && !presetFor(editor.value)){
      const line=move(checkRule.line);
      checkRule=line>0 && eligible(next[line-1])?{...checkRule,line}:null;
      checkOwner=lesson.id+"\n"+editor.value;
    }
    points=mapped;return {head,tail};
  }
  function invalidate(){
    ++session;dispose();clearTimeout(editTimer);mode="editing";watch.disabled=true;frontierPaused=false;noError();highlight(0);
    get("witness").hidden=true;get("console").hidden=true;get("stale").textContent="Last valid run";get("stale").hidden=!lastValid;status("editing","Editing…");
  }
  function changed(inputOnly=false){
    const old=lines,next=editor.value.split("\n");
    if(!inputOnly){
      const kind=presetFor(editor.value)||"custom";
      if(kind!==currentExample){
        drafts.set(currentExample,{code:old.join("\n"),input:input.value,target:targetField.value,points:[...points],...(lesson.batch?{check:checkRule}:{})});
        nameSource(kind);
      }
    }
    const {head,tail}=updatePoints(old,next);
    bindings={};
    let line=Math.min(next.length,Math.max(head+1,next.length-tail));
    while(line>0&&!eligible(next[line-1]))line--;
    const many=Math.max(old.length-head-tail,next.length-head-tail)>3 || head===0 && tail===0 && Math.min(old.length,next.length)>1;
    if(!inputOnly)editPaint();
    const cmd=points.size||inputOnly||many||!line?{mode:"continue"}:{mode:"focus",line};
    clearTimeout(editTimer);editTimer=setTimeout(()=>start(cmd),350);
    clearTimeout(saveTimer);saveTimer=setTimeout(save,420);
  }
  function queueEdit(){
    invalidate();if(!pendingEdit)pendingEdit=requestAnimationFrame(()=>{pendingEdit=0;changed();});
  }
  function flushEdit(){
    if(pendingEdit){cancelAnimationFrame(pendingEdit);pendingEdit=0;changed();}
  }
  function editorSnapshot(){return {text:editor.value,start:editor.selectionStart,end:editor.selectionEnd};}
  function applyPaste(e,text){
    if(!e.cancelable || typeof text!=="string" || !/[\r\n]/.test(text))return;
    e.preventDefault();
    const from=editorSnapshot();
    editor.setRangeText(text.replace(/\r\n?/g,"\n"),from.start,from.end,"end");
    pasteUndo={from,to:editorSnapshot()};pasteRedo=null;queueEdit();
  }
  function pasteHistory(e,redo){
    const step=redo?pasteRedo:pasteUndo;
    if(!step || editor.value!==(redo?step.from.text:step.to.text))return false;
    e.preventDefault();
    const next=redo?step.to:step.from;
    editor.value=next.text;editor.setSelectionRange(next.start,next.end);
    pasteUndo=redo?step:null;pasteRedo=redo?null:step;queueEdit();return true;
  }
  // Apply a pasted program as a single edit. Some embedded browsers otherwise split its lines across separate input events.
  editor.addEventListener("paste",e=>applyPaste(e,e.clipboardData?.getData("text/plain")));
  editor.addEventListener("beforeinput",e=>{
    if(e.inputType==="historyUndo"||e.inputType==="historyRedo"){pasteHistory(e,e.inputType==="historyRedo");return;}
    if(!e.isComposing && ["insertText","insertReplacementText","insertFromPaste"].includes(e.inputType))applyPaste(e,e.data);
  });
  for(const field of [input,targetField])field.addEventListener("input",()=>{invalidate();changed(true);});
  editor.addEventListener("input",queueEdit);editor.addEventListener("scroll",sync);
  editor.addEventListener("blur",()=>{tabEscape=false;});
  editor.addEventListener("keydown",e=>{
    if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==="z"&&pasteHistory(e,e.shiftKey))return;
    if(e.key==="Escape"){tabEscape=true;return;}
    if(e.key==="Tab"&&!tabEscape&&!e.shiftKey&&!e.ctrlKey&&!e.metaKey){e.preventDefault();editor.setRangeText("    ",editor.selectionStart,editor.selectionEnd,"end");queueEdit();}
    if(e.key==="Enter"&&!e.ctrlKey&&!e.metaKey&&!e.isComposing){
      const before=editor.value.slice(0,editor.selectionStart).split("\n").at(-1);
      const indent=runtime==="cpp"?/\{\s*(?:\/\/.*)?$/:/:\s*(?:#.*)?$/;
      e.preventDefault();editor.setRangeText("\n"+(before.match(/^\s*/)?.[0]||"")+(indent.test(before)?"    ":""),editor.selectionStart,editor.selectionEnd,"end");queueEdit();
    }
  });
  document.addEventListener("keydown",e=>{
    if(!root.contains(e.target) && e.target!==document.body && e.target!==document.documentElement)return;
    if(e.altKey||e.ctrlKey||e.metaKey)return;
    if(e.key==="F9"){e.preventDefault();togglePoint(document.activeElement===editor?editor.value.slice(0,editor.selectionStart).split("\n").length:selectedLine);return;}
    const key=e.key==="F5"?"go":e.key==="F10"?"over":e.key==="F11"?(e.shiftKey?"out":"into"):null;
    if(key){e.preventDefault();if(!get(key).disabled)get(key).click();}
  });
  function select(value,state=null,persist=false){
    cancelAnimationFrame(pendingEdit);pendingEdit=0;clearTimeout(saveTimer);clearTimeout(editTimer);dispose();pasteUndo=pasteRedo=null;
    bindings={};editor.value=state?.code??(lesson.programs[value]??lesson.programs[lesson.first]).code;
    input.value=state?.input??lesson.input;targetField.value=state?.target??lesson.target??"";
    selectStatementInput();
    nameSource(presetFor(editor.value)||"custom");
    checkOwner=lesson.id+"\n"+editor.value;
    checkRule=state && Object.hasOwn(state,"check")?state.check:lesson.programs[currentExample]?.check??null;
    const seed=lesson.programs[currentExample]?.points||[];
    points=new Set((Array.isArray(state?.points)?state.points:seed).filter(n=>Number.isInteger(n)&&eligible(editor.value.split("\n")[n-1])));
    editor.setSelectionRange(0,0);editor.scrollTop=editor.scrollLeft=0;get("inspector").scrollTop=0;selectedLine=0;pickVariable=null;lastValid=null;editPaint();get("stale").hidden=true;
    const initial=currentExample==="width" && !points.size?{mode:"widthExample"}:{mode:"continue"};
    start(state?.finished?{mode:"finish"}:state?.step>=0?{mode:"restore",at:state.step+1}:initial,persist);
  }
  example.addEventListener("change",()=>{
    const next=example.value;
    flushEdit();
    drafts.set(currentExample,{code:editor.value,input:input.value,target:targetField.value,points:[...points],...(lesson.batch?{check:checkRule}:{})});
    const draft=drafts.get(next);
    select(next,lesson.id===11?draft:{...draft,input:input.value,target:targetField.value},true);save();
  });
  for(const field of [input,targetField])field.addEventListener("input",selectStatementInput);
  function setLanguage(language,display=true){
    problemLanguage=language==="zh"?"zh":"en";
    updatePicker();if(display)showProblem();
    const btn=get("language"),zh=problemLanguage==="zh";
    btn.textContent=zh?"English":"中文";btn.lang=zh?"en":"zh-Hans";
    btn.setAttribute("aria-label",zh?"Read the problem in English":"Read the problem in Chinese");
  }
  get("language").addEventListener("click",()=>{setLanguage(problemLanguage==="en"?"zh":"en");save();});
  const picker=get("problem");
  function localDraft(id){
    try{return JSON.parse(localStorage.getItem("algorithm-atlas-"+draftKey(id)));}catch{}
    return null;
  }
  function openLesson(id,state=null,persist=false){
    const topic=lessons[id]||lessons[11];
    lesson=runtime==="cpp"?{...topic,programs:cpp.programs[topic.id],first:"reference"}:topic;
    picker.value=String(lesson.id);runtimePicker.value=runtime;
    editor.setAttribute("aria-label",(runtime==="cpp"?"C++":"Python")+" source code");
    drafts=programDrafts.get(draftKey(lesson.id))??new Map();programDrafts.set(draftKey(lesson.id),drafts);
    if(state?.custom?.code)drafts.set("custom",state.custom);
    showProblem();
    get("input-label").textContent=lesson.id===11?"Input":lesson.argument;
    input.setAttribute("aria-label",lesson.structured?"JSON input for "+lesson.fields.join(", "):lesson.id===11?"Input array of wall heights":"Input array "+lesson.argument);
    targetField.hidden=get("target-label").hidden=lesson.target===undefined;
    get("target-label").textContent=lesson.targetName??"target";
    get("check-tools").hidden=!lesson.batch;
    targetField.setAttribute("aria-label",lesson.id===1?"Target sum":"Target value");
    const custom=get("custom");
    example.replaceChildren(...Object.entries(lesson.programs).map(([k,p])=>new Option(p.label,k)),custom);
    custom.disabled=custom.hidden=!drafts.has("custom");
    select(state?.example??lesson.first,state,persist);
  }
  function updatePicker(){
    picker.lang=problemLanguage==="zh"?"zh-Hans":"en";
    picker.replaceChildren(...Object.values(lessons).map(p=>new Option("#"+p.id+"  "+(problemLanguage==="zh"?p.zh:p.title),p.id)));
    picker.value=String(lesson.id);
  }
  picker.addEventListener("change",()=>{
    const next=Number(picker.value);
    flushEdit();
    remember();openLesson(next,savedLessons.get(draftKey(next))??localDraft(next),true);save();
  });
  runtimePicker.addEventListener("change",()=>{
    flushEdit();remember();
    runtime=runtimePicker.value;
    if(query.has("runtime")){
      const url=new URL(location.href);
      url.searchParams.set("runtime",runtime);
      history.replaceState(history.state,"",url);
    }
    if(runtime==="cpp")releaseInterpreter();
    const id=lesson.id,prior=savedLessons.get(draftKey(id))??localDraft(id);
    openLesson(id,prior??{input:input.value,target:targetField.value},true);save();
  });
  window.addEventListener("pagehide",()=>{releaseInterpreter();if(runtime==="cpp"){flushEdit();save();dispose();}});
  window.addEventListener("pageshow",e=>{if(e.persisted&&runtime==="cpp")openLesson(lesson.id,localDraft(lesson.id));});
  const query=new URLSearchParams(location.search);
  const requestedId=Number(query.get("problem"));
  const requestedLanguage=query.get("lang");
  let startId=11;
  try{
    if(cpp.programs && localStorage.getItem("algorithm-atlas-runtime")==="cpp")runtime="cpp";
    const lastId=Number(localStorage.getItem("algorithm-atlas-active"));
    if(lessons[lastId])startId=lastId;
  }catch{}
  if(lessons[requestedId])startId=requestedId;
  if(query.get("runtime")==="python")runtime="python";
  if(query.get("runtime")==="cpp" && cpp.programs)runtime="cpp";
  const restored=localDraft(startId);
  setLanguage(["zh","en"].includes(requestedLanguage)?requestedLanguage:restored?.problemLanguage,false);
  openLesson(startId,restored);
