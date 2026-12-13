// The upper lane describes the matching rule for the portion of the input
// actually visited. The lower lane comes exclusively from recorded variables.
function prepareBrackets(m, f) {
  const source = f.originalInput.s;
  if (!source.length || /[^()[\]{}]/.test(source)) return;
  const inputName = f.inputNames?.[0] || "s";
  const names = Object.keys(f.vars || {}).filter(k => Array.isArray(f.vars[k]) &&
    ["list", "deque"].includes(f.types[k]) &&
    f.vars[k].every(v => v === "…" || typeof v === "string" && /^[()[\]{}]$/.test(v)));
  let index = null, prefix = 0, name = null, justRead = false;
  for (let i = 0; i <= pos; i++) {
    const step = frames[i];
    if (step?.fid !== f.fid) continue;
    for (const read of step.reads || []) {
      if (!read[4] || read[3] !== "read" || !Number.isInteger(read[1])) continue;
      const offset = read[6] ?? (read[1] < 0 ? source.length + read[1] : read[1]);
      if (source[offset] !== read[5] || offset < 0 || offset >= source.length) continue;
      index = offset;
      justRead = i === pos;
      if (offset === prefix) prefix++;
    }
    for (const op of step.operations || []) {
      if ((op.kind === "append" || op.kind === "pop") && names.includes(op.name)) name = op.name;
    }
  }
  if (!name && names.length === 1) name = names[0];
  // Never invent a stack for a submission that uses another representation.
  if (!name && Object.values(f.vars || {}).some(Array.isArray)) return;
  const items = f.vars?.[name] || [], last = (f.sizes?.[name] ?? items.length) - 1;
  const entries = (f.sequences?.[name]?.bars || items.map((v,i) => [i,v]));
  const top = entries.find(([i]) => i === last)?.[1];
  if (top === "…" || last >= 0 && top == null) return;
  const pairs = [], pending = [], closing = {"(":")", "[":"]", "{":"}"};
  let rule = null;
  if (index !== null && index < prefix) {
    for (let i = 0; i <= index; i++) {
      const ch = source[i];
      if (closing[ch]) { pending.push(i); continue; }
      const left = pending.pop(), expected = closing[source[left]];
      const pair = {left, right:i, expected, match:expected === ch};
      if (left != null) pairs.push(pair);
      if (i === index) rule = pair;
      if (!pair.match) break;
    }
  }
  m.caption = "Bracket pairs";
  m.brackets = {source, inputName, index, char:source[index], justRead, pairs, rule, name, entries, top, last};
}

function drawBrackets(g, m, w, h, now) {
  const b = m.brackets, small = h < 250 || w < 345;
  const row = h - 84, y = Math.round(row * .32), stackY = Math.round(row * .78);
  const visible = visibleRange(b.source.length, Math.max(3, Math.floor((w-26)/40)), b.index);
  const step = Math.min(76, (w-26)/visible.length), size = Math.min(small?34:46, step-7);
  const x = i => w/2 + (i-visible[0]-(visible.length-1)/2)*step;
  const t = clamp((now-started)/220, 0, 1);
  const color = b.rule && !b.rule.match ? "bad" : "good";
  const arcBase = y-size/2-4;
  for (const pair of b.pairs) {
    if (!visible.includes(pair.left) || !visible.includes(pair.right)) continue;
    const x1=x(pair.left), x2=x(pair.right), level=Math.min(arcBase-4,10+6*(pair.right-pair.left));
    const path = "M"+x1+" "+arcBase+" C"+x1+" "+(arcBase-level*1.32)+" "+x2+" "+(arcBase-level*1.32)+" "+x2+" "+arcBase;
    const style = pair === b.rule ? color : (pair.match ? "past" : "bad");
    element(g,"path",{class:"aa-pair-arc "+style,d:path,
      "data-pair":pair.left+"-"+pair.right, "data-match":pair.match});
    for (const px of [x1,x2]) element(g,"circle",{class:"aa-pair-end "+style,cx:px,cy:arcBase,r:2.4});
  }
  for (const i of visible) {
    const current=i===b.index, mate=i===b.rule?.left, px=x(i);
    const group=element(g,"g",{class:"aa-symbol "+(current?"current "+color:mate?"mate":""),
      "data-bracket":i,"data-current":current,"data-detail":b.inputName+"["+i+"] = "+fmt(b.source[i])});
    element(group,"rect",{x:px-size/2,y:y-size/2,width:size,height:size,rx:8});
    textAt(group,"aa-symbol-value",px,y+size*.205,b.source[i]).style.fontSize=size*.62+"px";
    textAt(group,"aa-index",px,y+size/2+17,i);
  }
  if (b.name) {
    const labelW=Math.min(w*.26,88), pad=14, available=w-2*pad-labelW-44;
    const cells=b.entries.slice(-Math.max(1,Math.floor(available/36)));
    const unit=Math.min(small?36:44,available/Math.max(1,cells.length)), box=unit-4;
    const start=Math.max(pad+labelW,(w-cells.length*unit)/2);
    textAt(g,"aa-lane-label",pad,stackY+5,shortLabel(b.name,labelW-6,14),"start");
    if (!cells.length) textAt(g,"aa-index",w/2,stackY+5,"Empty");
    const motion=m.items.find(op=>op.name===b.name && op.kind==="append");
    cells.forEach(([k,v],j)=>{
      const px=start+(j+.5)*unit, top=k===b.last;
      const ty=stackY-(top && motion?10*(1-t):0);
      const group=element(g,"g",{class:"aa-symbol "+(top?"top":""),"data-stack-index":k,
        "data-detail":b.name+"["+k+"] = "+fmt(v)});
      element(group,"rect",{x:px-box/2,y:ty-box/2,width:box,height:box,rx:6});
      textAt(group,"aa-symbol-value",px,ty+box*.2,v).style.fontSize=box*.6+"px";
      if (top) {
        const right=px+box/2+5;
        element(g,"path",{class:"aa-pair-arrow",d:"M"+right+" "+stackY+"l6 -4v8Z"});
        textAt(g,"aa-relation",right+10,stackY+5,"top","start");
      }
    });
  }
  const divider = row-4;
  line(g,"aa-pair-divider",14,divider,w-14,divider);
  // A loop variable's before/after values already appear in the caption.
  // Leave the comparison visible on the exact step that read the closer.
  const readChange = b.justRead && b.rule && m.activity?.kind === "variable" && m.activity.after === b.char;
  if (!m.answer && ((m.activity && !readChange) || m.check)) {
    drawDelta(m,g,w,h,row+15,now);
    return;
  }
  const rule = b.rule, answer = m.answer;
  if (answer || rule) {
    const good = answer ? answer.accepted : rule.match;
    const fields=answer?[["Program",fmt(answer.shown)],["Expected",fmt(answer.wanted)]]
      :[["Expected",rule.expected??"No opener"],["Read",b.char]];
    for(const [j,[label,value]] of fields.entries()){
      const center=w*(j===0 ? .26 : .74);
      textAt(g,"aa-index",center,row+20,label);
      const incorrect = !good && j === (answer ? 0 : 1);
      textAt(g,"aa-pair-value "+(incorrect?"bad":""),center,row+55,shortLabel(value,w*.4,24));
    }
    const comparison = answer
      ? {"data-expected":fields[1][1],"data-actual":fields[0][1]}
      : {"data-expected":fields[0][1],"data-read":fields[1][1]};
    const sign=element(g,"g",{"data-bracket-check":answer?"result":"input", ...comparison,
      class:"aa-pair-sign "+(good?"good":"bad")});
    const cy=row+45;
    for (const dy of [-3,3])line(sign,"",w/2-7,cy+dy,w/2+7,cy+dy);
    if (!good)line(sign,"",w/2-4,cy+9,w/2+4,cy-9);
  } else if (b.index !== null) {
    textAt(g,"aa-index",w/2,row+21,"Last read");
    textAt(g,"aa-pair-value",w/2,row+54,shortLabel(b.inputName+"["+b.index+"] = "+fmt(b.char),w-34,24));
  }
  ink.replaceChildren(g);
}
