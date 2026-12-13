function preparePrices(m,frame){
  m.difference=frame.priceDifference;
  m.subtraction=m.answer?null:frame.subtraction;
  m.scaleMax=frame.inputMax||1;
  if(!m.answer)return;
  // The judge's witness refers to the original prices, even if the program reordered its input.
  const input=emptyFrame(frame.originalPrices),prices=new Map(input.bars);
  m.difference=m.answer.optimal;m.n=input.n;m.lastIndex=null;
  if(m.difference)for(const [i,v] of [m.difference.buy,m.difference.sell])prices.set(i,v);
  m.bars=[...prices].sort((a,b)=>a[0]-b[0]);
}

function drawPrices(now){
  const m=model,d=m.difference,w=stage.clientWidth,h=stage.clientHeight;
  if(!w||!h)return;
  stage.setAttribute("viewBox","0 0 "+w+" "+h);
  const g=document.createDocumentFragment(),bars=m.bars.filter(([,v])=>Number.isFinite(v));
  const left=41,right=w-22,top=64,bottom=h-41;
  const low=Math.min(0,...bars.map(r=>r[1])),high=Math.max(m.scaleMax,...bars.map(r=>r[1]));
  const y=v=>bottom-(v-low)*(bottom-top)/(high-low||1);
  const x=i=>m.n>1?left+i/(m.n-1)*(right-left):(left+right)/2;
  const price=new Map(bars);
  const pair=d && [d.buy,d.sell].every(([i,v])=>price.get(i)===v)?d:null;
  const picked=new Set(pair?[pair.buy[0],pair.sell[0]]:[m.lastIndex]);
  const baseline=y(0);
  line(g,"aa-ground",left,baseline,right,baseline);
  textAt(g,"aa-index",left-9,baseline+4,"0","end");
  textAt(g,"aa-index",12,h-6,"Index","start");
  if(bars.length<m.n)textAt(g,"aa-index",right,h-6,bars.length+" of "+m.n+" prices","end");

  const ticks=new Set(),valued=new Set();
  const numericDays=bars.map(r=>r[0]);
  // Keep the time axis proportional and give directly observed days label priority.
  for(const i of [...picked,0,m.n-1,...numericDays]){
    if(!price.has(i))continue;
    if([...ticks].every(j=>Math.abs(x(i)-x(j))>Math.max(labelWidth(String(j),13),labelWidth(String(i),13))+9))ticks.add(i);
    if([...valued].every(j=>Math.abs(x(i)-x(j))>Math.max(labelWidth(String(price.get(j)),15),labelWidth(String(price.get(i)),15))+6 || Math.abs(y(price.get(j))-y(price.get(i)))>23))valued.add(i);
  }
  for(const [i,v] of bars){
    const xx=x(i),yy=y(v),active=picked.has(i);
    const group=element(g,"g",{"data-price-index":i,"data-detail":"prices["+i+"] = "+v});
    line(group,"aa-price-stem",xx,baseline,xx,yy);
    element(group,"circle",{class:"aa-price-mark"+(active?" aa-price-active":""),cx:xx,cy:yy,r:active?4.7:3});
    if(valued.has(i))textAt(group,"aa-index",xx,yy-10,shortLabel(v,66,14));
    if(ticks.has(i))textAt(group,"aa-index",xx,bottom+20,i);
  }
  if(pair){
    const [buy,sell]=[pair.buy[0],pair.sell[0]],a=x(buy),b=x(sell),yy=34;
    const direction=Math.sign(b-a),style=buy<sell?"aa-trade":"aa-trade aa-out-of-order";
    for(const [i,v] of [pair.buy,pair.sell])line(g,"aa-day-guide",x(i),yy+5,x(i),y(v)-23);
    if(direction){
      line(g,style,a,yy,b,yy);
      const head=Math.min(7,Math.abs(b-a)/2);
      element(g,"path",{class:style,d:"M "+(b-direction*head)+" "+(yy-4)+" L "+b+" "+yy+" L "+(b-direction*head)+" "+(yy+4)});
    }
    if(Math.abs(a-b)>Math.max(labelWidth("Buy",14),labelWidth("Sell",14))+12){
      textAt(g,"aa-relation",a,yy-10,"Buy");textAt(g,"aa-relation",b,yy-10,"Sell");
    }else{
      const label=buy===sell?"Same index "+buy:buy<sell?"Buy ["+buy+"] → sell ["+sell+"]":"Sell ["+sell+"] ← buy ["+buy+"]";
      textAt(g,"aa-relation",w/2,yy-10,shortLabel(label,w-20,14));
    }
    const t=clamp((now-started)/340,0,1);
    if(t<1 && direction && !m.answer){
      element(g,"circle",{class:"aa-price-active",cx:mix(a,b,t),cy:yy,r:3.6});animation=requestAnimationFrame(draw);
    }
  }
  ink.replaceChildren(g);
}
