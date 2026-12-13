function arrayScene(frame){
  const names=frame.inputNames||[], value=frame.vars?.[pickVariable], sample=frame.sequences?.[pickVariable];
  const local=pickVariable && !names.includes(pickVariable) && Array.isArray(value);
  const bars=local?(sample?.bars??value.map((v,i)=>[i,v])):frame.bars||[];
  const n=local?(sample?.n??value.length):frame.n;
  const current=new Map(bars), before=frame.beforeArray??{bars,n,line:0}, previous=new Map(before.bars);
  const maps=frame.maps||{},mapName=Object.hasOwn(maps,pickVariable)?pickVariable:
    frame.lookup?.name??Object.keys(maps)[0];
  const table=maps[mapName],priorTable=frame.priorMaps?.[mapName],mapChanges=new Map();
  if(table && priorTable){
    const earlier=new Map(priorTable.entries);
    for(const [key,v] of table.entries){
      if(earlier.has(key)?JSON.stringify(v)!==JSON.stringify(earlier.get(key)):earlier.size===priorTable.size)
        mapChanges.set(key,v);
    }
  }
  const inputs=(frame.reads||[]).filter(r=>r[4] && Number.isInteger(r[1]));
  const at=r=>r[6]??(r[1]<0?n+r[1]:r[1]);
  const writes=new Set(inputs.filter(r=>r[3]==="write" && current.has(at(r))).map(at));
  const reads=inputs.filter(r=>r[3]==="read" && r.length>5 && r[5]!==null);
  const last=(frame.pair||[]).findLast(r=>r[4] && r.length>5 && r[5]!==null),lastIndex=last?at(last):null;
  const changed=bars.filter(([i,v])=>previous.has(i) && JSON.stringify(previous.get(i))!==JSON.stringify(v)).map(([i])=>i);
  const fault=["error","exception"].includes(frame.kind)?inputs.find(r=>at(r)<0 || at(r)>=n):null;
  const detached=frame.rebound && !local?frame.rebound:null;
  const localSample=frame.sequences?.[detached],detachedValues=detached?
    new Map(localSample?.bars??frame.vars[detached].map((v,i)=>[i,v])):null;
  return {array:true,detached,detachedValues,detachedSize:localSample?.n??frame.vars?.[detached]?.length,problem:lesson.id,name:local?pickVariable:lesson.argument,local,n,bars,current,before,previous,
    mapName,table,mapChanges,lookup:frame.lookup,reads,lastIndex,lastValue:last?.[5],
    writes,changed,fault,target:frame.target,pointers:frame.pointers||{},answer:frame.answer};
}

function arrayCaption(m){
  const two=m.problem===1, answer=m.answer, lookup=m.lookup;
  let title=two?"Target "+(m.target??"—"):"Input memory", context="",label="",value="—";
  if(m.batchView){
    ({title,context,label,value}=batchCaption(m));
  }else if(m.local){
    title=m.name;context="Local array";label="Length";value=String(m.n);
  }else if(m.stepView){
    ({title,context,label,value}=stepCaption(m));
  }else if(m.problem===121){
    const d=m.difference;
    title=answer?"Best on input":"Daily prices";
    if(d){
      context=d.buy[0]===d.sell[0]?"Same day":d.buy[0]<d.sell[0]?"Buy then sell":"Sell before buy";
      label=answer?"Maximum profit":"Line "+d.line+" difference";
      value=d.sell[1]+" − "+d.buy[1]+" = "+d.profit;
    }else if(answer){label="Maximum profit";value=String(answer.expected);}
    else if(m.subtraction){
      const s=m.subtraction;
      label="Line "+s.line+" subtraction";value=s.left+" − "+s.right+" = "+s.result;
    }
    else if(m.lastIndex!==null){label="Last price read";value="prices["+m.lastIndex+"] = "+fmt(m.lastValue);}
    else {label="Trading days";value=String(m.n);}
  }else if(two){
    context=m.lastIndex!==null?"Read index "+m.lastIndex:"";
    if(answer){label="Returned indices";value=fmt(answer.actual,50);}
    else if(lookup){label="Dictionary lookup";value=fmt(lookup.key,20)+(lookup.found?" found in ":" absent from ")+lookup.name;}
    else if(m.mapChanges.size){
      const [key,v]=m.mapChanges.entries().next().value;
      label="Dictionary change";value=m.mapName+"["+fmt(key,20)+"] = "+fmt(v,25);
    }
    else if(m.reads.length===2 && m.reads.every(r=>Number.isFinite(r[5]))){
      label="Sum of the two reads";value=m.reads[0][5]+" + "+m.reads[1][5]+" = "+(m.reads[0][5]+m.reads[1][5]);
    }else if(Number.isFinite(m.lastValue)){
      label="Complement for "+m.lastValue;value=m.target+" − "+m.lastValue+" = "+(m.target-m.lastValue);
    }else {label="Indices needed";value="2 distinct indices";}
  }else{
    context=m.changed.length?m.changed.length+(m.changed.length===1?" value changed":" values changed"):"";
    if(answer){label="In-place result";value=fmt(answer.finalValues,54);}
    else if(m.detached){label="Local name reassigned";value=m.detached+" is a different list";}
    else if(m.changed.length){label="Changed slots";value=m.changed.slice(0,2).map(i=>"["+i+"] "+fmt(m.previous.get(i),8)+" → "+fmt(m.current.get(i),8)).join(", ");}
    else if(m.writes.size){label="Written indices";value=[...m.writes].join(", ");}
    else if(m.reads.length){label="Last input read";const r=m.reads.at(-1);value="nums["+r[1]+"] = "+fmt(r[5]);}
    else {label="Array length";value=String(m.n);}
  }
  if(m.fault){label="Array access";value="Index "+m.fault[1]+" outside the array";}
  get("plot-title").textContent=title;get("plot-title").title=title;get("plot-label").textContent=context;
  get("measure-label").textContent=label;get("equation").textContent=value;
  get("measure").classList.add("aa-array-caption");
  get("equation").title=value;get("width-formula").hidden=true;
  get("scene-note").textContent="";
  const graph=m.structure?.graph;
  const current=graph?graph.nodes.slice(0,10).map(([id,v,a,b])=>{
    const dest=x=>x==null?"None":"#"+x;
    return "#"+id+" = "+fmt(v,16)+(graph.tree?", left "+dest(a)+", right "+dest(b):", next "+dest(a)+(b!=null?", random "+dest(b):""));
  }).join(". "):m.bars.length<=10 && m.bars.length===m.n && (!m.structure || m.n)?m.name+" "+fmt(m.bars.map(r=>r[1]),120):"";
  const trade=m.difference?"Buy price "+m.difference.buy[1]+" at index "+m.difference.buy[0]+", sell price "+m.difference.sell[1]+" at index "+m.difference.sell[0]:"";
  stage.setAttribute("aria-label",[title,context,label+" "+value,trade,current,m.stepDescription,m.table&&!m.local?
    m.mapName+" dictionary, "+m.table.size+" entries, "+m.table.entries.map(([k,v])=>fmt(k)+" maps to "+fmt(v)).join(", "):""].filter(Boolean).join(". "));
}

function arraySlots(m,width){
  const source=new Set([...m.current.keys(),...(m.local||m.problem===1?[]:(m.detachedValues??m.previous).keys())]);
  const positions=[...source].sort((a,b)=>a-b);
  const longest=Math.max(43,...m.bars.map(([,v])=>Math.min(119,labelWidth(fmt(v,16),20)+21)));
  const limit=Math.max(2,Math.min(10,Math.floor((width-22)/longest)));
  if(positions.length<=limit)return positions;
  const priority=[...(m.answer?.indexPair?m.answer.actual:[]),...m.changed,...m.writes,m.lastIndex,...Object.values(m.pointers)];
  const selected=new Set(priority.filter(i=>source.has(i)).slice(0,limit));
  const focus=selected.values().next().value??0;
  for(const i of positions.sort((a,b)=>Math.abs(a-focus)-Math.abs(b-focus))){
    if(selected.size>=limit)break;
    selected.add(i);
  }
  return [...selected].sort((a,b)=>a-b);
}

function shortLabel(value,space,size=18){
  const text=String(value);
  if(labelWidth(text,size)<=space)return text;
  let end=Math.min(text.length,Math.ceil(space/5));
  while(end>0 && labelWidth(text.slice(0,end)+"…",size)>space)end--;
  return text.slice(0,end)+"…";
}

function drawArray(now){
  const m=model,w=stage.clientWidth,h=stage.clientHeight;
  if(!w||!h)return;
  stage.setAttribute("viewBox","0 0 "+w+" "+h);
  const g=document.createDocumentFragment(), slots=arraySlots(m,w);
  const count=Math.max(1,slots.length),slot=Math.min((w-28)/count,83),left=(w-slot*count)/2;
  const x=i=>left+(slots.indexOf(i)+.5)*slot,box=Math.min(66,slot-5);
  const yTop=h*.23,yBottom=h*.73,cellH=40;
  const progress=clamp((now-started)/340,0,1),motion=progress<1 && !m.local && !m.detached && !m.answer;
  let moving=false;
  function tracerDot(a,top,b,bottom,cls){
    if(!motion)return;
    const t=progress,u=1-t,mid=(top+bottom)/2;
    const cx=(u*u*u+3*u*u*t)*a+(3*u*t*t+t*t*t)*b;
    const cy=u*u*u*top+3*u*t*mid+t*t*t*bottom;
    element(g,"circle",{class:cls,cx,cy,r:3.6,"aria-hidden":true});moving=true;
  }
  const captured=m.answer?.indexPair?m.answer.actual:[];
  const heading=(text,y)=>textAt(g,"aa-lane-label",14,y,text,"start");
  const rangeNote=(n,y)=>{
    if(slots.length<n)textAt(g,"aa-index",w-14,y,slots.length+" of "+n,"end");
  };
  function cell(i,values,y,style,indexBelow=true){
    const v=values.get(i),str=values.has(i)?fmt(v,40):"…";
    const item=element(g,"g",{"data-array-slot":i,"data-detail":m.name+"["+i+"] = "+str});
    element(item,"rect",{class:"aa-slot "+style,x:x(i)-box/2,y:y-cellH/2,width:box,height:cellH,rx:6});
    textAt(item,"aa-cell-value",x(i),y+7,shortLabel(str,box-6,20));
    if(indexBelow)textAt(item,"aa-index",x(i),y+cellH/2+16,i);
    element(item,"title",{},m.name+"["+i+"] = "+str);
  }
  function route(i,j,top,bottom,style){
    const a=x(i),b=x(j),mid=(top+bottom)/2;
    return element(g,"path",{class:"aa-flow "+style,d:"M "+a+" "+top+" C "+a+" "+mid+", "+b+" "+mid+", "+b+" "+bottom});
  }
  if(m.local){
    heading("Local values",yTop-10);rangeNote(m.n,yTop-10);
    for(const i of slots)cell(i,m.current,h/2,"");
  }else if(m.problem===283){
    heading(m.detached?"Input in memory":m.before.line?"Before line "+m.before.line:"Starting array",yTop-29);
    rangeNote(Math.max(m.n,m.detached?m.detachedSize:m.before.n),yTop-29);
    const exchanged=m.changed.length===2 && m.writes.has(m.changed[0]) && m.writes.has(m.changed[1]) &&
      m.changed.every((i,k)=>m.previous.get(i)===m.current.get(m.changed[1-k]));
    for(const i of slots){
      if(m.detached||!m.previous.has(i)||!m.current.has(i))continue;
      const j=exchanged&&m.changed.includes(i)?m.changed.find(k=>k!==i):i;
      if(!slots.includes(j))continue;
      const top=yTop+cellH/2+21,bottom=yBottom-cellH/2-3;
      route(i,j,top,bottom,m.changed.includes(i)?"aa-flow-change":"aa-flow-still");
      if(exchanged && m.changed.includes(i))tracerDot(x(i),top,x(j),bottom,"aa-write-dot");
    }
    const reads=new Set(m.reads.map(r=>r[6]??(r[1]<0?m.n+r[1]:r[1])));
    for(const i of slots){
      cell(i,m.detached?m.current:m.previous,yTop,!m.detached && (m.changed.includes(i)||reads.has(i))?"aa-slot-read":"");
      cell(i,m.detachedValues??m.current,yBottom,m.changed.includes(i)?"aa-slot-change":m.writes.has(i)?"aa-slot-write":"");
      if(!m.detached){
        const labels=Object.entries(m.pointers).filter(([,index])=>(index<0?m.n+index:index)===i).map(([name])=>name);
        if(labels.length){
          const pointer=textAt(g,"aa-pointer-label",x(i),yBottom+cellH/2+32,shortLabel(labels.join(", "),slot-2,13));
          element(pointer,"title",{},labels.join(", "));
        }
      }
    }
    const after=m.detached?"Local "+m.detached:m.before.line?"After line "+m.before.line:"In memory";
    const ly=yBottom-cellH/2-8,label=shortLabel(after,w*.7,14);
    element(g,"rect",{class:"aa-label-paper",x:9,y:ly-13,width:labelWidth(label,14)+10,height:16,rx:2});
    heading(label,ly);
  }else{
    heading("nums",yTop-29);rangeNote(m.n,yTop-29);
    for(const i of slots){
      const style=captured.includes(i)?(m.answer.status==="wrong"?"aa-slot-change":"aa-slot-read"):
        i===m.lastIndex?"aa-slot-read":"";
      cell(i,m.current,yTop,style);
    }
    if(m.table){
      const map=m.table, maxEntries=Math.max(1,Math.floor((w-65)/62)),entries=map.entries.slice(0,maxEntries);
      const found=m.lookup?.found && m.lookup.name===m.mapName;
      if(found && !entries.some(([k])=>k===m.lookup.key)){
        const entry=map.entries.find(([k])=>k===m.lookup.key);
        if(entry && entries.length)entries[entries.length-1]=entry;
      }
      const rowY=h*.72, rowWidth=Math.min(80,(w-70)/Math.max(1,entries.length)), mapLeft=56;
      const entryX=i=>mapLeft+rowWidth*(i+.5);
      const match=found?entries.findIndex(([key])=>key===m.lookup.key):-1;
      if(match>=0 && slots.includes(m.lastIndex) && Number.isFinite(m.lastValue) && m.lookup.key===m.target-m.lastValue){
        const start=x(m.lastIndex),end=entryX(match),top=yTop+41,bottom=rowY-20,bend=(top+bottom)/2;
        element(g,"path",{class:"aa-lookup-path",d:"M "+start+" "+top+" C "+start+" "+bend+", "+end+" "+bend+", "+end+" "+bottom});
        tracerDot(start,top,end,bottom,"aa-read-dot");
        const relation=m.target+" − "+m.lastValue+" = "+m.lookup.key;
        const rw=labelWidth(relation,14)+14,rx=clamp((start+end)/2,rw/2+4,w-rw/2-4),ry=(top+bottom)/2-3;
        if(rw<w*.72){
          element(g,"rect",{class:"aa-label-paper",x:rx-rw/2,y:ry-11,width:rw,height:19,rx:4});
          textAt(g,"aa-relation",rx,ry+4,relation);
        }
      }
      heading(shortLabel("Dictionary  "+m.mapName,w*.57,14),rowY-30);
      textAt(g,"aa-index",w-14,rowY-30,(entries.length<map.size?entries.length+" of ":"")+map.size+(map.size===1?" entry":" entries"),"end");
      for(const [i,[key,v]] of entries.entries()){
        const cx=entryX(i),cw=rowWidth-5;
        const group=element(g,"g",{"data-detail":m.mapName+"["+fmt(key)+"] = "+fmt(v)});
        element(group,"rect",{class:"aa-slot "+(i===match?"aa-slot-read":m.mapChanges.has(key)?"aa-slot-change":""),x:cx-cw/2,y:rowY-16,width:cw,height:55,rx:6});
        line(group,"aa-map-rule",cx-cw/2+6,rowY+11,cx+cw/2-6,rowY+11);
        textAt(group,"aa-map-value",cx,rowY+4,shortLabel(fmt(key),cw-8));
        textAt(group,"aa-map-value",cx,rowY+31,shortLabel(fmt(v),cw-8));
      }
      if(entries.length){
        textAt(g,"aa-index",14,rowY+3,"Key","start");textAt(g,"aa-index",14,rowY+29,"Value","start");
      }else textAt(g,"aa-index",14,rowY+9,map.size?"No scalar keys in this sample":"Empty dictionary","start");
    }else if(m.reads.length>=2){
      const [a,b]=m.reads.slice(-2);
      heading("Last two reads",yBottom-20);
      const pair=[a,b].every(r=>Number.isFinite(r[5]))?fmt(a[5])+" + "+fmt(b[5]):fmt(a[5])+", "+fmt(b[5]);
      textAt(g,"aa-read-equation",w/2,yBottom+17,shortLabel(pair,w-35,24));
    }
  }
  ink.replaceChildren(g);
  if(moving)animation=requestAnimationFrame(draw);
}
