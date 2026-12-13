"""Convert C++ WebAssembly events into debugger frames and verdicts."""
import json
import re

from .contracts import BATCH, DESIGN, EXTENDED, GRIDS, LISTS, MUTATES, SPECS, TREES, inputs
from .driver import Driver
from .instrument import SourceError
from answers import equivalent, matches
from structures import ListNode, Node, TreeNode, normalize_result
from tracer import best_container


def node_value(v):
    return isinstance(v, dict) and type(v.get("$ref")) is int


def typename(v):
    return "node" if node_value(v) else type(v).__name__


def preview(v, graph, depth=0):
    if node_value(v):
        i = v["$ref"]
        return dict(node=i, value=graph.get(i, [None, "…"])[1])
    if type(v) is str:
        return v[:150]
    if depth >= 4 and isinstance(v, (list, dict)):
        return "…"
    if type(v) is list:
        return [preview(x, graph, depth + 1) for x in v[:12]] + (["…"] if len(v) > 12 else [])
    if type(v) is dict:
        if v.get("$undefined") is True:
            return "undefined"
        return {k[:40]: preview(x, graph, depth + 1) for k, x in list(v.items())[:10]}
    return v


def unmarshal(n, value, graph, original):
    """Link pointer IDs back to the original objects, including cycles and aliases."""
    if not (n in LISTS or n in TREES):
        return value
    cls = TreeNode if n in TREES else Node if n == 138 else ListNode
    objects = {i: original[i] if i < len(original) else cls() for i in graph}

    def lookup(i):
        if i is None:
            return None
        if type(i) is not int or i not in objects:
            raise ValueError("A node points outside the recorded graph.")
        return objects[i]

    for i, (_, v, left, right) in graph.items():
        node = objects[i]
        node.val = v
        if cls == TreeNode:
            node.left, node.right = lookup(left), lookup(right)
        else:
            node.next = lookup(left)
            if cls == Node:
                node.random = lookup(right)
    return lookup(value["$ref"]) if node_value(value) else value


def judge(s, raw, args, original, expected, entry, final):
    _, result, root, rows = final
    n = s.number
    graph = {row[0]: row for row in rows}
    actual = root if n in MUTATES else result
    out = dict(type="done", status="submitted", actual=actual, entry=entry, returnType=typename(result))
    if n == 11:
        maximum, pair = best_container(raw)
        out.update(
            expected=maximum, optimal=pair, status="pass" if equivalent(result, maximum) else "wrong"
        )
    elif n in EXTENDED:
        issue = None
        answer = expected["value"]
        try:
            if n == 287 and not equivalent(root, raw["nums"]):
                raise ValueError("The input array changed.")
            if n in MUTATES and n != 114:
                args[0] = root
            returned = unmarshal(n, result, graph, original)
            actual = normalize_result(n, returned, args, original)
            accepted = matches(n, actual, answer, raw, returned)
        except (ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError) as e:
            issue = str(e)[:170]
            accepted = False
        shown, wanted = preview(actual, graph), preview(answer, graph)
        at = -1
        if not accepted and not issue and "slot" in expected["series"] and type(actual) is list:
            at = next(
                (i for i, (a, b) in enumerate(zip(actual, answer)) if not equivalent(a, b, n == 295)),
                min(len(actual), len(answer)),
            )
            shown = preview(actual[at], graph) if at < len(actual) else "missing"
            wanted = preview(answer[at], graph) if at < len(answer) else "no entry"
        out.update(
            actual=preview(actual, graph),
            expected=preview(answer, graph),
            accepted=accepted,
            shown=shown,
            wanted=wanted,
            mismatch=at,
            issue=issue,
        )
    elif n == 1:
        out["indexPair"] = (
            type(result) is list and len(result) == 2 and all(type(x) is int for x in result)
        )
    elif n in (75, 283, 238, 739) and type(actual) is list:
        prefix = "final" if n in MUTATES else "output"
        out[prefix + "Values"] = actual
        out[prefix + "Length"] = len(actual)
        bad = out["nonInteger"] = next((i for i, v in enumerate(actual) if type(v) is not int), -1)
        if bad >= 0:
            out["nonIntegerType"] = typename(actual[bad])
    return out


def grid_data(root, old):
    if not isinstance(root, list):
        root = []
    cells = [
        [i, j, x] for i, row in enumerate(root[:12]) if type(row) is list for j, x in enumerate(row[:12])
    ]
    prev = {(i, j): x for i, j, x in (old or {}).get("grid", {}).get("values", [])}
    hits = [[i, j, True] for i, j, x in cells if (i, j) in prev and prev[i, j] != x]
    return dict(
        values=cells,
        rows=len(root),
        cols=len(root[0]) if root and type(root[0]) is list else 0,
        hits=hits,
    )


def product(expr, pair, line, values):
    if len(pair) != 2 or pair[0][1] == pair[1][1]:
        return
    walls = [[r[1], r[5]] for r in pair]
    if not all(type(x[1]) is int for x in walls):
        return
    _, a, x, b, y = expr
    if type(x) not in (int, float) or type(y) not in (int, float):
        return
    lo, hi = sorted(w[1] for w in walls)
    for s, h, t, w in ((a, x, b, y), (b, y, a, x)):
        # Only compare a factor with the walls when its height provenance is visible.
        level = re.search(r"\b(min|max)\s*\(", s)
        if level and h != (lo if level[1] == "min" else hi):
            continue
        if not level and not (s.strip() in values and values[s.strip()] == (h, walls)):
            continue
        expression = t.strip()
        if expression.startswith("(") and expression.endswith(")"):
            expression = expression[1:-1].strip()
        return dict(line=line, expression=expression, factors=[x, y], width=w, walls=walls, result=x * y)


def diagnostics(driver, output, frames, rc):
    pattern = re.escape(driver.filename) + r":(\d+)"
    loc = re.search(pattern + r":(\d+): (?:fatal )?error:", output) or re.search(pattern, output)
    line = max(1, int(loc[1])) if loc else frames[-1]["line"] if frames else 1
    if line > len(driver.code.splitlines()):
        line = frames[-1]["line"] if frames else 1
    messages = [l.strip() for l in output.splitlines() if l.strip()]
    msg = next(
        (
            s
            for s in messages
            if re.search(
                r"error:|Exception|\w+Error:|panic:|: \w+clared|undefined:|cannot use|Assertion ", s
            )
        ),
        None,
    )
    if msg is None:
        msg = next((s for s in messages if driver.filename in s), None)
    if not msg:
        msg = "Program stopped before returning a result (exit " + str(rc) + ")."
    msg = re.sub(r"^.*?" + pattern + r"(?::\d+)?:\s*", "", msg)[:200]
    result = dict(type="done", status="error", phase="run" if frames else "parse", line=line, message=msg)
    if not frames and loc and loc.lastindex == 2 and line == int(loc[1]):
        result["column"] = driver.trace.source_column(line, int(loc[2]))
    return result


class Trace:
    def __init__(self, driver):
        self.driver = driver
        self.n = driver.spec.number
        self.stack = []
        self.frames = []
        self.scopes = {}
        self.pair = []
        self.reads = []
        self.saved = {}
        self.prices = {}
        self.subtraction = None
        self.lookup = None
        self.cells = []
        self.main_scope = None
        self.return_id = None
        self.measurement = None
        self.stdout = ""
        self.result = None
        self.ops = []
        self.limited = False

    def record(self, event):
        kind = event[0]
        if kind == "limit":
            self.limited = True
            return
        if kind in ("z", "d"):
            if kind == "z":
                self.result = event
            if self.main_scope:
                f, values = self.main_scope
                if kind == "d" and f.get("methodCall") == event[1]:
                    self.ops.append(
                        dict(
                            kind="return",
                            line=f["line"],
                            owner=f["fn"],
                            name="",
                            value=event[2],
                            valueType=typename(event[2]),
                        )
                    )
                elif kind == "d" or self.n in DESIGN:
                    return
                if f["kind"] == "before":
                    root, rows = event[2:] if kind == "z" else [None, []]
                    self.add(
                        [
                            "e",
                            f["line"],
                            int(f["fid"]),
                            f["fn"],
                            f.get("methodCall", -1),
                            values,
                            root,
                            rows,
                            1,
                        ]
                    )
            return
        if kind == "i":
            _, name, label, i, observed = event
            if type(i) is not int or not self.frames:
                return
            if name.startswith("@"):
                table = self.last_vars.get(name[1:])
                if type(table) is dict and (len(table) < 64 or str(i) in table):
                    self.lookup = dict(name=name[1:], key=i, found=str(i) in table)
                return
            if name.startswith("[]"):
                row = next((r for r in reversed(self.reads) if r[0] == name[2:]), None)
                if row:
                    self.cells.append([row[1], i, False])
                return
            a = self.last_vars.get(name)
            value = a[i] if type(a) in (str, list) and 0 <= i < len(a) else None
            if value is None or value == "…":
                value = observed
            read = [name, i, label, "read", True, value, i]
            self.reads.append(read)
            if value is not None:
                self.pair = (self.pair + [read])[-2:]
        elif kind == "c" and self.frames:
            _, op, a, x, b, y, v = event
            indices = []
            for exp in (a, b):
                match = next((r for r in reversed(self.reads) if r[0] + "[" + r[2] + "]" in exp), None)
                indices.append(match[1] if match else None)
            self.ops.append(
                dict(
                    kind="compare",
                    op=op,
                    line=self.frames[-1]["line"],
                    values=[x, y],
                    result=v,
                    names=[a, b],
                    indices=indices,
                )
            )
        elif kind == "m" and self.frames:
            self.measurement = product(event, self.pair, self.frames[-1]["line"], self.saved)
        elif kind == "s" and self.frames:
            _, a, x, b, y, d = event
            if all(type(v) in (int, float) for v in (x, y, d)):
                self.subtraction = (a, x, b, y, d)
        elif kind in ("b", "e"):
            self.add(event)

    def add(self, event):
        _, line, fid, fn, call, values, root, rows, depth = event
        if type(line) is not int or not 1 <= line <= len(self.driver.code.splitlines()):
            return
        self.stack = self.stack[: max(depth - 1, 0)] + [fid]
        graph = {r[0]: r for r in rows}
        old = self.scopes.get(fid)
        display = {k: preview(v, graph) for k, v in values.items()}
        types = {k: typename(v) for k, v in values.items()}
        sizes = {
            k: len(v) for k, v in values.items() if isinstance(v, (dict, list, str)) and not node_value(v)
        }
        maps = {
            k: dict(size=len(v), entries=list(display[k].items()))
            for k, v in values.items()
            if type(v) is dict and type(display[k]) is dict and not node_value(v)
        }
        if self.n == 1:
            for table in maps.values():
                table["entries"] = [
                    [int(k) if re.fullmatch(r"-?\d+", k) else k, v] for k, v in table["entries"]
                ]
        primary = self.driver.params[:1] if fn == self.driver.entry else []
        names = [k for k in primary if isinstance(values.get(k), (list, str))]
        arr = root if type(root) in (list, str) and self.n not in DESIGN and self.n != 23 else []
        length, bars = len(arr), list(enumerate(arr))
        if type(root) is dict and "$length" in root:
            length, bars = root["$length"], root["$bars"]
            for key in names:
                sizes[key] = length
        elif event[0] == "e" and length > 64 and old and old["n"] == length:
            slots = sorted({i for i, _ in old["bars"]} | {r[1] for r in self.reads if 0 <= r[1] < length})
            bars = [(i, arr[i]) for i in slots]
        ops, self.ops = self.ops, []
        ids = {k: str(fid) + "-" + k for k, v in values.items() if type(v) is list}
        reads = self.reads
        pointers = {r[2]: values[r[2]] for r in self.pair if r[2] in values and type(values[r[2]]) is int}
        if old:
            for k, v in display.items():
                before = old["vars"].get(k)
                if type(v) is list and type(before) is list and self.n not in GRIDS:
                    for i, (a, b) in enumerate(zip(before, v)):
                        if a != b and isinstance(b, (int, float, str, bool)):
                            ops.append(
                                dict(
                                    kind="write",
                                    line=old["line"],
                                    name=k,
                                    id=ids[k],
                                    index=i,
                                    before=a,
                                    after=b,
                                )
                            )
                    if len(v) == len(before) + 1 and v[:-1] == before:
                        ops.append(
                            dict(
                                kind="append",
                                line=old["line"],
                                name=k,
                                id=ids[k],
                                size=len(v),
                                before=before,
                                after=v,
                                value=v[-1],
                            )
                        )
                    if len(v) + 1 == len(before) and before[:-1] == v:
                        ops.append(
                            dict(
                                kind="pop",
                                line=old["line"],
                                name=k,
                                id=ids[k],
                                size=len(v),
                                before=before,
                                after=v,
                                value=before[-1],
                            )
                        )
                if self.n == 11 and len(reads) == 2 and isinstance(v, int) and v in [r[5] for r in reads]:
                    source = self.driver.code.splitlines()[old["line"] - 1]
                    if re.search(r"\b" + re.escape(k) + r"\s*:?=\s*[\w.:]*(min|max)\s*\(", source):
                        self.saved[k] = (v, [[r[1], r[5]] for r in reads])
        f = dict(
            line=line,
            kind="before" if event[0] == "b" else "end",
            fid=str(fid),
            fn=fn,
            depth=depth,
            vars=display,
            types=types,
            sizes=sizes,
            maps=maps,
            listIds=ids,
            reads=reads,
            pair=self.pair,
            pointers=pointers,
            n=length,
            bars=bars,
            inputNames=names,
            operations=ops,
            stdout=self.stdout[:2500],
            sequences={
                k: dict(n=len(v), bars=list(enumerate(v)))
                for k, v in values.items()
                if type(v) is list and len(v) > 12
            },
            calls=[self.scopes[i]["fn"] for i in self.stack[:-1] if i in self.scopes] + [fn],
        )
        if old and old["kind"] == "before" and event[0] == "b" and line != old["line"]:
            span = self.driver.trace.branches.get(old["line"])
            if span:
                f["condition"] = span[0] <= line <= span[1]
        if self.measurement:
            f["measurement"] = self.measurement
        if self.lookup:
            f["lookup"] = self.lookup
        if event[0] == "e" and self.result and fn == self.driver.entry:
            result = self.result[1]
            match = re.search(r"\breturn\s+(\w+)\s*;", self.driver.code.splitlines()[line - 1])
            if match:
                self.return_id = ids.get(match[1])
            if self.n in EXTENDED or self.n in BATCH:
                ops.append(
                    dict(
                        kind="return",
                        line=line,
                        name=match[1] if match else "",
                        owner=fn,
                        value=preview(result, graph),
                        valueType=typename(result),
                    )
                )
        if self.n == 121 and old:
            self.trade(f, old, reads)
        if self.n in DESIGN:
            f["methodCall"] = call
        if self.n in LISTS or self.n in TREES:
            f["graph"] = dict(
                nodes=rows,
                tree=self.n in TREES,
                initial=len(self.driver.nodes),
                names={k: v["$ref"] for k, v in values.items() if node_value(v)},
            )
        if self.n in GRIDS:
            f["grid"] = grid_data(root, old)
            f["grid"]["hits"] = self.cells + f["grid"]["hits"]
        if depth == 1:
            self.main_scope = (f, values)
        self.last_vars = values
        self.frames.append(f)
        self.scopes[fid] = f
        self.reads = []
        self.measurement = None
        self.subtraction = None
        self.lookup = None
        self.cells = []

    def trade(self, frame, old, reads):
        # A numeric coincidence elsewhere in the array isn't evidence of a trade.
        def observed(expression, value):
            for name, i, key, _, _, price, _ in reversed(reads):
                if price == value and name + "[" + key + "]" in expression:
                    return [i, value]
            point = self.prices.get((old["fid"], expression.strip()))
            if point and point[1] == value:
                return point

        if self.subtraction:
            a, x, b, y, d = self.subtraction
            frame["subtraction"] = dict(left=x, right=y, result=d, line=old["line"])
            sell, buy = observed(a, x), observed(b, y)
            if buy and sell and d == x - y:
                frame["priceDifference"] = dict(buy=buy, sell=sell, profit=d, line=old["line"])
        source = self.driver.code.splitlines()[old["line"] - 1]
        for name, v in frame["vars"].items():
            if type(v) is not int or v == old["vars"].get(name):
                continue
            key = (old["fid"], name)
            self.prices.pop(key, None)
            assign = re.search(r"\b" + re.escape(name) + r"\s*=\s*([^;]+)", source)
            if assign and not self.subtraction:
                point = observed(assign[1], v)
                if point:
                    self.prices[key] = point


class Submission:
    """Map source locations, decode events and grade a WASI run."""

    def __init__(self, request):
        self.done = False
        self.messages = []
        self.spec = SPECS[request["problem"]]
        code = request["source"]
        if type(code) is not str or len(code) > 48000:
            raise ValueError("Use a smaller source file.")
        self.raw, self.args, self.nodes, self.expected = inputs(
            self.spec, request["raw"], request.get("target")
        )
        if self.expected is not None:
            self.messages.append(dict(type="reference", reference=self.expected))
        try:
            self.driver = Driver(self.spec, code, self.args, self.nodes)
        except SourceError as e:
            self.messages.append(
                dict(type="done", status="error", phase="parse", line=e.line, message=str(e))
            )
            self.done = True
            return
        self.trace = Trace(self.driver)
        possible = sorted(self.driver.trace.lines)
        mapping = {
            str(i): next((p for p in possible if p >= i), i) for i in range(1, len(code.splitlines()) + 1)
        }
        self.messages.append(dict(type="bindings", bindings=mapping))

    def outcome(self, rc):
        trace = self.trace
        frames = trace.frames
        if trace.limited or rc in (124, 137, 152, -9, -24):
            done = dict(type="done", status="limit", message="Execution limit reached.")
        elif rc or not trace.result:
            done = diagnostics(self.driver, trace.stdout, frames, rc)
            if frames and trace.reads and self.spec.number in (1, 11, 35, 121, 283, 739):
                frames[-1]["reads"] = trace.reads
                # The last stop may already have been sent before the trap.
                done["faultReads"] = trace.reads
                for read in trace.reads:
                    if read[1] < 0 or read[1] >= frames[-1]["n"]:
                        done[
                            "message"
                        ] = f"Index {read[1]} is outside {read[0]} (size {frames[-1]['n']})."
                        break
        else:
            done = judge(
                self.spec, self.raw, self.args, self.nodes, self.expected, self.driver.entry, trace.result
            )
            if trace.return_id:
                done["outputId"] = trace.return_id
        if done["status"] != "error":
            done["stdout"] = trace.stdout
        return done
