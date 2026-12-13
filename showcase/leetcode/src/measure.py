"""Observe arithmetic, comparisons and list operations without re-evaluating operands."""
import ast
import re
import sys


SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda, ast.ListComp,
          ast.SetComp, ast.DictComp, ast.GeneratorExp)
NAMESPACE_READS = {"locals", "globals", "vars", "dir", "eval", "exec", "inspect", "sys"}


def wall_call(node):
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id in ("min", "max") and len(node.args) == 2 and not node.keywords):
        return False
    return all(isinstance(arg, ast.Subscript) and isinstance(arg.value, ast.Name)
               and not isinstance(arg.slice, (ast.Slice, ast.Tuple)) for arg in node.args)


def bound_names(node):
    if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
        return [node.id]
    if isinstance(node, ast.arg):
        return [node.arg]
    if isinstance(node, (ast.Global, ast.Nonlocal)):
        return node.names
    if isinstance(node, ast.alias):
        return [node.asname or node.name.split('.')[0]]
    # These bindings are strings in the AST rather than Name(Store) nodes.
    if isinstance(node, ast.ExceptHandler) or type(node).__name__ in ("MatchAs", "MatchStar", "MatchMapping"):
        return [getattr(node, 'name', None) or getattr(node, 'rest', None)]
    return []


def measure_source(source, problem=11):
    operator={11:"*",121:"-"}.get(problem)
    batch=problem not in (1,11,35,121,283,739)
    if not batch and problem not in (35,739) and (not operator or operator not in source):
        return source, ""
    tree = ast.parse(source, filename="submission.py")
    prefix = "__atlas_measure_"
    while prefix in source:
        prefix = "_" + prefix
    lines = source.splitlines(True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))

    def offset(row, col):
        if sys.platform != "brython":
            col = len(lines[row-1].encode()[:col].decode())
        return offsets[row-1] + col

    def span(node):
        return offset(node.lineno, node.col_offset), offset(node.end_lineno, node.end_col_offset)

    edits = []
    def wrap(node, before, after, outer=False):
        start, end = span(node)
        # Close inner spans first, then open outer spans. The original newlines
        # stay in place so trace events and breakpoints still use editor lines.
        edits.append((start, 1, -end-(0.25 if outer else 0), start, before))
        edits.append((end, 0, -start+(0.25 if outer else 0), end, after))

    def split_operands(node, token):
        between=span(node.left)[1]
        gap=source[between:span(node.right)[0]]
        at=re.sub(r'#[^\r\n]*',lambda m:' '*len(m.group()),gap).find(token)
        if at<0:
            return False
        at+=between
        edits.append((at,2,0,at+1,","))
        return True

    def capture_level(call):
        wrap(call, prefix+"level__("+prefix+"tick__("+call.func.id+"), ", ")")
        for arg in call.args:
            wrap(arg.value, prefix+"base__(", ")")

    def scope(root):
        nodes, nested = [], []
        pending = list(ast.iter_child_nodes(root))
        while pending:
            node = pending.pop()
            if isinstance(node, SCOPES):
                nested.append(node)
            else:
                nodes.append(node)
                pending.extend(ast.iter_child_nodes(node))

        bindings, assignments = {}, {}
        for node in nodes:
            for name in bound_names(node):
                bindings[name] = bindings.get(name, 0) + 1
            if (isinstance(node, ast.Assign) and len(node.targets) == 1
                    and isinstance(node.targets[0], ast.Name) and wall_call(node.value)):
                assignments[node.targets[0].id] = node
        for child in nested:
            if hasattr(child, 'name'):
                bindings[child.name] = bindings.get(child.name, 0) + 1
        # Supplementary bindings must not affect user-visible namespace inspection.
        # A nested global or nonlocal store can invalidate a parent's wall value.
        for node in ast.walk(root):
            if isinstance(node, ast.Name) and node.id in NAMESPACE_READS:
                assignments.clear()
                break
            if isinstance(node, (ast.Nonlocal, ast.Global)):
                for name in node.names:
                    assignments.pop(name, None)
        local_heights = {name: stmt for name,stmt in assignments.items() if bindings[name] == 1}
        captured = {}

        def is_height(node):
            return wall_call(node) or isinstance(node, ast.Name) and node.id in local_heights

        for node in nodes:
            if not isinstance(node, ast.BinOp) or not isinstance(node.op, ast.Mult):
                continue
            height_first = is_height(node.left)
            if height_first == is_height(node.right):
                continue
            height, factor = (node.left, node.right) if height_first else (node.right, node.left)
            # Only the operator token changes. Parentheses, comments and line
            # continuations separating the operands belong to the original source.
            if not split_operands(node,'*'):
                continue
            start, end = span(factor)
            label = ' '.join(source[start:end].split())
            if len(label) > 100:
                label = label[:99] + "…"
            wrap(node, f"{prefix}mul__({node.lineno}, {label!r}, {height_first}, ", ")")
            if wall_call(height):
                capture_level(height)
            else:
                name = height.id
                if name not in captured:
                    assignment = local_heights[name]
                    captured[name] = f"{prefix}walls{span(assignment)[0]}__"
                    wrap(assignment.targets[0], "", ", "+captured[name])
                    capture_level(assignment.value)
                wrap(height, "(", ", "+captured[name]+")")
        for child in nested:
            scope(child)

    if batch:
        def returns(node,owner):
            if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)):
                owner=node.name
            if isinstance(node,ast.Return) and node.value is not None:
                name=node.value.id if isinstance(node.value,ast.Name) else ""
                wrap(node.value,f"{prefix}returned__({node.lineno}, {owner!r}, {name!r}, (","))",outer=True)
            for child in ast.iter_child_nodes(node):
                returns(child,owner)
        returns(tree,"")
    if batch or problem in (35,739):
        symbols={ast.Lt:"<",ast.LtE:"<=",ast.Gt:">",ast.GtE:">=",ast.Eq:"==",ast.NotEq:"!="}
        loops={id(n.test) for n in ast.walk(tree) if isinstance(n,ast.While)}
        for site,node in enumerate(ast.walk(tree)):
            if isinstance(node,ast.Compare) and len(node.ops)==1 and type(node.ops[0]) in symbols:
                operands=[node.left,node.comparators[0]]
                names=[v.id for v in operands if isinstance(v,ast.Name)]
                bounds=names if id(node) in loops and len(names)==2 else []
                op=symbols[type(node.ops[0])]
                wrap(node,f"{prefix}tested__({prefix}begin__({site}), {site}, {node.lineno}, {op!r}, {bounds!r}, (","))")
                for v in operands:
                    direct=isinstance(v,ast.Subscript) and isinstance(v.value,ast.Name)
                    wrap(v,f"{prefix}operand__({site}, {direct}, (","))")
                    if direct:
                        wrap(v.value,prefix+"base__(",")")
            if not batch and problem!=739:
                continue
            if (isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute) and node.func.attr in ("append","pop")
                    and isinstance(node.func.value,(ast.Name,ast.Attribute))
                    and not node.keywords and len(node.args)<=1 and not any(isinstance(v,(ast.Starred,ast.GeneratorExp)) for v in node.args)):
                base=node.func.value
                a,b=span(base)
                name=' '.join(source[a:b].split())[:60]
                wrap(node,f"{prefix}called__({prefix}begin__({site}), {site}, {node.lineno}, {name!r}, {node.func.attr!r}, (","))")
                wrap(base,f"{prefix}listbase__({site}, (","))")
                if node.args:
                    wrap(node.args[0],f"{prefix}argument__({site}, (","))")
            if isinstance(node,ast.Subscript) and isinstance(node.ctx,ast.Store) and isinstance(node.value,(ast.Name,ast.Attribute)):
                start,end=span(node.value)
                name=' '.join(source[start:end].split())[:60]
                wrap(node.value,f"{prefix}slot__({node.lineno}, {name!r}, (","))")
    elif problem==121:
        for node in ast.walk(tree):
            if not isinstance(node,ast.BinOp) or not isinstance(node.op,ast.Sub):
                continue
            operands=(node.left,node.right)
            if all(isinstance(v,ast.Subscript) and isinstance(v.value,ast.Name)
                   and not isinstance(v.slice,(ast.Slice,ast.Tuple)) for v in operands):
                # Keep both original indexed reads and their evaluation order.
                wrap(node,f"{prefix}difference__({node.lineno}, {prefix}start__(), (","))")
                for v in operands:
                    wrap(v.value,prefix+"base__(",")")
            elif split_operands(node,"-"):
                wrap(node,f"{prefix}subtract__({node.lineno}, ",")")
    else:
        scope(tree)
    if not edits:
        return source, ""
    parts, cursor = [], 0
    for start, order, nesting, end, text in sorted(edits):
        parts.extend([source[cursor:start], text])
        cursor = end
    parts.append(source[cursor:])
    return ''.join(parts), prefix
