"""Reference results use pristine inputs and run outside the learner's trace."""
from structures import DESIGN, TREES, LISTS, binary_tree, encode_tree


def design_answers(number, data):
    from bisect import insort
    allowed = {
        146: {"get":1, "put":2}, 155: {"push":1, "pop":0, "getMin":0, "top":0},
        208: {"insert":1, "search":1, "startsWith":1}, 295: {"addNum":1, "findMedian":0}
    }[number]
    calls = data["args"]
    if len(calls[0]) != int(number == 146) or (number == 146 and (type(calls[0][0]) is not int or calls[0][0] < 1)):
        raise ValueError("Check the constructor arguments.")
    answers, values, words, used, cache = [None], [], set(), [], {}
    for i, (op, params) in enumerate(zip(data["ops"][1:], calls[1:]), 1):
        if allowed.get(op) != len(params) or any(type(x) is not (str if number == 208 else int) for x in params):
            raise ValueError("Check operation " + str(i) + " and its arguments.")
        answer = None
        if number == 146:
            key = params[0]
            if op == "put":
                cache[key] = params[1]
            else:
                answer = cache.get(key, -1)
            if key in cache:
                if key in used:
                    used.remove(key)
                used.append(key)
                if len(used) > calls[0][0]:
                    del cache[used.pop(0)]
        elif number == 208:
            word = params[0]
            if op == "insert":
                words.add(word)
            elif op == "search":
                answer = word in words
            else:
                answer = any(w.startswith(word) for w in words)
        elif op == "addNum":
            insort(values, params[0])
        elif op == "push":
            values.append(params[0])
        elif not values:
            raise ValueError("Operation " + str(i) + " needs at least one stored value.")
        elif op == "pop":
            values.pop()
        elif op == "top":
            answer = values[-1]
        elif op == "getMin":
            answer = min(values)
        else:
            answer = (values[len(values)//2] + values[(len(values)-1)//2])/2
        answers.append(answer)
    return answers


def list_answer(number, data):
    head = data.get("head", [])
    if number == 160:
        return data["skipA"] if data["skipA"] < len(data["listA"]) else None
    if number == 206:
        return head[::-1]
    if number == 234:
        return head == head[::-1]
    if number == 141:
        return data["pos"] >= 0
    if number == 142:
        return data["pos"] if data["pos"] != -1 else None
    if number == 138:
        return head
    if number == 19:
        i = len(head) - data["n"]
        return head[:i] + head[i+1:]
    if number == 21:
        return sorted(data["list1"] + data["list2"])
    if number == 23:
        return sorted(x for row in data["lists"] for x in row)
    if number == 148:
        return sorted(head)
    if number == 2:
        def value(digits):
            return sum(d * 10**i for i, d in enumerate(digits))
        total = value(data["l1"]) + value(data["l2"])
        return [int(c) for c in str(total)[::-1]]
    k = data.get("k", 2)
    result = []
    for i in range(0,len(head),k):
        part = head[i:i+k]
        result.extend(part[::-1] if len(part) == k else part)
    return result


def tree_answer(number, data):
    if number in (105,108):
        ordered = data["inorder"] if number == 105 else data["nums"]
        queue, values = [(0,len(ordered))], []
        if number == 105:
            # Each inorder interval has a unique root, the earliest preorder value in it.
            ranks = {v:i for i,v in enumerate(data["preorder"])}
        for lo, hi in queue:
            if lo >= hi:
                values.append(None)
                continue
            mid = (lo + hi)//2
            if number == 105:
                mid = min(range(lo,hi),key=lambda i:ranks[ordered[i]])
            values.append(ordered[mid])
            queue.extend([(lo,mid),(mid+1,hi)])
        while values and values[-1] is None:
            values.pop()
        return values
    root, nodes = binary_tree(data["root"])
    if number == 226:
        for node in nodes:
            node.left, node.right = node.right, node.left
        return encode_tree(root)
    if number == 101:
        pairs = [(root, root)]
        for a, b in pairs:
            if a is None or b is None:
                if a is not b:
                    return False
            elif a.val != b.val:
                return False
            else:
                pairs.extend([(a.left,b.right),(a.right,b.left)])
        return True
    if number in (94,98,230):
        stack = [(root, False)]
        order = []
        while stack:
            node, seen = stack.pop()
            if not node:
                continue
            if seen:
                order.append(node.val)
            else:
                stack.extend([(node.right,False),(node,True),(node.left,False)])
        if number == 94:
            return order
        if number == 98:
            return all(a < b for a,b in zip(order,order[1:]))
        return order[data["k"]-1]
    if number in (102,104,199,236,437,114):
        parents, levels, preorder, count = {}, [], [], 0
        todo = [(root, None, 0)]
        while todo:
            node, parent, depth = todo.pop()
            if node is None:
                continue
            parents[node] = parent
            if depth == len(levels):
                levels.append([])
            levels[depth].append(node.val)
            preorder.append(node.val)
            if number == 437:
                p, amount = node, 0
                while p:
                    amount += p.val
                    count += int(amount == data["targetSum"])
                    p = parents[p]
            todo.extend([(node.right,node,depth+1),(node.left,node,depth+1)])
        if number == 236:
            lookup = {node.val:node for node in nodes}
            path = set()
            node = lookup[data["p"]]
            while node:
                path.add(node)
                node = parents[node]
            node = lookup[data["q"]]
            while node not in path:
                node = parents[node]
            return node.val
        return {102:levels,104:len(levels),199:[r[-1] for r in levels],437:count,114:preorder}[number]
    gains = {}
    best = 0 if number == 543 else root.val
    for node in reversed(nodes):
        left, right = gains.get(node.left,0), gains.get(node.right,0)
        weight = 1 if number == 543 else node.val
        best = max(best,left+right+(0 if number == 543 else weight))
        gains[node] = max(0,max(left,right)+weight)
    return best


def grid_answer(number, data):
    grid = data.get("grid",data.get("matrix",data.get("board")))
    rows, cols = len(grid), len(grid[0])
    if number in (74,240):
        return any(data["target"] in row for row in grid)
    if number == 48:
        return [[grid[rows-1-c][r] for c in range(rows)] for r in range(cols)]
    if number == 73:
        columns = {j for row in grid for j,v in enumerate(row) if v == 0}
        return [[0 if j in columns else v for j,v in enumerate(row)] if 0 not in row else [0]*cols for row in grid]
    if number == 54:
        out, r, c, dr, dc, seen = [], 0, 0, 0, 1, set()
        for _ in range(rows*cols):
            out.append(grid[r][c])
            seen.add((r,c))
            if not (0 <= r+dr < rows and 0 <= c+dc < cols) or (r+dr,c+dc) in seen:
                dr,dc = dc,-dr
            r,c = r+dr,c+dc
        return out
    if number == 64:
        costs = [row[:] for row in grid]
        for r in range(rows):
            for c in range(cols):
                options = []
                if r:
                    options.append(costs[r-1][c])
                if c:
                    options.append(costs[r][c-1])
                if options:
                    costs[r][c] += min(options)
        return costs[-1][-1]
    def neighbors(r,c):
        return [(x,y) for x,y in ((r-1,c),(r,c-1),(r+1,c),(r,c+1)) if 0 <= x < rows and 0 <= y < cols]
    coords = [(r,c) for r in range(rows) for c in range(cols)]
    if number == 79:
        word = data["word"]
        if not word:
            return True
        todo = [(p,0,set()) for p in coords]
        while todo:
            (r,c), i, visited = todo.pop()
            if grid[r][c] == word[i] and (r,c) not in visited:
                if i+1 == len(word):
                    return True
                for neighbor in neighbors(r,c):
                    todo.append((neighbor,i+1,visited | {(r,c)}))
        return False
    if number == 200:
        land = {(r,c) for r,c in coords if grid[r][c] == "1"}
        count = 0
        while land:
            group = [land.pop()]
            count += 1
            for r,c in group:
                for cell in neighbors(r,c):
                    if cell in land:
                        land.remove(cell)
                        group.append(cell)
        return count
    queue = [(r,c,0) for r,c in coords if grid[r][c] == 2]
    fresh = {(r,c) for r,c in coords if grid[r][c] == 1}
    minutes = 0
    for r,c,minutes in queue:
        for x,y in neighbors(r,c):
            if (x,y) in fresh:
                fresh.remove((x,y))
                queue.append((x,y,minutes+1))
    return -1 if fresh else minutes


def combinations_answer(number, data):
    from itertools import permutations, product, combinations
    if number == 46:
        return [list(row) for row in permutations(data["nums"])]
    if number == 78:
        values = data["nums"]
        return [list(row) for n in range(len(values)+1) for row in combinations(values,n)]
    if number == 17:
        digits = data["digits"]
        keys = ("","","abc","def","ghi","jkl","mno","pqrs","tuv","wxyz")
        return ["".join(row) for row in product(*(keys[int(c)] for c in digits))] if digits else []
    if number == 22:
        answers = [[""]]
        for i in range(1,data["n"]+1):
            answers.append(["("+l+")"+r for k in range(i) for l in answers[k] for r in answers[i-k-1]])
        return answers[-1]
    if number == 51:
        n = data["n"]
        boards = []
        def search(path):
            if len(path) == n:
                boards.append(["."*x+"Q"+"."*(n-1-x) for x in path])
                return
            for col in range(n):
                if all(col != x and abs(col-x) != len(path)-row for row,x in enumerate(path)):
                    search(path+[col])
        search([])
        return boards
    if number == 39:
        target = data["target"]
        ways = [[[]]] + [[] for _ in range(target)]
        for value in sorted(data["candidates"]):
            for i in range(value, target+1):
                ways[i].extend(row + [value] for row in ways[i-value])
        return ways[target]
    s = data["s"]
    ways = [[[]]]
    for end in range(1,len(s)+1):
        ways.append([row + [s[j:end]] for j in range(end) if s[j:end] == s[j:end][::-1] for row in ways[j]])
    return ways[-1]


def array_answer(number, data):
    nums = data.get("nums", [])
    if number == 49:
        from collections import Counter
        words = {}
        for word in data["strs"]:
            words.setdefault(tuple(sorted(Counter(word).items())), []).append(word)
        return list(words.values())
    if number == 15:
        triples = set()
        for i,v in enumerate(nums):
            seen = set()
            for w in nums[i+1:]:
                if -v-w in seen:
                    triples.add(tuple(sorted([v,w,-v-w])))
                seen.add(w)
        return [list(row) for row in sorted(triples)]
    if number == 239:
        from heapq import heappush, heappop
        k, heap, answers = data["k"], [], []
        for i,n in enumerate(nums):
            heappush(heap, (-n,i))
            while heap[0][1] <= i-k:
                heappop(heap)
            if i+1 >= k:
                answers.append(-heap[0][0])
        return answers
    if number == 56:
        events = sorted((v,i) for pair in data["intervals"] for i,v in enumerate(pair))
        n, out = 0, []
        for value, end in events:
            if n == 0:
                start = value
            n += -1 if end else 1
            if n == 0:
                out.append([start,value])
        return out
    if number == 189:
        return [nums[(i-data["k"]) % len(nums)] for i in range(len(nums))]
    if number == 41:
        seen = set(nums)
        return next(i for i in range(1,len(nums)+2) if i not in seen)
    if number == 4:
        values = sorted(data["nums1"] + data["nums2"])
        n = len(values)
        return (values[n//2] + values[(n-1)//2])/2
    if number == 33:
        return nums.index(data["target"]) if data["target"] in nums else -1
    if number == 34:
        matches = [i for i,v in enumerate(nums) if v == data["target"]]
        return [matches[0], matches[-1]] if matches else [-1,-1]
    if number == 153:
        return min(nums)
    if number == 215:
        return sorted(nums)[-data["k"]]
    if number == 347:
        from collections import Counter
        return [v for v,n in Counter(nums).most_common(data["k"])]
    if number == 31:
        for i in range(len(nums)-2,-1,-1):
            if nums[i] < nums[i+1]:
                rest = sorted(nums[i:])
                swap = next(v for v in rest if v > nums[i])
                rest.remove(swap)
                return nums[:i]+[swap]+rest
        return sorted(nums)
    if number == 287:
        seen = set()
        for v in nums:
            if v in seen:
                return v
            seen.add(v)
    if number == 84:
        heights = data["heights"]
        def widths(seq):
            out, stack = [], []
            for i,h in enumerate(seq):
                while stack and seq[stack[-1]] >= h:
                    stack.pop()
                out.append(i-(stack[-1] if stack else -1))
                stack.append(i)
            return out
        return max((v*(l+r-1) for v,l,r in zip(heights,widths(heights),widths(heights[::-1])[::-1])),default=0)
    if number == 207:
        neighbors = [[] for _ in range(data["numCourses"])]
        for child,parent in data["prerequisites"]:
            neighbors[parent].append(child)
        colors = [0]*len(neighbors)
        for start in range(len(neighbors)):
            todo = [(start,False)]
            while todo:
                v, exiting = todo.pop()
                if exiting:
                    colors[v] = 2
                elif colors[v] == 1:
                    return False
                elif not colors[v]:
                    colors[v] = 1
                    todo.append((v,True))
                    todo.extend((u,False) for u in neighbors[v])
        return True
    raise ValueError("Unknown exercise " + str(number))


def words_answer(number, data, series):
    s = data["s"]
    if number == 3:
        left, best, active, sizes, edges = 0, 0, set(), [], []
        for i,ch in enumerate(s):
            while ch in active:
                active.remove(s[left])
                left += 1
            active.add(ch)
            best = max(best,len(active))
            edges.append(left)
            sizes.append(best)
        series["prefix"] = dict(label="Longest unique length through index",values=sizes)
        series["left"] = dict(label="Unique suffix start at index",values=edges)
        return best
    if number in (438,76):
        from collections import Counter
        t = data.get("t",data.get("p"))
        if not t:
            return "" if number == 76 else []
        need = Counter(t)
        left, window, starts, matched = 0, {}, [], 0
        best = None
        for i,ch in enumerate(s):
            window[ch] = window.get(ch,0)+1
            if ch in need and window[ch] == need[ch]:
                matched += 1
            while matched == len(need):
                if best is None or i+1-left < best[1]-best[0]:
                    best = (left,i+1)
                if i+1-left == len(t):
                    starts.append(left)
                old = s[left]
                if old in need and window[old] == need[old]:
                    matched -= 1
                window[old] -= 1
                left += 1
        if number == 438:
            return starts
        return s[best[0]:best[1]] if best else ""
    if number == 20:
        stack = []
        pairs = dict(zip("([{",")]}"))
        for c in s:
            if c in pairs:
                stack.append(pairs[c])
            elif not stack or stack.pop() != c:
                return False
        return not stack
    if number == 394:
        stack = []
        for c in s:
            if c != "]":
                stack.append(c)
                continue
            parts = []
            while stack and stack[-1] != "[":
                parts.append(stack.pop())
            stack.pop()
            digits = []
            while stack and stack[-1].isdigit():
                digits.append(stack.pop())
            repeats = int("".join(reversed(digits)))
            unit = "".join(reversed(parts))
            if len(unit)*repeats > 100000:
                raise ValueError("Decoded text exceeds 100,000 characters.")
            stack.append(unit*repeats)
        return "".join(stack)
    if number == 763:
        spans = {}
        for i,c in enumerate(s):
            spans.setdefault(c,[i,i])[1] = i
        result = []
        for first,last in sorted(spans.values()):
            if not result or first > result[-1][1]:
                result.append([first,last])
            else:
                result[-1][1] = max(result[-1][1],last)
        return [end-start+1 for start,end in result]
    if number == 139:
        words = set(data["wordDict"])
        reachable = [True]+[False]*len(s)
        for i in range(len(s)):
            if reachable[i]:
                for word in words:
                    if s.startswith(word,i):
                        reachable[i+len(word)] = True
        series["prefix"] = dict(label="Can split the first i letters",values=reachable)
        return reachable[-1]
    if number == 32:
        sizes, best, prefix = [0]*(len(s)+1), 0, []
        for i,c in enumerate(s):
            j = i-sizes[i]-1
            if c == ")" and j >= 0 and s[j] == "(":
                sizes[i+1] = sizes[i]+2+sizes[j]
            best = max(best,sizes[i+1])
            prefix.append(best)
        series["prefix"] = dict(label="Best valid length through index",values=prefix)
        return best
    best = ""
    for end in range(1,len(s)+1):
        for length in (len(best)+2,len(best)+1):
            if length <= end:
                word = s[end-length:end]
                if word == word[::-1]:
                    best = word
                    break
    return best


def dp_answer(number, data, series):
    if number == 70:
        a = [1,1]
        for i in range(2,data["n"]+1):
            a.append(a[-1]+a[-2])
        series["ways"] = dict(label="Ways to reach step i",values=a)
        return a[-1]
    if number == 118:
        rows = []
        for i in range(data["numRows"]):
            row = [1]
            for j in range(1,i+1):
                row.append(row[-1]*(i+1-j)//j)
            rows.append(row)
        return rows
    if number in (279,322):
        amount = data.get("n",data.get("amount"))
        values = data["coins"] if number == 322 else [i*i for i in range(1,int(amount**0.5)+1)]
        cost = [0]+[None]*amount
        queue = [0]
        for v in queue:
            for step in values:
                j = v+step
                if j <= amount and cost[j] is None:
                    cost[j] = cost[v]+1
                    queue.append(j)
        series["cost"] = dict(label="Minimum count for amount i", values=cost)
        return -1 if cost[-1] is None else cost[-1]
    if number == 62:
        row = [1]
        for i in range(1,data["m"]):
            row.append(row[-1]*(data["n"]+i-1)//i)
        series["row"] = dict(label="Paths to last column at row i",values=row)
        return row[-1]
    a,b = (data["text1"],data["text2"]) if number == 1143 else (data["word1"],data["word2"])
    edit = number == 72
    prev = list(range(len(b)+1)) if edit else [0]*(len(b)+1)
    ends = [prev[-1]]
    for i,x in enumerate(a,1):
        row = [i if edit else 0]
        for j,y in enumerate(b,1):
            if edit:
                row.append(min(prev[j]+1,row[-1]+1,prev[j-1]+int(x != y)))
            else:
                row.append(max(prev[j],row[-1],prev[j-1]+int(x == y)))
        prev = row
        ends.append(row[-1])
    series["prefix"] = dict(label="Result for first i characters of input 1",values=ends)
    return prev[-1]


def reference(number, data):
    series = {}
    if number in DESIGN:
        value = design_answers(number,data)
    elif number in LISTS:
        value = list_answer(number,data)
    elif number in TREES:
        value = tree_answer(number,data)
    elif number in (48,54,64,73,74,79,200,240,994):
        value = grid_answer(number,data)
    elif number in (17,22,39,46,51,78,131):
        value = combinations_answer(number,data)
    elif number in (62,70,72,118,279,322,1143):
        value = dp_answer(number,data,series)
    elif number in (3,5,20,32,76,139,394,438,763):
        value = words_answer(number,data,series)
    else:
        value = array_answer(number,data)
    if isinstance(value,list) and number not in (15,17,22,39,46,49,51,78,131,347,438,108):
        series["slot"] = dict(label="Result at index",values=value)
    if isinstance(value,(str,list)):
        series["size"] = dict(label="Final result length",values=[len(value)])
    return dict(value=value,series=series)


def equivalent(got, expected, real=False):
    if isinstance(expected,list):
        return (type(got) in (tuple,list) and len(got) == len(expected)
                and all(equivalent(a,b,real) for a,b in zip(got,expected)))
    if real and type(expected) in (int,float):
        return type(got) in (int,float) and abs(got-expected) <= 1e-5
    return type(got) is type(expected) and got == expected


def matches(number, got, expected, raw, returned):
    if number in (5,76):
        if not isinstance(got,str) or len(got) != len(expected) or got not in raw["s"]:
            return False
        if number == 5:
            return got == got[::-1]
        from collections import Counter
        return not got or not (Counter(raw["t"]) - Counter(got))
    if number == 108:
        order, depths = [], {}
        todo = [(returned,False)]
        while todo:
            node, done = todo.pop()
            if node is None:
                continue
            if not done:
                todo.extend([(node,True),(node.right,False),(node.left,False)])
            else:
                l,r = depths.get(node.left,0),depths.get(node.right,0)
                if abs(l-r) > 1:
                    return False
                depths[node] = 1+max(l,r)
        stack, node = [], returned
        while stack or node:
            while node:
                stack.append(node)
                node = node.left
            node = stack.pop()
            order.append(node.val)
            node = node.right
        return equivalent(order,raw["nums"])
    if number in (15,17,22,39,46,49,51,78,131,347,438):
        if type(got) not in (list,tuple) or len(got) != len(expected):
            return False
        def canonical(rows):
            if number in (15,39,49,78):
                if any(type(r) not in (list,tuple) for r in rows):
                    return None
                return sorted(sorted(r) for r in rows)
            return sorted(rows)
        return equivalent(canonical(got),canonical(expected))
    return equivalent(got,expected,number in (4,295))
