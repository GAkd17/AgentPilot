import ast
import builtins
import json
import sys

from measure import measure_source
from observations import StepObservations
from catalog import BATCH
from extended import EXTENDED
from structures import DESIGN, MUTATING, validate_input, arguments, normalize_result
from structure_trace import StructureTrace, submission_environment, design_run
from answers import reference, matches, equivalent


class TraceLimit(BaseException):
    pass


def instrument(source, measurement_prefix="", lookups=False, structured=False):
    tree = ast.parse(source, filename="submission.py")
    prefix = "__atlas_"
    while prefix in source:
        prefix = "_" + prefix
    probe, iter_probe = prefix + "index__", prefix + "iter__"
    lines = source.splitlines(keepends=True)
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line))

    def offset(row, col):
        if sys.platform == "brython":
            return starts[row - 1] + col
        return starts[row - 1] + len(lines[row - 1].encode()[:col].decode())

    openings, closings, branches, repeatable = {}, {}, {}, set()
    def wrap(expr,left,right):
        a,b=offset(expr.lineno,expr.col_offset),offset(expr.end_lineno,expr.end_col_offset)
        openings.setdefault(str(a), []).append((b-a,left))
        closings.setdefault(str(b), []).append((b-a,right))
    for node in ast.walk(tree):
        if (lookups and isinstance(node, ast.Compare) and len(node.ops)==1
                and isinstance(node.ops[0], (ast.In,ast.NotIn)) and isinstance(node.comparators[0], ast.Name)):
            # Keep Python's membership operator and its evaluation order intact.
            site=offset(node.lineno,node.col_offset)
            wrap(node.left,probe+"key__((", "), "+str(site)+")")
            suffix="), "+", ".join(repr(v) for v in (site,node.comparators[0].id,isinstance(node.ops[0],ast.NotIn)))+")"
            wrap(node,probe+"lookup__((",suffix)
        if isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
            repeatable.add(node.lineno)
            # A multi-line loop visits its header between body executions.
            # Brython can emit extra same-line events for builtins such as max.
            if not structured and len(node.body) == 1:
                repeatable.add(node.body[0].lineno)
        if not structured and isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            repeatable.update(range(node.lineno, node.end_lineno + 1))
        if isinstance(node, (ast.If, ast.While)) and node.test.end_lineno == node.lineno and node.body[0].lineno > node.lineno:
            branches[str(node.lineno)] = (node.body[0].lineno, node.body[-1].end_lineno)
        if isinstance(node,(ast.For,ast.comprehension)):
            expr=node.iter
            name, enumerated, label = "", False, ""
            if isinstance(expr,ast.Name):
                name=expr.id
            elif (isinstance(expr,ast.Call) and isinstance(expr.func,ast.Name) and expr.func.id=="enumerate"
                  and len(expr.args)==1 and not expr.keywords and isinstance(expr.args[0],ast.Name)):
                name, enumerated = expr.args[0].id, True
                if isinstance(node.target,(ast.Tuple,ast.List)) and isinstance(node.target.elts[0],ast.Name):
                    label=node.target.elts[0].id
            if name:
                wrap(expr,iter_probe+"((", "), "+", ".join(repr(v) for v in (name,enumerated,label))+")")
        if not isinstance(node, ast.Subscript):
            continue
        base = node.value
        if measurement_prefix and isinstance(base, ast.Call) and isinstance(base.func, ast.Name) and base.func.id == measurement_prefix+"base__":
            base = base.args[0]
        elif measurement_prefix and isinstance(base,ast.Call) and isinstance(base.func,ast.Name) and base.func.id==measurement_prefix+"slot__":
            base=base.args[-1]
        if structured and isinstance(base,ast.Subscript) and not isinstance(node.slice,(ast.Slice,ast.Tuple)):
            site = str(offset(node.lineno,node.col_offset)) + "_" + str(offset(node.end_lineno,node.end_col_offset))
            wrap(base,probe+"row__("+repr(site)+", (","))")
            wrap(node.slice,probe+"col__("+repr(site)+", (","), "+str(isinstance(node.ctx,ast.Store))+")")
        if not isinstance(base, ast.Name):
            continue
        index = node.slice
        if isinstance(index, (ast.Slice, ast.Tuple)) or not getattr(index, "end_lineno", None):
            continue
        label = index.id if isinstance(index, ast.Name) else ""
        mode = "write" if isinstance(node.ctx, (ast.Store,ast.Del)) else "read"
        suffix = "), " + ", ".join(repr(v) for v in (base.id, label, mode)) + ")"
        wrap(index,probe+"((",suffix)
    parts, cursor = [], 0
    for pos in sorted(int(k) for k in set(openings) | set(closings)):
        parts.append(source[cursor:pos])
        parts.extend(s for _,s in sorted(closings.get(str(pos), [])))
        parts.extend(s for _,s in sorted(openings.get(str(pos), []), reverse=True))
        cursor = pos
    parts.append(source[cursor:])
    return compile("".join(parts), "submission.py", "exec"), probe, iter_probe, branches, repeatable


def compact(value, depth=0):
    if value is None or type(value) in (bool,int,float,str):
        if isinstance(value, int) and abs(value)>9007199254740991:
            return str(value)
        if isinstance(value,float) and not -float("inf")<value<float("inf"):
            return str(value)
        return value[:150] if isinstance(value,str) else value
    if depth<2 and isinstance(value,(list,tuple)):
        items = [compact(v,depth+1) for v in value[:10]]
        return items + (["…"] if len(value)>10 else [])
    if depth<2 and isinstance(value,dict):
        result = {}
        for i,(key,item) in enumerate(value.items()):
            if i>=8:
                break
            if type(key) in (int,str):
                result[str(key)[:35]]=compact(item,depth+1)
        return result
    return type(value).__name__


def best_container(heights):
    a, b, best = 0, len(heights)-1, 0
    optimal = [a, b]
    while a<b:
        area=(b-a)*min(heights[a],heights[b])
        if area>best:
            best, optimal = area, [a,b]
        if heights[a]<=heights[b]:
            a+=1
        else:
            b-=1
    return best, optimal


class Recorder:
    def __init__(self, heights, emit, branches, repeatable, debug_output=None, suspend=False, problem=11):
        self.heights, self.emit = heights, emit
        self.branches, self.repeatable = branches, repeatable
        self.stack, self.pending, self.history = [], {}, {}
        self.batch, self.count, self.last = [], 0, 0
        self.busy = False
        self.debug_output = debug_output
        self.suspend = suspend
        self.known_indices = set()
        self.activations, self.serial = {}, 0
        self.last_reads = []
        self.problem=problem
        self.batch_lesson = problem in BATCH or problem in EXTENDED
        self.structure = None
        self.observer=StepObservations(self,compact) if problem in (35,739) or self.batch_lesson else None
        self.lookup_keys, self.lookups = {}, {}
        self.read_number, self.other_bases, self.wall_reads, self.measurement = 0, 0, [], None
        self.price_difference, self.subtraction = None, None

    def lookup_key(self, value, site):
        if self.stack and type(value) in (int,str):
            self.lookup_keys[id(self.stack[-1]),site]=compact(value)
        return value

    def lookup_result(self, result, site, name, negative):
        if self.stack:
            frame=self.stack[-1]
            key=self.lookup_keys.pop((id(frame),site),None)
            table=frame.f_locals.get(name,frame.f_globals.get(name))
            if key is not None and type(table) is dict:
                self.lookups[id(frame)]={"name":name,"key":key,"found":not result if negative else bool(result)}
        return result

    def observed_wall(self, key, value):
        self.read_number += 1
        self.wall_reads = (self.wall_reads + [[key, value]])[-2:]

    def tick(self, fn):
        return (self.read_number, self.other_bases) if fn is min or fn is max else None

    def start_difference(self):
        return self.read_number,self.other_bases

    def difference(self,line,start,result):
        if (self.read_number==start[0]+2 and self.other_bases==start[1] and type(result) is int
                and all(type(r[1]) is int for r in self.wall_reads)):
            sell,buy=self.wall_reads
            if sell[1]-buy[1]==result:
                self.price_difference=dict(line=line,buy=buy[:],sell=sell[:],profit=result)
                self.subtraction=None
        return result

    def subtract(self,line,left,right):
        result=left-right
        if type(left) is int and type(right) is int:
            self.subtraction=dict(line=line,left=compact(left),right=compact(right),result=compact(result))
            self.price_difference=None
        return result

    def base(self, value):
        if value is not self.heights:
            self.other_bases += 1
        return value

    def level(self, start, value):
        pair = None
        if start and self.read_number-start[0] == 2 and self.other_bases==start[1] and type(value) in (int,float):
            a,b = self.wall_reads
            if a[0] != b[0] and all(type(r[1]) in (int,float) for r in (a,b)):
                pair = [a[:],b[:]]
        return value, pair

    def product(self, line, expression, height_first, left, right):
        height, pair = left if height_first else right
        width = right if height_first else left
        result = height*width if height_first else width*height
        if pair and type(width) in (int,float) and abs(width) <= 9007199254740991:
            factors = [height,width] if height_first else [width,height]
            self.measurement = dict(line=line, expression=expression, width=width, walls=pair,
                                    factors=factors, result=compact(result))
        return result

    def index(self, key, base, label, mode):
        if self.stack and type(key) in (int,str):
            frame=self.stack[-1]
            slot=self.pending.get(id(frame))
            if slot is not None:
                scope = frame.f_locals
                value = scope[base] if base in scope else frame.f_globals.get(base)
                access=[base,key if type(key) is int else key[:45],label,mode,value is self.heights]
                if mode=="read" and value is self.heights and type(key) is int and -len(value)<=key<len(value):
                    actual=compact(value[key])
                    self.observed_wall(key % len(value), actual)
                    if self.debug_output is not None:
                        access.append(actual)
                if self.problem!=11 and value is self.heights and type(key) is int:
                    if len(access)<6:
                        access.append(None)
                    access.append(key if key>=0 else len(value)+key)
                if len(slot[1])<24:
                    slot[1].append(access)
        return key

    def iterated(self, iterable, name, enumerated, label):
        if not self.stack:
            return iterable
        frame=self.stack[-1]
        scope=frame.f_locals
        source=scope[name] if name in scope else frame.f_globals.get(name)
        if source is not self.heights:
            return iterable
        if enumerated:
            factory=scope.get("enumerate",frame.f_globals.get("enumerate",builtins.enumerate))
            if factory is not builtins.enumerate:
                return iterable
        elif iterable is not self.heights:
            return iterable
        def observe():
            for i,item in enumerate(iterable):
                if self.stack:
                    slot=self.pending.get(id(self.stack[-1]))
                    if slot is not None:
                        value=compact(item[1] if enumerated else item)
                        self.observed_wall(i,value)
                        if len(slot[1])<24:
                            access=[name,i,label,"read",True]
                            if self.debug_output is not None:
                                access.append(value)
                            slot[1].append(access)
                yield item
        return observe()

    def flush(self):
        if self.batch:
            self.emit({"type":"frames","frames":self.batch})
            self.batch=[]

    def record(self,frame,line,kind,reads=None,returned=None,condition=None):
        if self.count>=1200:
            self.flush()
            raise TraceLimit()
        fid=id(frame)
        reads=reads or []
        recent=self.history.setdefault(fid,[])
        recent.extend(r for r in reads if r[4] and r[3]=="read" and type(r[1]) is int)
        del recent[:-2]
        n=len(self.heights)
        indices=set(range(n)) if n<=34 or self.problem==75 and n<=300 else {round(i*(n-1)/29) for i in range(30)}
        for r in recent:
            if -n<=r[1]<n:
                indices.add(r[1]%n)
        if self.problem!=11:
            for r in reads:
                if r[4] and type(r[1]) is int:
                    i=r[6] if len(r)>6 else r[1]
                    if 0<=i<n:
                        indices.add(i)
        if self.measurement:
            indices.update(i for i,_ in self.measurement["walls"] if 0<=i<n)
        if self.price_difference:
            indices.update(i for i,_ in (self.price_difference["buy"],self.price_difference["sell"]) if 0<=i<n)
        variables={}
        for key,v in frame.f_locals.items():
            if key.startswith(("__","$",".")) or key=="self" or callable(v) or type(v).__name__ in ("module", "_SpecialGenericAlias","GenericAlias"):
                continue
            if len(variables)>=24:
                break
            variables[key]=compact(v)
        local_indices=set()
        if self.batch_lesson:
            local_indices={v for k,v in frame.f_locals.items() if k in variables and type(v) is int}
            indices.update(i for i in local_indices if 0<=i<n)
        event={"line":line,"kind":kind,"fn":frame.f_code.co_name,"fid":str(self.activations.get(fid,fid) if self.batch_lesson else fid),"vars":variables,
               "reads":reads,"pair":[r[:] for r in recent],"n":n,
               "bars":[[i,compact(self.heights[i])] for i in sorted(indices)]}
        if self.observer and self.observer.events:
            event["operations"],self.observer.events=self.observer.events,[]
            if self.observer.skipped:
                event["skippedOps"],self.observer.skipped=self.observer.skipped,0
        if self.debug_output is not None:
            self.last_reads.extend(r for r in reads if r[4] and r[3]=="read" and type(r[1]) is int)
            del self.last_reads[:-2]
            self.known_indices.update((r[0],r[2]) for r in reads if r[4] and r[2])
            scope=frame.f_locals
            if self.batch_lesson:
                event["types"]={k:type(scope[k]).__name__ for k in variables}
                event["sizes"]={k:len(scope[k]) for k in variables if type(scope[k]) in (list,tuple,dict,set,frozenset)}
                event["listIds"]={k:self.observer.identity(scope[k]) for k in variables if type(scope[k]) is list}
                for k in variables:
                    if type(scope[k]) in (set,frozenset):
                        from itertools import islice
                        v=scope[k]
                        variables[k]=[compact(x) for x in islice(v,12)]+(["…"] if len(v)>12 else [])
            sequences={}
            for key in variables:
                value=scope.get(key)
                if type(value) in (list,tuple) and value is not self.heights and len(value)>(18 if self.problem==11 else 10):
                    size=len(value)
                    sampled={round(i*(size-1)/(min(30,size)-1)) for i in range(min(30,size))}
                    if self.batch_lesson:
                        list_id=event["listIds"].get(key)
                        sampled.update(i for i in local_indices if 0<=i<size)
                        sampled.update(op["index"] for op in event.get("operations",[]) if op["kind"]=="write" and op["id"] is not None and op["id"]==list_id and op["index"]<size)
                    describe=self.structure.preview if self.structure else compact
                    sequences[key]={"n":size,"bars":[[i,describe(value[i])] for i in sorted(sampled) if self.structure or type(value[i]) in (int,float,bool)]}
            if self.problem==1 or self.batch_lesson:
                maps={}
                for name in (() if self.structure else variables):
                    table=scope.get(name)
                    if type(table) is dict:
                        entries=[]
                        for i,(k,v) in enumerate(table.items()):
                            if i==8:
                                break
                            if type(k) in (int,str,bool):
                                entries.append([compact(k),compact(v)])
                        maps[name]={"size":len(table),"entries":entries}
                event["maps"]=maps
                lookup=self.lookups.pop(fid,None)
                if lookup:
                    event["lookup"]=lookup
            event.update(pair=self.last_reads[:], depth=max(1,len(self.stack)), stdout=self.debug_output.text,
                         sequences=sequences,
                         inputNames=[k for k in variables if scope.get(k) is self.heights],
                         pointers={k:scope[k] for base,k in self.known_indices
                                   if scope.get(base,frame.f_globals.get(base)) is self.heights and type(scope.get(k)) is int})
        if self.structure:
            self.structure.capture(event,frame,self.stack,self.observer)
        if self.measurement is not None:
            event["measurement"] = self.measurement
            self.measurement = None
        if self.price_difference is not None:
            event["priceDifference"]=self.price_difference
            self.price_difference=None
        if self.subtraction is not None:
            event["subtraction"]=self.subtraction
            self.subtraction=None
        if condition is not None:
            event["condition"]=condition
        if kind=="return":
            event["value"]=compact(returned)
        self.count+=1
        self.last=line
        self.batch.append(event)
        if self.suspend or self.count==1 or len(self.batch)>=12:
            self.flush()

    def trace(self,frame,event,arg):
        if self.busy or frame.f_code.co_filename!="submission.py":
            return None
        # A resumed comprehension can report several synthetic calls on one source line.
        if self.structure and frame.f_code.co_name in ("<genexpr>", "<listcomp>", "<dictcomp>", "<setcomp>"):
            return None
        self.busy=True
        try:
            fid=id(frame)
            if event=="call":
                self.serial+=1
                self.activations[fid]=self.serial
                self.stack.append(frame)
                self.history[fid]=[]
                if self.debug_output is None:
                    self.record(frame,frame.f_lineno,"call")
            elif event in ("line","exception","return"):
                prev=self.pending.get(fid)
                if sys.platform=="brython" and event=="line" and prev and prev[0]==frame.f_lineno and prev[0] not in self.repeatable:
                    return self.trace
                prev=self.pending.pop(fid,None)
                if self.debug_output is not None:
                    if event=="exception" and prev:
                        self.record(frame,prev[0],"exception",prev[1])
                    elif event=="line" or event=="return" and prev:
                        # The next executed line in this invocation tells us
                        # whether the body ran. Never evaluate a test twice.
                        condition=None
                        if prev and event=="line" and prev[0]!=frame.f_lineno:
                            bounds=self.branches.get(str(prev[0]))
                            if bounds:
                                condition=bounds[0]<=frame.f_lineno<=bounds[1]
                        self.record(frame,frame.f_lineno if event=="line" else prev[0],
                                    "before" if event=="line" else "end",prev[1] if prev else [],condition=condition)
                elif prev:
                    bounds=self.branches.get(str(prev[0]))
                    decision=None
                    if bounds and event=="line" and prev[0]!=frame.f_lineno:
                        decision=bounds[0]<=frame.f_lineno<=bounds[1]
                    self.record(frame,prev[0],"return" if event=="return" else "line",prev[1],arg,decision)
                if event=="line":
                    self.pending[fid]=(frame.f_lineno,[])
                elif event=="return":
                    if self.stack and id(self.stack[-1])==fid:
                        self.stack.pop()
                    self.history.pop(fid,None)
            return self.trace
        finally:
            self.busy=False


class Output:
    def __init__(self):
        self.text=""
    def write(self,value):
        self.text+=str(value)[:max(0,2500-len(self.text))]
        return len(value)
    def flush(self):
        pass


def judge_structure(spec, raw, result, args, nodes, expected, entry, trace, output):
    number = spec["id"]
    preview = trace.structure.preview
    answer = expected["value"]
    error = None
    try:
        if number == 287 and not equivalent(args[0], raw["nums"]):
            raise ValueError("The input array changed. This problem requires preserving it.")
        actual = normalize_result(number,result,args,nodes)
        ok = matches(number,actual,answer,raw,result)
    except (TypeError, ValueError, IndexError, KeyError, AttributeError, RecursionError) as exc:
        error = str(exc)[:170]
        actual, ok = result, False
    mismatch = -1
    shown, wanted = preview(actual),preview(answer)
    if not ok and not error and "slot" in expected["series"] and type(actual) in (tuple,list):
        mismatch = next((i for i,(a,b) in enumerate(zip(actual,answer)) if not equivalent(a,b,number==295)),
                        min(len(actual),len(answer)))
        shown = preview(actual[mismatch]) if mismatch < len(actual) else "missing"
        wanted = preview(answer[mismatch]) if mismatch < len(answer) else "no entry"
    output_id = trace.observer.identity(actual) if type(actual) is list else None
    return dict(type="done",status="submitted",accepted=ok,entry=entry,actual=preview(actual),
                expected=preview(answer),returnType=type(result).__name__,outputId=output_id,
                mismatch=mismatch,shown=shown,wanted=wanted,issue=error,stdout=output.text)


def run_submission(raw,source,emit,debug=False,suspend=False,problem=11,target=None):
    if problem in EXTENDED:
        spec = EXTENDED[problem]
        try:
            if not isinstance(raw,dict):
                raw = {spec["fields"][0]:raw}
            validate_input(spec,raw)
            args, nodes = arguments(spec,raw)
            expected = reference(problem,raw)
        except (ValueError, TypeError, KeyError, IndexError, OverflowError, RecursionError) as exc:
            emit(dict(type="done",status="input",message="Check input. "+str(exc)[:170]))
            return
        emit(dict(type="reference",reference=expected))
        first = args[0]
        if problem == 207:
            first = list(range(args[0]))
        heights = first if type(first) in (list,str) else []
        if problem == 23:
            heights = []
        run_code(raw,source,emit,debug,suspend,problem,heights,args,spec["method"],
                 dict(zip(spec["params"],args)),spec,nodes,expected)
        return
    contract=BATCH.get(problem,{})
    input_name=contract.get("argument") or {11:"height",121:"prices",739:"temperatures"}.get(problem,"nums")
    method=contract.get("method") or {1:"twoSum",11:"maxArea",35:"searchInsert",121:"maxProfit",283:"moveZeroes",739:"dailyTemperatures"}[problem]
    target_name=contract.get("targetName","target")
    has_target=problem in (1,35) or "targetName" in contract
    if isinstance(raw,dict):
        target=raw.get(target_name,target)
        raw=raw.get(input_name)
    minimum,limit,low,high=contract.get("bounds") or ({11:(2,100000,0,10000),121:(1,100000,0,10000),1:(2,10000,-10**9,10**9),
                              35:(1,10000,-10000,10000),283:(1,10000,-2**31,2**31-1),739:(1,100000,30,100)})[problem]
    target_low,target_high=contract.get("targetBounds",(low,high))
    if (not isinstance(raw,list) or not minimum<=len(raw)<=limit or any(type(h) is not int or not low<=h<=high for h in raw)
            or has_target and (type(target) is not int or not target_low<=target<=target_high)
            or problem==35 and any(raw[i-1]>=raw[i] for i in range(1,len(raw)))):
        message="Enter 2–100,000 integer heights between 0 and 10,000." if problem==11 else "Check the integer input for this problem."
        emit({"type":"done","status":"input","message":message})
        return
    heights=list(raw)
    args=(heights,target) if has_target else (heights,)
    params={input_name:heights}
    if has_target:
        params[target_name]=target
    run_code(raw,source,emit,debug,suspend,problem,heights,args,method,params)


def run_code(raw,source,emit,debug,suspend,problem,heights,args,method,params,spec=None,nodes=None,expected=None):
    from typing import List, Optional
    output=Output()
    trace=None
    old_out, old_err=sys.stdout, sys.stderr
    try:
        try:
            prepared, measurement_prefix=measure_source(source,problem)
            code, probe, iter_probe, branches, repeatable=instrument(prepared, measurement_prefix, problem==1, bool(spec))
        except Exception:
            # Report syntax and coordinates from the editor if a probe cannot be compiled.
            measurement_prefix=""
            code, probe, iter_probe, branches, repeatable=instrument(source)
        trace=Recorder(heights,emit,branches,repeatable,output if debug else None,suspend,problem)
        answered=True
        entry="result"
        env={"__name__":"__main__","List":List,"Optional":Optional,
             probe:trace.index,iter_probe:trace.iterated}
        if spec:
            trace.structure=StructureTrace(spec,args,nodes,compact)
            trace.observer.compact=trace.structure.preview
            env.update(submission_environment())
            env.update({probe+"row__":trace.structure.row,probe+"col__":trace.structure.column})
        env.update(params)
        if problem==1:
            env.update({probe+"key__":trace.lookup_key,probe+"lookup__":trace.lookup_result})
        if measurement_prefix:
            if trace.observer:
                env.update(trace.observer.bindings(measurement_prefix))
            env.update({measurement_prefix+"tick__":trace.tick,measurement_prefix+"base__":trace.base,
                        measurement_prefix+"level__":trace.level,measurement_prefix+"mul__":trace.product,
                        measurement_prefix+"start__":trace.start_difference,measurement_prefix+"difference__":trace.difference,
                        measurement_prefix+"subtract__":trace.subtract})
        sys.stdout=sys.stderr=output
        sys.settrace(trace.trace)
        try:
            exec(code,env)
            if problem in DESIGN and method in env:
                entry=method
                value=design_run(trace.structure,env[method],*args)
            elif "Solution" in env:
                entry=method
                value=getattr(env["Solution"](),method)(*args)
            elif callable(env.get(method)):
                entry=method
                value=env[method](*args)
            elif callable(env.get("solve")):
                entry="solve"
                value=env["solve"](*args)
            elif "result" in env:
                value=env["result"]
            elif debug or problem in (75,283) or problem in MUTATING:
                answered=problem in (75,283) or problem in MUTATING
                value=None
            else:
                raise ValueError(f"Define Solution.{method}, {method}, solve, or assign result.")
        finally:
            sys.settrace(None)
        trace.flush()
        if spec and answered:
            emit(judge_structure(spec,raw,value,args,nodes,expected,entry,trace,output))
            return
        if problem!=11:
            response={"type":"done","status":"submitted" if answered else "finished","actual":compact(value),
                      "returnType":type(value).__name__,"stdout":output.text}
            if problem in BATCH:
                response["entry"]=entry
            if problem==1:
                response["indexPair"]=type(value) in (list,tuple) and len(value)==2 and all(type(i) is int for i in value)
            elif problem in (238,739) and type(value) in (list,tuple):
                items=value if len(value)==len(raw) else value[:18]
                bad=next((i for i,v in enumerate(items) if type(v) is not int),-1)
                response.update(outputLength=len(value),outputValues=[compact(v) for v in items],nonInteger=bad,
                                outputId=trace.observer.identity(value) if type(value) is list else None)
                if bad>=0:
                    response["nonIntegerType"]=type(items[bad]).__name__
            elif problem in (75,283):
                if problem==75:
                    response["outputId"]=trace.observer.identity(heights)
                items=heights if len(heights)==len(raw) else heights[:18]
                response.update(finalLength=len(heights),finalValues=[compact(v) for v in items],
                                nonInteger=next((i for i,v in enumerate(items) if type(v) is not int),-1))
                if response["nonInteger"]>=0:
                    response["nonIntegerType"]=type(items[response["nonInteger"]]).__name__
            emit(response)
            return
        expected,optimal=best_container(raw)
        status=("pass" if type(value) is int and value==expected else "wrong") if answered else "finished"
        emit({"type":"done","status":status,"actual":compact(value),"returnType":type(value).__name__,
              "expected":expected,"optimal":optimal,"stdout":output.text})
    except TraceLimit:
        trace.flush()
        emit({"type":"done","status":"limit","line":trace.last,"message":"Paused at 1,200 execution events.","stdout":output.text})
    except BaseException as exc:
        sys.settrace(None)
        if trace:
            trace.flush()
        line=getattr(exc,"lineno",None) or (trace.last if trace else 0)
        tb=exc.__traceback__
        fault_scope=None
        while tb:
            if tb.tb_frame.f_code.co_filename=="submission.py":
                line=tb.tb_lineno
                fid=id(tb.tb_frame)
                fault_scope=str(trace.activations.get(fid,fid) if trace and trace.batch_lesson else fid)
            tb=tb.tb_next
        phase="parse" if trace is None and isinstance(exc,SyntaxError) else "run"
        emit({"type":"done","status":"error","phase":phase,"line":line,"column":getattr(exc,"offset",None),"fid":fault_scope,
              "message":type(exc).__name__+": "+str(exc)[:170],"stdout":output.text})
    finally:
        sys.stdout,sys.stderr=old_out,old_err
