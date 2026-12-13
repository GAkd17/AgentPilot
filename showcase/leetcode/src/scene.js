  const stage=get("stage"), ink=get("geometry"), wallTip=get("wall-tip");
  const reducedMotion=matchMedia("(prefers-reduced-motion: reduce)");
  const fontMeter=document.createElement("canvas").getContext("2d");
  const figureFont=getComputedStyle(root).getPropertyValue("--sans").trim();
  const clamp=(v,lo,hi)=>Math.max(lo,Math.min(hi,v));
  const mix=(a,b,t)=>a+(b-a)*t;
  let model=null, priorModel=null, pickVariable=null, animation=0, started=0, layout=null, pinned=null;

  let widthWatch=null;

  function wallsRead(frame){
    const heights=new Map(frame.bars||[]);
    return (frame.pair||[]).map(access=>{
      const i=access[1]<0?frame.n+access[1]:access[1],value=heights.get(i);
      return {i,value,read:access.length>5?access[5]:value};
    }).filter(hit=>Number.isFinite(hit.value));
  }
  function containerPair(hits){
    if(hits.length!==2 || hits[0].i===hits[1].i || hits.some(hit=>hit.read!==hit.value || hit.value<0))return null;
    const [left,right]=hits.slice().sort((a,b)=>a.i-b.i);
    return {left:left.i,right:right.i,height:Math.min(left.value,right.value),width:right.i-left.i};
  }
  function modelFor(frame){
    const value=frame.vars?.[pickVariable], sampled=frame.sequences?.[pickVariable];
    if(pickVariable && !(frame.inputNames||[]).includes(pickVariable) && Array.isArray(value) && (value.some(Number.isFinite)||sampled?.bars.length)){
      const bars=sampled?.bars??value.map((v,i)=>[i,v]).filter(([,v])=>Number.isFinite(v));
      return {name:pickVariable,n:sampled?.n??value.length,bars,pointers:{},hits:[],pair:null,local:true};
    }
    const n=frame.n, bars=frame.bars||[], pointers=frame.pointers||{};
    const measured=frame.measurement;
    const levels=new Map(bars);
    const observed=measured?.walls.map(([i,read])=>({i,read,value:levels.get(i)}));
    const automatic=observed?.every(h=>Number.isFinite(h.value)) && containerPair(observed) ? measured : null;
    const watched=widthWatch && widthWatch.fid===frame.fid && Number.isFinite(frame.vars?.[widthWatch.name]);
    const hits=automatic?observed:wallsRead(frame),pair=containerPair(hits);
    const comparison=watched && pair?{watch:true,expression:widthWatch.name,width:frame.vars[widthWatch.name]}:automatic;
    const reads=frame.reads||[];
    const miss=reads.find(r=>r[4] && Number.isInteger(r[1]) && (r[1]>=n || r[1]<(runtime==="cpp"?0:-n)));
    const write=reads.filter(r=>r[4] && r[3]==="write").at(-1);
    return {name:"height",n,bars,inputMax:frame.inputMax,pointers,roles:frame.roles,hits,pair,comparison,local:false,miss,write};
  }
  const operationSelect=get("operation");
  operationSelect.addEventListener("change",()=>{
    const op=(model?.batchView?model.items:frames[pos]?.operations)?.[Number(operationSelect.value)];
    if(op){get("witness").hidden=true;display(pos,false,{op});}
  });
  function setModel(frame,animate=true){
    operationSelect.hidden=true;get("measure-label").hidden=false;
    if(lesson.id!==11){
      cancelAnimationFrame(animation);priorModel=null;layout=null;pinned=null;wallTip.hidden=true;
      const next=arrayScene(frame);
      if(lesson.batch)prepareBatch(next,frame);
      if(lesson.id===121 && !next.local)preparePrices(next,frame);
      if((lesson.id===35 || lesson.id===739) && !next.local)prepareStep(next,frame);
      started=animate && !reducedMotion.matches && model?.array && model.problem===next.problem?performance.now():-Infinity;
      model=next;arrayCaption(model);
      const ops=next.batchView?next.items:frame.operations||[];
      if((next.stepView || next.batchView) && !frame.answer && ops.length>1){
        const skip=next.batchView?0:frame.skippedOps||0;
        operationSelect.replaceChildren(...ops.map((op,i)=>new Option((next.batchView?"":(skip+i+1)+"/"+(skip+ops.length)+"  ")+"L"+op.line+" "+(next.batchView?operationName(op):op.kind),String(i))));
        operationSelect.value=String(ops.indexOf(next.activity));
        operationSelect.hidden=false;get("measure-label").hidden=true;
      }
      draw(performance.now());return;
    }
    get("measure").classList.remove("aa-array-caption");get("equation").removeAttribute("title");
    const next=modelFor(frame);
    priorModel=animate && !reducedMotion.matches && model?.name===next.name && model.n===next.n?model:null;
    model=next;started=performance.now();pinned=null;wallTip.hidden=true;
    const {hits,pair,n}=model, indices=[...new Set(hits.map(v=>v.i))].sort((a,b)=>a-b);
    const title=model.local?model.name:indices.length>1?"Walls "+indices.join(" and "):indices.length?"Wall "+indices[0]:"Wall heights";
    const comparison=model.comparison;
    const product=comparison?.factors;
    get("plot-label").textContent=product?"Code "+product.join(" × ")+" = "+comparison.result:
      model.local?"Local array":indices.length?"Last read":"";
    get("width-formula").hidden=!comparison;
    if(comparison){
      get("width-line").textContent=comparison.watch?"Watched variable":"Line "+comparison.line+" width";
      const formula=get("width-expression");
      formula.textContent=comparison.expression+" = "+comparison.width;formula.title=formula.textContent;
    }
    const heading=get("plot-title");heading.textContent=title;heading.title=title;
    get("measure-label").textContent=model.local?"Values":"Wall capacity";
    const equation=get("equation");equation.replaceChildren();
    if(pair){
      const result=document.createElement("strong");result.textContent=pair.width*pair.height;
      equation.append(document.createTextNode(pair.width+" × "+pair.height+" = "),result);
    }else equation.textContent=model.local?n.toLocaleString():"—";
    const note=get("scene-note");
    if(model.miss)note.textContent="Index "+model.miss[1]+" is outside the array (0–"+(n-1)+").";
    else if(model.write)note.textContent="Wrote to index "+model.write[1]+".";
    else if(n>model.bars.length)note.textContent="Showing "+model.bars.length+" of "+n.toLocaleString()+" positions.";
    else note.textContent="";
    const pointers=Object.entries(model.pointers).map(([k,v])=>k+" at "+v);
    const summary=[model.name+", "+n+" values",title,...hits.map(h=>"wall "+h.i+" has height "+h.read)];
    if(pair)summary.push("width "+pair.width,"water height "+pair.height,"area "+pair.width*pair.height);
    if(product)summary.push("code product "+product.join(" times ")+" equals "+comparison.result);
    if(comparison)summary.push((comparison.watch?"Watched variable":"Line "+comparison.line)+": "+comparison.expression+" = "+comparison.width,
      (comparison.watch?"watched width ":"code width ")+comparison.width+", wall distance "+pair.width);
    stage.setAttribute("aria-label",summary.concat(pointers,note.textContent).filter(Boolean).join(". "));
    cancelAnimationFrame(animation);draw(started);
  }
  function element(parent,tag,attrs,content){
    const node=document.createElementNS("http://www.w3.org/2000/svg",tag);
    for(const [key,value] of Object.entries(attrs))node.setAttribute(key,value);
    if(content!==undefined)node.textContent=content;
    parent.append(node);return node;
  }
  function line(parent,className,x1,y1,x2,y2){
    return element(parent,"line",{class:className,x1,y1,x2,y2});
  }
  function textAt(parent,className,x,y,value,anchor="middle"){
    return element(parent,"text",{class:className,x,y,"text-anchor":anchor},value);
  }
  function labelWidth(value,size=13){
    const text=String(value);
    if(!fontMeter)return text.length*size*.68;
    fontMeter.font="500 "+size+"px "+figureFont;
    return Math.ceil(fontMeter.measureText(text).width);
  }
  const tickLabel=v=>String(Number(v.toPrecision(3)));
  function makeLayout(m){
    const width=stage.clientWidth,height=stage.clientHeight;
    if(!width || !height)return null;
    const vals=m.bars.map(p=>p[1]).filter(Number.isFinite);
    const min=Math.min(0,...vals),max=Math.max(m.inputMax??1,...vals);
    const small=width<370;
    const tickWidth=Math.max(labelWidth(tickLabel(min)),labelWidth(tickLabel(max)));
    const indexLabelX=12;
    const left=Math.max(indexLabelX+labelWidth("Index")+8+tickWidth+20,labelWidth("Height "+max,14)+26);
    const right=width-(small?18:29);
    const top=small?24:28,bottom=height-72;
    return {width,height,left,right,top,bottom,min,max,indexLabelX,
      x:i=>m.n<2?(left+right)/2:left+i*(right-left)/(m.n-1),
      y:v=>bottom-(v-min)*(bottom-top)/(max-min)};
  }
  function drawScale(g,chart,caption){
    const {left,top,bottom,min,max,y}=chart,axisX=left-12;
    const title=textAt(g,"aa-axis aa-axis-title",0,0,caption);
    title.setAttribute("dominant-baseline","central");
    title.setAttribute("transform","translate(18 "+((top+bottom)/2)+") rotate(-90)");
    line(g,"aa-tick",axisX,top,axisX,bottom);
    for(const v of [min,max]){
      const yy=y(v);
      line(g,"aa-tick",axisX-4,yy,axisX,yy);
      textAt(g,"aa-axis aa-axis-value",axisX-8,yy+4,tickLabel(v),"end");
    }
  }
  function drawWater(g,chart,p,old,t){
    const {left,bottom,x,y}=chart;
    const a=x(mix(old?.left??p.left,p.left,t)), b=x(mix(old?.right??p.right,p.right,t));
    const surface=y(mix(old?.height??p.height,p.height,t)), floor=y(0), depth=Math.max(0,floor-surface);
    const clip=get("water-clip");
    for(const [key,value] of Object.entries({x:a,y:surface,width:b-a,height:depth}))clip.setAttribute(key,value);
    const water=element(g,"g",{"clip-path":"url(#atlas-water-clip)"});
    element(water,"rect",{x:a,y:surface,width:b-a,height:depth,fill:"url(#atlas-water-wash)"});
    // The straight upper edge is the measured height. Reflections stay within the water.
    if(depth>10 && b-a>34){
      for(const [start,end,offset] of [[.06,.22,5],[.43,.55,9],[.72,.91,4]]){
        const span=(b-a)*(end-start),x1=mix(a,b,start);
        element(water,"path",{class:"aa-reflection",d:"M "+x1+" "+(surface+offset)+" q "+span*.25+" 1 "+span*.5+" 0 t "+span*.5+" 0"});
      }
    }
    if(depth>0)line(g,"aa-surface",a,surface,b,surface);
    const guide=left-12;
    if(a>guide+6)line(g,"aa-guide",guide,surface,a-3,surface);
    line(g,"aa-dimension",guide,surface,guide,floor);
    for(const yy of [surface,floor])line(g,"aa-dimension",guide-3,yy,guide+3,yy);
    const middle=clamp((floor+surface)/2,chart.top+10,bottom-10);
    textAt(g,"aa-dim-label",guide-7,middle+4,"Height "+p.height,"end");
    // The width bracket stays aligned with the read walls, independently of the live pointers.
    if(model.comparison){drawWidths(g,chart,p.width,model.comparison.width);return;}
    const by=bottom+47;
    line(g,"aa-bracket",a,by-4,a,by+3);line(g,"aa-bracket",b,by-4,b,by+3);
    line(g,"aa-bracket",a,by,b,by);
    const label="Width "+p.width,margin=labelWidth(label,14)/2+5;
    textAt(g,"aa-width-label",clamp((a+b)/2,margin,chart.width-margin),by+17,label);
  }
  function drawWidths(g,chart,distance,code){
    const rows=[["Wall distance",distance],[model.comparison.watch?"Watched width":"Code width",code]];
    const extent=Math.max(distance,code),min=Math.min(0,code);
    const labels=rows.map(([name,v])=>name+" "+(String(v).length>10?v.toExponential(2):v));
    const start=16+Math.max(...labels.map(s=>labelWidth(s,13))),end=chart.width-15;
    const x=v=>start+(v-min)*(end-start)/(extent-min);
    for(let i=0;i<2;i++){
      const [,value]=rows[i], y=chart.bottom+49+16*i;
      const kind=i && code!==distance?"aa-code-ruler":"aa-wall-ruler";
      textAt(g,"aa-ruler-label",8,y+4,labels[i],"start");
      line(g,kind,x(0),y,x(value),y);
      if(i && code>distance)line(g,"aa-extra-unit",x(distance),y,x(code),y);
      for(const v of [0,value])line(g,kind,x(v),y-3,x(v),y+3);
      if(Number.isInteger(value) && extent-min<=18){
        for(let k=Math.min(value,0)+1;k<Math.max(value,0);k++)line(g,"aa-unit-tick",x(k),y-2,x(k),y+2);
      }
    }
    if(code!==distance){
      const y=chart.bottom+65;
      line(g,"aa-distance-guide",x(distance),y-12,x(distance),y+4);
      const delta=code-distance, amount=(delta>0?"+":"−")+Math.abs(delta);
      const clearEnd=x(Math.max(0,code)),gap=Math.abs(clearEnd-x(distance));
      if(gap>labelWidth(amount,13)+5){
        const labelY=delta>0?y-12:y+4;
        textAt(g,"aa-width-delta",(clearEnd+x(distance))/2,labelY,amount);
      }
    }
  }
  function drawPointers(g,chart,t){
    const grouped=new Map(),{x,width,bottom}=chart;
    for(const [name,value] of Object.entries(model.pointers)){
      const index=value<0?model.n+value:value;
      if(index<0||index>=model.n)continue;
      if(!grouped.has(index))grouped.set(index,[]);grouped.get(index).push(name);
    }
    const labels=[];
    for(const [i,keys] of [...grouped].sort((a,b)=>a[0]-b[0])){
      const oldValue=priorModel?.pointers[keys[0]],from=oldValue<0?model.n+oldValue:oldValue;
      const px=x(Number.isInteger(from)&&from>=0&&from<model.n?mix(from,i,t):i);
      element(g,"path",{class:"aa-pointer",d:"M "+(px-3.3)+" "+(bottom+25)+" l 3.3 -4.5 3.3 4.5 Z"});
      const names=keys.map(k=>model.roles?.[k]==="Left index"?"Left":model.roles?.[k]==="Right index"?"Right":k).join(", ");
      const label=names.length>16?names.slice(0,15)+"…":names;
      const half=Math.min(width/2-5,labelWidth(label)/2+3);
      labels.push({label,half,at:clamp(px,half+4,width-half-4)});
    }
    if(labels.length===2){
      const [a,b]=labels,overlap=a.at+a.half+3-(b.at-b.half);
      if(overlap>0){
        b.at=Math.min(width-b.half-4,b.at+overlap/2);
        a.at=Math.max(a.half+4,b.at-b.half-3-a.half);
      }
    }
    let occupied=-Infinity;
    for(const {label,half,at} of labels){
      if(at-half<occupied+2)continue;
      textAt(g,"aa-pointer-label",at,bottom+38,label);occupied=at+half;
    }
  }
  function draw(now){
    if(!model)return;
    if(model.array){
      if(model.batchView)drawBatch(now);
      else if(model.stepView)drawStepScene(now);
      else if(model.problem===121 && !model.local)drawPrices(now);
      else drawArray(now);
      return;
    }
    layout=makeLayout(model);if(!layout)return;
    const {width,height,left,right,bottom,x,y}=layout;
    const m=model,t=priorModel?clamp((now-started)/180,0,1):1,ease=1-(1-t)**3;
    stage.setAttribute("viewBox","0 0 "+width+" "+height);
    const g=document.createDocumentFragment(),oldBars=new Map(priorModel?.bars||[]), selected=new Set(m.hits.map(r=>r.i)),floor=y(0);
    const spacing=(right-left)/Math.max(1,m.n-1),bars=[];
    for(const [i,v] of m.bars){
      if(i<0 || i>=m.n || !Number.isFinite(v))continue;
      const old=oldBars.get(i),y1=y(Number.isFinite(old)?mix(old,v,ease):v);
      bars.push({i,v,px:x(i),y1});
      line(g,"aa-wall",x(i),floor,x(i),y1);
      if(v===0)line(g,"aa-wall-cap",x(i)-2,y1,x(i)+2,y1);
    }
    if(m.pair)drawWater(g,layout,m.pair,priorModel?.pair,ease);
    else if(m.n)drawScale(g,layout,m.local?"Value":"Height");
    const valueSpace=Math.max(24,...bars.map(b=>labelWidth(b.v,16)+6));
    const nearby=selected.size===2&&Math.abs(x(m.hits[0].i)-x(m.hits[1].i))<valueSpace&&Math.abs(y(m.hits[0].value)-y(m.hits[1].value))<21;
    for(const {i,v,px,y1} of bars){
      const hit=selected.has(i);
      if(hit){
        line(g,"aa-wall aa-wall-read",px,floor,px,y1);
        line(g,"aa-read-cap",px-3.6,y1,px+3.6,y1);
      }
      if(hit || (!selected.size && m.n<=12 && spacing>=valueSpace)){
        const half=labelWidth(v,hit?16:13)/2+3;
        const offset=nearby?(i===Math.min(...selected)?-half:half):0;
        const tx=clamp(px+offset,half,width-half);
        textAt(g,hit?"aa-wall-height aa-read-height":"aa-wall-height",tx,y1<=floor?y1-9:Math.min(bottom-3,y1+15),v);
      }
    }
    line(g,"aa-ground",left-5,floor,right+5,floor);
    if(m.miss && m.n){
      const beyond=m.miss[1]>=m.n,edge=beyond?right:left,outside=beyond?right+12:left-14;
      line(g,"aa-fault-guide",edge,floor,outside,floor);
      line(g,"aa-fault-mark",outside-3,floor-3,outside+3,floor+3);line(g,"aa-fault-mark",outside-3,floor+3,outside+3,floor-3);
    }
    if(m.n){
      textAt(g,"aa-axis aa-index-title",layout.indexLabelX,bottom+17,"Index","start");
      const ticks=new Set([0]),priority=[...selected,m.n-1];
      const gap=i=>Math.max(19,String(i).length*7+6);
      const addTick=i=>{if([...ticks].every(k=>Math.abs(x(i)-x(k))>=(gap(i)+gap(k))/2))ticks.add(i);};
      priority.forEach(addTick);
      const stride=Math.max(1,Math.ceil(30/Math.max(.001,spacing)));
      for(let i=0;i<m.n;i+=stride)addTick(i);
      for(const i of ticks){
        line(g,"aa-tick",x(i),bottom+1,x(i),bottom+4);
        textAt(g,selected.has(i)?"aa-index aa-read-index":"aa-index",x(i),bottom+17,i);
      }
    }
    drawPointers(g,layout,ease);
    ink.replaceChildren(g);
    if(t<1)animation=requestAnimationFrame(draw);else priorModel=null;
  }
  function inspectWall(event){
    if(model?.array){
      const mark=event.target.closest("[data-detail]");wallTip.hidden=!mark;
      if(mark){
        wallTip.textContent=mark.dataset.detail;
        const rect=stage.getBoundingClientRect();
        wallTip.style.left=clamp(event.clientX-rect.left-wallTip.offsetWidth/2,3,rect.width-wallTip.offsetWidth-3)+"px";
        wallTip.style.top=clamp(event.clientY-rect.top-35,0,rect.height-30)+"px";
      }
      return;
    }
    if(!layout||!model?.bars.length)return;
    const rect=stage.getBoundingClientRect(),px=event.clientX-rect.left,py=event.clientY-rect.top;
    if(px<layout.left-9||px>layout.right+9||py<layout.top-12||py>layout.bottom+20){
      wallTip.hidden=true;return;
    }
    const visible=model.bars.filter(([,v])=>Number.isFinite(v));
    if(!visible.length){wallTip.hidden=true;return;}
    const [i,v]=visible.reduce((a,b)=>Math.abs(layout.x(a[0])-px)<=Math.abs(layout.x(b[0])-px)?a:b);
    if(event.type==="click" && pinned===i){pinned=null;wallTip.hidden=true;return;}
    pinned=event.type==="click"?i:null;
    wallTip.textContent="Index "+i+", "+(model.local?"value ":"height ")+v;wallTip.hidden=false;
    const tipWidth=wallTip.offsetWidth;
    wallTip.style.left=clamp(layout.x(i)-tipWidth/2,5,rect.width-tipWidth-5)+"px";
    wallTip.style.top=clamp(layout.y(v)-43,1,layout.bottom-32)+"px";
  }
  stage.addEventListener("pointermove",e=>{if(e.pointerType==="mouse")inspectWall(e);});
  stage.addEventListener("click",inspectWall);
  stage.addEventListener("pointerleave",()=>{if(pinned===null)wallTip.hidden=true;});
  new ResizeObserver(()=>{pinned=null;wallTip.hidden=true;draw(performance.now());}).observe(stage);
  document.fonts?.ready.then(()=>draw(performance.now()));
