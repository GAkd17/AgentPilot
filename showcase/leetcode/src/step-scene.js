const comparisonSymbol={"<":"<","<=":"≤",">":">",">=":"≥","==":"=","!=":"≠"};
const comparisonText=op=>op.values[0]+" "+comparisonSymbol[op.op]+" "+op.values[1]+" → "+fmt(op.result);

function rememberStep(f,old){
  const ops=f.operations||[];
  const reads=(f.reads||[]).filter(r=>r[4] && r[3]==="read" && Number.isInteger(r[6]) && r[5]!==null);
  f.probes=[...(old?.probes||[]),...reads.map(r=>r[6])].slice(-4);
  f.priorTest=old?.inputTest;f.priorList=old?.listAction;
  f.inputTest=ops.findLast(op=>op.kind==="compare" && op.indices.some(Number.isInteger))??old?.inputTest;
  if(lesson.id===739){
    f.listAction=ops.findLast(op=>op.kind==="pop" || op.kind==="append")??old?.listAction;
    return;
  }
  f.boundNames=ops.findLast(op=>op.kind==="compare" && op.names.length===2)?.names??old?.boundNames??[];
  f.boundChange=f.boundNames.filter(name=>Number.isFinite(old?.vars?.[name]) && Number.isFinite(f.vars[name]) && old.vars[name]!==f.vars[name])
    .map(name=>({name,before:old.vars[name],after:f.vars[name]}));
  if(f.boundChange.length)f.boundLine=old.line;
}

function operationWitness(problem,out,input,target,history){
  const witness={text:out.feedback,read:null};
  const day=out.mismatch;
  if(problem===739 && (day<0 || out.outputId==null || out.nonInteger===day))return witness;
  for(let i=history.length-1;i>=0;i--){
    const events=history[i].operations||[];
    for(let j=events.length-1;j>=0;j--){
      const op=events[j];
      if(problem===35){
        if(op.kind!=="compare" || !op.indices.some((index,p)=>index===Math.min(out.expected,input.length-1) && op.values[p]===input[index] && op.values[1-p]===target))continue;
      }else{
        if(op.id!==out.outputId)continue;
        const write=op.kind==="write" && op.index===day, append=op.kind==="append" && op.size-1===day;
        if(!write && !append)continue;
        if((write?op.after:op.value)!==out.outputValues[day])return witness;
      }
      witness.read={i,op};
      witness.action="Revisit "+(op.kind==="compare"?"comparison":op.kind)+" on line "+op.line;
      return witness;
    }
  }
  return witness;
}

function prepareStep(m,f){
  m.stepView=true;
  m.probes=f.probes||[];
  m.changes=f.boundChange||[];
  m.bounds=(f.boundNames||[]).filter(n=>Number.isFinite(f.vars?.[n])).map(name=>[name,f.vars[name]]);
  const change=f.boundChange?.[0];
  m.activity=m.answer?null:f.review?.op??f.operations?.at(-1)??(change?{kind:"change",line:f.boundLine,...change}:null);
  m.collection=f.listAction;
  m.inputTest=m.activity?.kind==="compare"?m.activity:f.inputTest;
  if(f.review?.op){
    const ops=f.operations.slice(0,f.operations.indexOf(f.review.op)+1);
    m.inputTest=m.activity.kind==="compare"?m.activity:ops.findLast(op=>op.kind==="compare" && op.indices.some(Number.isInteger))??f.priorTest;
    m.collection=ops.findLast(op=>op.kind==="pop" || op.kind==="append")??f.priorList;
  }
  m.focus=[];
  if(m.answer && f.originalInput){
    const original=f.originalInput,input=emptyFrame(original),a=m.answer;
    m.current=new Map(input.bars);m.n=original.length;
    if(m.problem===35){
      for(const i of [a.expected,a.returnType==="int"?a.actual:null]){
        if(Number.isInteger(i) && i>=0 && i<=m.n)m.focus.push(i===m.n?i-1:i);
      }
    }else if(a.mismatch>=0){
      const i=a.mismatch,got=a.outputValues[i];
      m.focus.push(i,i+a.expected[i]);
      if(a.nonInteger!==i && Number.isInteger(got) && got>0 && i+got<m.n)m.focus.push(i+got);
    }
    for(const i of m.focus)for(const j of [i-1,i,i+1])if(j>=0 && j<m.n)m.current.set(j,original[j]);
    m.bars=[...m.current];m.lastIndex=null;
  }else{
    const op=m.activity;
    if(m.inputTest)m.focus.push(...m.inputTest.indices.filter(Number.isInteger));
    if(m.fault)m.focus.push(m.fault[1]<0?0:m.n-1);
    if(m.lastIndex!==null)m.focus.push(m.lastIndex);
    if(op?.kind==="write" && op.index>=0 && op.index<m.n)m.focus.push(op.index);
  }
  m.focus=[...new Set(m.focus)];
  m.stepDescription=m.answer?m.answer.feedback:[
    m.inputTest?"Line "+m.inputTest.line+" compared "+comparisonText(m.inputTest):"",
    m.bounds.map(([name,value])=>name+" = "+value).join(", "),
    m.collection?"After line "+m.collection.line+", "+m.collection.name+" contains "+m.collection.size+" items":""
  ].filter(Boolean).join(". ");
}

function stepCaption(m){
  const search=m.problem===35, a=m.answer, op=m.activity;
  const title=search?"Search positions":"Daily temperatures";
  let context=search?"Target "+(m.target??"—"):"",label=search?"Input positions":"Input days",value=String(m.n);
  if(a){
    if(search){label="Insertion index";value=a.status==="pass"?"Returned "+a.actual:"Returned "+fmt(a.actual,18)+", expected "+a.expected;}
    else if(a.mismatch>=0){
      const i=a.mismatch;label="Day "+i+" wait";value="Returned "+fmt(a.outputValues[i],16)+", expected "+a.expected[i];
    }else{label="Returned waits";value=fmt(a.actual,45);}
  }else if(op){
    label="Line "+op.line+" "+({compare:"comparison",change:"change",write:"write",pop:"pop",append:"append"})[op.kind];
    if(op.kind==="compare")value=comparisonText(op);
    if(op.kind==="change")value=op.name+" "+op.before+" → "+op.after;
    if(op.kind==="write")value=op.name+"["+op.index+"] "+fmt(op.before,12)+" → "+fmt(op.after,12);
    if(op.kind==="append" || op.kind==="pop"){
      const label=runtime==="cpp"?(op.kind==="append"?"  + ":"  − "):(op.kind==="append"?".append(":".pop → ");
      value=op.name+label+fmt(op.value,20)+(runtime==="python" && op.kind==="append"?")":"");
    }
  }else if(m.reads.length){
    const r=m.reads.at(-1);label="Last input read";value=r[0]+"["+r[1]+"] = "+fmt(r[5],22);
  }
  return {title,context,label,value};
}

function drawStepScene(now){
  const m=model,w=stage.clientWidth,h=stage.clientHeight;
  if(!w || !h)return;
  stage.setAttribute("viewBox","0 0 "+w+" "+h);
  const g=document.createDocumentFragment(),a=m.answer,op=m.activity, search=m.problem===35;
  const head=(label,y)=>textAt(g,"aa-lane-label",14,y,shortLabel(label,w-28,14),"start");
  const positions=[...m.current.keys()].sort((a,b)=>a-b);
  const minCell=Math.max(45,...m.bars.map(([,v])=>Math.min(95,labelWidth(fmt(v,12)+(search?"":"°"),21)+13)));
  const cap=Math.max(2,Math.min(10,Math.floor((w-28)/minCell)));
  let slots=positions;
  if(positions.length>cap){
    const chosen=new Set(m.focus.filter(i=>m.current.has(i)).slice(0,cap));
    const center=chosen.values().next().value??0;
    for(const i of positions.slice().sort((a,b)=>Math.abs(a-center)-Math.abs(b-center))){
      if(chosen.size===cap)break;
      chosen.add(i);
    }
    slots=[...chosen].sort((a,b)=>a-b);
  }
  const step=Math.min((w-28)/Math.max(1,slots.length),75),left=(w-slots.length*step)/2;
  const cx=i=>left+(slots.indexOf(i)+.5)*step,box=Math.min(65,step-4),top=41,cellH=39;
  head(search?"Array index":"Day",20);
  if(slots.length<m.n)textAt(g,"aa-index",w-14,20,slots.length+" of "+m.n,"end");
  const judgements=a && !search && a.mismatch>=0?[a.mismatch,a.mismatch+a.expected[a.mismatch]]:[];
  const test=m.inputTest;
  const tested=test?.indices.filter((i,k)=>Number.isInteger(i) && m.current.get(i)===test.values[k])??[];
  const marked=a?judgements:tested.length?tested:m.reads.filter(r=>m.current.get(r[6])===r[5]).map(r=>r[6]);
  for(const i of slots){
    const value=fmt(m.current.get(i),30), group=element(g,"g",{"data-probe-index":i,"data-detail":m.name+"["+i+"] = "+value});
    textAt(group,"aa-index",cx(i),top-4,i);
    element(group,"rect",{class:"aa-slot"+(marked.includes(i)?" aa-slot-read":""),x:cx(i)-box/2,y:top+4,width:box,height:cellH,rx:4});
    textAt(group,"aa-cell-value",cx(i),top+30,shortLabel(value+(search?"":"°"),box-5,21));
    element(group,"title",{},m.name+"["+i+"] = "+value);
  }

  const base=h*.50, lower=h*.77;
  const centerText=(label,y,cls="aa-read-equation")=>textAt(g,cls,w/2,y,shortLabel(label,w-30,cls==="aa-read-equation"?22:14));
  const note=(label,y)=>textAt(g,"aa-index",14,y,shortLabel(label,w-28,13),"start");
  if(a && search){
    const gap=(i,tag,y)=>{
      const row=element(g,"g",{"data-gap":tag,"data-index":i});
      textAt(row,"aa-lane-label",14,y+18,(tag==="returned"?"Returned":"Expected")+"   "+fmt(i,18),"start");
      if(!Number.isInteger(i) || i<0 || i>m.n || (tag==="returned" && a.returnType!=="int"))return;
      const at=i===m.n?slots.indexOf(i-1):slots.indexOf(i);
      if(at<0)return;
      const x=left+(i===m.n?at+1:at)*step, color=tag==="expected"?"aa-trade":"aa-flow aa-flow-change";
      line(row,color,x,top+cellH+8,x,y);
      line(row,color,14,y,x,y);
      element(row,"circle",{class:tag==="expected"?"aa-read-dot":"aa-write-dot",cx:x,cy:top+cellH+8,r:3});
    };
    gap(a.actual,"returned",base+5);gap(a.expected,"expected",lower+1);
  }else if(a && !search){
    if(a.mismatch>=0){
      const i=a.mismatch,next=i+a.expected[i],got=a.outputValues[i];
      const comparisonRow=(title,desc,day,yy,y,cls)=>{
        const row=element(g,"g",{"data-wait":title});
        textAt(row,"aa-lane-label",14,y,title,"start");
        textAt(row,"aa-map-value",14,y+22,shortLabel(desc,w-28,18),"start");
        if(slots.includes(i) && slots.includes(day) && day!==i){
          const x1=cx(i),x2=cx(day),edge=top+cellH+5;
          element(row,"path",{class:cls,d:"M "+x1+" "+edge+" V "+yy+" H "+x2+" V "+(edge+3)});
          element(row,"circle",{class:title==="Returned"?"aa-write-dot":"aa-read-dot",cx:x2,cy:edge+3,r:3});
        }
      };
      const dest=Number.isInteger(got) && a.nonInteger!==i && got>0 && i+got<m.n?i+got:null;
      const written=dest!==null?"Day "+i+" → day "+dest+" ("+m.current.get(dest)+"°)":"Wait "+fmt(got,22);
      comparisonRow("Returned",written,dest,top+cellH+16,base+20,"aa-flow aa-flow-change");
      comparisonRow("First warmer",next===i?"No later warmer day":"Day "+i+" → day "+next+" ("+m.current.get(next)+"°)",next,top+cellH+30,lower+12,"aa-trade");
    }else{
      head(a.status==="pass"?"Wait by day":"Returned waits",base+9);
      if(a.status==="pass"){
        for(const i of slots)textAt(g,"aa-cell-value",cx(i),lower,shortLabel(a.outputValues[i],box-5,20));
      }else centerText(a.feedback,lower,"aa-relation");
    }
  }else if(search){
    const bounds=m.bounds;
    head(bounds.length?"Loop variables":"Input probes",base+9);
    if(bounds.length){
      const part=(w-28)/bounds.length, axis=base+29, scale=v=>18+(w-36)*v/m.n;
      const scaled=m.n>0 && bounds.every(([,v])=>Number.isInteger(v) && v>=0 && v<=m.n);
      if(scaled){
        line(g,"aa-ground",18,axis,w-18,axis);
        textAt(g,"aa-index",w-14,base+9,"0 – "+m.n,"end");
      }
      bounds.forEach(([name,value],k)=>{
        const change=m.changes.find(c=>c.name===name);
        const caption=name+"  "+(change?change.before+" → ":"")+value;
        const labelX=14+(k+.5)*part;
        if(scaled){
          const at=scale(value),t=clamp((now-started)/240,0,1);
          const x=change && change.before>=0 && change.before<=m.n?mix(scale(change.before),at,t):at;
          line(g,"aa-day-guide",x,axis+3,labelX,axis+11);
          element(g,"circle",{class:"aa-read-dot",cx:x,cy:axis,r:3.8,"data-loop-position":name,"data-value":value});
        }
        textAt(g,"aa-cell-value",labelX,scaled?axis+32:base+43,shortLabel(caption,part-4,22));
      });
      if(scaled && m.changes.length && now-started<240)animation=requestAnimationFrame(draw);
      note(m.probes.length?"Recent probes   "+m.probes.map(i=>"["+i+"]").join(" → "):"Before first probe",h-16);
    }else{
      centerText(m.probes.length?m.probes.map(i=>"["+i+"]").join(" → "):"—",lower);
    }
  }else if(op?.kind==="write"){
    head("Write to "+op.name+"["+op.index+"]",base+8);
    const row=element(g,"g",{"data-op-kind":"write"});
    textAt(row,"aa-cell-value",w*.27,lower+6,shortLabel(fmt(op.before,25),w*.33,22));
    textAt(row,"aa-index",w*.5,lower+4,"→");
    textAt(row,"aa-cell-value",w*.72,lower+6,shortLabel(fmt(op.after,25),w*.33,22));
    note("Before",h-17);textAt(g,"aa-index",w-14,h-17,"After","end");
  }else if(m.collection){
    const list=op && ["append","pop"].includes(op.kind)?op:m.collection;
    const current=op===list,title=current?"List   "+list.name:list.name+" after line "+list.line;
    head(title,base+7);
    const row=element(g,"g",{"data-op-kind":list.kind,"data-stack-lane":list.name});
    const limit=current?(w-58)/2:w-28;
    const listText=(tail,size,x)=>{
      const items=tail.map(v=>fmt(v,10));
      const excerpt=skip=>"["+(size>items.length-skip?"…, ":"")+items.slice(skip).join(", ")+"]";
      let from=0;
      while(from+1<items.length && labelWidth(excerpt(from),22)>limit)from++;
      const label=excerpt(from),group=element(row,"g",{"data-detail":list.name+"   "+excerpt(0)});
      textAt(group,"aa-cell-value",x,lower+3,shortLabel(label,limit,22));
      if(size>items.length-from)textAt(group,"aa-index",x,lower+23,size+" items");
    };
    if(current){
      listText(list.before,list.beforeSize,w*.25);listText(list.after,list.size,w*.75);
      textAt(row,"aa-index",w*.5,lower+2,"→");
      const t=clamp((now-started)/260,0,1);
      if(t<1){element(row,"circle",{class:"aa-write-dot",cx:mix(w*.43,w*.57,t),cy:lower+11,r:2.5});animation=requestAnimationFrame(draw);}
    }else listText(list.after,list.size,w*.5);
    if(m.inputTest)note("Line "+m.inputTest.line+"   "+comparisonText(m.inputTest),h-14);
  }else{
    head(m.inputTest?"Comparison on line "+m.inputTest.line:"Input reads",base+7);
    centerText(m.inputTest?comparisonText(m.inputTest):m.probes.length?m.probes.map(i=>"["+i+"]").join(" → "):"—",lower);
  }
  ink.replaceChildren(g);
}
