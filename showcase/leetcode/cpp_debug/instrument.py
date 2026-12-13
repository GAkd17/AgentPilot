"""Map C++ statement boundaries to editor lines using Tree-sitter byte offsets."""
import json
import re

from .contracts import GRIDS

LOOPS = {"for_statement", "for_range_loop", "while_statement", "do_statement"}
SKIP = {
    "comment",
    "empty_statement",
    "preproc_include",
    "preproc_def",
    "using_declaration",
    "alias_declaration",
    "type_definition",
    "static_assert_declaration",
    "class_specifier",
    "struct_specifier",
}
EXIT = {"return_statement", "break_statement", "continue_statement", "throw_statement", "goto_statement"}


def text(n):
    return n.text.decode() if n else ""


def field(n, k):
    return n.child_by_field_name(k) if n else None


def line(n):
    return n.start_point[0] + 1


def walk(n):
    todo = [n]
    while todo:
        n = todo.pop()
        yield n
        todo.extend(reversed(n.named_children))


def names(n):
    if not n:
        return []
    if n.type in ("identifier", "field_identifier"):
        return [text(n)]
    if n.type in ("structured_binding_declarator", "parameter_list"):
        return [k for c in n.named_children for k in names(c)]
    if n.type in ("declaration", "field_declaration"):
        # Reading an uninitialized scalar just to display it would be undefined behavior.
        return [
            k
            for c in n.named_children
            if c.type == "init_declarator"
            or (
                c.type in ("identifier", "field_identifier")
                and field(n, "type")
                and field(n, "type").type in ("template_type", "type_identifier", "qualified_identifier")
            )
            for k in names(c)
        ]
    if n.type == "reference_declarator":
        return names(n.named_children[-1])
    return names(field(n, "declarator"))


def function_info(n):
    decl = field(n, "declarator")
    while decl and decl.type not in ("function_declarator", "abstract_function_declarator"):
        decl = field(decl, "declarator")
    key = names(field(decl, "declarator")) or names(field(n.parent, "declarator"))
    return key[0] if key else "lambda", names(field(decl, "parameters"))


class SyntaxNode:
    def __init__(self, source, row, parent=None):
        kind, start, end, first, last, children = row
        self.type = kind
        self.start_byte, self.end_byte = start, end
        self.start_point, self.end_point = (first, 0), (last, 0)
        self.parent = parent
        self.source = source
        self.fields = {}
        self.named_children = []
        for name, named, data in children:
            child = SyntaxNode(source, data, self)
            if name and name not in self.fields:
                self.fields[name] = child
            if named:
                self.named_children.append(child)

    @property
    def text(self):
        return self.source[self.start_byte:self.end_byte]

    def child_by_field_name(self, name):
        return self.fields.get(name)


def parse_tree(source):
    from browser import self as _host

    class Tree:
        pass
    tree = Tree()
    tree.root_node = SyntaxNode(source, json.loads(str(_host.syntaxTree)))
    tree.root_node.has_error = bool(_host.syntaxError)
    return tree


class SourceError(ValueError):
    def __init__(self, message, line=1):
        self.line = line
        super().__init__(message)


class Instrument:
    def __init__(self, spec, source):
        self.spec = spec
        self.source = source.encode()
        self.edits = {}
        self.methods = {}
        self.lines = set()
        self.branches = {}
        self.classes = set()
        self.tree = parse_tree(self.source)
        nodes = list(walk(self.tree.root_node))
        if len(nodes) > 25000:
            raise SourceError("Use a smaller source file.")
        # Let Clang diagnose ill-formed code with unmodified source coordinates.
        broken = self.tree.root_node.has_error
        serial = 0
        for n in nodes:
            if n.type in ("class_specifier", "struct_specifier"):
                self.classes.add(text(field(n, "name")))
            if n.type not in ("function_definition", "lambda_expression"):
                continue
            body = field(n, "body")
            if not body or body.type != "compound_statement":
                continue
            name, params = function_info(n)
            if n.type == "function_definition":
                self.methods[name] = params
            if broken:
                continue
            serial += 1
            self.fid = "zzAt" + str(serial)
            self.name = name
            self.put(body.start_byte + 1, "AT::Invocation " + self.fid + ";")
            scope = {k: k for k in params}
            if n.parent.type == "field_declaration_list" and not re.search(
                r"\bstatic\b", text(n).split("{")[0]
            ):
                for c in n.parent.named_children:
                    if c.type == "field_declaration":
                        for k in names(c):
                            scope["this." + k] = "this->" + k
            self.block(body, scope, fn=True)
        if broken:
            self.methods.setdefault(spec.method, [])
        else:
            self.accesses(nodes)

    def put(self, pos, s):
        self.edits.setdefault(pos, []).append(s.encode())

    def offsets(self):
        # Brython can expose integer keys from setdefault as strings.
        return sorted((int(k), edits) for k, edits in self.edits.items())

    def render(self):
        parts = []
        i = 0
        for pos, values in self.offsets():
            parts.append(self.source[i:pos])
            parts.extend(values)
            i = pos
        return b"".join(parts + [self.source[i:]]).decode()

    def source_column(self, row, column):
        """Map a compiler byte column back through probes to a Unicode editor column."""
        lines = self.source.split(b"\n")
        start = sum(len(s) + 1 for s in lines[:row - 1])
        offset = column - 1
        for pos, parts in self.offsets():
            if pos < start:
                continue
            if pos >= start + offset:
                break
            offset = max(pos - start, offset - sum(map(len, parts)))
        return len(lines[row - 1][:offset].decode("utf-8", "ignore")) + 1

    def step(self, at, scope, mode="b"):
        if mode == "b":
            self.lines.add(at)
        values = ",".join(
            "{" + json.dumps(k) + ",AT::val(" + e + ")}" for k, e in list(scope.items())[:28]
        )
        return (
            'AT::step("'
            + mode
            + '",'
            + str(at)
            + ","
            + self.fid
            + ".id,"
            + json.dumps(self.name)
            + ",{"
            + values
            + "});"
        )

    def block(self, node, scope, loop=None, fn=False):
        scope = scope.copy()
        items = [n for n in node.named_children if n.type not in SKIP]
        for statement in items:
            self.statement(statement, scope)
            if statement.type == "declaration":
                for k in names(statement):
                    scope[k] = k
            if statement.type == "expression_statement" and statement.named_children:
                expr = statement.named_children[0]
                lhs = field(expr, "left")
                if expr.type == "assignment_expression" and lhs and lhs.type == "identifier":
                    key = text(lhs)
                    if key.isidentifier():
                        scope[key] = key
        if items and items[-1].type not in EXIT:
            if loop:
                self.put(node.end_byte - 1, self.step(line(loop), scope))
            elif fn:
                self.put(node.end_byte - 1, self.step(line(items[-1]), scope, "e"))

    def statement(self, n, scope, wrap=False, loop=None):
        if n.type in SKIP:
            return
        if n.type == "compound_statement":
            self.block(n, scope, loop)
            return
        if n.type in ("case_statement", "labeled_statement"):
            for child in n.named_children:
                if child.type.endswith("_statement"):
                    self.statement(child, scope)
            return
        if wrap:
            self.put(n.start_byte, "{")
        # A direct range-for over the bracket string never calls operator[].
        # Count entries into its body so two identical characters still have
        # different input indices, including after a continue.
        cursor = None
        if self.spec.number == 20 and n.type == "for_range_loop":
            source = text(field(n, "right"))
            if (self.name in (self.spec.method, "solve")
                    and source in self.methods.get(self.name, [])[:1]
                    and source not in names(field(n, "declarator"))):
                cursor = "zzAtlasIndex" + str(n.start_byte)
                self.put(n.start_byte, "{std::size_t " + cursor + "=0;")
        self.put(n.start_byte, self.step(line(n), scope))
        if n.type in ("if_statement", "while_statement"):
            body = field(n, "consequence") or field(n, "body")
            test = field(n, "condition")
            if (test and body and test.end_point[0] == n.start_point[0]
                    and body.type != "empty_statement"):
                start = body
                if body.type == "compound_statement":
                    start = next((c for c in body.named_children if c.type not in SKIP), None)
                if start and line(start) > line(n):
                    self.branches[line(n)] = (line(start), body.end_point[0] + 1)
        if n.type in LOOPS or n.type in ("if_statement", "switch_statement"):
            variables = names(field(n, "initializer"))
            if n.type == "for_range_loop":
                variables += names(field(n, "declarator"))
            local = {**scope, **{k: k for k in variables}}
            for label in ("body", "consequence", "alternative"):
                child = field(n, label)
                if child:
                    if child.type == "else_clause":
                        child = child.named_children[-1]
                    if cursor:
                        self.put(child.start_byte, "{AT::idx(" + json.dumps(source) + ',"",' + cursor + "++);")
                    self.statement(child, local, True, n if n.type in LOOPS else None)
                    if cursor:
                        self.put(child.end_byte, "}}")
        if wrap:
            if loop and n.type not in EXIT:
                self.put(n.end_byte, self.step(line(loop), scope))
            self.put(n.end_byte, "}")

    def accesses(self, nodes):
        # Insert each probe around its operand once. Do not re-evaluate user subscripts.
        entry = self.methods.get(self.spec.method) or self.methods.get("solve") or []
        arr = set(entry[:1] + self.spec.names[:1])
        ends = []

        def probe(key, name):
            self.put(
                key.start_byte, "AT::idx(" + json.dumps(name) + "," + json.dumps(text(key)[:40]) + ",("
            )
            ends.append((key.end_byte, "))"))

        for n in nodes:
            if self.spec.number == 1 and n.type == "call_expression":
                fun, args = field(n, "function"), field(n, "arguments")
                if (
                    fun
                    and fun.type == "field_expression"
                    and text(field(fun, "field")) in ("find", "contains", "count")
                    and args
                    and len(args.named_children) == 1
                ):
                    probe(args.named_children[0], "@" + text(field(fun, "argument")))
            if n.type == "subscript_expression":
                a, sub = field(n, "argument"), field(n, "indices")
                if not sub or len(sub.named_children) != 1:
                    continue
                key = sub.named_children[0]
                if text(a) in arr:
                    probe(key, text(a))
                elif (
                    self.spec.number in GRIDS
                    and a.type == "subscript_expression"
                    and text(field(a, "argument")) in arr
                ):
                    probe(key, "[]" + text(field(a, "argument")))
            if n.type != "binary_expression":
                continue
            op = field(n, "operator")
            a, b = field(n, "left"), field(n, "right")
            if not a or not b:
                continue
            if (self.spec.number, text(op)) in ((11, "*"), (121, "-")):
                operation = "mul" if self.spec.number == 11 else "sub"
                left = "AT::" + operation + "(" + json.dumps(text(a)) + ",("
                mid = ")," + json.dumps(text(b)) + ",("
            elif self.spec.number in (35, 739) and text(op) in ("<", ">", "==", "!=", ">=", "<="):
                left = (
                    "AT::compare("
                    + json.dumps(text(op))
                    + ","
                    + json.dumps(text(a))
                    + ","
                    + json.dumps(text(b))
                    + ",("
                )
                mid = "),("
            else:
                continue
            self.put(a.start_byte, left)
            self.put(op.start_byte, mid + "/*")
            self.put(op.end_byte, "*/")
            ends.append((b.end_byte, "))"))
        for pos, tail in ends:
            self.edits.setdefault(pos, []).insert(0, tail.encode())
