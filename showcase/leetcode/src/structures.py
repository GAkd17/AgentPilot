"""Object adapters shared by the Python recorder and the independent answer checks."""
from copy import deepcopy


class ListNode:
    def __init__(self, val=0, next=None):
        self.val = val
        self.next = next


class TreeNode:
    def __init__(self, val=0, left=None, right=None):
        self.val = val
        self.left = left
        self.right = right


class Node(ListNode):
    def __init__(self, x=0, next=None, random=None):
        super().__init__(x, next)
        self.random = random


DESIGN = {146, 155, 208, 295}
LISTS = {2, 19, 21, 23, 24, 25, 138, 141, 142, 148, 160, 206, 234}
TREES = {94, 98, 101, 102, 104, 105, 108, 114, 124, 199, 226, 230, 236, 437, 543}
GRIDS = {48, 54, 64, 73, 74, 79, 200, 240, 994}
MUTATING = {31, 48, 73, 114, 189}
NODE_TYPES = (ListNode, TreeNode)


def linked(values, cls=ListNode):
    nodes = [cls(value) for value in values]
    for i in range(1, len(nodes)):
        nodes[i - 1].next = nodes[i]
    return (nodes[0] if nodes else None), nodes


def binary_tree(values):
    nodes = [TreeNode(values[0])] if values and values[0] is not None else []
    pos = 1
    for parent in nodes:
        for side in ("left", "right"):
            if pos < len(values) and values[pos] is not None:
                child = TreeNode(values[pos])
                setattr(parent, side, child)
                nodes.append(child)
            pos += 1
    if any(v is not None for v in values[pos:]):
        raise ValueError("A tree value has no parent in level order.")
    return (nodes[0] if nodes else None), nodes


def validate_input(spec, raw):
    number = spec["id"]
    missing = [name for name in spec["fields"] if name not in raw]
    if missing:
        raise ValueError("Missing input field " + missing[0])
    for name in spec["fields"]:
        v = raw[name]
        if name in ("word", "word1", "word2", "text1", "text2", "digits", "s", "p", "t") and number != 236:
            if not isinstance(v, str):
                raise ValueError("Enter a string for " + name + ".")
        elif name in ("k", "n", "m", "numRows", "target", "amount", "pos", "skipA", "skipB",
                      "targetSum", "numCourses", "p", "q"):
            if type(v) is not int:
                raise ValueError("Enter an integer for " + name + ".")
        elif type(v) is not list:
            raise ValueError("Enter an array for " + name + ".")
        elif name in ("strs", "wordDict", "ops"):
            if not all(type(x) is str for x in v):
                raise ValueError("Expected an array of strings for " + name + ".")
        elif name in ("grid", "matrix", "board", "prerequisites", "intervals", "lists", "args") or number == 138:
            if any(type(row) is not list for row in v):
                raise ValueError("Enter rows as JSON arrays.")
            if name != "args":
                for row in v:
                    if name in ("prerequisites","intervals") or number == 138:
                        if len(row) != 2:
                            raise ValueError("Each entry must have two values.")
                    for j, x in enumerate(row):
                        if number == 79 and type(x) is str and len(x) == 1:
                            continue
                        if number == 200 and x in ("0", "1"):
                            continue
                        if number == 138 and j == 1 and x is None:
                            continue
                        if type(x) is not int or number in (79, 200):
                            raise ValueError("Check the cell types in " + name + ".")
        elif not all(type(x) is int or name == "root" and x is None for x in v):
            raise ValueError("Expected integer values in " + name + ".")
    if number in GRIDS:
        rows = raw[spec["params"][0]]
        if not rows or not rows[0] or any(len(row) != len(rows[0]) for row in rows):
            raise ValueError("Enter a nonempty rectangular grid.")
        if number == 48 and len(rows) != len(rows[0]):
            raise ValueError("Rotation requires a square grid.")
    if number in (19, 25, 215, 239, 347, 230):
        size = len(raw.get("head", raw.get("nums", [])))
        if number == 347:
            size = len(set(raw["nums"]))
        if number == 230:
            size = sum(v is not None for v in raw["root"])
        if not 1 <= raw.get("k",raw.get("n")) <= size:
            raise ValueError("The requested count is outside the input.")
    if number in (39, 322) and any(x <= 0 for x in raw[spec["params"][0]]):
        raise ValueError("Use positive denominations.")
    if number in (33, 153, 189, 287) and not raw["nums"]:
        raise ValueError("Enter a nonempty array.")
    if number in (22, 51, 62, 70, 118, 279) and min(raw[k] for k in spec["fields"]) < 1:
        raise ValueError("Use positive dimensions.")
    # Reject oversized enumeration requests before constructing their result sets.
    bounds = {17:("digits",4), 22:("n",8), 39:("target",40), 46:("nums",6),
              51:("n",9), 70:("n",45), 78:("nums",10), 118:("numRows",30),
              131:("s",16), 207:("numCourses",2000), 279:("n",10000), 322:("amount",10000)}
    if number in bounds:
        name, limit = bounds[number]
        size = raw[name] if type(raw[name]) is int else len(raw[name])
        if not 0 <= size <= limit:
            raise ValueError("Use " + name + " in the problem range, up to " + str(limit) + ".")
    if number in (39,46,78):
        values = raw[spec["params"][0]]
        if len(set(values)) != len(values):
            raise ValueError("Enter distinct values.")
    if number == 124 and (not raw["root"] or raw["root"][0] is None):
        raise ValueError("Enter at least one tree node.")
    if number == 79 and not raw["word"]:
        raise ValueError("Enter a nonempty word.")
    if number == 62 and max(raw["m"],raw["n"]) > 100:
        raise ValueError("Use up to 100 rows and columns.")
    if number == 17 and any(x not in "23456789" for x in raw["digits"]):
        raise ValueError("Use digits 2 through 9.")
    if number == 207 and (raw["numCourses"] < 1 or any(not 0 <= x < raw["numCourses"] for edge in raw["prerequisites"] for x in edge)):
        raise ValueError("Course numbers must run from zero to numCourses minus one.")
    if number == 4 and not (raw["nums1"] or raw["nums2"]):
        raise ValueError("At least one array must contain a number.")
    if number == 138 and any(i is not None and not 0 <= i < len(raw["head"]) for v,i in raw["head"]):
        raise ValueError("Random links must be null or point into the list.")
    if number == 105 and (len(set(raw["preorder"])) != len(raw["preorder"]) or sorted(raw["inorder"]) != sorted(raw["preorder"])):
        raise ValueError("Both traversals must contain the same distinct values.")
    if number == 160:
        ia, ib = raw["skipA"], raw["skipB"]
        if not (0 <= ia <= len(raw["listA"]) and 0 <= ib <= len(raw["listB"]) and raw["listA"][ia:] == raw["listB"][ib:]):
            raise ValueError("The suffixes starting at skipA and skipB must agree.")
    if number == 287:
        nums = raw["nums"]
        if min(nums) < 1 or max(nums) >= len(nums):
            raise ValueError("Use values from 1 through len(nums) minus one.")


def arguments(spec, raw):
    number = spec["id"]
    data = deepcopy(raw)
    refs = []
    if number in DESIGN:
        ops, calls = data["ops"], data["args"]
        if not ops or ops[0] != spec["method"] or len(ops) != len(calls):
            raise ValueError("Use equal-length ops and args, starting with " + spec["method"] + ".")
    elif number == 160:
        a, an = linked(data["listA"])
        b, bn = linked(data["listB"][:data["skipB"]])
        start = data["skipA"]
        shared = an[start] if start < len(an) else None
        if bn:
            bn[-1].next = shared
        else:
            b = shared
        return [a, b], an + bn
    elif number == 138:
        head, refs = linked([pair[0] for pair in data["head"]], Node)
        for node, (_, index) in zip(refs, data["head"]):
            if index is not None:
                node.random = refs[index]
        return [head], refs
    elif number in LISTS:
        for name in spec["params"]:
            if name == "lists":
                heads = []
                for row in data[name]:
                    head, chain = linked(row)
                    heads.append(head)
                    refs.extend(chain)
                data[name] = heads
            elif name not in ("n", "k"):
                data[name], chain = linked(data[name])
                refs.extend(chain)
        if number in (141, 142) and data["pos"] != -1:
            if not 0 <= data["pos"] < len(refs):
                raise ValueError("Set pos to a valid node index or −1.")
            refs[-1].next = refs[data["pos"]]
    elif number in TREES and "root" in data:
        data["root"], refs = binary_tree(data["root"])
        if number == 236:
            by_value = {node.val:node for node in refs}
            if len(by_value) != len(refs) or any(data[name] not in by_value for name in ("p","q")):
                raise ValueError("Identify p and q by distinct input node values.")
            data["p"], data["q"] = by_value[data["p"]], by_value[data["q"]]
    return [data[name] for name in spec["params"]], refs


def encode_tree(root):
    queue, result, visited = [root], [], set()
    for node in queue:
        if node is None:
            result.append(None)
            continue
        if not isinstance(node, TreeNode) or id(node) in visited:
            raise ValueError("The returned tree contains a cycle, shared child or invalid link.")
        visited.add(id(node))
        result.append(node.val)
        queue.extend((node.left, node.right))
    while result and result[-1] is None:
        result.pop()
    return result


def chain_nodes(head, kind):
    seen, nodes = set(), []
    while head is not None:
        if not isinstance(head, kind) or id(head) in seen:
            raise ValueError("The returned chain contains a cycle or an invalid link.")
        seen.add(id(head))
        nodes.append(head)
        head = head.right if kind is TreeNode else head.next
    return nodes


def normalize_result(number, value, args, original):
    if number in MUTATING:
        value = args[0]
    if number in (142, 160, 236):
        if value is None:
            return None
        for i, node in enumerate(original):
            if node is value:
                return node.val if number == 236 else i
        raise ValueError("Return a reference to the original input node.")
    if number == 138:
        nodes = chain_nodes(value, Node)
        positions = {id(n): i for i, n in enumerate(nodes)}
        if any(id(n) in positions for n in original):
            raise ValueError("The copy shares nodes with the original list.")
        if any(n.random is not None and id(n.random) not in positions for n in nodes):
            raise ValueError("A random pointer leaves the copied list.")
        return [[n.val, positions[id(n.random)] if n.random is not None else None] for n in nodes]
    if number == 114:
        nodes = chain_nodes(value, TreeNode)
        if any(n.left is not None for n in nodes):
            raise ValueError("The flattened chain still has a left child.")
        if {id(n) for n in nodes} != {id(n) for n in original}:
            raise ValueError("The chain must contain every original node exactly once.")
        return [n.val for n in nodes]
    if number in (2, 19, 21, 23, 24, 25, 148, 206):
        nodes = chain_nodes(value, ListNode)
        if number in (24, 25):
            k = 2 if number == 24 else args[1]
            for i, node in enumerate(nodes):
                start = i // k * k
                index = start + k - 1 - i % k if start + k <= len(original) else i
                if index >= len(original) or original[index] is not node:
                    raise ValueError("Node order differs at position " + str(i) + ". Check the links.")
        return [n.val for n in nodes]
    if number in (105, 108, 226):
        return encode_tree(value)
    return value
