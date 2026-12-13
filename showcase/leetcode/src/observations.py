"""Record only operations that actually complete in the user's Python code."""


class ListTarget:
    def __init__(self, observer, line, name, items):
        self.observer, self.line, self.name, self.items = observer, line, name, items

    def __getitem__(self, key):
        return self.items[key]

    def __setitem__(self, key, value):
        items = self.items
        scalar = type(key) is int and -len(items) <= key < len(items)
        if scalar:
            index = key % len(items)
            before = self.observer.compact(items[index])
        items[key] = value
        if scalar:
            self.observer.emit(dict(kind="write", line=self.line, name=self.name, id=self.observer.identity(items),
                                    index=index, before=before, after=self.observer.compact(value)))


class StepObservations:
    def __init__(self, trace, compact):
        self.trace, self.compact = trace, compact
        self.serial, self.marks, self.events, self.skipped = 0, {}, [], 0
        self.lists, self.retained_size = {}, 0

    def bindings(self, prefix):
        return {prefix+name+"__":getattr(self, name) for name in
                ("begin","operand","tested","listbase","argument","called","slot","returned")}

    def identity(self, items):
        key = id(items)
        if key in self.lists:
            return self.lists[key][0]
        # Keep a bounded set of actual objects so a recycled Python id cannot match an earlier write.
        if len(self.lists)>=256 or self.retained_size+len(items)>500000:
            return None
        number = len(self.lists)+1
        self.lists[key]=(number,items)
        self.retained_size+=len(items)
        return number

    def emit(self, event):
        self.events.append(event)
        if len(self.events)>32:
            self.skipped+=1
            del self.events[0]

    def begin(self, site):
        self.serial+=1
        self.marks[site]=dict(serial=self.serial, reads=self.trace.read_number, bases=self.trace.other_bases,
                              values=[], indices=[])
        return self.serial

    def operand(self, site, direct, value):
        mark=self.marks.get(site)
        if mark is not None:
            index=None
            if (direct and type(value) is int and self.trace.read_number==mark["reads"]+1
                    and self.trace.other_bases==mark["bases"] and self.trace.wall_reads[-1][1]==value):
                index=self.trace.wall_reads[-1][0]
            mark["values"].append(self.compact(value) if type(value) is int else None)
            mark["indices"].append(index)
            mark["reads"],mark["bases"]=self.trace.read_number,self.trace.other_bases
        return value

    def completed(self, serial, site):
        mark=self.marks.get(site)
        if mark is not None and mark["serial"]==serial:
            return self.marks.pop(site)
        return None

    def tested(self, serial, site, line, op, names, result):
        mark=self.completed(serial,site)
        if mark and type(result) is bool and len(mark["values"])==2 and None not in mark["values"]:
            self.emit(dict(kind="compare",line=line,op=op,values=mark["values"],indices=mark["indices"],
                           result=result,names=names))
        return result

    def listbase(self, site, value):
        mark=self.marks.get(site)
        if mark is not None and type(value) is list:
            mark["items"]=value
            self.argument(site,None)
        return value

    def argument(self, site, value):
        # Argument expressions can mutate this list before its method starts.
        mark=self.marks.get(site)
        if mark and "items" in mark:
            items=mark["items"]
            mark.update(before=[self.compact(v) for v in items[-6:]],size=len(items))
        return value

    def called(self, serial, site, line, name, op, result):
        mark=self.completed(serial,site)
        if mark and "items" in mark:
            items=mark["items"]
            item=items[-1] if op=="append" else result
            self.emit(dict(kind=op,line=line,name=name,id=self.identity(items),value=self.compact(item),
                           before=mark["before"],beforeSize=mark["size"],after=[self.compact(v) for v in items[-6:]],
                           size=len(items)))
        return result

    def returned(self, line, owner, name, value):
        self.emit(dict(kind="return",line=line,owner=owner,name=name,value=self.compact(value),valueType=type(value).__name__))
        return value

    def slot(self, line, name, value):
        return ListTarget(self,line,name,value) if type(value) is list else value
