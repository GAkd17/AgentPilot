let batchRef=null, checkRule=null, checkOwner="", firstMismatch=-1;
const own=(o,k)=>Object.prototype.hasOwnProperty.call(o??{},k);
const scalarType=t=>["int","float","bool"].includes(t);

function changeList(f,old){
  if(!old || old.kind!=="before")return [];
  const changes=[];
  for(const name of new Set([...Object.keys(f.vars),...Object.keys(old.vars)])){
    const was=own(old.vars,name),is=own(f.vars,name),before=old.vars[name],after=f.vars[name];
    const type=f.types?.[name],earlier=old.types?.[name];
    const beforeSize=old.sizes?.[name],afterSize=f.sizes?.[name];
    const rebound=was && old.listIds?.[name]!=null && f.listIds?.[name]!=null && old.listIds[name]!==f.listIds[name];
    const samePreview=JSON.stringify(before)===JSON.stringify(after);
    if(type===earlier && own(f.maps??{},name) && own(old.maps??{},name)){
      const past=old.maps?.[name],now=f.maps?.[name];
      if(past && now){
        const prev=new Map(past.entries),next=new Map(now.entries);
        const entries=[];
        for(const key of new Set([...prev.keys(),...next.keys()])){
          if(!prev.has(key) && past.size!==past.entries.length || !next.has(key) && now.size!==now.entries.length)continue;
          if(prev.has(key)===next.has(key) && JSON.stringify(prev.get(key))===JSON.stringify(next.get(key)))continue;
          entries.push({kind:"entry",name,key,before:prev.get(key),after:next.get(key),was:prev.has(key),is:next.has(key),line:old.line});
        }
        if(entries.length){changes.push(...entries);continue;}
      }
    }
    if(was && is && type===earlier && samePreview && beforeSize===afterSize && !rebound)continue;
    // A recorded indexed store is more precise than the preview of the whole list.
    if(!rebound && type==="list" && (f.operations||[]).some(op=>op.kind==="write" && op.id!=null && op.id===f.listIds?.[name]))continue;
    changes.push({kind:"variable",name,before,after,was,is,line:old.line,type,earlier,beforeSize,afterSize,samePreview,rebound});
  }
  return changes;
}

function frameCheck(f,rule){
  if(lesson.structured)return structureCheck(f,rule);
  if(!rule || !batchRef || f.afterLine!==rule.line || !own(f.vars,rule.variable) || ["exception","error"].includes(f.kind))return null;
  let actual=f.vars[rule.variable],name=rule.variable,expected=batchRef.value,index=null;
  if(rule.series!=="answer"){
    const ref=batchRef.series[rule.series];
    if(!ref)return null;
    index=/^\d+$/.test(rule.index)?Number(rule.index):f.vars[rule.index];
    if(!Number.isSafeInteger(index) || index<0)return null;
    if(rule.series==="partition"){
      if(!f.inputNames?.includes(name) || index>f.n)return null;
      const cells=new Map(f.bars);
      let last=0;
      actual=true;expected=true;
      for(let j=0;j<index;j++){
        if(!cells.has(j))return null;
        const color=cells.get(j);
        if((color!==0 && color!==1) || color<last){actual=false;break;}
        last=color;
      }
      name="Partitioned "+name+"[:"+index+"]";
    }else{
      if(index>=ref.values.length || ref.values[index]==null)return null;
      expected=ref.values[index];
    }
    if(rule.series!=="partition" && ["list","tuple"].includes(f.types?.[name])){
      // Only use sampled cells that really exist at this stop.
      const sample=(f.inputNames||[]).includes(name)?f.bars:f.sequences?.[name]?.bars;
      const observed=sample?.find(([i])=>i===index);
      if(observed)actual=observed[1];
      else if(Array.isArray(actual) && index<actual.length && actual[index]!=="…")actual=actual[index];
      else return null;
      name+="["+index+"]";
    }
  }
  if(typeof actual!=="boolean" && typeof actual!=="number" || typeof expected==="object")return null;
  return {actual,expected,name,index,series:rule.series,line:rule.line,ok:actual===expected,
    label:rule.series==="answer"?"Final answer":batchRef.series[rule.series].label};
}

function rememberBatch(f,old){
  f.afterLine=old?.kind==="before"?old.line:null;
  f.changes=changeList(f,old);
  if(lesson.structured)structureChanges(f,old);
  f.check=frameCheck(f,checkRule);
  if(f.check && !f.check.ok && firstMismatch<0)firstMismatch=frames.length;
}

function batchWitness(out,history){
  const text=out.feedback||out.message||"";
  if(firstMismatch>=0){
    const c=history[firstMismatch].check;
    return {text:"First failed check after line "+c.line+". "+c.name+" was "+fmt(c.actual)+", expected "+fmt(c.expected)+". "+text,
      read:{i:firstMismatch,check:true},action:"Revisit first failed check"};
  }
  if(out.status!=="wrong")return null;
  const witness={text,read:null};
  if(lesson.structured){
    const match=structureWitness(out,history);
    if(match)return {text,...match};
  }
  // Every link below describes an observed event, independent of program or variable names.
  if(out.mismatch>=0 && out.outputId!=null){
    const actual=lesson.structured?out.shown:(out.finalValues??out.outputValues)[out.mismatch];
    for(let i=history.length-1;i>=0;i--){
      const ops=history[i].operations||[];
      for(const op of ops.slice().reverse()){
        if(op.id!==out.outputId)continue;
        const write=op.kind==="write" && op.index===out.mismatch,append=op.kind==="append" && op.size-1===out.mismatch;
        if(!write && !append)continue;
        if((write?op.after:op.value)===actual && out.nonInteger!==out.mismatch)
          return {text,read:{i,op},action:"Revisit "+op.kind+" on line "+op.line};
        return witness;
      }
    }
  }
  if(out.entry==="result"){
    const i=history.findLastIndex(f=>f.fn==="<module>" && f.changes?.some(c=>c.name==="result" && c.after===out.actual));
    if(i>=0)return {text,read:{i,op:history[i].changes.find(c=>c.name==="result")},action:"Revisit result assignment"};
  }
  for(let i=history.length-1;i>=0;i--){
    const op=history[i].operations?.findLast(op=>op.kind==="return" && op.owner===out.entry && op.valueType===out.returnType && JSON.stringify(op.value)===JSON.stringify(out.actual));
    if(!op)continue;
    if(op.name && scalarType(op.valueType)){
      // A return may flush in the caller. Resolve its own invocation from the actual return stop.
      const j=history.findLastIndex((f,j)=>j<=i && f.line===op.line && f.fn===op.owner);
      if(j>=0){
        const fid=history[j].fid;
        const at=history.findLastIndex((f,k)=>k<=j && f.fid===fid && f.changes?.some(c=>c.name===op.name));
        const change=history[at]?.changes?.find(c=>c.name===op.name);
        if(change && change.after===op.value)return {text,read:{i:at,op:change},action:"Revisit "+op.name+" on line "+change.line};
      }
    }
    return {text,read:{i,op},action:"Revisit return on line "+op.line};
  }
  return witness;
}

function operationName(op){
  if(op.kind==="variable" || op.kind==="check")return op.name;
  if(op.kind==="write")return op.name+"["+op.index+"]";
  if(op.kind==="entry")return op.name+"["+fmt(op.key,20)+"]";
  if(op.kind==="return")return "return"+(op.name?" "+op.name:"");
  return op.kind==="compare"?"Comparison":op.name+"."+op.kind;
}
function deltaText(op){
  if(op.kind==="compare")return comparisonText(op);
  if(op.kind==="check")return "Observed "+fmt(op.actual)+", expected "+fmt(op.expected);
  if(op.kind==="return")return fmt(op.value,42);
  if(op.kind==="variable" || op.kind==="entry")return (op.was?fmt(op.before,20):"unbound")+" → "+(op.is?fmt(op.after,20):"unbound");
  if(op.kind==="write")return fmt(op.before,18)+" → "+fmt(op.after,18);
  return fmt(op.before,22)+" → "+fmt(op.after,22);
}

function prepareBatch(m,f){
  m.batchView=true;m.inputMax=f.inputMax;m.check=f.check;m.ref=f.batchRef??batchRef;
  m.items=[...(f.changes||[]),...(f.operations||[])];
  if(f.check){
    const focus=m.items.find(op=>operationName(op)===f.check.name);
    if(focus)m.items=[focus,...m.items.filter(op=>op!==focus)];
    else if(!f.check.ok || !m.items.length){
      const prior=frames[previous[pos]]?.vars;
      if(lesson.structured && prior && own(prior,f.check.name) && prior[f.check.name]===f.check.actual){
        m.items.unshift({kind:"variable",name:f.check.name,before:f.check.actual,after:f.check.actual,line:f.check.line,was:true,is:true});
      }else m.items.unshift({kind:"check",...f.check});
    }
  }
  m.activity=f.review?.op??m.items[0]??null;m.afterLine=f.afterLine;
  m.condition=f.condition;m.nextLine=f.kind==="before"?f.line:null;
  m.conditionText=lines[m.afterLine-1]?.trim();
  m.nextText=lines[m.nextLine-1]?.trim();
  if(lesson.structured){prepareStructure(m,f);return;}
  m.shape=m.ref?.shape??"selection";
  m.tableView=!m.answer && pickVariable?f.maps?.[pickVariable]:null;
  m.caption=lesson.argument==="height"?"Wall heights":({houses:"Houses",path:"Positions",water:"Wall heights",colors:"Colors",span:"Subarray",products:"Factors"})[m.shape]??"Input values";
  if(m.tableView)m.caption=pickVariable;
  if(m.local && !m.answer){
    m.caption=m.name;m.shape="cells";m.reads=[];m.lastIndex=null;m.pointers={};m.changed=[];m.fault=null;
    const id=f.listIds?.[m.name];
    m.writes=new Set((f.operations||[]).filter(op=>id!=null && op.id===id && ["write","append"].includes(op.kind))
      .map(op=>op.kind==="write"?op.index:op.size-1));
    const old=frames[previous[pos]];
    if(id!=null && id===old?.listIds?.[m.name]){
      const previousCells=new Map(old.sequences?.[m.name]?.bars??old.vars[m.name].map((v,i)=>[i,v]));
      m.changed=m.bars.filter(([i,v])=>previousCells.has(i) && JSON.stringify(v)!==JSON.stringify(previousCells.get(i))).map(([i])=>i);
    }
  }
  if(m.answer && f.originalInput){
    m.local=false;m.name=lesson.argument;m.input=f.originalInput;m.n=m.input.length;m.bars=emptyFrame(m.input).bars;m.current=new Map(m.bars);
    m.activity=null;
  }
}

function batchCaption(m){
  const a=m.answer,op=m.activity,c=m.check;
  let label="Next statement",value="—",context="";
  if(a){
    label=lesson.contract==="inplace"?"Input after return":"Returned";
    value=fmt(lesson.contract==="inplace" && !lesson.structured?a.finalValues:a.actual,46);
    context=a.status==="pass"?"Matches input case":"Result differs";
  }else if(op){label="Executed line "+op.line;value=operationName(op)+"   "+deltaText(op);}
  else if(m.afterLine){label="Executed line "+m.afterLine;value=m.reads.length?"Read ["+m.reads.at(-1)[1]+"]":"No local change";}
  if(!a && c)context=c.ok?"Check passed":"Check failed";
  if(m.brackets && !c){
    const b=m.brackets;
    if(!a && b.index!==null)context=b.inputName+"["+b.index+"]";
    if(!op && !a && b.index!==null){
      label=b.top!=null?b.name+"["+b.last+"]":b.inputName+"["+b.index+"]";
      value=fmt(b.top??b.char);
    }
  }
  m.stepDescription=a?a.feedback:[c?(c.name+" was "+fmt(c.actual)+", expected "+fmt(c.expected)):"",...m.items.map(op=>operationName(op)+" "+deltaText(op))].filter(Boolean).join(". ");
  if(!a && m.brackets?.rule){
    const b=m.brackets;
    const expected=b.rule.expected ? "Expected "+b.rule.expected : "No opening bracket";
    m.stepDescription=[m.stepDescription,expected+", read "+b.char+" at "+b.inputName+"["+b.index+"]"].filter(Boolean).join(". ");
  }
  return {title:m.caption,context,label,value};
}

function drawBatch(now){
  const m=model,w=stage.clientWidth,h=stage.clientHeight;
  if(!w || !h)return;
  if(m.structure)return drawStructure(m,w,h,now);
  stage.setAttribute("viewBox","0 0 "+w+" "+h);
  const g=document.createDocumentFragment(),ref=m.ref,a=m.answer,op=m.activity,c=m.check;
  const pad=14,cut=w-2*pad,marked=new Set(a?ref?.marks:[]),values=new Map(m.current);
  const checkAppliesToPlot=!m.local || c?.name===m.name+"["+c?.index+"]";
  const reads=new Set(m.reads.map(r=>r[6]??r[1]));
  const priority=a?[a.mismatch,...(ref?.marks||[]).slice(0,3),ref?.marks.at(-1)]:
    [c?.index,...reads,...m.writes,m.lastIndex,...Object.values(m.pointers)];
  const limit=Math.max(3,Math.min(12,Math.floor(cut/(Math.max(44,...[...values.values()].map(v=>Math.min(82,labelWidth(fmt(v,14),19)+12)))))));
  const positions=new Set();
  const add=i=>{
    if(!Number.isInteger(i)||i<0||i>=m.n||positions.size>=limit)return;
    if(m.input)values.set(i,m.input[i]);
    if(values.has(i))positions.add(i);
  };
  if(m.n<=limit){for(let i=0;i<m.n;i++)add(i);}
  else{
    priority.forEach(add);const focus=positions.values().next().value??0;
    for(const i of [focus-1,focus+1,0,m.n-1])add(i);
    for(const i of [...values.keys()].sort((x,y)=>Math.abs(x-focus)-Math.abs(y-focus)))add(i);
  }
  const slots=[...positions].sort((a,b)=>a-b),step=Math.min(76,cut/Math.max(1,slots.length));
  const left=(w-step*slots.length)/2,x=i=>left+(slots.indexOf(i)+.5)*step,box=Math.min(62,step-4);
  const text=(cls,xx,yy,s,space=cut,anchor="start",size=14)=>textAt(g,cls,xx,yy,shortLabel(s,space,size),anchor);
  const table=m.tableView;
  if(table){
    text("aa-lane-label",pad,18,"Dictionary",cut*.60);
    text("aa-index",w-pad,18,table.size+" keys",cut*.40,"end");
    const pairs=table.entries.slice(0,Math.max(2,Math.floor(cut/68))),step=cut/Math.max(1,pairs.length);
    pairs.forEach(([key,value],k)=>{
      const xx=pad+(k+.5)*step;
      text("aa-index",xx,45,fmt(key,20),step-3,"middle");
      text("aa-cell-value",xx,80,fmt(value,22),step-3,"middle",21);
    });
    if(!pairs.length)text("aa-cell-value",w/2,74,"{}",cut,"middle",21);
  }else{
    text("aa-lane-label",pad,18,a?"Original input":m.local?"Local array":"Input",cut*.52);
    if(slots.length<m.n)text("aa-index",w-pad,18,slots.length+" of "+m.n,cut*.43,"end");
    const top=40,bottom=89;
    for(const i of slots){
      const v=values.get(i),hit=a?(marked.has(i) || ref?.shape==="span" && i>=ref.marks[0] && i<=ref.marks[1]):reads.has(i);
      const changed=a?i===a.mismatch:m.writes.has(i) || m.changed.includes(i);
      const cls="aa-slot "+(changed?"aa-slot-change":hit?"aa-slot-read":"");
      const group=element(g,"g",{"data-batch-index":i,"data-detail":m.name+"["+i+"] = "+fmt(v)});
      const xx=x(i),hh=33;
      textAt(group,"aa-index",xx,top-5,i);
      if(m.shape==="houses"){
        element(group,"path",{class:cls,d:"M "+(xx-box/2)+" "+(top+15)+" L "+xx+" "+top+" L "+(xx+box/2)+" "+(top+15)+" V "+bottom+" H "+(xx-box/2)+" Z"});
      }else if(m.shape==="water" && Number.isFinite(v)){
        const max=Math.max(1,m.inputMax??1,...m.bars.map(p=>Number(p[1])||0)),dy=34/max,level=Math.max(0,v)*dy;
        element(group,"rect",{class:cls,x:xx-box/2,y:bottom-level,width:box,height:Math.max(2,level)});
        if(a && ref.water[i])element(group,"rect",{class:"aa-water-cell",x:xx-box/2,y:bottom-(v+ref.water[i])*dy,width:box,height:ref.water[i]*dy});
      }else{
        element(group,"rect",{class:cls,x:xx-box/2,y:top+6,width:box,height:hh,rx:m.shape==="colors"?(v===0?15:v===1?6:0):4});
      }
      textAt(group,"aa-cell-value",xx,m.shape==="houses"?bottom-8:m.shape==="water"?top+15:top+30,shortLabel(fmt(v,26),box-4,20));
      if(!a && checkAppliesToPlot && c?.index===i)element(group,"circle",{class:"aa-read-dot",cx:xx,cy:bottom+5,r:3.2});
    }
    if(!m.n)text("aa-map-value",w/2,70,"[]",cut,"middle",19);
    if(a && ["path","span"].includes(m.shape)){
      const anchors=ref.marks.filter(i=>positions.has(i));
      for(let j=1;j<anchors.length;j++)line(g,"aa-trade",x(anchors[j-1]),bottom+7,x(anchors[j]),bottom+7);
      for(const i of anchors)element(g,"circle",{class:"aa-read-dot",cx:x(i),cy:bottom+7,r:3});
    }
    if(!a && checkAppliesToPlot && c && c.index!==null){
      const i=c.index;
      if(m.shape==="water" && c.series==="water" && positions.has(i) && Number.isFinite(c.actual)){
        const max=Math.max(1,m.inputMax,...values.values()),dy=34/max,v=values.get(i);
        const x0=x(i)-box*.38,x1=x(i)+box*.38;
        line(g,"aa-trade",x0,bottom-(v+c.expected)*dy,x1,bottom-(v+c.expected)*dy);
        const actualY=clamp(bottom-(v+c.actual)*dy,top,bottom);
        element(g,"circle",{class:"aa-write-dot",cx:x(i),cy:actualY,r:3});
      }else if(["prefix","ending","xor","sum","reach","majority","partition"].includes(c.series) && slots.length){
        const through=slots.filter(p=>c.series==="partition"?p<i:p<=i);
        if(through.length){
          const x0=x(through[0])-box*.32,x1=x(through.at(-1))+box*.32,yy=bottom+8;
          line(g,"aa-trade",x0,yy,x1,yy);line(g,"aa-trade",x0,yy-4,x0,yy);line(g,"aa-trade",x1,yy-4,x1,yy);
        }
      }
    }
  }
  const y=Math.max(120,h*.53),mid=y+31;
  if(a){
    const idx=a.mismatch,arr=lesson.contract==="inplace"?a.finalValues:a.outputValues;
    const result=idx>=0?arr?.[idx]:lesson.contract==="inplace"?a.finalValues:a.actual;
    const want=idx>=0?a.expected[idx]:a.expected;
    text("aa-lane-label",pad,y,idx>=0?"Index "+idx+" in result":"Result on this input");
    const half=cut/2;
    text("aa-index",pad,mid,"Program",half-4);text("aa-index",pad+half,mid,"Expected",half-4);
    text("aa-cell-value",pad,mid+25,fmt(result,45),half-5,"start",21);
    text("aa-cell-value",pad+half,mid+25,fmt(want,45),half-5,"start",21);
    return ink.replaceChildren(g);
  }
  drawDelta(m,g,w,h,y,now);
}

function drawDelta(m,g,w,h,y,now){
  const mid=y+31,op=m.activity,c=m.check,pad=14,cut=w-2*pad;
  const text=(cls,xx,yy,s,space=cut,anchor="start",size=14)=>textAt(g,cls,xx,yy,shortLabel(s,space,size),anchor);
  if(!op){
    const move=m.afterLine && m.nextLine ? "L"+m.afterLine+" → L"+m.nextLine : "";
    if(typeof m.condition==="boolean" && m.afterLine){
      text("aa-lane-label",pad,y,move);
      text("aa-map-value",pad,mid,m.conditionText||"",cut-69,"start",18);
      const flag=text("aa-relation",w-pad,mid,fmt(m.condition),66,"end");
      flag.setAttribute("data-condition",String(m.condition));
    }else{
      text("aa-lane-label",pad,y,move || (m.afterLine?"After line "+m.afterLine:"Before execution"));
      const step=m.reads.length?"Read "+m.reads.map(r=>"["+r[1]+"]").join(", "):
        m.nextLine?m.nextText:"No observed change";
      text("aa-map-value",pad,mid,step||"",cut,"start",18);
    }
  }else{
    const lane=element(g,"g",{"data-change-name":operationName(op),"data-executed-line":op.line});
    textAt(lane,"aa-lane-label",pad,y,shortLabel(operationName(op),cut*.67,14),"start");
    textAt(lane,"aa-index",w-pad,y,"Line "+op.line,"end");
    if(["variable","entry","write","append","pop"].includes(op.kind)){
      let before=["variable","entry"].includes(op.kind)&&!op.was?"unbound":fmt(op.before,40);
      let after=["variable","entry"].includes(op.kind)&&!op.is?"unbound":fmt(op.after,40);
      if(op.samePreview && op.beforeSize!==op.afterSize){before=op.beforeSize+" items";after=op.afterSize+" items";}
      else if(op.samePreview && op.rebound){before="Previous list";after="New list";}
      else if(op.samePreview && op.type!==op.earlier){before+=" ("+op.earlier+")";after+=" ("+op.type+")";}
      lane.setAttribute("data-before",before);lane.setAttribute("data-after",after);
      const room=cut*.41, xx1=w*.25,xx2=w*.75;
      textAt(lane,"aa-cell-value",xx1,mid,shortLabel(before,room,21));
      textAt(lane,"aa-index",w/2,mid-2,"→");textAt(lane,"aa-cell-value",xx2,mid,shortLabel(after,room,21));
      const t=clamp((now-started)/245,0,1);
      if(t<1){element(lane,"circle",{class:"aa-write-dot",cx:mix(w*.43,w*.57,t),cy:mid+6,r:2.5});animation=requestAnimationFrame(draw);}
    }else text("aa-cell-value",w/2,mid,deltaText(op),cut,"middle",21);
    if(c){
      const nodeText=id=>id===null?fmt(null):"#"+id;
      const label=c.series==="link"?c.name+(w<340?" → ":" points to ")+nodeText(c.actual)+", expected "+nodeText(c.expected):
        c.name+" = "+fmt(c.actual)+"    Expected "+fmt(c.expected)+(c.index!==null?" at ["+c.index+"]":"");
      const node=text(c.ok?"aa-relation":"aa-pointer-label",pad,h-13,label,cut);
      node.setAttribute("data-check-value",String(c.actual));node.setAttribute("data-check-expected",String(c.expected));
    }else{
      const others=m.items.filter(it=>it!==op && it.kind==="variable").map(it=>it.name+" "+deltaText(it));
      if(others.length)text("aa-index",pad,h-13,others.join(", "),cut);
    }
  }
  ink.replaceChildren(g);
}

function checkMessage(c){
  return c?"After line "+c.line+", "+c.name+" was "+fmt(c.actual)+". "+c.label+(c.index!==null?" ["+c.index+"]":"")+" is "+fmt(c.expected)+".":"";
}
function setupCheckTools(){
  if(!lesson.batch)return;
  const sel=get("check-series");
  sel.replaceChildren(...Object.entries(batchRef.series).map(([key,item])=>new Option(item.label,key)));
  if(lesson.structured || !Array.isArray(batchRef.value))sel.add(new Option("Final answer","answer"));
  if(lesson.id===206)sel.add(new Option("Next points to previous input node","link"));
  if(lesson.structured)sel.add(new Option("Specific value (JSON)","literal"));
  if(checkRule && Array.from(sel.options).some(o=>o.value===checkRule.series))sel.value=checkRule.series;
  get("check-line").value=checkRule?.line??"";
  get("check-var").value=checkRule?.variable??"";
  get("check-index").value=checkRule?.index??"";
  updateIndexField();
}
function updateCheckTools(){
  if(!lesson.batch)return;
  const f=frames[pos],busy=["starting","running","editing","invalid"].includes(mode);
  for(const k of ["check-apply","check-clear","check-first"])get(k).disabled=busy;
  get("check-first").hidden=firstMismatch<0;
  const count=frames.reduce((n,f)=>n+Number(!!f.check),0);
  get("check-status").textContent=!checkRule?"":firstMismatch>=0?checkMessage(frames[firstMismatch].check):
    count?count+" matching check"+(count===1?"":"s")+" in the recorded steps.":
    mode==="done"?"No recorded visit with that variable and index.":"Waiting for a matching step.";
  if(f)get("check-names").replaceChildren(...Object.keys(f.vars||{}).map(n=>new Option(n,n)));
}
function updateIndexField(){
  const key=get("check-series").value;
  get("check-index").disabled=["answer","size","link"].includes(key);
  get("check-index-label").textContent=key==="literal"?"Value (JSON)":"Index";
}
get("check-series").addEventListener("change",updateIndexField);
get("check-tools").addEventListener("toggle",()=>{
  if(get("check-tools").open && !get("check-line").value && frames[pos]?.afterLine)get("check-line").value=frames[pos].afterLine;
});
function replaceCheck(rule){
  checkRule=rule;firstMismatch=-1;
  frames.forEach((f,i)=>{f.check=frameCheck(f,rule);if(f.check && !f.check.ok && firstMismatch<0)firstMismatch=i;});
  if(outcome)witness=findWitness();
  if(mode==="done")finished(false);
  else if(frames[pos]){get("witness").hidden=true;display(pos,false);updateCheckTools();}
  save();
}
get("check-apply").addEventListener("click",()=>{
  const line=Number(get("check-line").value),variable=get("check-var").value.trim(),index=get("check-index").value.trim(),key=get("check-series").value;
  if(key==="literal"){
    try{JSON.parse(index);}catch{get("check-status").textContent="Enter a JSON value to compare.";return;}
  }
  if(!Number.isInteger(line)||line<1||line>lines.length||!variable||!get("check-index").disabled&&!index){
    get("check-status").textContent="Choose a source line, variable and index for this check.";return;
  }
  replaceCheck({line,variable,index,series:key,custom:true});
});
get("check-clear").addEventListener("click",()=>{replaceCheck(null);setupCheckTools();});
get("check-first").addEventListener("click",()=>{if(firstMismatch>=0){pickVariable=null;paused(firstMismatch,"step",true,true,{check:true});}});
