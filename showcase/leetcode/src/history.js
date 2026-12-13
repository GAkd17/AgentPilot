// Compare successive observations in the same call. An inner recursive call can
// use exactly the same local names without contributing to the outer timeline.
const trail = get("history"), trailList = get("history-list");
let followed = null;
function closeHistory() {
  followed = null;
  trail.hidden = true;
  trailList.replaceChildren();
  for (const button of get("vars").querySelectorAll("[data-follow]"))
    button.setAttribute("aria-pressed", "false");
}

function followVariable(f, name) {
  if (followed?.name === name && followed.fid === f.fid) return closeHistory();
  closeHistory();
  followed = {name, fid:f.fid, count:0, events:[]};
  get("history-name").textContent = name;
  trail.hidden = false;
  paintHistory();
}

function paintHistory() {
  if (!followed) return;
  const {name,fid,events} = followed;
  for (const button of get("vars").querySelectorAll("[data-follow]"))
    button.setAttribute("aria-pressed", String(button.dataset.follow===name && frames[pos]?.fid===fid));
  // Append only newly observed stops. Going back in time must not run any code.
  for (let i=followed.count; i<frames.length; i++) {
    const f=frames[i], old=frames[previous[i]];
    if (f.fid!==fid || !own(f.vars,name)) continue;
    const known=own(old?.vars,name);
    const op=[...(f.changes||[]),...(f.operations||[])].find(o=>o.name===name &&
      ["variable","entry","write","append","pop"].includes(o.kind));
    const from=old?.vars?.[name], to=f.vars[name];
    if (known && JSON.stringify(from)===JSON.stringify(to) &&
        old.types?.[name]===f.types?.[name] && old.sizes?.[name]===f.sizes?.[name] &&
        !op?.rebound && !(op?.kind==="write" && op.before!==op.after)) continue;
    const line=op?.line??old?.line;
    const button=document.createElement("button"), label=document.createElement("span");
    button.type="button";
    button.dataset.historyStep=i+1;
    label.textContent=line?"L"+line:"Entry";
    if(line) button.dataset.historyLine=line;
    let value=known ? fmt(from,16)+" → "+fmt(to,16) : fmt(to,28);
    if (known && op && ["entry","write"].includes(op.kind)) {
      const key=op.kind==="entry"?fmt(op.key,12):op.index;
      value="["+key+"] "+deltaText(op);
    } else if (known && Array.isArray(to) && Array.isArray(from)) {
      const delta=to.findIndex((item,j)=>JSON.stringify(item)!==JSON.stringify(from[j]));
      if (old.sizes?.[name]!==f.sizes?.[name] || from.length!==to.length)
        value="Length "+(old.sizes?.[name]??from.length)+" → "+(f.sizes?.[name]??to.length);
      else if(delta>=0 && !to.includes("…") && !from.includes("…"))
        value="["+delta+"] "+fmt(from[delta],12)+" → "+fmt(to[delta],12);
      else if(op?.rebound && op.samePreview) value="New list";
    }
    button.append(label,document.createTextNode(value));
    button.title="Step "+(i+1)+"   "+name+" = "+fmt(to,160)+(line?"\n"+(lines[line-1]||"").trim():"");
    events.push({i,op,line,button});
    trailList.append(button);
  }
  followed.count=frames.length;
  const active=events.findLast(e=>e.i<=pos);
  for (const event of events) {
    event.button.setAttribute("aria-current", String(event===active));
    event.button.classList.toggle("future",event.i>pos);
  }
  if (active) {
    const b=active.button, left=b.offsetLeft-trailList.scrollLeft;
    if(left<0 || left+b.offsetWidth>trailList.clientWidth)
      trailList.scrollLeft=b.offsetLeft-(trailList.clientWidth-b.offsetWidth)/2;
  }
}

trailList.addEventListener("click",event=>{
  const button=event.target.closest("[data-history-step]");
  const item=followed?.events.find(e=>e.button===button);
  if (!item || !["history","paused","done"].includes(mode)) return;
  pickVariable=null;
  paused(item.i,"trace",true,true,lesson.batch && item.op?{op:item.op,history:true}:null);
  if(item.line) {
    get("syntax").querySelector(".aa-evaluated")?.classList.remove("aa-evaluated");
    get("syntax").children[item.line-1]?.classList.add("aa-evaluated");
  }
});
get("history-close").addEventListener("click",closeHistory);
