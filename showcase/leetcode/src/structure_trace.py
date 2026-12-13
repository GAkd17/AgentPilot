"""Capture object identity, grid cells, recursive calls and stateful method calls."""
from structures import DESIGN, GRIDS, LISTS, TREES, NODE_TYPES, TreeNode


class StructureTrace:
    def __init__(self, spec, inputs, original, compact):
        from collections import deque
        self.spec, self.inputs, self.compact = spec, inputs, compact
        self.deque = deque
        self.number = spec["id"]
        self.call = None
        self.indices = {id(node):i for i,node in enumerate(original)}
        self.objects = list(original)
        self.initial = len(original)
        self.cells, self.rows = [], {}
        self.original_grid = inputs[0] if self.number in GRIDS else None
        self.active = set()

    def node_id(self, value):
        if value is None:
            return None
        if not isinstance(value, NODE_TYPES):
            return "invalid"
        key = id(value)
        if key not in self.indices:
            self.indices[key] = len(self.objects)
            self.objects.append(value)
        index = self.indices[key]
        self.active.add(index)
        return index

    def preview(self, value, depth=0):
        from itertools import islice
        if isinstance(value, NODE_TYPES):
            return {"node":self.node_id(value), "value":self.compact(value.val)}
        if depth < 3:
            if isinstance(value,(list,tuple,self.deque,set,frozenset)):
                out = [self.preview(v,depth+1) for v in islice(value,12)]
                if len(value) > len(out):
                    out.append("…")
                return out
            if isinstance(value,dict):
                entries = {}
                for k,v in islice(value.items(),10):
                    key = "#"+str(self.node_id(k)) if isinstance(k,NODE_TYPES) else str(self.compact(k))
                    entries[key] = self.preview(v,depth+1)
                return entries
        return self.compact(value,depth)

    def row(self, site, obj):
        self.rows[site] = obj
        return obj

    def column(self, site, key, writing):
        row = self.rows.pop(site,None)
        if type(key) is int and row is not None and self.original_grid is not None:
            i = next((i for i,x in enumerate(self.original_grid) if row is x), None)
            if i is not None and -len(row) <= key < len(row):
                self.cells.append([i,key%len(row),writing])
        return key

    def graph(self, scope):
        # Hold strong references across the trace so equal values and recycled ids stay distinct.
        names = {k:self.node_id(v) for k,v in scope.items() if isinstance(v,NODE_TYPES)}
        selected = set(range(min(25,len(self.objects)))) | self.active
        nodes = []
        for index in sorted(selected):
            obj = self.objects[index]
            links = ("left","right") if isinstance(obj,TreeNode) else ("next","random")
            a,b = (self.node_id(getattr(obj,key,None)) for key in links)
            nodes.append([index,self.compact(obj.val),a,b])
        self.active.clear()
        return dict(nodes=nodes, names=names, initial=self.initial, tree=self.number in TREES)

    def grid(self):
        rows = self.original_grid
        chosen = set((i,j) for i,j,_ in self.cells)
        for i in range(min(12,len(rows))):
            if type(rows[i]) is list:
                chosen.update((i,j) for j in range(min(12,len(rows[i]))))
        cells = [[i,j,self.compact(rows[i][j])] for i,j in sorted(chosen)
                 if i < len(rows) and type(rows[i]) is list and j < len(rows[i])]
        result = dict(values=cells,rows=len(rows),cols=len(rows[0]) if rows and type(rows[0]) is list else 0,
                      hits=self.cells[-12:])
        self.cells = []
        return result

    def capture(self, event, frame, stack, observer):
        scope = frame.f_locals
        values = {key:scope[key] for key in event["vars"]}
        instance = scope.get("self")
        if instance is not None and hasattr(instance,"__dict__"):
            for key, val in vars(instance).items():
                if isinstance(key,str) and not key.startswith("__") and not callable(val):
                    values["self."+key] = val
        event["vars"] = {k:self.preview(v) for k,v in values.items()}
        event["types"] = {k:type(v).__name__ for k,v in values.items()}
        event["listIds"] = {k:observer.identity(v) for k,v in values.items() if type(v) is list}
        event["sizes"] = {k:len(v) for k,v in values.items() if isinstance(v,(list,tuple,dict,set,self.deque,str))}
        from itertools import islice
        event["maps"] = {}
        for name, table in values.items():
            if isinstance(table,dict):
                entries = []
                for key,value in islice(table.items(),10):
                    if isinstance(key,NODE_TYPES):
                        key = "#" + str(self.node_id(key))
                    elif type(key) not in (str,int,float,bool):
                        key = str(key)[:50]
                    entries.append([self.compact(key),self.preview(value)])
                event["maps"][name] = dict(entries=entries,size=len(table))
        event["calls"] = [f.f_code.co_name for f in stack[-6:]]
        if self.number in DESIGN:
            event["methodCall"] = self.call
        if self.number in GRIDS:
            event["grid"] = self.grid()
        if self.number in TREES or self.number in LISTS:
            event["graph"] = self.graph(values)


def submission_environment():
    import collections
    import heapq
    import bisect
    import math
    from functools import lru_cache
    from typing import List, Optional, Dict, Set, Tuple
    from structures import ListNode, TreeNode, Node
    return dict(ListNode=ListNode, TreeNode=TreeNode, Node=Node, List=List, Optional=Optional,
                Set=Set, Dict=Dict, Tuple=Tuple, deque=collections.deque, Counter=collections.Counter,
                defaultdict=collections.defaultdict, collections=collections, heapq=heapq,
                bisect=bisect, math=math, lru_cache=lru_cache, cache=lru_cache(None))


def design_run(trace, cls, ops, calls):
    trace.call = 0
    instance = cls(*calls[0])
    values = [None]
    for i in range(1,len(calls)):
        trace.call = i
        values.append(getattr(instance,ops[i])(*calls[i]))
    return values
