// Additional lessons share the source debugger and use their own data structures.
function gradeStructure(out){
  const status=out.accepted?"pass":"wrong";
  const at=out.mismatch>=0?(own(raw,"ops")?"Operation "+out.mismatch+" ("+raw.ops[out.mismatch]+")":"Index "+out.mismatch):"Result";
  const feedback=out.issue || (out.accepted?"Matches this input.":at+" gave "+fmt(out.shown,70)+". Expected "+fmt(out.wanted,70)+".");
  return {...out,status,feedback};
}

function structureChanges(f,old){
  if(!old || old.kind!=="before")return;
  const specific=[];
  const change=(name,before,after,where)=>{
    if(JSON.stringify(before)!==JSON.stringify(after)){
      specific.push({kind:"variable",name,before,after,line:old.line,was:true,is:true,...where});
    }
  };
  if(f.graph && old.graph){
    const prior=new Map(old.graph.nodes.map(node=>[node[0],node]));
    const fields=f.graph.tree?["val","left","right"]:["val","next","random"];
    const ref=(graph,id)=>id==null?null:{node:id,value:graph.nodes.find(n=>n[0]===id)?.[1]??"…"};
    for(const node of f.graph.nodes){
      const id=node[0],before=prior.get(id);
      if(!before)continue;
      const alias=Object.keys(old.graph.names).find(k=>old.graph.names[k]===id && [".","->"].some(op=>lines[old.line-1]?.includes(k+op)));
      for(let j=1;j<=3;j++){
        if(before[j]===node[j])continue;
        const name=(alias??("#"+id))+"."+fields[j-1];
        change(name,j===1?before[j]:ref(old.graph,before[j]),j===1?node[j]:ref(f.graph,node[j]),{node:id,field:j});
      }
    }
  }
  if(f.grid && old.grid){
    const prior=new Map(old.grid.values.map(([r,c,v])=>[r+","+c,v]));
    const label=old.inputNames?.[0]??lesson.params[0];
    for(const [r,c,value] of f.grid.values){
      if(prior.has(r+","+c))change(label+"["+r+"]["+c+"]",prior.get(r+","+c),value,{cell:[r,c]});
    }
    if(specific.length)f.changes=f.changes.filter(op=>!f.inputNames.includes(op.name));
  }
  if(specific.length)f.changes=[...specific,...f.changes];
  if(f.changes.length>1){
    const source=lines[old.line-1]?.trim()??"";
    const target=source.match(/^([\p{L}_][\p{L}\p{N}_.]*)\s*(?:[+\-*/%]?=)(?!=)/u)?.[1];
    const main=f.changes.findIndex(c=>c.name===target);
    if(main>0)f.changes.unshift(...f.changes.splice(main,1));
  }
}

function structureWitness(out,history){
  const at=out.mismatch;
  if(at>=0 && raw.ops){
    const index=history.findLastIndex(f=>f.methodCall===at && f.fn===raw.ops[at] && f.kind==="end");
    if(index>=0)return {read:{i:index,op:history[index].operations?.findLast(op=>op.kind==="return")},action:"Revisit "+raw.ops[at]+" at call "+at};
  }
  if(lesson.contract==="inplace" && at>=0){
    const i=history.findLastIndex(f=>f.changes.some(op=>op.cell?.[0]===at));
    if(i>=0){
      const op=history[i].changes.find(op=>op.cell?.[0]===at);
      return {read:{i,op},action:"Revisit row "+at+" on line "+op.line};
    }
  }
  const i=history.findLastIndex(f=>f.kind==="end" && f.fn===out.entry);
  if(i>=0 && !["number","boolean"].includes(typeof out.actual)){
    const op=history[i].operations?.findLast(op=>op.kind==="return" && op.owner===out.entry);
    if(op && !Array.isArray(out.actual))return {read:{i,op},action:"Revisit return on line "+op.line};
  }
  return null;
}

function structureCheck(f,rule){
  if(!rule || !batchRef || f.afterLine!==rule.line || ["error","exception"].includes(f.kind))return null;
  let name=rule.variable,actual=f.vars[name],index=null,expected=batchRef.value,label="Final answer";
  if(rule.series==="link"){
    const id=f.graph?.names[name],node=f.graph?.nodes.find(row=>row[0]===id);
    if(!node || id>=f.graph.initial)return null;
    name+=".next";actual=node[2];expected=id===0?null:id-1;label="Previous node index";index=id;
  }else{
    if(!own(f.vars,name))return null;
    if(rule.series==="literal"){
      try{expected=JSON.parse(rule.index);}catch{return null;}
      label="Expected value";
    }else if(rule.series==="size"){
      expected=batchRef.value.length;label="Result length";
      if(f.sizes?.[name]!=null)actual=f.sizes[name];
    }else if(rule.series!=="answer"){
      const series=batchRef.series[rule.series];
      index=/^\d+$/.test(rule.index)?Number(rule.index):f.vars[rule.index];
      if(!Number.isSafeInteger(index) || index<0 || !series || index>=series.values.length)return null;
      expected=series.values[index];label=series.label;
      // An unreachable subproblem can use any sentinel in a learner's DP table.
      if(rule.series==="cost" && expected===null)return null;
      if(Array.isArray(actual)){
        const sample=f.inputNames?.includes(name)?f.bars:f.sequences?.[name]?.bars;
        const cell=sample?.find(([i])=>i===index);
        actual=cell?cell[1]:actual[index];
        if(actual===undefined || actual==="…")return null;
        name+="["+index+"]";
      }
    }
  }
  if(actual===undefined || JSON.stringify(actual).includes('"…"'))return null;
  return {name,actual,expected,label,line:rule.line,series:rule.series,index,ok:JSON.stringify(actual)===JSON.stringify(expected)};
}

function prepareStructure(m,f){
  m.structure=f;
  const raw=f.originalInput??{};
  m.caption=f.graph?(f.graph.tree?"Binary tree":"Linked nodes"):f.grid?"Grid":raw.ops?"Operations":lesson.id===207?"Prerequisites":"Input";
  m.tableView=pickVariable && f.maps?.[pickVariable];
  if(raw.ops && f.methodCall!=null)m.caption=raw.ops[f.methodCall]+"("+raw.args[f.methodCall].map(v=>fmt(v,12)).join(", ")+")";
  if([3,76,239,438].includes(lesson.id))m.caption="Sliding window";
  if([22,39,46,51,78,131].includes(lesson.id))m.caption="Search path";
  if([62,70,72,118,139,279,322,1143].includes(lesson.id))m.caption="Subproblems";
  if(lesson.id===56)m.caption="Intervals";
  if(lesson.id===84)m.caption="Histogram";
  if(f.graph?.tree && f.depth>1 && f.fn)m.caption="Binary tree   "+f.fn;
  if(m.local || m.tableView)m.caption=pickVariable;
  if(lesson.id===20 && typeof raw.s==="string" && !m.local && !m.tableView)prepareBrackets(m,f);
  if(!f.graph && !f.grid && !raw.ops && !m.local && !m.tableView && !m.brackets){
    m.valuePath=observedScalars(f);
  }
  if(lesson.id===70 && checkRule?.series==="ways"){
    m.stepVariable=checkRule.variable;
    m.steps=new Map();
    for(let i=0;i<=pos;i++){
      const c=frames[i]?.check;
      if(c?.series==="ways")m.steps.set(c.index,c.actual);
    }
  }
}


function drawStructure(m,w,h,now){
  stage.setAttribute("viewBox","0 0 "+w+" "+h);
  const g=document.createDocumentFragment(),a=m.answer,f=m.structure;
  const y=h-82;
  if(!f.originalInput){ink.replaceChildren(g);return;}
  if(m.brackets)return drawBrackets(g,m,w,h,now);
  if(f.graph && !m.local && !m.tableView)drawNodes(g,m,w,y-9);
  else if(f.grid && !m.local && !m.tableView)drawGrid(g,m,w,y-9);
  else drawSequence(g,m,w,y-9);
  if(!a){drawDelta(m,g,w,h,y,now);return;}
  textAt(g,"aa-lane-label",14,y,a.mismatch>=0?(f.originalInput.ops?"Operation ":"Index ")+a.mismatch:"Result","start");
  for(const [x,label,value] of [[14,"Program",a.shown],[w/2+6,a.accepted?"Accepted":"Expected",a.accepted?a.shown:a.wanted]]){
    textAt(g,"aa-index",x,y+23,label,"start");
    textAt(g,"aa-map-value",x,y+48,shortLabel(fmt(value),w/2-24,18),"start");
  }
  ink.replaceChildren(g);
}


function valueLabel(value){
  if(value && typeof value==="object" && Number.isInteger(value.node))return "#"+value.node;
  if(typeof value==="string")return value===" "?"␣":value;
  return fmt(value,32);
}

function visibleRange(size,count,focus){
  const length=Math.min(size,count),start=clamp((focus??0)-Math.floor(length/2),0,size-length);
  return Array.from({length},(_,k)=>start+k);
}

function linkArrow(g,points,radius,style,curve=0){
  const [[x1,y1],[x2,y2]]=points;
  const group=element(g,"g",{class:"aa-link "+style});
  const distance=Math.hypot(x2-x1,y2-y1);
  let path,angle,ex,ey;
  if(!distance){
    ex=x1+radius*.78;ey=y1-radius*.75;
    path="M "+(x1-radius*.78)+" "+ey+" c -21 -34 44 -34 "+(radius*1.56)+" 0";
    angle=2.04;
  }else{
    const theta=Math.atan2(y2-y1,x2-x1);
    const bend=Math.atan2(2*curve,distance);
    angle=theta-bend;
    const sx=x1+Math.cos(theta+bend)*radius,sy=y1+Math.sin(theta+bend)*radius;
    ex=x2-Math.cos(angle)*(radius+1);ey=y2-Math.sin(angle)*(radius+1);
    const cx=(x1+x2)/2-Math.sin(theta)*curve,cy=(y1+y2)/2+Math.cos(theta)*curve;
    path="M "+sx+" "+sy+" Q "+cx+" "+cy+" "+ex+" "+ey;
  }
  element(group,"path",{d:path,fill:"none"});
  const dx=Math.cos(angle),dy=Math.sin(angle);
  element(group,"path",{class:"aa-arrowhead",d:"M "+ex+" "+ey+" l "+(-6*dx+3*dy)+" "+(-6*dy-3*dx)+" l "+(-6*dy)+" "+(6*dx)+" Z"});
  return group;
}

function treePositions(nodes,w,height){
  const ids=new Set(nodes.map(n=>n[0])),children=new Set(),map=new Map(),levels=[];
  const byId=new Map(nodes.map(n=>[n[0],n]));
  for(const n of nodes)for(const id of n.slice(2))if(ids.has(id))children.add(id);
  const roots=nodes.filter(n=>!children.has(n[0]));
  // Preserve left/right order even for an incomplete tree, and stop on cyclic user links.
  const visit=(id,depth,low,high)=>{
    if(map.has(id)||!ids.has(id))return;
    const mid=(low+high)/2,node=byId.get(id);
    map.set(id,[mid,depth]);(levels[depth]??=[]).push(id);
    visit(node[2],depth+1,low,mid);
    visit(node[3],depth+1,mid,high);
  };
  roots.forEach((node,i)=>visit(node[0],0,i/roots.length,(i+1)/roots.length));
  for(const n of nodes)if(!map.has(n[0]))visit(n[0],levels.length,0,1);
  const spacing=Math.min(54,(height-36)/Math.max(1,levels.length-1));
  for(const level of levels){
    const dense=level.some((id,i)=>i && (map.get(id)[0]-map.get(level[i-1])[0])*(w-48)<34);
    level.forEach((id,i)=>{
      const [x,depth]=map.get(id);
      const x0=dense?(i+.5)/level.length:x;
      map.set(id,[18+x0*(w-36),height/2+(depth-(levels.length-1)/2)*spacing]);
    });
  }
  return map;
}

function drawNodes(g,m,w,height){
  const f=m.structure,graph=f.graph,active=m.activity;
  if(!graph.nodes.length){
    if(m.bars.length)drawSequence(g,m,w,height);
    else textAt(g,"aa-cell-value",w/2,height/2,fmt(null));
    return;
  }
  const tree=graph.tree;
  const focus=active?.node??active?.after?.node??Object.values(graph.names).at(-1)??graph.nodes[0][0];
  let limit=tree?Math.min(15,Math.floor(w/32)*2):Math.max(4,Math.floor((w-14)/50));
  const first=graph.nodes.findIndex(n=>n[0]===focus);
  const subset=()=>visibleRange(graph.nodes.length,limit,Math.max(first,0)).map(i=>graph.nodes[i]);
  let nodes=subset();
  const step=Math.min(92,(w-12)/nodes.length);
  let points,separation;
  do{
    nodes=subset();
    points=tree?treePositions(nodes,w,height):new Map(nodes.map(([id],i)=>[id,[w/2+(i-(nodes.length-1)/2)*step,height/2]]));
    separation=100;
    for(const [id,[x,y]] of points)for(const [other,[u,v]] of points){
      if(id!==other)separation=Math.min(separation,Math.hypot(x-u,y-v));
    }
    limit=nodes.length-1;
  }while(tree && separation<25 && limit>1);
  const radius=Math.max(9,Math.min(tree?16:21,separation*.35));
  for(const [id,,a,b] of nodes){
    for(const [field,target] of [[2,a],[3,b]]){
      if(!points.has(target))continue;
      const changed=active?.node===id && active.field===field;
      const curve=tree?0:field===3?-54:Math.abs(target-id)>1?45:0;
      const edge=linkArrow(g,[points.get(id),points.get(target)],radius+1,
                           changed?"aa-link-change":!tree&&field===3?"aa-link-random":"",curve);
      edge.setAttribute("data-edge",id+"-"+field+"-"+target);
    }
  }
  if(!tree && active?.field===2 && points.has(active.node) && points.has(active.before?.node)){
    linkArrow(g,[points.get(active.node),points.get(active.before.node)],radius+1,"aa-link-old",19);
  }
  for(const [id,v,a,b] of nodes){
    const [x,y]=points.get(id);
    const aliases=Object.keys(graph.names).filter(k=>graph.names[k]===id);
    const changed=active?.node===id || active?.after?.node===id;
    const links=tree?["left","right"]:["next","random"];
    const linked=target=>target==null?fmt(null):"#"+target;
    const desc=["#"+id+" = "+fmt(v),aliases.join(", "),links[0]+" → "+linked(a),tree||b!=null?links[1]+" → "+linked(b):""];
    const mark=element(g,"g",{"data-node":id,"data-detail":desc.filter(Boolean).join("   ")});
    element(mark,"circle",{class:"aa-slot "+(changed?"aa-slot-change":aliases.length?"aa-slot-read":""),cx:x,cy:y,r:radius});
    textAt(mark,"aa-node-value",x,y+5,shortLabel(fmt(v),radius*2-2,14));
    if(!tree){
      textAt(mark,"aa-index",x,y+radius+18,"#"+id);
      if(aliases.length){
        const lead=aliases.find(name=>name===active?.name || active?.name?.startsWith(name+"."))??aliases[0];
        textAt(mark,changed?"aa-pointer-label":"aa-relation",x,18,shortLabel(lead,step-2,14));
        if(aliases.length>1 && height>150){
          textAt(mark,"aa-index",x,height-12,shortLabel(aliases.filter(k=>k!==lead).join(", "),step-3,13));
        }
      }
    }
  }
}

function drawGrid(g,m,w,height){
  const {values,rows,cols,hits}=m.structure.grid;
  const cell=m.activity?.cell??hits.at(-1);
  const lookup=new Map(values.map(([r,c,v])=>[r+","+c,v]));
  const rr=visibleRange(rows,Math.max(1,Math.floor((height-24)/23)),cell?.[0]??m.answer?.mismatch);
  const cc=visibleRange(cols,Math.max(1,Math.floor((w-38)/35)),cell?.[1]);
  const dx=Math.min(58,(w-42)/Math.max(1,cc.length)),dy=Math.min(44,(height-23)/Math.max(1,rr.length));
  const x0=w/2+8-(cc.length-1)*dx/2,y0=height/2+9-(rr.length-1)*dy/2;
  cc.forEach((col,j)=>textAt(g,"aa-index",x0+j*dx,y0-dy/2-5,col));
  rr.forEach((r,i)=>{
    const y=y0+i*dy;
    textAt(g,"aa-index",x0-dx/2-7,y+4,r,"end");
    cc.forEach((c,j)=>{
      const x=x0+j*dx,v=lookup.get(r+","+c);
      const changed=m.items.some(op=>op.cell?.[0]===r && op.cell[1]===c);
      const read=hits.some(([a,b])=>a===r && b===c);
      const relevant=m.answer && m.answer.mismatch===r && Array.isArray(m.answer.wanted) && m.answer.wanted[c]!==v;
      const group=element(g,"g",{"data-cell":r+","+c,"data-detail":lesson.params[0]+"["+r+"]["+c+"] = "+fmt(v)});
      const background=lesson.id===200 && v==="1"?"aa-land":lesson.id===994 && v===2?"aa-spoiled":lesson.id===994 && v===1?"aa-fresh":"";
      element(group,"rect",{class:"aa-slot "+(changed||relevant?"aa-slot-change":read?"aa-slot-read":background),
                            x:x-dx/2+1.5,y:y-dy/2+1.5,width:dx-3,height:dy-3,rx:4});
      textAt(group,"aa-node-value",x,y+5,v===undefined?"…":shortLabel(valueLabel(v),dx-6,15));
    });
  });
}

function drawStrip(g,w,y,data,label,focus,changed=[],marked=[],options={}){
  const items=Array.from(data),longest=Math.max(30,...items.slice(0,30).map(v=>Math.min(84,labelWidth(valueLabel(v),16)+12)));
  const width=w-24,limit=Math.max(2,Math.floor(width/longest));
  const indexAt=j=>options.positions?.[j]??j;
  const target=options.positions?.indexOf(focus)??focus;
  const slots=visibleRange(items.length,limit,Number.isInteger(target)?target:0);
  const step=Math.min(86,width/Math.max(slots.length,1)),box=step-4;
  const x0=w/2-(slots.length-1)*step/2;
  const title=label+(items.length>slots.length?"   ["+indexAt(slots[0])+" … "+indexAt(slots.at(-1))+"]":"");
  textAt(g,"aa-lane-label",12,y,shortLabel(title,width,14),"start");
  if(!slots.length)textAt(g,"aa-map-value",w/2,y+31,"[]");
  slots.forEach((slot,j)=>{
    const i=indexAt(slot),x=x0+j*step,v=valueLabel(items[slot]);
    const group=element(g,"g",{"data-slot":i,"data-detail":label+"["+i+"] = "+fmt(items[slot])});
    const state=changed.includes(i)?"aa-slot-change":marked.includes(i)?"aa-slot-read":"";
    element(group,"rect",{class:"aa-slot "+state,x:x-box/2,y:y+8,width:box,height:28,rx:4});
    textAt(group,"aa-node-value",x,y+27,shortLabel(v,box-5,15));
    if(options.indices)textAt(group,"aa-index",x,y+52,i);
  });
}

// A scalar-only submission can have no list, table or graph to draw. Use the
// values the learner actually computed, even if they diverge from the answer.
function observedScalars(f){
  const values=[], pinnedName=followed && followed.fid===f.fid ? followed.name : null;
  let name=Number.isFinite(f.vars[pinnedName]) ? pinnedName : null;
  for(let i=pos;i>=0 && values.length<10;i=previous[i]){
    const frame=frames[i];
    if(!frame || frame.fid!==f.fid)break;
    const op=frame.changes?.find(c=>c.kind==="variable" && Number.isFinite(c.after) &&
      Number.isFinite(f.vars[c.name]) && (!name || name===c.name));
    if(!op)continue;
    name=op.name;
    values.push({line:op.line,value:op.after,step:i+1});
  }
  return values.length ? {name,values:values.reverse()} : null;
}

function drawValuePath(g,path,w,top,bottom){
  const height=bottom-top;
  const values=path.values.slice(-Math.max(2,Math.floor((w-22)/64)));
  const step=Math.min(96,(w-22)/values.length),box=Math.min(62,step-18);
  const mid=top+height*.54;
  textAt(g,"aa-lane-label",12,top+13,shortLabel(path.name,w-24,14),"start");
  for(const [i,item] of values.entries()){
    const x=w/2+(i-(values.length-1)/2)*step, last=i===values.length-1;
    if(i){
      const end=x-box/2-4;
      line(g,"aa-link",x-step+box/2+3,mid,end,mid);
      element(g,"path",{class:"aa-pair-arrow",d:"M"+end+" "+mid+"l-5 -3v6Z"});
    }
    const group=element(g,"g",{"data-scalar-step":item.step,
      "data-detail":path.name+" = "+fmt(item.value)+"    Line "+item.line});
    element(group,"rect",{class:"aa-slot "+(last?"aa-slot-read":""),x:x-box/2,y:mid-15,width:box,height:30,rx:6});
    textAt(group,"aa-node-value",x,mid+5,shortLabel(fmt(item.value),box-6,15));
    textAt(group,"aa-index",x,mid+32,"L"+item.line);
  }
}

function drawSequence(g,m,w,height){
  const f=m.structure,vars=f.vars??{},op=m.activity,topic=lesson.id;
  const raw=f.originalInput;
  if(m.tableView){
    const rows=m.tableView.entries;
    drawStrip(g,w,18,rows.map(pair=>pair[0]),"Keys");
    drawStrip(g,w,height/2+12,rows.map(pair=>pair[1]),"Values");
    return;
  }
  if(m.local){
    const index=op?.name===m.name?op.index:m.check?.index;
    drawStrip(g,w,height/2-17,m.bars.map(([i,v])=>v),m.name,index,[index],[],
              {indices:true,positions:m.bars.map(([i])=>i)});
    return;
  }
  if(topic===207 && Array.isArray(raw.prerequisites)){
    const shown=visibleRange(raw.numCourses,Math.floor(w/46),op?.index),space=(w-24)/Math.max(shown.length,1);
    const p=new Map(shown.map((v,i)=>[v,[12+(i+.5)*space,height/2-12]]));
    for(const [b,a] of raw.prerequisites)if(p.has(a)&&p.has(b))linkArrow(g,[p.get(a),p.get(b)],16,"",Math.abs(a-b)>1?-45:0);
    for(const [v,[x,y]] of p){
      element(g,"circle",{class:"aa-slot "+(op?.index===v?"aa-slot-change":""),cx:x,cy:y,r:16});
      textAt(g,"aa-node-value",x,y+5,v);
      if(Array.isArray(vars.indegree))textAt(g,"aa-index",x,y+39,"in "+fmt(vars.indegree[v]));
    }
    return;
  }
  if(raw.ops){
    const index=m.answer?.mismatch>=0?m.answer.mismatch:f.methodCall;
    const labels=raw.ops.map((op,i)=>op+"("+raw.args[i].join(",")+")");
    drawStrip(g,w,16,labels,"Calls",index,[],[index]);
    const attrs=Object.entries(vars).filter(([name])=>name.startsWith(runtime==="cpp"?"this.":"self."));
    if(attrs.length){
      const selected=attrs.find(([name])=>name===op?.name)??attrs.at(-1);
      const [name,value]=selected;
      const contents=Array.isArray(value)?value:value && typeof value==="object"?Object.entries(value).map(([key,v])=>key+" → "+fmt(v,18)):[value];
      drawStrip(g,w,height/2+9,contents,name,contents.length-1);
    }else if(m.answer)drawStrip(g,w,height/2+9,m.answer.actual,"Returned",index,[index]);
    return;
  }
  if(topic===56 && Array.isArray(raw.intervals) && raw.intervals.length){
    const intervals=raw.intervals.slice(0,6).map((row,i)=>m.current.get(i)??row);
    if(intervals.some(row=>!Array.isArray(row)||row.length!==2||!row.every(Number.isFinite))){
      drawStrip(g,w,18,intervals,"intervals");return;
    }
    const lo=Math.min(...intervals.map(v=>v[0])),hi=Math.max(...intervals.map(v=>v[1]));
    const x=value=>25+(w-50)*(value-lo)/Math.max(1,hi-lo);
    const gap=(height-19)/intervals.length;
    intervals.forEach(([a,b],i)=>{
      const y=18+gap*i;
      line(g,"aa-trade",x(a),y,x(b),y);
      if(a!==b && Math.abs(x(b)-x(a))<labelWidth(String(a)+String(b),13)/2+6){
        textAt(g,"aa-index",(x(a)+x(b))/2,y+16,"["+a+", "+b+"]");return;
      }
      for(const v of new Set([a,b])){
        element(g,"circle",{class:"aa-read-dot",cx:x(v),cy:y,r:3.2});
        textAt(g,"aa-index",x(v),y+16,v);
      }
    });
    return;
  }
  if(topic===84 && raw.heights){
    const heights=raw.heights,indices=visibleRange(heights.length,Math.floor(w/33),m.lastIndex);
    const scale=(height-48)/Math.max(1,...heights.slice(0,100000)),step=(w-22)/indices.length;
    indices.forEach((i,j)=>{
      const x=11+j*step,h=heights[i]*scale;
      element(g,"rect",{class:"aa-slot "+(m.lastIndex===i?"aa-slot-change":""),x:x+2,y:height-h-24,width:step-4,height:Math.max(1,h)});
      textAt(g,"aa-index",x+step/2,height-h-28,heights[i]);
      textAt(g,"aa-index",x+step/2,height-9,i);
    });
    return;
  }
  if(topic===51){
    const board=Object.values(vars).find(v=>Array.isArray(v)&&typeof v[0]==="string"&&/^[.Q]+$/.test(v[0]))??m.answer?.actual?.[0]??[];
    const n=Math.min(10,raw.n),size=Math.min(35,(height-8)/n);
    for(let r=0;r<n;r++)for(let c=0;c<n;c++){
      const x=w/2+(c-n/2)*size,y=4+r*size;
      element(g,"rect",{class:(r+c)%2?"aa-land":"aa-slot",x,y,width:size,height:size});
      if(board[r]?.[c]==="Q")textAt(g,"aa-node-value",x+size/2,y+size/2+5,"Q");
    }
    return;
  }
  if(topic===70 && m.steps){
    const latest=m.check?.index??Array.from(m.steps.keys()).at(-1)??0;
    const slots=visibleRange(raw.n+1,Math.floor((w-20)/43),latest);
    const step=Math.min(68,(w-20)/slots.length),rise=(height-67)/slots.length;
    slots.forEach((index,i)=>{
      const x=w/2+(i-(slots.length-1)/2)*step,top=height-29-rise*i;
      const v=m.steps.get(index),current=m.check?.index===index;
      const mark=element(g,"g",{"data-step":index,"data-detail":"Step "+index+(v===undefined?"":"   "+fmt(v))});
      element(mark,"rect",{class:"aa-slot "+(current?"aa-slot-change":v!==undefined?"aa-slot-read":""),
                             x:x-step/2+1,y:top,width:step-2,height:height-top-5,rx:3});
      textAt(mark,"aa-index",x,height-11,index);
      if(v!==undefined)textAt(mark,"aa-node-value",x,top-7,shortLabel(fmt(v),step-3,15));
    });
    textAt(g,"aa-lane-label",12,16,shortLabel(m.stepVariable,w-24,14),"start");
    return;
  }
  if(topic===118){
    const rows=Object.values(vars).find(v=>Array.isArray(v) && Array.isArray(v[0]) && v[0].length===1);
    if(rows){
      const seen=rows.filter(Array.isArray),limit=Math.min(6,Math.floor(height/25));
      const levels=seen.slice(-limit),dy=Math.min(33,height/levels.length);
      levels.forEach((row,r)=>{
        const dx=Math.min(54,(w-20)/Math.max(1,row.length)),y=height/2+(r-(levels.length-1)/2)*dy;
        row.forEach((v,i)=>{
          const x=w/2+(i-(row.length-1)/2)*dx;
          element(g,"rect",{class:"aa-slot "+(r===levels.length-1?"aa-slot-read":""),x:x-dx/2+2,y:y-dy/2+2,width:dx-4,height:dy-4,rx:4});
          textAt(g,"aa-node-value",x,y+5,shortLabel(fmt(v),dx-6,15));
        });
      });
      return;
    }
  }
  const first=lesson.params[0],source=raw[first],reads=m.reads.map(r=>r[6]??r[1]);
  const cells=typeof source==="string"?Array.from(source):Array.isArray(source)?source.slice():[];
  if(Array.isArray(source))for(const [i,v] of m.bars)cells[i]=v;
  const local=Object.keys(vars).filter(k=>!f.inputNames?.includes(k) && Array.isArray(vars[k]));
  const chosen=local.find(k=>op?.name===k)??local.find(k=>k==="dp" || k==="stack" || k==="path" || k==="queue")??local.at(-1);
  const other=lesson.params[1],aux=raw[other];
  const index=m.check?.index??reads.at(-1)??m.lastIndex;
  const marked=[...reads];
  if([3,76,239,438].includes(topic) && Number.isInteger(index)){
    const left=topic===239?Math.max(0,index-raw.k+1):topic===438?Math.max(0,index-raw.p.length+1):vars.left;
    if(Number.isInteger(left))for(let j=Math.max(0,left);j<Math.min(cells.length,index+1);j++)marked.push(j);
  }
  if(cells.length){
    drawStrip(g,w,15,cells,first,index,[...m.writes,...m.changed],marked,{indices:true});
  }else{
    const args=lesson.params.map(k=>k+" = "+fmt(raw[k],20)).join("    ");
    textAt(g,"aa-lane-label",12,18,shortLabel(args,w-24,14),"start");
    if(f.calls?.length>1 && height>=162)textAt(g,"aa-map-value",12,48,shortLabel(f.calls.join(" → "),w-24,18),"start");
  }
  const baseline=Math.max(87,height/2+11);
  if(chosen){
    const list=vars[chosen],sample=f.sequences?.[chosen]?.bars;
    const focus=op?.name===chosen?op.index??list.length-1:m.check?.index??list.length-1;
    drawStrip(g,w,baseline,sample?.map(([i,v])=>v)??list,chosen,focus,op?.name===chosen?[focus]:[],[],
              {positions:sample?.map(([i])=>i)});
  }else if(typeof aux==="string" || Array.isArray(aux)){
    drawStrip(g,w,baseline,aux,other);
  }else if(m.valuePath && (!cells.length || height>=166)){
    drawValuePath(g,m.valuePath,w,cells.length?76:(f.calls?.length>1 && height>=162?62:30),height);
  }else if(f.calls?.length>1 && (cells.length || height<162)){
    textAt(g,"aa-index",12,baseline,shortLabel(f.calls.join(" → "),w-24,13),"start");
  }
}
