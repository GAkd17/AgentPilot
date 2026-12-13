"""Bilingual lessons for the remaining Hot 100 problems."""
import json

EXTENDED = {}


def register(number, title, slug, zh, method, params, sample,
             label, mistake, before, after, source, *, reference_stop=None):
    source = source.strip()
    assert source.count(before) == 1, (number, before)
    programs = {}
    for key, name, code in (("reference", label, source), ("bug", mistake, source.replace(before, after))):
        stop = reference_stop if key == "reference" and reference_stop else before
        line = source[:source.index(stop)].count("\n") + 1
        programs[key] = dict(label=name, code=code, points=[line])
    single = len(sample) == 1
    raw = next(iter(sample.values())) if single else sample
    EXTENDED[number] = dict(id=number, title=title, slug=slug, zh=zh, method=method, params=params,
                            argument=next(iter(sample)) if single else "Input", fields=list(sample),
                            input=json.dumps(raw, ensure_ascii=False, separators=(",", ":")),
                            first="reference", programs=programs,
                            batch=True, structured=True,
                            contract="inplace" if number in (31,48,73,114,189) else "result")


register(49, 'Group Anagrams', 'group-anagrams', '字母异位词分组',
         'groupAnagrams', ['strs'], {'strs': ['tea', 'dog', 'eat', 'god']},
         'Group by counts', 'Group by spelling',
         'tuple(sorted(word))', 'tuple(word)', """
class Solution:
    def groupAnagrams(self, strs):
        groups = {}
        for word in strs:
            key = tuple(sorted(word))
            groups.setdefault(key, []).append(word)
        return list(groups.values())
""")


register(15, '3Sum', '3sum', '三数之和',
         'threeSum', ['nums'], {'nums': [-3, 0, 1, 2, -1]},
         'Two pointers', 'Skip the nearest pair',
         'lo, hi = i + 1', 'lo, hi = i + 2', """
class Solution:
    def threeSum(self, nums):
        nums.sort()
        triples = []
        for i in range(len(nums) - 2):
            if i and nums[i] == nums[i - 1]:
                continue
            lo, hi = i + 1, len(nums) - 1
            while lo < hi:
                total = nums[i] + nums[lo] + nums[hi]
                if total < 0:
                    lo += 1
                elif total > 0:
                    hi -= 1
                else:
                    triples.append([nums[i], nums[lo], nums[hi]])
                    lo += 1
                    hi -= 1
                    while lo < hi and nums[lo] == nums[lo - 1]:
                        lo += 1
        return triples
""")


register(3, 'Longest Substring Without Repeating Characters', 'longest-substring-without-repeating-characters', '无重复字符的最长子串',
         'lengthOfLongestSubstring', ['s'], {'s': 'abcbdea'},
         'Last seen', 'Drop the right endpoint',
         'right - left + 1', 'right - left', """
class Solution:
    def lengthOfLongestSubstring(self, s):
        left = best = 0
        last = {}
        for right, char in enumerate(s):
            left = max(left, last.get(char, -1) + 1)
            best = max(best, right - left + 1)
            last[char] = right
        return best
""")


register(438, 'Find All Anagrams in a String', 'find-all-anagrams-in-a-string', '找到字符串中所有字母异位词',
         'findAnagrams', ['s', 'p'], {'s': 'baebab', 'p': 'ab'},
         'Frequency window', 'Report the end',
         'starts.append(i - len(p) + 1)', 'starts.append(i)', """
class Solution:
    def findAnagrams(self, s, p):
        from collections import Counter
        target, window = Counter(p), Counter()
        starts = []
        for i, char in enumerate(s):
            window[char] += 1
            if i >= len(p):
                old = s[i - len(p)]
                window[old] -= 1
                if not window[old]:
                    del window[old]
            if window == target:
                starts.append(i - len(p) + 1)
        return starts
""")


register(239, 'Sliding Window Maximum', 'sliding-window-maximum', '滑动窗口最大值',
         'maxSlidingWindow', ['nums', 'k'], {'nums': [2, 1, 4, 3, 6], 'k': 3},
         'Monotonic deque', 'Read the newest index',
         'maxima.append(nums[queue[0]])', 'maxima.append(nums[queue[-1]])', """
class Solution:
    def maxSlidingWindow(self, nums, k):
        from collections import deque
        queue = deque()
        maxima = []
        for i, value in enumerate(nums):
            while queue and queue[0] <= i - k:
                queue.popleft()
            while queue and nums[queue[-1]] <= value:
                queue.pop()
            queue.append(i)
            if i >= k - 1:
                maxima.append(nums[queue[0]])
        return maxima
""")


register(76, 'Minimum Window Substring', 'minimum-window-substring', '最小覆盖子串',
         'minWindow', ['s', 't'], {'s': 'ADOBECODEBANC', 't': 'ABC'},
         'Shrink the cover', 'Cut off the last letter',
         'best = (left, right + 1)', 'best = (left, right)', """
class Solution:
    def minWindow(self, s, t):
        from collections import Counter
        if not t:
            return ""
        need = Counter(t)
        left, missing = 0, len(t)
        best = (0, len(s) + 1)
        for right, char in enumerate(s):
            if need[char] > 0:
                missing -= 1
            need[char] -= 1
            while missing == 0:
                if right + 1 - left < best[1] - best[0]:
                    best = (left, right + 1)
                old = s[left]
                need[old] += 1
                if need[old] > 0:
                    missing += 1
                left += 1
        return s[best[0]:best[1]] if best[1] <= len(s) else ""
""")


register(56, 'Merge Intervals', 'merge-intervals', '合并区间',
         'merge', ['intervals'], {'intervals': [[1, 4], [3, 6], [9, 10]]},
         'Sort and merge', 'Shrink the merged interval',
         'max(merged[-1][1], end)', 'min(merged[-1][1], end)', """
class Solution:
    def merge(self, intervals):
        merged = []
        for start, end in sorted(intervals):
            if merged and start <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end])
        return merged
""")


register(189, 'Rotate Array', 'rotate-array', '轮转数组',
         'rotate', ['nums', 'k'], {'nums': [1, 3, 5, 7, 9], 'k': 2},
         'Wrap the suffix', 'Rotate left',
         'nums[-k:] + nums[:-k]', 'nums[k:] + nums[:k]', """
class Solution:
    def rotate(self, nums, k):
        k %= len(nums)
        nums[:] = nums[-k:] + nums[:-k]
""")


register(41, 'First Missing Positive', 'first-missing-positive', '缺失的第一个正数',
         'firstMissingPositive', ['nums'], {'nums': [2, 3, -1, 1]},
         'Place by value', 'Return the index',
         'return i + 1', 'return i', """
class Solution:
    def firstMissingPositive(self, nums):
        n = len(nums)
        for i in range(n):
            while 1 <= nums[i] <= n and nums[nums[i] - 1] != nums[i]:
                pos = nums[i] - 1
                nums[i], nums[pos] = nums[pos], nums[i]
        for i, value in enumerate(nums):
            if value != i + 1:
                return i + 1
        return n + 1
""")


register(73, 'Set Matrix Zeroes', 'set-matrix-zeroes', '矩阵置零',
         'setZeroes', ['matrix'], {'matrix': [[1, 2, 0], [4, 5, 6]]},
         'Mark rows and columns', 'Clear only intersections',
         'i in rows or j in cols', 'i in rows and j in cols', """
class Solution:
    def setZeroes(self, matrix):
        rows, cols = set(), set()
        for i, row in enumerate(matrix):
            for j, value in enumerate(row):
                if value == 0:
                    rows.add(i)
                    cols.add(j)
        for i, row in enumerate(matrix):
            for j in range(len(row)):
                if i in rows or j in cols:
                    matrix[i][j] = 0
""")


register(54, 'Spiral Matrix', 'spiral-matrix', '螺旋矩阵',
         'spiralOrder', ['matrix'], {'matrix': [[1, 2, 3], [4, 5, 6]]},
         'Peel the border', 'Keep the bottom row forward',
         'matrix[bottom][left:right + 1][::-1]', 'matrix[bottom][left:right + 1]', """
class Solution:
    def spiralOrder(self, matrix):
        top, bottom = 0, len(matrix) - 1
        left, right = 0, len(matrix[0]) - 1
        answer = []
        while top <= bottom and left <= right:
            answer.extend(matrix[top][left:right + 1])
            top += 1
            for i in range(top, bottom + 1):
                answer.append(matrix[i][right])
            right -= 1
            if top <= bottom:
                answer.extend(matrix[bottom][left:right + 1][::-1])
                bottom -= 1
            if left <= right:
                for i in range(bottom, top - 1, -1):
                    answer.append(matrix[i][left])
                left += 1
        return answer
""")


register(48, 'Rotate Image', 'rotate-image', '旋转图像',
         'rotate', ['matrix'], {'matrix': [[1, 2, 3], [4, 5, 6], [7, 8, 9]]},
         'Flip and transpose', 'Flip the wrong axis',
         'matrix.reverse()', 'for row in matrix:\n            row.reverse()', """
class Solution:
    def rotate(self, matrix):
        matrix.reverse()
        for i in range(len(matrix)):
            for j in range(i):
                matrix[i][j], matrix[j][i] = matrix[j][i], matrix[i][j]
""")


register(240, 'Search a 2D Matrix II', 'search-a-2d-matrix-ii', '搜索二维矩阵 II',
         'searchMatrix', ['matrix', 'target'], {'matrix': [[1, 3, 7], [2, 5, 9]], 'target': 5},
         'Search from the corner', 'Skip a row',
         'row += 1', 'row += 2', """
class Solution:
    def searchMatrix(self, matrix, target):
        row, col = 0, len(matrix[0]) - 1
        while row < len(matrix) and col >= 0:
            value = matrix[row][col]
            if value == target:
                return True
            if value > target:
                col -= 1
            else:
                row += 1
        return False
""")


register(160, 'Intersection of Two Linked Lists', 'intersection-of-two-linked-lists', '相交链表',
         'getIntersectionNode', ['headA', 'headB'], {'listA': [4, 1, 8, 6], 'listB': [2, 8, 6], 'skipA': 2, 'skipB': 1},
         'Exchange heads', 'Return the successor',
         'return a', 'return a.next if a else None', """
class Solution:
    def getIntersectionNode(self, headA, headB):
        a, b = headA, headB
        while a is not b:
            a = a.next if a else headB
            b = b.next if b else headA
        return a
""")


register(206, 'Reverse Linked List', 'reverse-linked-list', '反转链表',
         'reverseList', ['head'], {'head': [2, 5, 7, 9]},
         'Reverse links', 'Link to itself',
         'node.next = prev', 'node.next = node', """
class Solution:
    def reverseList(self, head):
        prev, node = None, head
        while node:
            following = node.next
            node.next = prev
            prev, node = node, following
        return prev
""")


register(234, 'Palindrome Linked List', 'palindrome-linked-list', '回文链表',
         'isPalindrome', ['head'], {'head': [2, 8, 8, 2]},
         'Compare both ends', 'Drop the first value',
         'values == values[::-1]', 'values[1:] == values[::-1]', """
class Solution:
    def isPalindrome(self, head):
        values = []
        while head:
            values.append(head.val)
            head = head.next
        return values == values[::-1]
""")


register(141, 'Linked List Cycle', 'linked-list-cycle', '环形链表',
         'hasCycle', ['head'], {'head': [4, 6, 2, 8], 'pos': 1},
         'Two speeds', 'Reject a meeting',
         'return True', 'return False', """
class Solution:
    def hasCycle(self, head):
        slow = fast = head
        while fast and fast.next:
            slow = slow.next
            fast = fast.next.next
            if slow is fast:
                return True
        return False
""")


register(142, 'Linked List Cycle II', 'linked-list-cycle-ii', '环形链表 II',
         'detectCycle', ['head'], {'head': [4, 6, 2, 8], 'pos': 1},
         'Reset one pointer', 'Advance past entry',
         'return entry', 'return entry.next', """
class Solution:
    def detectCycle(self, head):
        slow = fast = head
        while fast and fast.next:
            slow = slow.next
            fast = fast.next.next
            if slow is fast:
                entry = head
                while entry is not slow:
                    entry = entry.next
                    slow = slow.next
                return entry
        return None
""")


register(21, 'Merge Two Sorted Lists', 'merge-two-sorted-lists', '合并两个有序链表',
         'mergeTwoLists', ['list1', 'list2'], {'list1': [1, 4, 7], 'list2': [2, 3, 8]},
         'Merge heads', 'Take the larger head',
         'list1.val <= list2.val', 'list1.val >= list2.val', """
class Solution:
    def mergeTwoLists(self, list1, list2):
        dummy = tail = ListNode()
        while list1 and list2:
            if list1.val <= list2.val:
                tail.next, list1 = list1, list1.next
            else:
                tail.next, list2 = list2, list2.next
            tail = tail.next
        tail.next = list1 or list2
        return dummy.next
""")


register(2, 'Add Two Numbers', 'add-two-numbers', '两数相加',
         'addTwoNumbers', ['l1', 'l2'], {'l1': [9, 1], 'l2': [4, 2]},
         'Carry digits', 'Forget the carry',
         'value = carry', 'value = 0', """
class Solution:
    def addTwoNumbers(self, l1, l2):
        dummy = tail = ListNode()
        carry = 0
        while l1 or l2 or carry:
            value = carry
            if l1:
                value += l1.val
                l1 = l1.next
            if l2:
                value += l2.val
                l2 = l2.next
            carry, digit = divmod(value, 10)
            tail.next = ListNode(digit)
            tail = tail.next
        return dummy.next
""")


register(19, 'Remove Nth Node From End of List', 'remove-nth-node-from-end-of-list', '删除链表的倒数第 N 个结点',
         'removeNthFromEnd', ['head', 'n'], {'head': [1, 3, 5, 8], 'n': 2},
         'Fixed gap', 'Start one step short',
         'range(n)', 'range(n - 1)', """
class Solution:
    def removeNthFromEnd(self, head, n):
        dummy = ListNode(0, head)
        fast = slow = dummy
        for _ in range(n):
            fast = fast.next
        while fast.next:
            fast = fast.next
            slow = slow.next
        slow.next = slow.next.next
        return dummy.next
""")


register(24, 'Swap Nodes in Pairs', 'swap-nodes-in-pairs', '两两交换链表中的节点',
         'swapPairs', ['head'], {'head': [1, 3, 5]},
         'Swap links', 'Lose the second node',
         'before.next = second', 'before.next = first', """
class Solution:
    def swapPairs(self, head):
        dummy = ListNode(0, head)
        before = dummy
        while before.next and before.next.next:
            first = before.next
            second = first.next
            first.next = second.next
            second.next = first
            before.next = second
            before = first
        return dummy.next
""")


register(25, 'Reverse Nodes in k-Group', 'reverse-nodes-in-k-group', 'K 个一组翻转链表',
         'reverseKGroup', ['head', 'k'], {'head': [1, 2, 3, 4, 5], 'k': 3},
         'Reverse complete groups', 'Shorten each group',
         'range(k)', 'range(max(1, k - 1))', """
class Solution:
    def reverseKGroup(self, head, k):
        dummy = ListNode(0, head)
        before = dummy
        while True:
            end = before
            for _ in range(k):
                end = end.next
                if not end:
                    return dummy.next
            after = end.next
            prev, node = after, before.next
            while node is not after:
                following = node.next
                node.next = prev
                prev, node = node, following
            tail = before.next
            before.next = end
            before = tail
""")


register(138, 'Copy List with Random Pointer', 'copy-list-with-random-pointer', '随机链表的复制',
         'copyRandomList', ['head'], {'head': [[4, 1], [7, None], [2, 0]]},
         'Copy then connect', 'Erase random links',
         'copies[node].random = copies[node.random]', 'copies[node].random = None', """
class Solution:
    def copyRandomList(self, head):
        copies = {None: None}
        node = head
        while node:
            copies[node] = Node(node.val)
            node = node.next
        node = head
        while node:
            copies[node].next = copies[node.next]
            copies[node].random = copies[node.random]
            node = node.next
        return copies[head]
""")


register(148, 'Sort List', 'sort-list', '排序链表',
         'sortList', ['head'], {'head': [4, 1, 5, 2]},
         'Merge sort', 'Merge in reverse',
         'left.val <= right.val', 'left.val >= right.val', """
class Solution:
    def sortList(self, head):
        if not head or not head.next:
            return head
        slow, fast = head, head.next
        while fast and fast.next:
            slow = slow.next
            fast = fast.next.next
        right, slow.next = slow.next, None
        left = self.sortList(head)
        right = self.sortList(right)
        tail = dummy = ListNode()
        while left and right:
            if left.val <= right.val:
                tail.next, left = left, left.next
            else:
                tail.next, right = right, right.next
            tail = tail.next
        tail.next = left or right
        return dummy.next
""")


register(23, 'Merge k Sorted Lists', 'merge-k-sorted-lists', '合并 K 个升序链表',
         'mergeKLists', ['lists'], {'lists': [[1, 3], [2], [1, 6]]},
         'Heap of heads', 'Discard the first chain',
         'enumerate(lists)', 'enumerate(lists[1:])', """
class Solution:
    def mergeKLists(self, lists):
        import heapq
        heap = []
        for i, node in enumerate(lists):
            if node:
                heapq.heappush(heap, (node.val, i, node))
        dummy = tail = ListNode()
        while heap:
            _, i, node = heapq.heappop(heap)
            tail.next = node
            tail = node
            if node.next:
                heapq.heappush(heap, (node.next.val, i, node.next))
        return dummy.next
""")


register(146, 'LRU Cache', 'lru-cache', 'LRU 缓存',
         'LRUCache', ['ops', 'args'], {'ops': ['LRUCache', 'put', 'put', 'get', 'put', 'get'], 'args': [[2], [1, 4], [2, 7], [1], [3, 9], [2]]},
         'Ordered dictionary', 'Evict the newest',
         'popitem(last=False)', 'popitem(last=True)', """
class LRUCache:
    def __init__(self, capacity):
        from collections import OrderedDict
        self.capacity = capacity
        self.cache = OrderedDict()

    def get(self, key):
        if key not in self.cache:
            return -1
        self.cache.move_to_end(key)
        return self.cache[key]

    def put(self, key, value):
        self.cache[key] = value
        self.cache.move_to_end(key)
        if len(self.cache) > self.capacity:
            self.cache.popitem(last=False)
""")


register(94, 'Binary Tree Inorder Traversal', 'binary-tree-inorder-traversal', '二叉树的中序遍历',
         'inorderTraversal', ['root'], {'root': [4, 2, 7, 1, 3]},
         'Explicit stack', 'Ignore left children',
         'node = node.left', 'node = None', """
class Solution:
    def inorderTraversal(self, root):
        stack, values = [], []
        node = root
        while stack or node:
            while node:
                stack.append(node)
                node = node.left
            node = stack.pop()
            values.append(node.val)
            node = node.right
        return values
""")


register(104, 'Maximum Depth of Binary Tree', 'maximum-depth-of-binary-tree', '二叉树的最大深度',
         'maxDepth', ['root'], {'root': [4, 2, 7, 1]},
         'Recursive depth', 'Follow the shorter side',
         '1 + max(', '1 + min(', """
class Solution:
    def maxDepth(self, root):
        if root is None:
            return 0
        return 1 + max(self.maxDepth(root.left), self.maxDepth(root.right))
""")


register(226, 'Invert Binary Tree', 'invert-binary-tree', '翻转二叉树',
         'invertTree', ['root'], {'root': [4, 2, 7, 1]},
         'Mirror subtrees', 'Swap only at the root',
         'self.invertTree(root.right), self.invertTree(root.left)', 'root.right, root.left', """
class Solution:
    def invertTree(self, root):
        if root:
            root.left, root.right = self.invertTree(root.right), self.invertTree(root.left)
        return root
""")


register(101, 'Symmetric Tree', 'symmetric-tree', '对称二叉树',
         'isSymmetric', ['root'], {'root': [1, 2, 2, 3, None, None, 3]},
         'Compare mirror pairs', 'Compare the same side',
         'mirror(a.left, b.right)', 'mirror(a.left, b.left)', """
class Solution:
    def isSymmetric(self, root):
        def mirror(a, b):
            if not a or not b:
                return a is b
            return a.val == b.val and mirror(a.left, b.right) and mirror(a.right, b.left)
        return not root or mirror(root.left, root.right)
""")


register(543, 'Diameter of Binary Tree', 'diameter-of-binary-tree', '二叉树的直径',
         'diameterOfBinaryTree', ['root'], {'root': [4, 2, 7, 1, 3]},
         'Two branch depths', 'Count nodes instead',
         'left + right)', 'left + right + 1)', """
class Solution:
    def diameterOfBinaryTree(self, root):
        longest = 0
        def depth(node):
            nonlocal longest
            if not node:
                return 0
            left = depth(node.left)
            right = depth(node.right)
            longest = max(longest, left + right)
            return 1 + max(left, right)
        depth(root)
        return longest
""")


register(102, 'Binary Tree Level Order Traversal', 'binary-tree-level-order-traversal', '二叉树的层序遍历',
         'levelOrder', ['root'], {'root': [4, 2, 7, 1, 3]},
         'Level by level', 'Reverse siblings',
         'for node in level])', 'for node in reversed(level)])', """
class Solution:
    def levelOrder(self, root):
        level = [root] if root else []
        result = []
        while level:
            result.append([node.val for node in level])
            following = []
            for node in level:
                if node.left:
                    following.append(node.left)
                if node.right:
                    following.append(node.right)
            level = following
        return result
""")


register(108, 'Convert Sorted Array to Binary Search Tree', 'convert-sorted-array-to-binary-search-tree', '将有序数组转换为二叉搜索树',
         'sortedArrayToBST', ['nums'], {'nums': [-2, 0, 3, 8]},
         'Split at midpoint', 'Drop the split position',
         'TreeNode(nums[mid])', 'TreeNode(nums[lo])', """
class Solution:
    def sortedArrayToBST(self, nums):
        def build(lo, hi):
            if lo >= hi:
                return None
            mid = (lo + hi) // 2
            node = TreeNode(nums[mid])
            node.left = build(lo, mid)
            node.right = build(mid + 1, hi)
            return node
        return build(0, len(nums))
""")


register(98, 'Validate Binary Search Tree', 'validate-binary-search-tree', '验证二叉搜索树',
         'isValidBST', ['root'], {'root': [4, 2, 7, 1, 3]},
         'Ancestor bounds', 'Reverse the lower bound',
         'lo < node.val < hi', 'lo > node.val < hi', """
class Solution:
    def isValidBST(self, root):
        def inside(node, lo, hi):
            if node is None:
                return True
            return lo < node.val < hi and inside(node.left, lo, node.val) and inside(node.right, node.val, hi)
        return inside(root, -float("inf"), float("inf"))
""")


register(230, 'Kth Smallest Element in a BST', 'kth-smallest-element-in-a-bst', '二叉搜索树中第 K 小的元素',
         'kthSmallest', ['root', 'k'], {'root': [4, 2, 7, 1, 3], 'k': 3},
         'Count inorder', 'Shift the rank',
         'if k == 0:', 'if k == 1:', """
class Solution:
    def kthSmallest(self, root, k):
        stack = []
        node = root
        while node or stack:
            while node:
                stack.append(node)
                node = node.left
            node = stack.pop()
            k -= 1
            if k == 0:
                return node.val
            node = node.right
""")


register(199, 'Binary Tree Right Side View', 'binary-tree-right-side-view', '二叉树的右视图',
         'rightSideView', ['root'], {'root': [4, 2, 7, 1, 3]},
         'Last at each level', 'Take the leftmost',
         'level[-1].val', 'level[0].val', """
class Solution:
    def rightSideView(self, root):
        if not root:
            return []
        level, answer = [root], []
        while level:
            answer.append(level[-1].val)
            level = [child for node in level for child in (node.left, node.right) if child]
        return answer
""")


register(114, 'Flatten Binary Tree to Linked List', 'flatten-binary-tree-to-linked-list', '二叉树展开为链表',
         'flatten', ['root'], {'root': [4, 2, 7, 1, 3]},
         'Splice left subtree', 'Drop the old right branch',
         'tail.right = node.right', 'tail.right = None', """
class Solution:
    def flatten(self, root):
        node = root
        while node:
            if node.left:
                tail = node.left
                while tail.right:
                    tail = tail.right
                tail.right = node.right
                node.right = node.left
                node.left = None
            node = node.right
""")


register(105, 'Construct Binary Tree from Preorder and Inorder Traversal', 'construct-binary-tree-from-preorder-and-inorder-traversal', '从前序与中序遍历序列构造二叉树',
         'buildTree', ['preorder', 'inorder'], {'preorder': [4, 2, 1, 7], 'inorder': [1, 2, 4, 7]},
         'Split inorder', 'Shift the node value',
         'TreeNode(value)', 'TreeNode(preorder[position - 2])', """
class Solution:
    def buildTree(self, preorder, inorder):
        indices = {value: i for i, value in enumerate(inorder)}
        position = 0
        def build(lo, hi):
            nonlocal position
            if lo >= hi:
                return None
            value = preorder[position]
            position += 1
            mid = indices[value]
            node = TreeNode(value)
            node.left = build(lo, mid)
            node.right = build(mid + 1, hi)
            return node
        return build(0, len(inorder))
""")


register(437, 'Path Sum III', 'path-sum-iii', '路径总和 III',
         'pathSum', ['root', 'targetSum'], {'root': [4, 2, 7, 1, 3], 'targetSum': 7},
         'Path prefix counts', 'Lose paths from the root',
         'counts = {0: 1}', 'counts = {0: 0}', """
class Solution:
    def pathSum(self, root, targetSum):
        counts = {0: 1}
        def visit(node, total):
            if not node:
                return 0
            total += node.val
            found = counts.get(total - targetSum, 0)
            counts[total] = counts.get(total, 0) + 1
            found += visit(node.left, total) + visit(node.right, total)
            counts[total] -= 1
            return found
        return visit(root, 0)
""")


register(236, 'Lowest Common Ancestor of a Binary Tree', 'lowest-common-ancestor-of-a-binary-tree', '二叉树的最近公共祖先',
         'lowestCommonAncestor', ['root', 'p', 'q'], {'root': [4, 2, 7, 1, 3], 'p': 1, 'q': 3},
         'Meet at the split', 'Keep one branch',
         'if left and right:\n            return root', 'if left and right:\n            return left', """
class Solution:
    def lowestCommonAncestor(self, root, p, q):
        if root is None or root is p or root is q:
            return root
        left = self.lowestCommonAncestor(root.left, p, q)
        right = self.lowestCommonAncestor(root.right, p, q)
        if left and right:
            return root
        return left or right
""")


register(124, 'Binary Tree Maximum Path Sum', 'binary-tree-maximum-path-sum', '二叉树中的最大路径和',
         'maxPathSum', ['root'], {'root': [-4, 6, 8]},
         'Combine child gains', 'Use one branch only',
         'node.val + left + right', 'node.val + max(left, right)', """
class Solution:
    def maxPathSum(self, root):
        best = root.val
        def gain(node):
            nonlocal best
            if not node:
                return 0
            left = max(0, gain(node.left))
            right = max(0, gain(node.right))
            best = max(best, node.val + left + right)
            return node.val + max(left, right)
        gain(root)
        return best
""")


register(200, 'Number of Islands', 'number-of-islands', '岛屿数量',
         'numIslands', ['grid'], {'grid': [['1', '1', '0'], ['0', '0', '1']]},
         'Flood fill', 'Ignore horizontal neighbors',
         '((y-1,x), (y+1,x), (y,x-1), (y,x+1))', '((y-1,x), (y+1,x))', """
class Solution:
    def numIslands(self, grid):
        rows, cols = len(grid), len(grid[0])
        islands = 0
        for r in range(rows):
            for c in range(cols):
                if grid[r][c] != "1":
                    continue
                islands += 1
                stack = [(r, c)]
                grid[r][c] = "0"
                while stack:
                    y, x = stack.pop()
                    for ny, nx in ((y-1,x), (y+1,x), (y,x-1), (y,x+1)):
                        if 0 <= ny < rows and 0 <= nx < cols and grid[ny][nx] == "1":
                            grid[ny][nx] = "0"
                            stack.append((ny, nx))
        return islands
""")


register(994, 'Rotting Oranges', 'rotting-oranges', '腐烂的橘子',
         'orangesRotting', ['grid'], {'grid': [[2, 1, 1], [0, 1, 1]]},
         'Spread by minute', 'Charge for the initial state',
         'minutes = 0', 'minutes = 1', """
class Solution:
    def orangesRotting(self, grid):
        rows, cols = len(grid), len(grid[0])
        frontier = [(r, c) for r in range(rows) for c in range(cols) if grid[r][c] == 2]
        fresh = sum(row.count(1) for row in grid)
        minutes = 0
        while frontier and fresh:
            following = []
            for r, c in frontier:
                for y, x in ((r-1,c), (r+1,c), (r,c-1), (r,c+1)):
                    if 0 <= y < rows and 0 <= x < cols and grid[y][x] == 1:
                        grid[y][x] = 2
                        fresh -= 1
                        following.append((y, x))
            frontier = following
            minutes += 1
        return -1 if fresh else minutes
""")


register(207, 'Course Schedule', 'course-schedule', '课程表',
         'canFinish', ['numCourses', 'prerequisites'], {'numCourses': 3, 'prerequisites': [[1, 0], [2, 1]]},
         'Remove free courses', 'Add incoming edges again',
         'indegree[dest] -= 1', 'indegree[dest] += 1', """
class Solution:
    def canFinish(self, numCourses, prerequisites):
        edges = [[] for _ in range(numCourses)]
        indegree = [0] * numCourses
        for dest, source in prerequisites:
            edges[source].append(dest)
            indegree[dest] += 1
        ready = [i for i, degree in enumerate(indegree) if degree == 0]
        finished = 0
        while ready:
            course = ready.pop()
            finished += 1
            for dest in edges[course]:
                indegree[dest] -= 1
                if indegree[dest] == 0:
                    ready.append(dest)
        return finished == numCourses
""")


register(208, 'Implement Trie (Prefix Tree)', 'implement-trie-prefix-tree', '实现 Trie (前缀树)',
         'Trie', ['ops', 'args'], {'ops': ['Trie', 'insert', 'search', 'startsWith'], 'args': [[], ['tea'], ['te'], ['te']]},
         'Nested dictionaries', 'Accept every prefix',
         'return "$" in node', 'return True', """
class Trie:
    def __init__(self):
        self.root = {}

    def insert(self, word):
        node = self.root
        for char in word:
            node = node.setdefault(char, {})
        node["$"] = True

    def search(self, word):
        node = self.root
        for char in word:
            if char not in node:
                return False
            node = node[char]
        return "$" in node

    def startsWith(self, prefix):
        node = self.root
        for char in prefix:
            if char not in node:
                return False
            node = node[char]
        return True
""")


register(46, 'Permutations', 'permutations', '全排列',
         'permute', ['nums'], {'nums': [1, 2, 3]},
         'Choose and recurse', 'Skip the last choice',
         'enumerate(left)', 'enumerate(left[:-1])', """
class Solution:
    def permute(self, nums):
        results = []
        def visit(path, left):
            if not left:
                results.append(path[:])
            for i, value in enumerate(left):
                visit(path + [value], left[:i] + left[i+1:])
        visit([], nums)
        return results
""")


register(78, 'Subsets', 'subsets', '子集',
         'subsets', ['nums'], {'nums': [2, 5]},
         'Double the subsets', 'Leave out the empty set',
         'return result', 'return result[1:]', """
class Solution:
    def subsets(self, nums):
        result = [[]]
        for value in nums:
            result += [part + [value] for part in result]
        return result
""")


register(17, 'Letter Combinations of a Phone Number', 'letter-combinations-of-a-phone-number', '电话号码的字母组合',
         'letterCombinations', ['digits'], {'digits': '23'},
         'Extend each prefix', 'Use only the first letter',
         'in keypad[digit]', 'in keypad[digit][:1]', """
class Solution:
    def letterCombinations(self, digits):
        if not digits:
            return []
        keypad = {"2":"abc", "3":"def", "4":"ghi", "5":"jkl", "6":"mno", "7":"pqrs", "8":"tuv", "9":"wxyz"}
        words = [""]
        for digit in digits:
            words = [prefix + letter for prefix in words for letter in keypad[digit]]
        return words
""")


register(39, 'Combination Sum', 'combination-sum', '组合总和',
         'combinationSum', ['candidates', 'target'], {'candidates': [2, 3, 5], 'target': 7},
         'Backtracking', 'Forbid reuse',
         'search(i, remaining', 'search(i + 1, remaining', """
class Solution:
    def combinationSum(self, candidates, target):
        values = sorted(candidates)
        results = []
        def search(start, remaining, path):
            if remaining == 0:
                results.append(path[:])
                return
            for i in range(start, len(values)):
                if values[i] > remaining:
                    break
                path.append(values[i])
                search(i, remaining - values[i], path)
                path.pop()
        search(0, target, [])
        return results
""")


register(22, 'Generate Parentheses', 'generate-parentheses', '括号生成',
         'generateParenthesis', ['n'], {'n': 3},
         'Balanced prefixes', 'Close only at the end',
         'closed < opened', 'closed < opened and opened == n', """
class Solution:
    def generateParenthesis(self, n):
        results = []
        def build(word, opened, closed):
            if closed == n:
                results.append(word)
                return
            if opened < n:
                build(word + "(", opened + 1, closed)
            if closed < opened:
                build(word + ")", opened, closed + 1)
        build("", 0, 0)
        return results
""")


register(79, 'Word Search', 'word-search', '单词搜索',
         'exist', ['board', 'word'], {'board': [['A', 'B'], ['C', 'D']], 'word': 'ABD'},
         'Track the path', 'Move horizontally only',
         '((r-1,c),(r+1,c),(r,c-1),(r,c+1))', '((r,c-1),(r,c+1))', """
class Solution:
    def exist(self, board, word):
        rows, cols = len(board), len(board[0])
        def match(r, c, i, path):
            if i == len(word):
                return True
            if not (0 <= r < rows and 0 <= c < cols) or (r, c) in path:
                return False
            if board[r][c] != word[i]:
                return False
            path.add((r, c))
            found = any(match(y, x, i + 1, path) for y, x in ((r-1,c),(r+1,c),(r,c-1),(r,c+1)))
            path.remove((r, c))
            return found
        return any(match(r, c, 0, set()) for r in range(rows) for c in range(cols))
""")


register(131, 'Palindrome Partitioning', 'palindrome-partitioning', '分割回文串',
         'partition', ['s'], {'s': 'aab'},
         'Split on palindromes', 'Only allow single letters',
         'if part == part[::-1]:', 'if len(part) == 1:', """
class Solution:
    def partition(self, s):
        results = []
        def split(i, path):
            if i == len(s):
                results.append(path[:])
            for end in range(i + 1, len(s) + 1):
                part = s[i:end]
                if part == part[::-1]:
                    split(end, path + [part])
        split(0, [])
        return results
""")


register(51, 'N-Queens', 'n-queens', 'N 皇后',
         'solveNQueens', ['n'], {'n': 4},
         'Track both diagonals', 'Ban the first column',
         'for c in range(n):', 'for c in range(1, n):', """
class Solution:
    def solveNQueens(self, n):
        boards = []
        def place(cols, diag1, diag2, rows):
            r = len(rows)
            if r == n:
                boards.append(rows[:])
                return
            for c in range(n):
                if c in cols or r-c in diag1 or r+c in diag2:
                    continue
                row = "." * c + "Q" + "." * (n - c - 1)
                place(cols | {c}, diag1 | {r-c}, diag2 | {r+c}, rows + [row])
        place(set(), set(), set(), [])
        return boards
""")


register(74, 'Search a 2D Matrix', 'search-a-2d-matrix', '搜索二维矩阵',
         'searchMatrix', ['matrix', 'target'], {'matrix': [[1, 3, 5], [7, 8, 11]], 'target': 8},
         'Virtual array', 'Read column zero',
         'matrix[mid // cols][mid % cols]', 'matrix[mid // cols][0]', """
class Solution:
    def searchMatrix(self, matrix, target):
        cols = len(matrix[0])
        lo, hi = 0, len(matrix) * cols - 1
        while lo <= hi:
            mid = (lo + hi) // 2
            value = matrix[mid // cols][mid % cols]
            if value == target:
                return True
            if value < target:
                lo = mid + 1
            else:
                hi = mid - 1
        return False
""")


register(34, 'Find First and Last Position of Element in Sorted Array', 'find-first-and-last-position-of-element-in-sorted-array', '在排序数组中查找元素的第一个和最后一个位置',
         'searchRange', ['nums', 'target'], {'nums': [1, 2, 2, 2, 5], 'target': 2},
         'Two boundaries', 'Include the upper bound',
         'bisect_right(nums, target) - 1', 'bisect_right(nums, target)', """
class Solution:
    def searchRange(self, nums, target):
        from bisect import bisect_left, bisect_right
        first = bisect_left(nums, target)
        if first == len(nums) or nums[first] != target:
            return [-1, -1]
        return [first, bisect_right(nums, target) - 1]
""")


register(33, 'Search in Rotated Sorted Array', 'search-in-rotated-sorted-array', '搜索旋转排序数组',
         'search', ['nums', 'target'], {'nums': [6, 8, 1, 3, 5], 'target': 3},
         'Identify sorted half', 'Skip over a candidate',
         'elif nums[mid] < target <= nums[hi]:\n                lo = mid + 1', 'elif nums[mid] < target <= nums[hi]:\n                lo = mid + 2', """
class Solution:
    def search(self, nums, target):
        lo, hi = 0, len(nums) - 1
        while lo <= hi:
            mid = (lo + hi) // 2
            if nums[mid] == target:
                return mid
            if nums[lo] <= nums[mid]:
                if nums[lo] <= target < nums[mid]:
                    hi = mid - 1
                else:
                    lo = mid + 1
            elif nums[mid] < target <= nums[hi]:
                lo = mid + 1
            else:
                hi = mid - 1
        return -1
""")


register(153, 'Find Minimum in Rotated Sorted Array', 'find-minimum-in-rotated-sorted-array', '寻找旋转排序数组中的最小值',
         'findMin', ['nums'], {'nums': [6, 8, 1, 3, 5]},
         'Compare with end', 'Discard the midpoint',
         'hi = mid', 'hi = mid - 1', """
class Solution:
    def findMin(self, nums):
        lo, hi = 0, len(nums) - 1
        while lo < hi:
            mid = (lo + hi) // 2
            if nums[mid] > nums[hi]:
                lo = mid + 1
            else:
                hi = mid
        return nums[lo]
""")


register(4, 'Median of Two Sorted Arrays', 'median-of-two-sorted-arrays', '寻找两个正序数组的中位数',
         'findMedianSortedArrays', ['nums1', 'nums2'], {'nums1': [1, 6], 'nums2': [2, 7]},
         'Partition arrays', 'Take the lower middle',
         '(max(a_left, b_left) + min(a_right, b_right)) / 2', 'max(a_left, b_left)', """
class Solution:
    def findMedianSortedArrays(self, nums1, nums2):
        a, b = nums1, nums2
        if len(a) > len(b):
            a, b = b, a
        half = (len(a) + len(b) + 1) // 2
        lo, hi = 0, len(a)
        while lo <= hi:
            i = (lo + hi) // 2
            j = half - i
            a_left = a[i - 1] if i else -float("inf")
            b_left = b[j - 1] if j else -float("inf")
            a_right = a[i] if i < len(a) else float("inf")
            b_right = b[j] if j < len(b) else float("inf")
            if a_left > b_right:
                hi = i - 1
            elif b_left > a_right:
                lo = i + 1
            elif (len(a) + len(b)) % 2:
                return max(a_left, b_left)
            else:
                return (max(a_left, b_left) + min(a_right, b_right)) / 2
""")


register(20, 'Valid Parentheses', 'valid-parentheses', '有效的括号',
         'isValid', ['s'], {'s': '([])'},
         'Match the stack', 'Require a leftover',
         'return not stack', 'return bool(stack)', """
class Solution:
    def isValid(self, s):
        matching = {")": "(", "]": "[", "}": "{"}
        stack = []
        for char in s:
            if char in matching:
                if not stack or stack.pop() != matching[char]:
                    return False
            else:
                stack.append(char)
        return not stack
""", reference_stop="if not stack or stack.pop()")

register(155, 'Min Stack', 'min-stack', '最小栈',
         'MinStack', ['ops', 'args'], {'ops': ['MinStack', 'push', 'push', 'getMin', 'pop', 'top'], 'args': [[], [4], [1], [], [], []]},
         'Prefix minima', 'Keep the maximum',
         'min(val, self.stack[-1][1])', 'max(val, self.stack[-1][1])', """
class MinStack:
    def __init__(self):
        self.stack = []

    def push(self, val):
        low = min(val, self.stack[-1][1]) if self.stack else val
        self.stack.append((val, low))

    def pop(self):
        self.stack.pop()

    def top(self):
        return self.stack[-1][0]

    def getMin(self):
        return self.stack[-1][1]
""")


register(394, 'Decode String', 'decode-string', '字符串解码',
         'decodeString', ['s'], {'s': '2[a3[b]]'},
         'Nested stacks', 'Lose the prefix',
         'word = prefix + word * repeat', 'word = word * repeat', """
class Solution:
    def decodeString(self, s):
        stack = []
        word, count = "", 0
        for char in s:
            if char.isdigit():
                count = count * 10 + int(char)
            elif char == "[":
                stack.append((word, count))
                word, count = "", 0
            elif char == "]":
                prefix, repeat = stack.pop()
                word = prefix + word * repeat
            else:
                word += char
        return word
""")


register(84, 'Largest Rectangle in Histogram', 'largest-rectangle-in-histogram', '柱状图中最大的矩形',
         'largestRectangleArea', ['heights'], {'heights': [2, 1, 3, 4]},
         'Monotonic stack', 'Include the shorter bar',
         'i - stack[-1] - 1', 'i - stack[-1]', """
class Solution:
    def largestRectangleArea(self, heights):
        stack = [-1]
        best = 0
        for i, height in enumerate(heights + [0]):
            while stack[-1] != -1 and heights[stack[-1]] > height:
                previous = stack.pop()
                best = max(best, heights[previous] * (i - stack[-1] - 1))
            stack.append(i)
        return best
""")


register(215, 'Kth Largest Element in an Array', 'kth-largest-element-in-an-array', '数组中的第K个最大元素',
         'findKthLargest', ['nums', 'k'], {'nums': [4, 9, 1, 7, 3], 'k': 2},
         'Size k heap', 'Keep an extra candidate',
         'if len(heap) > k:', 'if len(heap) > k + 1:', """
class Solution:
    def findKthLargest(self, nums, k):
        import heapq
        heap = []
        for value in nums:
            heapq.heappush(heap, value)
            if len(heap) > k:
                heapq.heappop(heap)
        return heap[0]
""")


register(347, 'Top K Frequent Elements', 'top-k-frequent-elements', '前 K 个高频元素',
         'topKFrequent', ['nums', 'k'], {'nums': [4, 4, 4, 2, 2, 7], 'k': 2},
         'Frequency buckets', 'Read small buckets first',
         'in reversed(buckets)', 'in buckets', """
class Solution:
    def topKFrequent(self, nums, k):
        from collections import Counter
        counts = Counter(nums)
        buckets = [[] for _ in range(len(nums) + 1)]
        for value, count in counts.items():
            buckets[count].append(value)
        answer = []
        for bucket in reversed(buckets):
            answer.extend(bucket)
            if len(answer) >= k:
                return answer[:k]
""")


register(295, 'Find Median from Data Stream', 'find-median-from-data-stream', '数据流的中位数',
         'MedianFinder', ['ops', 'args'], {'ops': ['MedianFinder', 'addNum', 'addNum', 'findMedian', 'addNum', 'findMedian'], 'args': [[], [2], [8], [], [3], []]},
         'Two heaps', 'Use lower median',
         '(-self.lower[0] + self.upper[0]) / 2', '-self.lower[0]', """
class MedianFinder:
    def __init__(self):
        self.lower = []
        self.upper = []

    def addNum(self, num):
        import heapq
        heapq.heappush(self.lower, -num)
        heapq.heappush(self.upper, -heapq.heappop(self.lower))
        if len(self.upper) > len(self.lower):
            heapq.heappush(self.lower, -heapq.heappop(self.upper))

    def findMedian(self):
        if len(self.lower) > len(self.upper):
            return -self.lower[0]
        return (-self.lower[0] + self.upper[0]) / 2
""")


register(763, 'Partition Labels', 'partition-labels', '划分字母区间',
         'partitionLabels', ['s'], {'s': 'abacbcdeed'},
         'Last occurrences', 'Count only the gaps',
         'end - start + 1', 'end - start', """
class Solution:
    def partitionLabels(self, s):
        last = {char: i for i, char in enumerate(s)}
        start = end = 0
        lengths = []
        for i, char in enumerate(s):
            end = max(end, last[char])
            if i == end:
                lengths.append(end - start + 1)
                start = i + 1
        return lengths
""")


register(70, 'Climbing Stairs', 'climbing-stairs', '爬楼梯',
         'climbStairs', ['n'], {'n': 5},
         'Rolling counts', 'Forget the empty path',
         'previous, current = 1, 1', 'previous, current = 0, 1', """
class Solution:
    def climbStairs(self, n):
        previous, current = 1, 1
        for step in range(2, n + 1):
            previous, current = current, previous + current
        return current
""")


register(118, "Pascal's Triangle", 'pascals-triangle', '杨辉三角',
         'generate', ['numRows'], {'numRows': 4},
         'Add adjacent parents', 'Reuse one parent',
         'triangle[-1][j - 1] + triangle[-1][j]', '2 * triangle[-1][j]', """
class Solution:
    def generate(self, numRows):
        triangle = []
        for i in range(numRows):
            row = [1] * (i + 1)
            for j in range(1, i):
                row[j] = triangle[-1][j - 1] + triangle[-1][j]
            triangle.append(row)
        return triangle
""")


register(279, 'Perfect Squares', 'perfect-squares', '完全平方数',
         'numSquares', ['n'], {'n': 12},
         'Square transitions', 'Exclude exact squares',
         'while j * j <= i:', 'while j * j < i:', """
class Solution:
    def numSquares(self, n):
        dp = [0] + [n] * n
        for i in range(1, n + 1):
            j = 1
            while j * j <= i:
                dp[i] = min(dp[i], dp[i - j * j] + 1)
                j += 1
        return dp[n]
""")


register(322, 'Coin Change', 'coin-change', '零钱兑换',
         'coinChange', ['coins', 'amount'], {'coins': [1, 3, 4], 'amount': 6},
         'Best for each amount', 'Skip exact matches',
         'if coin <= value:', 'if coin < value:', """
class Solution:
    def coinChange(self, coins, amount):
        dp = [0] + [amount + 1] * amount
        for value in range(1, amount + 1):
            for coin in coins:
                if coin <= value:
                    dp[value] = min(dp[value], dp[value - coin] + 1)
        return dp[-1] if dp[-1] <= amount else -1
""")


register(139, 'Word Break', 'word-break', '单词拆分',
         'wordBreak', ['s', 'wordDict'], {'s': 'applepie', 'wordDict': ['apple', 'pie', 'pe']},
         'Reachable prefixes', 'Skip the empty prefix',
         'dp = [True]', 'dp = [False]', """
class Solution:
    def wordBreak(self, s, wordDict):
        words = set(wordDict)
        dp = [True] + [False] * len(s)
        for end in range(1, len(s) + 1):
            for start in range(end):
                if dp[start] and s[start:end] in words:
                    dp[end] = True
                    break
        return dp[-1]
""")


register(32, 'Longest Valid Parentheses', 'longest-valid-parentheses', '最长有效括号',
         'longestValidParentheses', ['s'], {'s': ')()())'},
         'Stack of indices', 'Leave out the closing bracket',
         'i - stack[-1]', 'i - stack[-1] - 1', """
class Solution:
    def longestValidParentheses(self, s):
        stack = [-1]
        best = 0
        for i, char in enumerate(s):
            if char == "(":
                stack.append(i)
            else:
                stack.pop()
                if not stack:
                    stack.append(i)
                else:
                    best = max(best, i - stack[-1])
        return best
""")


register(62, 'Unique Paths', 'unique-paths', '不同路径',
         'uniquePaths', ['m', 'n'], {'m': 3, 'n': 4},
         'Rolling row', 'Skip the last row',
         'range(1, m)', 'range(1, m - 1)', """
class Solution:
    def uniquePaths(self, m, n):
        dp = [1] * n
        for row in range(1, m):
            for col in range(1, n):
                dp[col] += dp[col - 1]
        return dp[-1]
""")


register(64, 'Minimum Path Sum', 'minimum-path-sum', '最小路径和',
         'minPathSum', ['grid'], {'grid': [[1, 3, 1], [1, 1, 2]]},
         'Rolling costs', 'Ignore all costs',
         ' + grid[r][c]', ' + 0', """
class Solution:
    def minPathSum(self, grid):
        rows, cols = len(grid), len(grid[0])
        dp = [float("inf")] * cols
        dp[0] = 0
        for r in range(rows):
            for c in range(cols):
                left = dp[c - 1] if c else float("inf")
                dp[c] = min(dp[c], left) + grid[r][c]
        return dp[-1]
""")


register(5, 'Longest Palindromic Substring', 'longest-palindromic-substring', '最长回文子串',
         'longestPalindrome', ['s'], {'s': 'babad'},
         'Expand around centers', 'Check even lengths only',
         '((center, center), (center, center + 1))', '((center, center + 1),)', """
class Solution:
    def longestPalindrome(self, s):
        start = end = 0
        for center in range(len(s)):
            for lo, hi in ((center, center), (center, center + 1)):
                while lo >= 0 and hi < len(s) and s[lo] == s[hi]:
                    if hi + 1 - lo > end - start:
                        start, end = lo, hi + 1
                    lo -= 1
                    hi += 1
        return s[start:end]
""")


register(1143, 'Longest Common Subsequence', 'longest-common-subsequence', '最长公共子序列',
         'longestCommonSubsequence', ['text1', 'text2'], {'text1': 'abcde', 'text2': 'ace'},
         'Rolling lengths', 'Drop the diagonal',
         'dp[j] = diagonal + 1', 'dp[j] = 1', """
class Solution:
    def longestCommonSubsequence(self, text1, text2):
        dp = [0] * (len(text2) + 1)
        for a in text1:
            diagonal = 0
            for j, b in enumerate(text2, 1):
                old = dp[j]
                if a == b:
                    dp[j] = diagonal + 1
                else:
                    dp[j] = max(dp[j], dp[j - 1])
                diagonal = old
        return dp[-1]
""")


register(72, 'Edit Distance', 'edit-distance', '编辑距离',
         'minDistance', ['word1', 'word2'], {'word1': 'cat', 'word2': 'cut'},
         'Rolling distances', 'Free replacement',
         '1 + min(old, dp[j - 1], diagonal)', 'min(old + 1, dp[j - 1] + 1, diagonal)', """
class Solution:
    def minDistance(self, word1, word2):
        dp = list(range(len(word2) + 1))
        for i, a in enumerate(word1, 1):
            diagonal, dp[0] = dp[0], i
            for j, b in enumerate(word2, 1):
                old = dp[j]
                dp[j] = diagonal if a == b else 1 + min(old, dp[j - 1], diagonal)
                diagonal = old
        return dp[-1]
""")


register(31, 'Next Permutation', 'next-permutation', '下一个排列',
         'nextPermutation', ['nums'], {'nums': [2, 1, 3]},
         'Pivot and reverse', 'Forget the exchange',
         'nums[i], nums[j] = nums[j], nums[i]', 'nums[i], nums[j] = nums[i], nums[j]', """
class Solution:
    def nextPermutation(self, nums):
        i = len(nums) - 2
        while i >= 0 and nums[i] >= nums[i + 1]:
            i -= 1
        if i >= 0:
            j = len(nums) - 1
            while nums[j] <= nums[i]:
                j -= 1
            nums[i], nums[j] = nums[j], nums[i]
        nums[i + 1:] = nums[i + 1:][::-1]
""")


register(287, 'Find the Duplicate Number', 'find-the-duplicate-number', '寻找重复数',
         'findDuplicate', ['nums'], {'nums': [2, 5, 1, 1, 4, 3]},
         'Cycle entry', 'Return the meeting point',
         'return entry', 'return fast', """
class Solution:
    def findDuplicate(self, nums):
        slow = fast = nums[0]
        while True:
            slow = nums[slow]
            fast = nums[nums[fast]]
            if slow == fast:
                break
        entry = nums[0]
        while entry != slow:
            entry = nums[entry]
            slow = nums[slow]
        return entry
""")

# These bindings describe the included programs. Custom code supplies its own bindings.
def bind(number, statement, variable, series, index=""):
    for program in EXTENDED[number]["programs"].values():
        lines = program["code"].splitlines()
        line, = [i for i,row in enumerate(lines,1) if row.strip().startswith(statement)]
        program["check"] = dict(line=line,variable=variable,series=series,index=index)


bind(206,"node.next =", "node", "link")
bind(3,"best = max(", "best", "prefix", "right")
bind(32,"best = max(", "best", "prefix", "i")
bind(70,"previous, current = current", "current", "ways", "step")
bind(118,"triangle.append", "triangle", "slot", "i")
bind(139,"dp = [", "dp", "prefix", "0")
bind(279,"return dp[n]", "dp", "cost", "n")
bind(322,"return dp[-1]", "dp", "cost", "amount")
bind(94,"return values", "values", "answer")
bind(102,"return result", "result", "answer")
bind(199,"return answer", "answer", "answer")
bind(54,"return answer", "answer", "answer")
bind(239,"return maxima", "maxima", "answer")
bind(763,"return lengths", "lengths", "answer")
bind(56,"return merged", "merged", "answer")
bind(189,"nums[:] =", "nums", "answer")
bind(31,"nums[i + 1:]", "nums", "answer")
