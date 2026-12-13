"""Build one C++ translation unit with typed arguments and the user's source lines."""
import json

from .contracts import DESIGN, spell
from .instrument import Instrument, SourceError
from structures import NODE_TYPES


def quote(value):
    return json.dumps(value, ensure_ascii=False)


class Driver:
    filename = "solution.cpp"

    def __init__(self, spec, code, args, nodes):
        self.spec, self.code, self.args, self.nodes = spec, code, args, nodes
        self.index = {id(x): "zzN" + str(i) for i, x in enumerate(nodes)}
        self.trace = Instrument(spec, code)
        self.entry = spec.method
        self.body = []
        if spec.number in DESIGN:
            self.design_calls()
        else:
            if self.entry not in self.trace.methods:
                if "solve" not in self.trace.methods:
                    raise SourceError("Define " + spec.method + " or solve with the example's arguments.")
                self.entry = "solve"
            self.create_inputs()
            fun = ("Solution()." if "Solution" in self.trace.classes else "") + self.entry
            call = fun + "(" + ",".join("zzA" + str(i) for i in range(len(args))) + ")"
            if spec.result == "void":
                self.add(call)
                call = "zzA0"
            self.add("AT::finish(" + call + ")")
        self.params = self.trace.methods.get(self.entry, [])
        self.source = (
            '#line 1 "solution.cpp"\n'
            + self.trace.render()
            + '\n#line 1 "arguments.cpp"\nint main(){\n'
            + "\n".join(self.body)
            + "\n}\n"
        )

    def literal(self, typ, value):
        if value is None:
            return "nullptr"
        if isinstance(value, NODE_TYPES):
            return self.index[id(value)]
        if typ.endswith("[]"):
            items = ",".join(self.literal(typ[:-2], x) for x in value)
            return spell(typ) + "{" + items + "}"
        if typ == "char":
            return "'" + quote(value)[1:-1].replace("'", "\\'") + "'"
        if typ == "int" and type(value) is not int:
            raise ValueError("Expected an integer.")
        return quote(value)

    def add(self, s):
        self.body.append(s + ";")

    def create_inputs(self):
        for i, o in enumerate(self.nodes):
            name = "zzN" + str(i)
            self.add("auto " + name + "=new " + type(o).__name__ + "(" + str(o.val) + ")")
            self.add("AT::id(" + name + ")")
        for i, o in enumerate(self.nodes):
            for k in ("next", "random", "left", "right"):
                child = getattr(o, k, None)
                if child is not None:
                    self.add("zzN" + str(i) + "->" + k + "=" + self.index[id(child)])
        for i, ((_, ty), v) in enumerate(zip(self.spec.params, self.args)):
            self.add(spell(ty) + " zzA" + str(i) + "=" + self.literal(ty, v))
        if self.spec.params[0][1] == "int[]":
            self.add("AT::input=&zzA0")
            self.add("AT::root=AT::sample")
        else:
            self.add("AT::root=[&]{return AT::val(zzA0);}")

    def design_calls(self):
        ops, calls = self.args
        self.add("AT::call=0")
        self.add(self.spec.method + " zzObject{" + ",".join(map(quote, calls[0])) + "}")
        self.add('string zzAnswers="[null"')
        for j, (op, values) in enumerate(zip(ops[1:], calls[1:]), 1):
            self.add("AT::call=" + str(j))
            call = "zzObject." + op + "(" + ",".join(map(quote, values)) + ")"
            if op in {"insert", "put", "addNum", "push", "pop"}:
                self.add(call)
                call = "nullptr"
            self.add('zzAnswers+=","+AT::method(' + call + ")")
        self.add('AT::emit("[\\"z\\","+zzAnswers+"],null,[]]")')
