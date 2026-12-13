"""LeetCode calling conventions shared by the editor, runners and independent grader."""
from dataclasses import dataclass

from catalog import BATCH
from extended import EXTENDED
from structures import DESIGN, GRIDS, LISTS, TREES, MUTATING, arguments, validate_input
from answers import reference


BASIC = {
    1: ("twoSum", "nums target"),
    11: ("maxArea", "height"),
    35: ("searchInsert", "nums target"),
    121: ("maxProfit", "prices"),
    283: ("moveZeroes", "nums"),
    739: ("dailyTemperatures", "temperatures"),
}
MUTATES = MUTATING | {75, 283}
RETURNS = {
    "bool": {20, 55, 74, 79, 98, 101, 139, 141, 207, 234, 240, 416},
    "float": {4},
    "str": {5, 76, 394},
    "str[]": {17, 22},
    "str[][]": {49, 51, 131},
    "int[]": {1, 34, 54, 94, 199, 238, 239, 347, 438, 739, 763},
    "int[][]": {15, 39, 46, 56, 78, 102, 118},
    "list": {2, 19, 21, 23, 24, 25, 142, 148, 160, 206},
    "tree": {105, 108, 226, 236},
    "random": {138},
    "void": MUTATES,
    "design": DESIGN,
}
TYPES = {
    "int": "int",
    "float": "double",
    "bool": "bool",
    "str": "string",
    "char": "char",
    "list": "ListNode*",
    "tree": "TreeNode*",
    "random": "Node*",
    "void": "void",
}


def spell(typ):
    if typ.endswith("[]"):
        return "vector<" + spell(typ[:-2]) + ">"
    return TYPES[typ]


def argtype(n, k):
    if k == "lists":
        return "list[]"
    if k in ("head", "l1", "l2", "list1", "list2", "headA", "headB"):
        return "random" if n == 138 else "list"
    if k == "root" or n == 236 and k in ("p", "q"):
        return "tree"
    if k in ("s", "t", "p", "word", "word1", "word2", "digits", "text1", "text2"):
        return "str"
    if k in ("strs", "wordDict", "ops"):
        return "str[]"
    if k in ("matrix", "grid", "board", "prerequisites", "intervals"):
        return "char[][]" if n in (79, 200) else "int[][]"
    if k in (
        "nums",
        "nums1",
        "nums2",
        "prices",
        "temperatures",
        "height",
        "heights",
        "candidates",
        "coins",
        "preorder",
        "inorder",
    ):
        return "int[]"
    return "int"


@dataclass
class Spec:
    number: int
    method: str
    params: list
    result: str

    @property
    def names(self):
        return [k for k, _ in self.params]


def spec(n):
    if n in BASIC:
        method, names = BASIC[n]
        names = names.split()
    elif n in BATCH:
        item = BATCH[n]
        method, names = item["method"], [item["argument"]]
        if "targetName" in item:
            names.append(item["targetName"])
    else:
        method, names = EXTENDED[n]["method"], EXTENDED[n]["params"]
    result = next((k for k, group in RETURNS.items() if n in group), "int")
    return Spec(n, method, [(name, argtype(n, name)) for name in names], result)


SPECS = {n: spec(n) for n in [*BASIC, *BATCH, *EXTENDED]}


def inputs(s, raw, target):
    if s.number in EXTENDED:
        item = EXTENDED[s.number]
        if not isinstance(raw, dict):
            if len(item["fields"]) != 1:
                raise ValueError("Expected a JSON object.")
            raw = {item["fields"][0]: raw}
        raw = {key: raw[key] for key in item["fields"]}
        validate_input(item, raw)
        args, nodes = arguments(item, raw)
        expected = reference(s.number, raw)
        return raw, args, nodes, expected
    if type(raw) is not list or not raw or any(type(v) is not int for v in raw):
        raise ValueError("Enter an integer array.")
    if len(s.params) > 1 and type(target) is not int:
        raise ValueError("Enter an integer target.")
    return raw, [raw] + ([target] if len(s.params) > 1 else []), [], None
