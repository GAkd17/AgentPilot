// Each reference is calculated once from the original input. Its indexed quantities
// are mathematical checkpoints a learner can bind to their own variables.
Object.assign(lessons,batchLessons);
const series=(label,values)=>({label,values});
const indicesBetween=(left,right)=>left<=right?[left,right]:[];
function int32Product(x,y){
  const v=x*y;
  if(v < -2147483648 || v > 2147483647)throw Error("This problem requires products to fit in a signed 32-bit integer.");
  return v===0?0:v;
}

function rainReference(a){
  const right=Array(a.length),water=[],prefix=[];
  for(let i=a.length-1,peak=0;i>=0;i--)right[i]=peak=Math.max(peak,a[i]);
  let left=0,total=0,deepest=0;
  a.forEach((value,i)=>{
    left=Math.max(left,value);
    water[i]=Math.min(left,right[i])-value;
    prefix[i]=total+=water[i];
    if(water[i]>water[deepest])deepest=i;
  });
  return {value:total,marks:[deepest],shape:"water",water,summary:"Trapped water totals "+total+".",
    series:{water:series("Water at index",water),prefix:series("Water through index",prefix)}};
}

function jumpReference(a,minimum){
  const parent=Array(a.length).fill(-1),distance=Array(a.length).fill(null),reach=[],can=[];
  distance[0]=0;
  let furthest=0;
  a.forEach((stride,i)=>{
    if(i<=furthest){
      const next=Math.max(furthest,i+stride);
      for(let j=furthest+1;j<=Math.min(next,a.length-1);j++){parent[j]=i;distance[j]=distance[i]+1;}
      furthest=next;
    }
    reach.push(furthest);can.push(distance[i]!==null);
  });
  const path=[];
  if(can.at(-1))for(let i=a.length-1;i>=0;i=parent[i])path.push(i);
  path.reverse();
  if(minimum && !path.length)throw Error("Jump Game II requires a reachable last index.");
  return {value:minimum?distance.at(-1):can.at(-1),marks:path.length?path:[furthest,furthest+1],shape:"path",
    summary:path.length?"A shortest path takes "+distance.at(-1)+" jump"+(distance.at(-1)===1?"":"s")+".":"Index "+(furthest+1)+" is the first unreachable position.",
    series:{reach:series("Farthest reach after index",reach),hops:series("Fewest jumps to index",distance),can:series("Can reach index",can)}};
}

function sumReference(a){
  let prefix=0,low=0,lowAt=0,best=-Infinity,start=0,end=0;
  const ending=[],bestThrough=[];
  a.forEach((v,i)=>{
    prefix+=v;ending.push(prefix-low);
    if(prefix-low>best){best=prefix-low;start=lowAt;end=i;}
    bestThrough.push(best);
    if(prefix<low){low=prefix;lowAt=i+1;}
  });
  return {value:best,marks:indicesBetween(start,end),shape:"span",summary:"Indices "+start+" to "+end+" sum to "+best+".",
    series:{ending:series("Best sum ending at index",ending),prefix:series("Best sum through index",bestThrough)}};
}

function colorsReference(a){
  const counts=[0,0,0];for(const v of a)counts[v]++;
  const output=a.map((_,i)=>i<counts[0]?0:i<counts[0]+counts[1]?1:2);
  return {value:output,marks:[],shape:"colors",summary:"Color counts   "+counts.join(", ")+".",
    series:{slot:series("Sorted color at index",output),partition:{label:"Colors before index are 0s then 1s"}}};
}

function consecutiveReference(a){
  const seen=new Set(a),lengths=new Map();
  let best=0,start=null;
  for(const v of seen){
    if(seen.has(v-1))continue;
    let end=v;while(seen.has(end+1))end++;
    const n=end-v+1;
    if(n>best){best=n;start=v;}
    for(let x=v;x<=end;x++)lengths.set(x,n);
  }
  const used=new Set(),marks=[];
  a.forEach((v,i)=>{if(v>=start && v<start+best && !used.has(v)){marks.push(i);used.add(v);}});
  return {value:best,marks,shape:"selection",summary:best?"The values "+start+" through "+(start+best-1)+" form a run of "+best+".":"The input has no values.",
    series:{run:series("Run length containing value at index",a.map(v=>lengths.get(v)))}};
}

function frequencyReference(a,single){
  const counts=new Map(),running=[],prefixCounts=new Map();
  let xor=0;
  for(const v of a){counts.set(v,(counts.get(v)||0)+1);running.push(xor^=v);}
  const hits=[...counts].filter(([,n])=>single?n===1:n>a.length/2);
  if(hits.length!==1 || single && [...counts.values()].some(n=>n!==1 && n!==2))
    throw Error(single?"Use exactly one singleton and two copies of each other value.":"Use an input with a strict majority.");
  const [value,count]=hits[0],marks=[];
  a.forEach((v,i)=>{if(v===value)marks.push(i);});
  const frequency=[],majorities=[];
  let leader=value;
  a.forEach((v,i)=>{
    const n=(prefixCounts.get(v)||0)+1;
    prefixCounts.set(v,n);
    if(n>(prefixCounts.get(leader)||0))leader=v;
    frequency.push(n);
    majorities.push(prefixCounts.get(leader)>(i+1)/2?leader:null);
  });
  return {value,marks,shape:"selection",summary:value+" occurs "+count+(count===1?" time":" times")+" in "+a.length+" positions.",
    series:single?{xor:series("XOR through index",running)}:{count:series("Occurrences of current value so far",frequency),
      majority:series("Strict majority through index",majorities)}};
}

function productReference(a){
  let high=1,low=1,startH=0,startL=0,best=-Infinity,first=0,last=0;
  const ending=[],prefix=[];
  a.forEach((x,i)=>{
    const choices=[[x,i],[int32Product(high,x),startH],[int32Product(low,x),startL]];
    choices.sort((a,b)=>a[0]-b[0]);
    [low,startL]=choices[0];[high,startH]=choices[2];
    ending.push(high);
    if(high>best){best=high;first=startH;last=i;}
    prefix.push(best);
  });
  return {value:best,marks:indicesBetween(first,last),shape:"span",summary:"Indices "+first+" to "+last+" have product "+best+".",
    series:{ending:series("Best product ending at index",ending),prefix:series("Best product through index",prefix)}};
}

function robberyReference(a){
  const dp=[0],picked=[];
  for(let i=0;i<a.length;i++)dp.push(Math.max(dp[i],(dp[i-1]??0)+a[i]));
  for(let n=a.length;n>0;){
    if(dp[n]===dp[n-1])n--;
    else{picked.push(n-1);n-=2;}
  }
  picked.reverse();
  return {value:dp.at(-1),marks:picked,shape:"houses",summary:"A choice of "+picked.length+" nonadjacent houses totals "+dp.at(-1)+".",
    series:{prefix:series("Best nonadjacent sum through index",dp.slice(1))}};
}

function excludedReference(a){
  const out=Array(a.length),left=[],right=[];
  for(let i=0,p=1;i<a.length;i++){left[i]=p;p=int32Product(p,a[i]);}
  for(let i=a.length-1,p=1;i>=0;i--){right[i]=p;out[i]=int32Product(left[i],p);p=int32Product(p,a[i]);}
  return {value:out,marks:[],shape:"products",summary:"Each output skips its own position.",
    series:{slot:series("Product except at index",out),left:series("Product before index",left),right:series("Product after index",right)}};
}

function increasingReference(a){
  const tails=[],parent=[],ending=[],prefix=[];
  a.forEach((v,i)=>{
    let lo=0,hi=tails.length;
    while(lo<hi){const mid=(lo+hi)>>1;if(a[tails[mid]]<v)lo=mid+1;else hi=mid;}
    parent[i]=lo?tails[lo-1]:-1;tails[lo]=i;ending[i]=lo+1;prefix[i]=tails.length;
  });
  const marks=[];for(let i=tails.at(-1);i>=0;i=parent[i])marks.push(i);
  marks.reverse();
  return {value:tails.length,marks,shape:"path",summary:"These "+tails.length+" positions form a strictly increasing subsequence.",
    series:{ending:series("LIS length ending at index",ending),prefix:series("LIS length through index",prefix)}};
}

function partitionReference(a){
  const total=a.reduce((s,v)=>s+v,0),half=total/2,marks=[],prefix=[];
  if(total%2)return {value:false,marks,shape:"selection",summary:"An odd total of "+total+" cannot be split equally.",
    series:{prefix:series("Prefix can make half the total",a.map(()=>false))}};
  const at=new Int32Array(half+1).fill(-1);at[0]=-2;
  a.forEach((v,i)=>{
    for(let n=half;n>=v;n--)if(at[n]===-1 && at[n-v]!==-1)at[n]=i;
    prefix.push(at[half]!==-1);
  });
  if(at[half]!==-1)for(let n=half;n>0;n-=a[at[n]])marks.push(at[n]);
  marks.reverse();
  return {value:at[half]!==-1,marks,shape:"selection",summary:marks.length?"The selected group and its complement each total "+half+".":"No subset sums to "+half+".",
    series:{prefix:series("Prefix can make half the total",prefix)}};
}

function subarrayReference(a,k){
  let sum=0,count=0,marks=[];
  const frequency=new Map([[0,1]]),first=new Map([[0,0]]),prefix=[],sums=[];
  a.forEach((v,i)=>{
    sum+=v;
    if(!marks.length && first.has(sum-k))marks=[first.get(sum-k),i];
    count+=frequency.get(sum-k)||0;
    frequency.set(sum,(frequency.get(sum)||0)+1);
    if(!first.has(sum))first.set(sum,i+1);
    prefix.push(count);sums.push(sum);
  });
  return {value:count,marks,shape:"span",summary:count+" matching subarray"+(count===1?"":"s")+(marks.length?". One spans indices "+marks[0]+" to "+marks[1]+".":"."),
    series:{prefix:series("Matching subarrays through index",prefix),sum:series("Prefix sum through index",sums)}};
}

const batchReferences={42:rainReference,45:a=>jumpReference(a,true),53:sumReference,55:a=>jumpReference(a,false),
  75:colorsReference,128:consecutiveReference,136:a=>frequencyReference(a,true),152:productReference,
  169:a=>frequencyReference(a,false),198:robberyReference,238:excludedReference,300:increasingReference,
  416:partitionReference,560:subarrayReference};

function gradeBatch(lesson,ref,result){
  const expected=ref.value,a=lesson.contract,mutable=a==="inplace";
  let mismatch=-1,ok=false,feedback=ref.summary;
  if(a==="array" || mutable){
    const items=mutable?result.finalValues:result.outputValues, size=mutable?result.finalLength:result.outputLength;
    if(!Array.isArray(items))feedback="Return an array of integer values.";
    else if(size!==expected.length)feedback="The "+(mutable?"input":"returned array")+" has length "+size+". Expected "+expected.length+".";
    else{
      mismatch=expected.findIndex((value,i)=>value!==items[i] || result.nonInteger===i);
      ok=mismatch===-1;
      if(!ok)feedback="Index "+mismatch+" holds "+fmt(items[mismatch],22)+(result.nonInteger===mismatch?" ("+result.nonIntegerType+")":"")+". Expected "+expected[mismatch]+".";
    }
  }else{
    ok=result.returnType===a && result.actual===expected;
    if(!ok)feedback="Returned "+fmt(result.actual,26)+(result.returnType!==a?" ("+(result.returnType??"None")+")":"")+". Expected "+fmt(expected)+". "+ref.summary;
  }
  return {...result,expected,mismatch,feedback,status:ok?"pass":"wrong"};
}
