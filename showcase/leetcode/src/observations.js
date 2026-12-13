// The two browser interpreters send the same operation records to the renderer.
function stepObserver(){
  const marks=new Map(),ids=new WeakMap();
  let serial=0,nextId=0,skipped=0,events=[];
  function identity(list){
    if(!ids.has(list))ids.set(list,++nextId);
    return ids.get(list);
  }
  function emit(op){events.push(op);if(events.length>32){events.shift();skipped++;}}
  function complete(site,ticket){
    const mark=marks.get(site.v);
    if(mark?.ticket!==ticket.v)return null;
    marks.delete(site.v);return mark;
  }
  function install(prefix){
    const bind=(name,fn)=>{Sk.builtins[prefix+name+"__"]=new Sk.builtin.func(fn);};
    bind("begin",site=>{
      marks.set(site.v,{ticket:++serial,reads:wallReadNumber,bases:otherBases,values:[],indices:[]});
      return new Sk.builtin.int_(serial);
    });
    bind("operand",(site,direct,value)=>{
      const mark=marks.get(site.v);
      if(mark){
        const number=value.ob$type===Sk.builtin.int_?compact(value):null;
        const hit=wallReadTail.at(-1);
        mark.indices.push(direct.v && wallReadNumber===mark.reads+1 && otherBases===mark.bases && hit && hit[1]===number?hit[0]:null);
        mark.values.push(number);mark.reads=wallReadNumber;mark.bases=otherBases;
      }
      return value;
    });
    bind("tested",(ticket,site,line,op,names,result)=>{
      const mark=complete(site,ticket);
      if(mark && mark.values.length===2 && !mark.values.includes(null) && result.ob$type===Sk.builtin.bool)
        emit({kind:"compare",line:line.v,op:op.v,values:mark.values,indices:mark.indices,result:!!result.v,names:names.v.map(v=>v.v)});
      return result;
    });
    const tail=list=>list.v.slice(-6).map(v=>compact(v));
    function argument(site,value){
      const mark=marks.get(site.v);
      if(mark?.list)Object.assign(mark,{before:tail(mark.list),size:mark.list.v.length});
      return value;
    }
    bind("argument",argument);
    bind("listbase",(site,value)=>{
      const mark=marks.get(site.v);
      if(mark && value.ob$type===Sk.builtin.list){mark.list=value;argument(site,value);}
      return value;
    });
    bind("called",(ticket,site,line,name,op,result)=>{
      const mark=complete(site,ticket),list=mark?.list;
      if(list)emit({kind:op.v,line:line.v,name:name.v,id:identity(list),value:compact(op.v==="append"?list.v.at(-1):result),
        before:mark.before,beforeSize:mark.size,after:tail(list),size:list.v.length});
      return result;
    });
    bind("returned",(line,owner,name,value)=>{
      emit({kind:"return",line:line.v,owner:owner.v,name:name.v,value:compact(value),valueType:value.tp$name});
      return value;
    });
    bind("slot",(line,name,list)=>{
      if(list.ob$type!==Sk.builtin.list)return list;
      // Only the transient subscript target is wrapped. Aliases keep the original list.
      const target=new Sk.builtin.list([]);
      target.mp$subscript=(...args)=>list.mp$subscript(...args);
      target.mp$ass_subscript=(key,value,...rest)=>{
        const at=key.ob$type===Sk.builtin.int_?(key.v<0?list.v.length+key.v:key.v):-1;
        const valid=Number.isSafeInteger(at) && at>=0 && at<list.v.length;
        const before=valid?compact(list.v[at]):null;
        const result=list.mp$ass_subscript(key,value,...rest);
        if(valid)emit({kind:"write",line:line.v,name:name.v,id:identity(list),index:at,before,after:compact(value)});
        return result;
      };
      return target;
    });
  }
  return {install,identity,flush(frame){
    if(events.length)frame.operations=events;
    if(skipped)frame.skippedOps=skipped;
    events=[];skipped=0;
  }};
}
