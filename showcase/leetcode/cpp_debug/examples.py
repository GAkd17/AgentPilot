"""Editable C++ programs. Each mistake is a single, explicit edit to its solution."""

PROGRAMS = {}


def lesson(number, title, bug, before, after, stop, code):
    code = code.strip()
    assert code.count(before) == 1, number
    line = code[:code.index(stop or before)].count("\n") + 1
    PROGRAMS[number] = {
        "reference": dict(label=title, code=code, points=[line]),
        "bug": dict(label=bug, code=code.replace(before, after, 1), points=[line]),
    }


lesson(1, 'Hash table', 'Subtract in reverse', 'target - nums[i]', 'nums[i] - target', None, r"""
class Solution {
public:
    vector<int> twoSum(vector<int>& nums, int target) {
        unordered_map<int, int> seen;
        for (int i = 0; i < nums.size(); ++i) {
            int need = target - nums[i];
            if (seen.count(need))
                return {seen[need], i};
            seen[nums[i]] = i;
        }
        return {};
    }
};
""")

lesson(2, 'Digit addition', 'Forget the carry', 'carry = sum / 10', 'carry = 0', None, r"""
class Solution {
public:
    ListNode* addTwoNumbers(ListNode* l1, ListNode* l2) {
        ListNode dummy;
        ListNode* tail = &dummy;
        int carry = 0;
        while (l1 || l2 || carry) {
            int sum = carry;
            if (l1) {
                sum += l1->val;
                l1 = l1->next;
            }
            if (l2) {
                sum += l2->val;
                l2 = l2->next;
            }
            tail->next = new ListNode(sum % 10);
            tail = tail->next;
            carry = sum / 10;
        }
        return dummy.next;
    }
};
""")

lesson(3, 'Sliding window', 'Omit the last character', 'right - left + 1', 'right - left', None, r"""
class Solution {
public:
    int lengthOfLongestSubstring(string s) {
        vector<int> last(256, -1);
        int left = 0, best = 0;
        for (int right = 0; right < s.size(); ++right) {
            unsigned char ch = s[right];
            left = max(left, last[ch] + 1);
            best = max(best, right - left + 1);
            last[ch] = right;
        }
        return best;
    }
};
""")

lesson(4, 'Binary partition', 'Take only the lower middle', '(lo + hi) / 2.0', 'lo', None, r"""
class Solution {
public:
    double findMedianSortedArrays(vector<int>& nums1,
                                  vector<int>& nums2) {
        if (nums1.size() > nums2.size())
            return findMedianSortedArrays(nums2, nums1);
        int m = nums1.size(), n = nums2.size();
        int left = 0, right = m;
        while (left <= right) {
            int i = (left + right) / 2;
            int j = (m + n + 1) / 2 - i;
            int a = i ? nums1[i - 1] : INT_MIN;
            int b = i < m ? nums1[i] : INT_MAX;
            int c = j ? nums2[j - 1] : INT_MIN;
            int d = j < n ? nums2[j] : INT_MAX;
            if (a > d)
                right = i - 1;
            else if (c > b)
                left = i + 1;
            else {
                double lo = max(a, c), hi = min(b, d);
                if ((m + n) % 2)
                    return lo;
                return (lo + hi) / 2.0;
            }
        }
        return 0;
    }
};
""")

lesson(5, 'Expand centers', 'Even lengths only', 'int gap = 0', 'int gap = 1', None, r"""
class Solution {
public:
    string longestPalindrome(string s) {
        int start = 0, length = 0;
        for (int i = 0; i < s.size(); ++i) {
            for (int gap = 0; gap <= 1; ++gap) {
                int l = i, r = i + gap;
                while (l >= 0 && r < s.size() && s[l] == s[r]) {
                    if (r - l + 1 > length) {
                        start = l;
                        length = r - l + 1;
                    }
                    --l;
                    ++r;
                }
            }
        }
        return s.substr(start, length);
    }
};
""")

lesson(11, 'Two pointers', 'Inclusive width', '(v - u) *', '(v - u + 1) *', None, r"""
class Solution {
public:
    int maxArea(vector<int>& height) {
        int u = 0, v = height.size() - 1;
        int best = 0;
        while (u < v) {
            int h = min(height[u], height[v]);
            int area = (v - u) * h;
            best = max(best, area);
            if (height[u] < height[v])
                ++u;
            else
                --v;
        }
        return best;
    }
};
""")

lesson(15, 'Sorted two pointers', 'Skip a neighbor', 'lo = i + 1', 'lo = i + 2', None, r"""
class Solution {
public:
    vector<vector<int>> threeSum(vector<int>& nums) {
        sort(nums.begin(), nums.end());
        vector<vector<int>> out;
        for (int i = 0; i + 2 < nums.size(); ++i) {
            if (i > 0 && nums[i] == nums[i - 1])
                continue;
            int lo = i + 1, hi = nums.size() - 1;
            while (lo < hi) {
                int sum = nums[i] + nums[lo] + nums[hi];
                if (sum < 0)
                    ++lo;
                else if (sum > 0)
                    --hi;
                else {
                    out.push_back({nums[i], nums[lo], nums[hi]});
                    ++lo;
                    --hi;
                    while (lo < hi && nums[lo] == nums[lo - 1])
                        ++lo;
                }
            }
        }
        return out;
    }
};
""")

lesson(17, 'Build combinations', 'Discard the prefix', 'prefix + ch', 'string(1, ch)', None, r"""
class Solution {
public:
    vector<string> letterCombinations(string digits) {
        if (digits.empty())
            return {};
        vector<string> keys = {"",    "",    "abc",  "def", "ghi",
                               "jkl", "mno", "pqrs", "tuv", "wxyz"};
        vector<string> result = {""};
        for (char d : digits) {
            vector<string> next;
            for (const string& prefix : result) {
                for (char ch : keys[d - '0'])
                    next.push_back(prefix + ch);
            }
            result = next;
        }
        return result;
    }
};
""")

lesson(19, 'Delayed pointer', 'Skip deletion', 'slow->next = slow->next->next', 'slow->next = slow->next', None, r"""
class Solution {
public:
    ListNode* removeNthFromEnd(ListNode* head, int n) {
        ListNode dummy(0, head);
        ListNode* fast = &dummy;
        ListNode* slow = &dummy;
        for (int i = 0; i < n; ++i)
            fast = fast->next;
        while (fast->next) {
            fast = fast->next;
            slow = slow->next;
        }
        slow->next = slow->next->next;
        return dummy.next;
    }
};
""")

lesson(20, 'Expected closers', 'Mix bracket types', "'['", "'('", 'if (stack.empty()', r"""
class Solution {
public:
    bool isValid(string s) {
        vector<char> stack;
        for (char ch : s) {
            if (ch == '(')
                stack.push_back(')');
            else if (ch == '[')
                stack.push_back(']');
            else if (ch == '{')
                stack.push_back('}');
            else {
                if (stack.empty() || stack.back() != ch)
                    return false;
                stack.pop_back();
            }
        }
        return stack.empty();
    }
};
""")

lesson(21, 'Merge two chains', 'Prefer the larger value', 'list1->val <= list2->val', 'list1->val >= list2->val', None, r"""
class Solution {
public:
    ListNode* mergeTwoLists(ListNode* list1, ListNode* list2) {
        ListNode dummy;
        ListNode* tail = &dummy;
        while (list1 && list2) {
            if (list1->val <= list2->val) {
                tail->next = list1;
                list1 = list1->next;
            } else {
                tail->next = list2;
                list2 = list2->next;
            }
            tail = tail->next;
        }
        tail->next = list1 ? list1 : list2;
        return dummy.next;
    }
};
""")

lesson(22, 'Balanced prefixes', 'Forbid consecutive opens', 'open < n', 'open < n && open == close', None, r"""
class Solution {
public:
    void build(int n, int open, int close, string path,
               vector<string>& out) {
        if (close == n) {
            out.push_back(path);
            return;
        }
        if (open < n)
            build(n, open + 1, close, path + "(", out);
        if (close < open)
            build(n, open, close + 1, path + ")", out);
    }

    vector<string> generateParenthesis(int n) {
        vector<string> out;
        build(n, 0, 0, "", out);
        return out;
    }
};
""")

lesson(23, 'Merge by rounds', 'Skip the first chain', 'int i = 0', 'int i = 1', None, r"""
class Solution {
public:
    ListNode* mergeKLists(vector<ListNode*>& lists) {
        ListNode* result = nullptr;
        for (int i = 0; i < lists.size(); ++i) {
            ListNode dummy;
            ListNode* tail = &dummy;
            ListNode* other = lists[i];
            while (result && other) {
                if (result->val < other->val) {
                    tail->next = result;
                    result = result->next;
                } else {
                    tail->next = other;
                    other = other->next;
                }
                tail = tail->next;
            }
            tail->next = result ? result : other;
            result = dummy.next;
        }
        return result;
    }
};
""")

lesson(24, 'Swap links', 'Lose the first node', 'second->next = first', 'second->next = first->next', None, r"""
class Solution {
public:
    ListNode* swapPairs(ListNode* head) {
        ListNode dummy(0, head);
        ListNode* prev = &dummy;
        while (prev->next && prev->next->next) {
            ListNode* first = prev->next;
            ListNode* second = first->next;
            first->next = second->next;
            second->next = first;
            prev->next = second;
            prev = first;
        }
        return dummy.next;
    }
};
""")

lesson(25, 'Reverse full groups', 'Drop the remaining chain', 'ListNode* prev = stop', 'ListNode* prev = nullptr', None, r"""
class Solution {
public:
    ListNode* reverseKGroup(ListNode* head, int k) {
        ListNode dummy(0, head);
        ListNode* before = &dummy;
        while (before->next) {
            ListNode* end = before;
            for (int i = 0; i < k && end; ++i)
                end = end->next;
            if (!end)
                break;
            ListNode* stop = end->next;
            ListNode* prev = stop;
            ListNode* first = before->next;
            ListNode* cur = first;
            while (cur != stop) {
                ListNode* following = cur->next;
                cur->next = prev;
                prev = cur;
                cur = following;
            }
            before->next = end;
            before = first;
        }
        return dummy.next;
    }
};
""")

lesson(31, 'Pivot and suffix', 'Skip the exchange', 'swap(nums[i], nums[j])', 'swap(nums[i], nums[i])', None, r"""
class Solution {
public:
    void nextPermutation(vector<int>& nums) {
        int i = (int)nums.size() - 2;
        while (i >= 0 && nums[i] >= nums[i + 1])
            --i;
        if (i >= 0) {
            int j = nums.size() - 1;
            while (nums[j] <= nums[i])
                --j;
            swap(nums[i], nums[j]);
        }
        reverse(nums.begin() + i + 1, nums.end());
    }
};
""")

lesson(32, 'Unmatched indices', 'Include the boundary', 'i - stack.back()', 'i - stack.back() + 1', None, r"""
class Solution {
public:
    int longestValidParentheses(string s) {
        vector<int> stack = {-1};
        int best = 0;
        for (int i = 0; i < s.size(); ++i) {
            if (s[i] == '(')
                stack.push_back(i);
            else {
                stack.pop_back();
                if (stack.empty())
                    stack.push_back(i);
                else
                    best = max(best, i - stack.back());
            }
        }
        return best;
    }
};
""")

lesson(33, 'Select a sorted half', 'Return a one-based index', 'return mid;', 'return mid + 1;', None, r"""
class Solution {
public:
    int search(vector<int>& nums, int target) {
        int left = 0, right = (int)nums.size() - 1;
        while (left <= right) {
            int mid = left + (right - left) / 2;
            if (nums[mid] == target)
                return mid;
            if (nums[left] <= nums[mid]) {
                if (nums[left] <= target && target < nums[mid])
                    right = mid - 1;
                else
                    left = mid + 1;
            } else {
                if (nums[mid] < target && target <= nums[right])
                    left = mid + 1;
                else
                    right = mid - 1;
            }
        }
        return -1;
    }
};
""")

lesson(34, 'Two boundaries', 'Keep an exclusive end', 'right - 1', 'right', None, r"""
class Solution {
public:
    vector<int> searchRange(vector<int>& nums, int target) {
        int left = lower_bound(nums.begin(), nums.end(), target) -
                   nums.begin();
        if (left == nums.size() || nums[left] != target)
            return {-1, -1};
        int right = upper_bound(nums.begin(), nums.end(), target) -
                    nums.begin();
        return {left, right - 1};
    }
};
""")

lesson(35, 'Lower bound', 'Skip equal values', 'nums[mid] < target', 'nums[mid] <= target', None, r"""
class Solution {
public:
    int searchInsert(vector<int>& nums, int target) {
        int lo = 0, hi = nums.size();
        while (lo < hi) {
            int mid = lo + (hi - lo) / 2;
            if (nums[mid] < target)
                lo = mid + 1;
            else
                hi = mid;
        }
        return lo;
    }
};
""")

lesson(39, 'Reuse candidates', 'Use each only once', 'pick(a, i,', 'pick(a, i + 1,', None, r"""
class Solution {
public:
    void pick(vector<int>& a, int start, int left,
              vector<int>& path, vector<vector<int>>& out) {
        if (left == 0) {
            out.push_back(path);
            return;
        }
        for (int i = start; i < a.size(); ++i) {
            if (a[i] > left)
                continue;
            path.push_back(a[i]);
            pick(a, i, left - a[i], path, out);
            path.pop_back();
        }
    }

    vector<vector<int>> combinationSum(vector<int>& candidates,
                                       int target) {
        vector<vector<int>> out;
        vector<int> path;
        pick(candidates, 0, target, path, out);
        return out;
    }
};
""")

lesson(41, 'Place each value', 'Skip the last missing value', 'return i + 1;', 'return i;', 'nums[i] != i + 1', r"""
class Solution {
public:
    int firstMissingPositive(vector<int>& nums) {
        int n = nums.size();
        for (int i = 0; i < n; ++i) {
            while (nums[i] >= 1 && nums[i] <= n &&
                   nums[i] != nums[nums[i] - 1]) {
                int target = nums[i] - 1;
                swap(nums[i], nums[target]);
            }
        }
        for (int i = 0; i < n; ++i) {
            if (nums[i] != i + 1)
                return i + 1;
        }
        return n + 1;
    }
};
""")

lesson(42, 'Boundary heights', 'Use the taller side', 'min(left, right[i])', 'max(left, right[i])', None, r"""
class Solution {
public:
    int trap(vector<int>& height) {
        int n = height.size();
        vector<int> right(n);
        int peak = 0;
        for (int i = n - 1; i >= 0; --i) {
            peak = max(peak, height[i]);
            right[i] = peak;
        }
        int left = 0, water = 0;
        for (int i = 0; i < n; ++i) {
            left = max(left, height[i]);
            water += min(left, right[i]) - height[i];
        }
        return water;
    }
};
""")

lesson(45, 'Greedy frontier', 'Count the starting cell', 'steps = 0', 'steps = 1', None, r"""
class Solution {
public:
    int jump(vector<int>& nums) {
        int steps = 0, end = 0, reach = 0;
        for (int i = 0; i + 1 < nums.size(); ++i) {
            reach = max(reach, i + nums[i]);
            if (i == end) {
                ++steps;
                end = reach;
            }
        }
        return steps;
    }
};
""")

lesson(46, 'Swap and restore', 'Skip the first choice', 'int i = start', 'int i = start + 1', None, r"""
class Solution {
public:
    void visit(vector<int>& nums, int start,
               vector<vector<int>>& out) {
        if (start == nums.size()) {
            out.push_back(nums);
            return;
        }
        for (int i = start; i < nums.size(); ++i) {
            swap(nums[i], nums[start]);
            visit(nums, start + 1, out);
            swap(nums[i], nums[start]);
        }
    }

    vector<vector<int>> permute(vector<int>& nums) {
        vector<vector<int>> out;
        visit(nums, 0, out);
        return out;
    }
};
""")

lesson(48, 'Flip and transpose', 'Only transpose', 'reverse(matrix.begin(), matrix.end())', 'reverse(matrix.begin(), matrix.begin())', None, r"""
class Solution {
public:
    void rotate(vector<vector<int>>& matrix) {
        reverse(matrix.begin(), matrix.end());
        for (int i = 0; i < matrix.size(); ++i) {
            for (int j = 0; j < i; ++j) {
                swap(matrix[i][j], matrix[j][i]);
            }
        }
    }
};
""")

lesson(49, 'Sort the letters', 'Group by spelling', 'sort(key.begin(), key.end())', 'sort(key.begin(), key.begin())', None, r"""
class Solution {
public:
    vector<vector<string>> groupAnagrams(vector<string>& strs) {
        map<string, vector<string>> groups;
        for (string word : strs) {
            string key = word;
            sort(key.begin(), key.end());
            groups[key].push_back(word);
        }
        vector<vector<string>> out;
        for (auto& item : groups)
            out.push_back(item.second);
        return out;
    }
};
""")

lesson(51, 'Place one queen per row', 'Reject adjacent rows', 'abs(col[k] - c) == r - k', 'abs(col[k] - c) >= r - k', None, r"""
class Solution {
public:
    void search(int r, vector<int>& col, vector<string>& board,
                vector<vector<string>>& out) {
        int n = board.size();
        if (r == n) {
            out.push_back(board);
            return;
        }
        for (int c = 0; c < n; ++c) {
            bool ok = true;
            for (int k = 0; k < r; ++k) {
                if (col[k] == c || abs(col[k] - c) == r - k)
                    ok = false;
            }
            if (!ok)
                continue;
            col[r] = c;
            board[r][c] = 'Q';
            search(r + 1, col, board, out);
            board[r][c] = '.';
        }
    }

    vector<vector<string>> solveNQueens(int n) {
        vector<vector<string>> out;
        vector<int> col(n);
        vector<string> board(n, string(n, '.'));
        search(0, col, board, out);
        return out;
    }
};
""")

lesson(53, 'Best ending here', 'Restart too often', 'ending + nums[i]', 'ending - nums[i]', None, r"""
class Solution {
public:
    int maxSubArray(vector<int>& nums) {
        int ending = nums[0], best = ending;
        for (int i = 1; i < nums.size(); ++i) {
            ending = max(nums[i], ending + nums[i]);
            best = max(best, ending);
        }
        return best;
    }
};
""")

lesson(54, 'Shrink four edges', 'Miss the final column', 'c <= right', 'c < right', None, r"""
class Solution {
public:
    vector<int> spiralOrder(vector<vector<int>>& matrix) {
        int top = 0, left = 0;
        int bottom = matrix.size() - 1,
            right = matrix[0].size() - 1;
        vector<int> out;
        while (top <= bottom && left <= right) {
            for (int c = left; c <= right; ++c)
                out.push_back(matrix[top][c]);
            ++top;
            for (int r = top; r <= bottom; ++r)
                out.push_back(matrix[r][right]);
            --right;
            if (top <= bottom) {
                for (int c = right; c >= left; --c)
                    out.push_back(matrix[bottom][c]);
                --bottom;
            }
            if (left <= right) {
                for (int r = bottom; r >= top; --r)
                    out.push_back(matrix[r][left]);
                ++left;
            }
        }
        return out;
    }
};
""")

lesson(55, 'Reachable prefix', 'Ignore the start index', 'i + nums[i]', 'nums[i]', None, r"""
class Solution {
public:
    bool canJump(vector<int>& nums) {
        int reach = 0;
        for (int i = 0; i < nums.size(); ++i) {
            if (i > reach)
                return false;
            reach = max(reach, i + nums[i]);
        }
        return true;
    }
};
""")

lesson(56, 'Merge sorted intervals', 'Shorten the merged end', 'max(out.back()[1], row[1])', 'min(out.back()[1], row[1])', None, r"""
class Solution {
public:
    vector<vector<int>> merge(vector<vector<int>>& intervals) {
        sort(intervals.begin(), intervals.end());
        vector<vector<int>> out;
        for (auto& row : intervals) {
            if (out.empty() || out.back()[1] < row[0])
                out.push_back(row);
            else
                out.back()[1] = max(out.back()[1], row[1]);
        }
        return out;
    }
};
""")

lesson(62, 'Rolling row', 'Skip the last row', 'r < m', 'r < m - 1', None, r"""
class Solution {
public:
    int uniquePaths(int m, int n) {
        vector<int> dp(n, 1);
        for (int r = 1; r < m; ++r) {
            for (int c = 1; c < n; ++c)
                dp[c] += dp[c - 1];
        }
        return dp[n - 1];
    }
};
""")

lesson(64, 'Rolling costs', 'Prefer the larger cost', 'grid[r][c] + min', 'grid[r][c] + max', None, r"""
class Solution {
public:
    int minPathSum(vector<vector<int>>& grid) {
        int cols = grid[0].size();
        vector<int> dp(cols, 100000000);
        dp[0] = 0;
        for (int r = 0; r < grid.size(); ++r) {
            for (int c = 0; c < cols; ++c) {
                int left = c ? dp[c - 1] : 100000000;
                dp[c] = grid[r][c] + min(dp[c], left);
            }
        }
        return dp.back();
    }
};
""")

lesson(70, 'Rolling counts', 'Forget the empty path', 'previous = 1', 'previous = 0', 'current = next', r"""
class Solution {
public:
    int climbStairs(int n) {
        int previous = 1, current = 1;
        for (int step = 2; step <= n; ++step) {
            int next = previous + current;
            previous = current;
            current = next;
        }
        return current;
    }
};
""")

lesson(72, 'Edit costs', 'Free substitution', '1 + min({up, left, diagonal})', 'min({up + 1, left + 1, diagonal})', None, r"""
class Solution {
public:
    int minDistance(string word1, string word2) {
        int n = word2.size();
        vector<int> dp(n + 1);
        iota(dp.begin(), dp.end(), 0);
        for (int i = 1; i <= word1.size(); ++i) {
            int diagonal = dp[0];
            dp[0] = i;
            for (int j = 1; j <= n; ++j) {
                int up = dp[j], left = dp[j - 1];
                if (word1[i - 1] == word2[j - 1])
                    dp[j] = diagonal;
                else
                    dp[j] = 1 + min({up, left, diagonal});
                diagonal = up;
            }
        }
        return dp[n];
    }
};
""")

lesson(73, 'Mark then clear', 'Require both marks', 'row[r] || col[c]', 'row[r] && col[c]', None, r"""
class Solution {
public:
    void setZeroes(vector<vector<int>>& matrix) {
        int m = matrix.size(), n = matrix[0].size();
        vector<int> row(m), col(n);
        for (int r = 0; r < m; ++r) {
            for (int c = 0; c < n; ++c) {
                if (matrix[r][c] == 0)
                    row[r] = col[c] = 1;
            }
        }
        for (int r = 0; r < m; ++r) {
            for (int c = 0; c < n; ++c) {
                if (row[r] || col[c])
                    matrix[r][c] = 0;
            }
        }
    }
};
""")

lesson(74, 'Flattened binary search', 'Reject an exact match', 'return true;', 'return false;', None, r"""
class Solution {
public:
    bool searchMatrix(vector<vector<int>>& matrix, int target) {
        int n = matrix[0].size();
        int lo = 0, hi = matrix.size() * n - 1;
        while (lo <= hi) {
            int mid = (lo + hi) / 2;
            int value = matrix[mid / n][mid % n];
            if (value == target)
                return true;
            if (value < target)
                lo = mid + 1;
            else
                hi = mid - 1;
        }
        return false;
    }
};
""")

lesson(75, 'Three partitions', 'Swap the wrong color', 'nums[i] == 0', 'nums[i] == 1', None, r"""
class Solution {
public:
    void sortColors(vector<int>& nums) {
        int left = 0, i = 0, right = nums.size() - 1;
        while (i <= right) {
            if (nums[i] == 0) {
                swap(nums[left], nums[i]);
                ++left;
                ++i;
            } else if (nums[i] == 2) {
                swap(nums[i], nums[right]);
                --right;
            } else
                ++i;
        }
    }
};
""")

lesson(76, 'Minimum cover', 'Drop the final letter', 's.substr(start, best)', 's.substr(start, best - 1)', None, r"""
class Solution {
public:
    string minWindow(string s, string t) {
        if (t.empty())
            return "";
        vector<int> need(256);
        for (unsigned char ch : t)
            ++need[ch];
        int left = 0, missing = t.size();
        int start = 0, best = INT_MAX;
        for (int right = 0; right < s.size(); ++right) {
            if (need[(unsigned char)s[right]]-- > 0)
                --missing;
            while (missing == 0) {
                if (right - left + 1 < best) {
                    start = left;
                    best = right - left + 1;
                }
                if (++need[(unsigned char)s[left++]] > 0)
                    ++missing;
            }
        }
        if (best == INT_MAX)
            return "";
        return s.substr(start, best);
    }
};
""")

lesson(78, 'Double the choices', 'Skip the empty subset', 'vector<vector<int>> out = {{}}', 'vector<vector<int>> out = {}', None, r"""
class Solution {
public:
    vector<vector<int>> subsets(vector<int>& nums) {
        vector<vector<int>> out = {{}};
        for (int x : nums) {
            int size = out.size();
            for (int i = 0; i < size; ++i) {
                vector<int> row = out[i];
                row.push_back(x);
                out.push_back(row);
            }
        }
        return out;
    }
};
""")

lesson(79, 'Search and restore', 'Skip vertical moves', 'dfs(a, s, i + 1, r + 1, c)', 'false', 'bool found', r"""
class Solution {
public:
    bool dfs(vector<vector<char>>& a, const string& s, int i, int r,
             int c) {
        if (i == s.size())
            return true;
        if (r < 0 || r >= a.size() || c < 0 || c >= a[0].size())
            return false;
        if (a[r][c] != s[i])
            return false;
        char old = a[r][c];
        a[r][c] = '#';
        bool found = dfs(a, s, i + 1, r + 1, c) ||
                     dfs(a, s, i + 1, r - 1, c) ||
                     dfs(a, s, i + 1, r, c + 1) ||
                     dfs(a, s, i + 1, r, c - 1);
        a[r][c] = old;
        return found;
    }

    bool exist(vector<vector<char>>& board, string word) {
        for (int r = 0; r < board.size(); ++r) {
            for (int c = 0; c < board[0].size(); ++c) {
                if (dfs(board, word, 0, r, c))
                    return true;
            }
        }
        return false;
    }
};
""")

lesson(84, 'Monotonic stack', 'Count the boundary', 'i - stack.back() - 1', 'i - stack.back()', None, r"""
class Solution {
public:
    int largestRectangleArea(vector<int>& heights) {
        vector<int> stack = {-1};
        int best = 0, n = heights.size();
        for (int i = 0; i <= n; ++i) {
            int h = i == n ? 0 : heights[i];
            while (stack.size() > 1 && heights[stack.back()] > h) {
                int top = stack.back();
                stack.pop_back();
                int width = i - stack.back() - 1;
                best = max(best, width * heights[top]);
            }
            stack.push_back(i);
        }
        return best;
    }
};
""")

lesson(94, 'Iterative inorder', 'Record the root first', 'values.push_back(node->val)', 'values.insert(values.begin(), node->val)', None, r"""
class Solution {
public:
    vector<int> inorderTraversal(TreeNode* root) {
        vector<int> values;
        vector<TreeNode*> pending;
        TreeNode* node = root;
        while (node || !pending.empty()) {
            while (node) {
                pending.push_back(node);
                node = node->left;
            }
            node = pending.back();
            pending.pop_back();
            values.push_back(node->val);
            node = node->right;
        }
        return values;
    }
};
""")

lesson(98, 'Strict inorder', 'Reverse the comparison', 'node->val <= last', 'node->val >= last', None, r"""
class Solution {
public:
    bool isValidBST(TreeNode* root) {
        vector<TreeNode*> stack;
        long long last = LLONG_MIN;
        TreeNode* node = root;
        while (node || !stack.empty()) {
            while (node) {
                stack.push_back(node);
                node = node->left;
            }
            node = stack.back();
            stack.pop_back();
            if (node->val <= last)
                return false;
            last = node->val;
            node = node->right;
        }
        return true;
    }
};
""")

lesson(101, 'Mirror subtrees', 'Compare the same side', 'a->left, b->right', 'a->left, b->left', None, r"""
class Solution {
public:
    bool mirror(TreeNode* a, TreeNode* b) {
        if (!a || !b)
            return a == b;
        if (a->val != b->val)
            return false;
        return mirror(a->left, b->right) &&
               mirror(a->right, b->left);
    }

    bool isSymmetric(TreeNode* root) {
        return mirror(root, root);
    }
};
""")

lesson(102, 'Breadth first', 'Reverse each level', 'row.push_back(node->val)', 'row.insert(row.begin(), node->val)', None, r"""
class Solution {
public:
    vector<vector<int>> levelOrder(TreeNode* root) {
        vector<vector<int>> result;
        queue<TreeNode*> q;
        if (root)
            q.push(root);
        while (!q.empty()) {
            int width = q.size();
            vector<int> row;
            for (int i = 0; i < width; ++i) {
                TreeNode* node = q.front();
                q.pop();
                row.push_back(node->val);
                if (node->left)
                    q.push(node->left);
                if (node->right)
                    q.push(node->right);
            }
            result.push_back(row);
        }
        return result;
    }
};
""")

lesson(104, 'Recursive depth', 'Use the shallower side', 'max(left, right)', 'min(left, right)', None, r"""
class Solution {
public:
    int maxDepth(TreeNode* root) {
        if (!root)
            return 0;
        int left = maxDepth(root->left);
        int right = maxDepth(root->right);
        return 1 + max(left, right);
    }
};
""")

lesson(105, 'Split by inorder', 'Exchange the subtrees', 'return root;', 'swap(root->left, root->right); return root;', None, r"""
class Solution {
public:
    TreeNode* build(vector<int>& order,
                    unordered_map<int, int>& pos, int& next, int lo,
                    int hi) {
        if (lo >= hi)
            return nullptr;
        int value = order[next++];
        TreeNode* root = new TreeNode(value);
        int mid = pos[value];
        root->left = build(order, pos, next, lo, mid);
        root->right = build(order, pos, next, mid + 1, hi);
        return root;
    }

    TreeNode* buildTree(vector<int>& preorder,
                        vector<int>& inorder) {
        unordered_map<int, int> position;
        for (int i = 0; i < inorder.size(); ++i)
            position[inorder[i]] = i;
        int next = 0;
        return build(preorder, position, next, 0, inorder.size());
    }
};
""")

lesson(108, 'Balanced split', 'Always take the first', 'int mid = (lo + hi) / 2', 'int mid = lo', None, r"""
class Solution {
public:
    TreeNode* build(vector<int>& a, int lo, int hi) {
        if (lo >= hi)
            return nullptr;
        int mid = (lo + hi) / 2;
        TreeNode* node = new TreeNode(a[mid]);
        node->left = build(a, lo, mid);
        node->right = build(a, mid + 1, hi);
        return node;
    }

    TreeNode* sortedArrayToBST(vector<int>& nums) {
        return build(nums, 0, nums.size());
    }
};
""")

lesson(114, 'Splice left branches', 'Lose the right subtree', 'tail->right = node->right', 'tail->right = nullptr', None, r"""
class Solution {
public:
    void flatten(TreeNode* root) {
        TreeNode* node = root;
        while (node) {
            if (node->left) {
                TreeNode* tail = node->left;
                while (tail->right)
                    tail = tail->right;
                tail->right = node->right;
                node->right = node->left;
                node->left = nullptr;
            }
            node = node->right;
        }
    }
};
""")

lesson(118, 'Adjacent sums', 'Omit one parent', 'out[i - 1][j - 1] + out[i - 1][j]', 'out[i - 1][j]', None, r"""
class Solution {
public:
    vector<vector<int>> generate(int numRows) {
        vector<vector<int>> out;
        for (int i = 0; i < numRows; ++i) {
            vector<int> row(i + 1, 1);
            for (int j = 1; j < i; ++j) {
                row[j] = out[i - 1][j - 1] + out[i - 1][j];
            }
            out.push_back(row);
        }
        return out;
    }
};
""")

lesson(121, 'Running minimum', 'Reverse the trade', 'prices[i] - lowest', 'lowest - prices[i]', None, r"""
class Solution {
public:
    int maxProfit(vector<int>& prices) {
        int lowest = prices[0], best = 0;
        for (int i = 1; i < prices.size(); ++i) {
            int gain = prices[i] - lowest;
            best = max(best, gain);
            lowest = min(lowest, prices[i]);
        }
        return best;
    }
};
""")

lesson(124, 'Subtree gains', 'Keep one branch only', 'node->val + l + r', 'node->val + max(l, r)', None, r"""
class Solution {
public:
    int gain(TreeNode* node, int& best) {
        if (!node)
            return 0;
        int l = max(0, gain(node->left, best));
        int r = max(0, gain(node->right, best));
        best = max(best, node->val + l + r);
        return node->val + max(l, r);
    }

    int maxPathSum(TreeNode* root) {
        int best = INT_MIN;
        gain(root, best);
        return best;
    }
};
""")

lesson(128, 'Sequence starts', 'Count one too few', 'max(best, length)', 'max(best, length - 1)', None, r"""
class Solution {
public:
    int longestConsecutive(vector<int>& nums) {
        unordered_set<int> values(nums.begin(), nums.end());
        int best = 0;
        for (int x : values) {
            if (values.count(x - 1))
                continue;
            int length = 1;
            while (values.count(x + length))
                ++length;
            best = max(best, length);
        }
        return best;
    }
};
""")

lesson(131, 'Partition by palindrome', 'Reject adjacent equals', 'if (!ok)', 'if (!ok || j == start + 1)', None, r"""
class Solution {
public:
    void split(string& s, int start, vector<string>& path,
               vector<vector<string>>& out) {
        if (start == s.size()) {
            out.push_back(path);
            return;
        }
        for (int j = start; j < s.size(); ++j) {
            bool ok = true;
            for (int l = start, r = j; l < r; ++l, --r) {
                if (s[l] != s[r])
                    ok = false;
            }
            if (!ok)
                continue;
            path.push_back(s.substr(start, j - start + 1));
            split(s, j + 1, path, out);
            path.pop_back();
        }
    }

    vector<vector<string>> partition(string s) {
        vector<vector<string>> out;
        vector<string> path;
        split(s, 0, path, out);
        return out;
    }
};
""")

lesson(136, 'Cancel pairs', 'Use bitwise OR', 'answer ^= x', 'answer |= x', None, r"""
class Solution {
public:
    int singleNumber(vector<int>& nums) {
        int answer = 0;
        for (int x : nums) {
            answer ^= x;
        }
        return answer;
    }
};
""")

lesson(138, 'Copy with a map', 'Keep original random links', 'copy[p]->random = copy[p->random]', 'copy[p]->random = p->random', None, r"""
class Solution {
public:
    Node* copyRandomList(Node* head) {
        unordered_map<Node*, Node*> copy;
        for (Node* p = head; p; p = p->next) {
            copy[p] = new Node(p->val);
        }
        for (Node* p = head; p; p = p->next) {
            copy[p]->next = copy[p->next];
            copy[p]->random = copy[p->random];
        }
        return copy[head];
    }
};
""")

lesson(139, 'Reachable prefixes', 'Forget the empty prefix', 'dp[0] = 1', 'dp[0] = 0', None, r"""
class Solution {
public:
    bool wordBreak(string s, vector<string>& wordDict) {
        int n = s.size();
        vector<int> dp(n + 1);
        dp[0] = 1;
        for (int end = 1; end <= n; ++end) {
            for (const string& word : wordDict) {
                int start = end - (int)word.size();
                if (start >= 0 && dp[start] &&
                    s.compare(start, word.size(), word) == 0) {
                    dp[end] = 1;
                    break;
                }
            }
        }
        return dp[n];
    }
};
""")

lesson(141, 'Fast and slow', 'Miss the collision', 'return true', 'return false', None, r"""
class Solution {
public:
    bool hasCycle(ListNode* head) {
        ListNode* slow = head;
        ListNode* fast = head;
        while (fast && fast->next) {
            slow = slow->next;
            fast = fast->next->next;
            if (slow == fast)
                return true;
        }
        return false;
    }
};
""")

lesson(142, 'Cycle entry', 'Return the head', 'return slow', 'return head', 'slow = head', r"""
class Solution {
public:
    ListNode* detectCycle(ListNode* head) {
        ListNode* slow = head;
        ListNode* fast = head;
        while (fast && fast->next) {
            slow = slow->next;
            fast = fast->next->next;
            if (slow != fast)
                continue;
            slow = head;
            while (slow != fast) {
                slow = slow->next;
                fast = fast->next;
            }
            return slow;
        }
        return nullptr;
    }
};
""")

lesson(146, 'LRU cache', 'Forget to refresh on get', 'recent.splice(recent.begin(), recent, pos[key])', 'recent.splice(recent.end(), recent, pos[key])', None, r"""
class LRUCache {
    int limit;
    list<int> recent;
    unordered_map<int, int> values;
    unordered_map<int, list<int>::iterator> pos;

public:
    LRUCache(int capacity) : limit(capacity) {
    }

    int get(int key) {
        if (!values.count(key))
            return -1;
        recent.splice(recent.begin(), recent, pos[key]);
        return values[key];
    }

    void put(int key, int value) {
        if (values.count(key))
            recent.erase(pos[key]);
        recent.push_front(key);
        values[key] = value;
        pos[key] = recent.begin();
        if (recent.size() > limit) {
            int old = recent.back();
            values.erase(old);
            pos.erase(old);
            recent.pop_back();
        }
    }
};
""")

lesson(148, 'Merge sort', 'Reverse the ordering', 'a->val > b->val', 'a->val < b->val', None, r"""
class Solution {
public:
    ListNode* sortList(ListNode* head) {
        if (!head || !head->next)
            return head;
        ListNode* slow = head;
        ListNode* fast = head->next;
        while (fast && fast->next) {
            slow = slow->next;
            fast = fast->next->next;
        }
        ListNode* mid = slow->next;
        slow->next = nullptr;
        ListNode* a = sortList(head);
        ListNode* b = sortList(mid);
        ListNode dummy;
        ListNode* tail = &dummy;
        while (a && b) {
            if (a->val > b->val)
                swap(a, b);
            tail->next = a;
            a = a->next;
            tail = tail->next;
        }
        tail->next = a ? a : b;
        return dummy.next;
    }
};
""")

lesson(152, 'Track both extrema', 'Discard negative pairs', 'swap(low, high)', 'low = high', None, r"""
class Solution {
public:
    int maxProduct(vector<int>& nums) {
        int low = nums[0], high = low, best = low;
        for (int i = 1; i < nums.size(); ++i) {
            int x = nums[i];
            if (x < 0)
                swap(low, high);
            low = min(x, low * x);
            high = max(x, high * x);
            best = max(best, high);
        }
        return best;
    }
};
""")

lesson(153, 'Binary minimum', 'Return the first item', 'return nums[lo]', 'return nums[0]', None, r"""
class Solution {
public:
    int findMin(vector<int>& nums) {
        int lo = 0, hi = nums.size() - 1;
        while (lo < hi) {
            int mid = (lo + hi) / 2;
            if (nums[mid] > nums[hi])
                lo = mid + 1;
            else
                hi = mid;
        }
        return nums[lo];
    }
};
""")

lesson(155, 'Parallel minima', 'Track the maximum', 'min(x, mins.back())', 'max(x, mins.back())', None, r"""
class MinStack {
    vector<int> values, mins;

public:
    MinStack() {
    }

    void push(int x) {
        values.push_back(x);
        int low = mins.empty() ? x : min(x, mins.back());
        mins.push_back(low);
    }

    void pop() {
        values.pop_back();
        mins.pop_back();
    }

    int top() {
        return values.back();
    }

    int getMin() {
        return mins.back();
    }
};
""")

lesson(160, 'Switch heads', 'Compare only the heads', 'return a;', 'return headA;', None, r"""
class Solution {
public:
    ListNode* getIntersectionNode(ListNode* headA,
                                  ListNode* headB) {
        ListNode* a = headA;
        ListNode* b = headB;
        while (a != b) {
            a = a ? a->next : headB;
            b = b ? b->next : headA;
        }
        return a;
    }
};
""")

lesson(169, 'Majority vote', 'Use votes as the candidate', 'candidate = x', 'candidate = votes', None, r"""
class Solution {
public:
    int majorityElement(vector<int>& nums) {
        int candidate = nums[0], votes = 0;
        for (int x : nums) {
            if (votes == 0)
                candidate = x;
            votes += x == candidate ? 1 : -1;
        }
        return candidate;
    }
};
""")

lesson(189, 'Three reversals', 'Skip the first reversal', 'reverse(nums.begin(), nums.end())', 'reverse(nums.begin(), nums.begin())', None, r"""
class Solution {
public:
    void rotate(vector<int>& nums, int k) {
        if (nums.empty())
            return;
        k %= nums.size();
        reverse(nums.begin(), nums.end());
        reverse(nums.begin(), nums.begin() + k);
        reverse(nums.begin() + k, nums.end());
    }
};
""")

lesson(198, 'Nonadjacent sums', 'Add adjacent houses', 'older + nums[i]', 'best + nums[i]', None, r"""
class Solution {
public:
    int rob(vector<int>& nums) {
        int older = 0, best = 0;
        for (int i = 0; i < nums.size(); ++i) {
            int saved = best;
            best = max(best, older + nums[i]);
            older = saved;
        }
        return best;
    }
};
""")

lesson(199, 'Rightmost node', 'Take the first node', 'i == width - 1', 'i == 0', None, r"""
class Solution {
public:
    vector<int> rightSideView(TreeNode* root) {
        vector<int> answer;
        queue<TreeNode*> q;
        if (root)
            q.push(root);
        while (!q.empty()) {
            int width = q.size();
            for (int i = 0; i < width; ++i) {
                TreeNode* node = q.front();
                q.pop();
                if (i == width - 1)
                    answer.push_back(node->val);
                if (node->left)
                    q.push(node->left);
                if (node->right)
                    q.push(node->right);
            }
        }
        return answer;
    }
};
""")

lesson(200, 'Flood fill', 'Omit horizontal neighbors', 'flood(a, r, c + 1);', 'return;', "a[r][c] = '0'", r"""
class Solution {
public:
    void flood(vector<vector<char>>& a, int r, int c) {
        if (r < 0 || r >= a.size() || c < 0 || c >= a[0].size())
            return;
        if (a[r][c] != '1')
            return;
        a[r][c] = '0';
        flood(a, r + 1, c);
        flood(a, r - 1, c);
        flood(a, r, c - 1);
        flood(a, r, c + 1);
    }

    int numIslands(vector<vector<char>>& grid) {
        int count = 0;
        for (int r = 0; r < grid.size(); ++r) {
            for (int c = 0; c < grid[0].size(); ++c) {
                if (grid[r][c] == '1') {
                    ++count;
                    flood(grid, r, c);
                }
            }
        }
        return count;
    }
};
""")

lesson(206, 'Reverse links', 'Link to itself', 'node->next = prev', 'node->next = node', None, r"""
class Solution {
public:
    ListNode* reverseList(ListNode* head) {
        ListNode* prev = nullptr;
        ListNode* node = head;
        while (node) {
            ListNode* following = node->next;
            node->next = prev;
            prev = node;
            node = following;
        }
        return prev;
    }
};
""")

lesson(207, 'Topological order', 'Increase indegree', '--indegree[next]', '++indegree[next]', None, r"""
class Solution {
public:
    bool canFinish(int numCourses,
                   vector<vector<int>>& prerequisites) {
        vector<vector<int>> edges(numCourses);
        vector<int> indegree(numCourses);
        for (auto& edge : prerequisites) {
            edges[edge[1]].push_back(edge[0]);
            ++indegree[edge[0]];
        }
        queue<int> ready;
        for (int i = 0; i < numCourses; ++i)
            if (!indegree[i])
                ready.push(i);
        int count = 0;
        while (!ready.empty()) {
            int node = ready.front();
            ready.pop();
            ++count;
            for (int next : edges[node]) {
                --indegree[next];
                if (!indegree[next])
                    ready.push(next);
            }
        }
        return count == numCourses;
    }
};
""")

lesson(208, 'Prefix tree', 'Require a complete word', 'return find(prefix) != -1;', 'return search(prefix);', None, r"""
class Trie {
    vector<map<char, int>> edges;
    vector<int> finalWord;

    int find(string word) {
        int node = 0;
        for (char c : word) {
            if (!edges[node].count(c))
                return -1;
            node = edges[node][c];
        }
        return node;
    }

public:
    Trie() {
        edges.emplace_back();
        finalWord.push_back(0);
    }

    void insert(string word) {
        int node = 0;
        for (char c : word) {
            if (!edges[node].count(c)) {
                edges[node][c] = edges.size();
                edges.emplace_back();
                finalWord.push_back(0);
            }
            node = edges[node][c];
        }
        finalWord[node] = 1;
    }

    bool search(string word) {
        int node = find(word);
        return node != -1 && finalWord[node];
    }

    bool startsWith(string prefix) {
        return find(prefix) != -1;
    }
};
""")

lesson(215, 'Bounded min heap', 'Keep too many elements', 'heap.size() > k', 'heap.size() > k + 1', None, r"""
class Solution {
public:
    int findKthLargest(vector<int>& nums, int k) {
        priority_queue<int, vector<int>, greater<int>> heap;
        for (int x : nums) {
            heap.push(x);
            if (heap.size() > k)
                heap.pop();
        }
        return heap.top();
    }
};
""")

lesson(226, 'Invert subtrees', 'Duplicate the left child', 'root->left = right', 'root->left = left', None, r"""
class Solution {
public:
    TreeNode* invertTree(TreeNode* root) {
        if (!root)
            return nullptr;
        TreeNode* left = invertTree(root->left);
        TreeNode* right = invertTree(root->right);
        root->left = right;
        root->right = left;
        return root;
    }
};
""")

lesson(230, 'Rank in inorder', 'Count from zero', '--k == 0', 'k-- == 0', None, r"""
class Solution {
public:
    int kthSmallest(TreeNode* root, int k) {
        vector<TreeNode*> stack;
        TreeNode* node = root;
        while (node || !stack.empty()) {
            while (node) {
                stack.push_back(node);
                node = node->left;
            }
            node = stack.back();
            stack.pop_back();
            if (--k == 0)
                return node->val;
            node = node->right;
        }
        return -1;
    }
};
""")

lesson(234, 'Mirror pairs', 'Use the same direction', 'values[n - i - 1]', 'values[(i + 1) % n]', None, r"""
class Solution {
public:
    bool isPalindrome(ListNode* head) {
        vector<int> values;
        for (ListNode* p = head; p; p = p->next)
            values.push_back(p->val);
        int n = values.size();
        for (int i = 0; i < n / 2; ++i) {
            if (values[i] != values[n - i - 1])
                return false;
        }
        return true;
    }
};
""")

lesson(236, 'Find the split', 'Choose a child at the split', 'return root;\n        return left', 'return left;\n        return left', 'if (left && right)', r"""
class Solution {
public:
    TreeNode* lowestCommonAncestor(TreeNode* root, TreeNode* p,
                                   TreeNode* q) {
        if (!root || root == p || root == q)
            return root;
        TreeNode* left = lowestCommonAncestor(root->left, p, q);
        TreeNode* right = lowestCommonAncestor(root->right, p, q);
        if (left && right)
            return root;
        return left ? left : right;
    }
};
""")

lesson(238, 'Prefix and suffix', 'Use the current factor', 'out[i] = prefix', 'out[i] = prefix * nums[i]', None, r"""
class Solution {
public:
    vector<int> productExceptSelf(vector<int>& nums) {
        int n = nums.size();
        vector<int> out(n);
        int prefix = 1;
        for (int i = 0; i < n; ++i) {
            out[i] = prefix;
            prefix *= nums[i];
        }
        int suffix = 1;
        for (int i = n - 1; i >= 0; --i) {
            out[i] *= suffix;
            suffix *= nums[i];
        }
        return out;
    }
};
""")

lesson(239, 'Decreasing deque', 'Read the newest item', 'out.push_back(q.front())', 'out.push_back(q.back())', None, r"""
class Solution {
public:
    vector<int> maxSlidingWindow(vector<int>& nums, int k) {
        deque<int> q;
        vector<int> out;
        for (int i = 0; i < nums.size(); ++i) {
            if (!q.empty() && q.front() <= i - k)
                q.pop_front();
            while (!q.empty() && nums[q.back()] <= nums[i])
                q.pop_back();
            q.push_back(i);
            if (i >= k - 1)
                out.push_back(q.front());
        }
        for (int& i : out)
            i = nums[i];
        return out;
    }
};
""")

lesson(240, 'Search from the corner', 'Discard a row too early', '--col', '++row', 'int value', r"""
class Solution {
public:
    bool searchMatrix(vector<vector<int>>& matrix, int target) {
        int row = 0, col = matrix[0].size() - 1;
        while (row < matrix.size() && col >= 0) {
            int value = matrix[row][col];
            if (value == target)
                return true;
            if (value > target)
                --col;
            else
                ++row;
        }
        return false;
    }
};
""")

lesson(279, 'Square costs', 'Ignore exact squares', 'j * j <= i', 'j * j < i', None, r"""
class Solution {
public:
    int numSquares(int n) {
        vector<int> dp(n + 1, n + 1);
        dp[0] = 0;
        for (int i = 1; i <= n; ++i) {
            for (int j = 1; j * j <= i; ++j) {
                dp[i] = min(dp[i], dp[i - j * j] + 1);
            }
        }
        return dp[n];
    }
};
""")

lesson(283, 'Compact in place', 'Keep the old tail', 'swap(nums[write], nums[read])', 'nums[write] = nums[read]', None, r"""
class Solution {
public:
    void moveZeroes(vector<int>& nums) {
        int write = 0;
        for (int read = 0; read < nums.size(); ++read) {
            if (nums[read] != 0) {
                swap(nums[write], nums[read]);
                ++write;
            }
        }
    }
};
""")

lesson(287, 'Cycle entry', 'Return the meeting point', 'return entry;', 'return fast;', None, r"""
class Solution {
public:
    int findDuplicate(vector<int>& nums) {
        int slow = 0, fast = 0;
        do {
            slow = nums[slow];
            fast = nums[nums[fast]];
        } while (slow != fast);
        int entry = 0;
        while (entry != slow) {
            entry = nums[entry];
            slow = nums[slow];
        }
        return entry;
    }
};
""")

lesson(295, 'Two heaps', 'Use the lower middle', '(low.top() + high.top()) / 2.0', 'low.top()', None, r"""
class MedianFinder {
    priority_queue<int> low;
    priority_queue<int, vector<int>, greater<int>> high;

public:
    MedianFinder() {
    }

    void addNum(int x) {
        low.push(x);
        high.push(low.top());
        low.pop();
        if (high.size() > low.size()) {
            low.push(high.top());
            high.pop();
        }
    }

    double findMedian() {
        if (low.size() > high.size())
            return low.top();
        return (low.top() + high.top()) / 2.0;
    }
};
""")

lesson(300, 'Increasing tails', 'Allow equal values', 'lower_bound', 'upper_bound', None, r"""
class Solution {
public:
    int lengthOfLIS(vector<int>& nums) {
        vector<int> tails;
        for (int x : nums) {
            auto it = lower_bound(tails.begin(), tails.end(), x);
            if (it == tails.end())
                tails.push_back(x);
            else
                *it = x;
        }
        return tails.size();
    }
};
""")

lesson(322, 'Minimum coin count', 'Skip exact matches', 'coin <= value', 'coin < value', None, r"""
class Solution {
public:
    int coinChange(vector<int>& coins, int amount) {
        vector<int> dp(amount + 1, amount + 1);
        dp[0] = 0;
        for (int value = 1; value <= amount; ++value) {
            for (int coin : coins) {
                if (coin <= value)
                    dp[value] =
                        min(dp[value], dp[value - coin] + 1);
            }
        }
        return dp[amount] > amount ? -1 : dp[amount];
    }
};
""")

lesson(347, 'Frequency heap', 'Rank by value', '{count, value}', '{value, value}', None, r"""
class Solution {
public:
    vector<int> topKFrequent(vector<int>& nums, int k) {
        unordered_map<int, int> counts;
        for (int x : nums)
            ++counts[x];
        priority_queue<pair<int, int>> heap;
        for (auto [value, count] : counts) {
            heap.push({count, value});
        }
        vector<int> out;
        while (k--) {
            out.push_back(heap.top().second);
            heap.pop();
        }
        return out;
    }
};
""")

lesson(394, 'Repeat stack', 'Repeat once too often', 'i < copies', 'i <= copies', None, r"""
class Solution {
public:
    string decodeString(string s) {
        vector<string> saved;
        vector<int> counts;
        string current = "";
        int times = 0;
        for (char ch : s) {
            if (isdigit(ch))
                times = times * 10 + ch - '0';
            else if (ch == '[') {
                saved.push_back(current);
                counts.push_back(times);
                times = 0;
                current.clear();
            } else if (ch == ']') {
                string part = current;
                current = saved.back();
                saved.pop_back();
                int copies = counts.back();
                counts.pop_back();
                for (int i = 0; i < copies; ++i)
                    current += part;
            } else
                current += ch;
        }
        return current;
    }
};
""")

lesson(416, 'Subset sums', 'Reuse each number', 's = goal; s >= x; --s', 's = x; s <= goal; ++s', None, r"""
class Solution {
public:
    bool canPartition(vector<int>& nums) {
        int total = accumulate(nums.begin(), nums.end(), 0);
        if (total % 2)
            return false;
        int goal = total / 2;
        vector<int> dp(goal + 1);
        dp[0] = 1;
        for (int x : nums) {
            for (int s = goal; s >= x; --s) {
                dp[s] = dp[s] || dp[s - x];
            }
        }
        return dp[goal];
    }
};
""")

lesson(437, 'Prefix frequencies', 'Skip root paths', 'freq[0] = 1', 'freq[0] = 0', None, r"""
class Solution {
public:
    int countPaths(TreeNode* node, long long sum, int target,
                   unordered_map<long long, int>& freq) {
        if (!node)
            return 0;
        sum += node->val;
        int count = freq[sum - target];
        ++freq[sum];
        count += countPaths(node->left, sum, target, freq);
        count += countPaths(node->right, sum, target, freq);
        --freq[sum];
        return count;
    }

    int pathSum(TreeNode* root, int targetSum) {
        unordered_map<long long, int> freq;
        freq[0] = 1;
        return countPaths(root, 0, targetSum, freq);
    }
};
""")

lesson(438, 'Fixed window', 'Report the right edge', 'out.push_back(left)', 'out.push_back(right)', None, r"""
class Solution {
public:
    vector<int> findAnagrams(string s, string p) {
        vector<int> need(26), freq(26), out;
        for (char c : p)
            ++need[c - 'a'];
        int k = p.size();
        for (int right = 0; right < s.size(); ++right) {
            ++freq[s[right] - 'a'];
            if (right >= k)
                --freq[s[right - k] - 'a'];
            int left = right - k + 1;
            if (left >= 0 && freq == need)
                out.push_back(left);
        }
        return out;
    }
};
""")

lesson(543, 'Postorder heights', 'Count nodes as edges', 'best, l + r', 'best, l + r + 1', None, r"""
class Solution {
public:
    int depth(TreeNode* node, int& best) {
        if (!node)
            return 0;
        int l = depth(node->left, best);
        int r = depth(node->right, best);
        best = max(best, l + r);
        return 1 + max(l, r);
    }

    int diameterOfBinaryTree(TreeNode* root) {
        int best = 0;
        depth(root, best);
        return best;
    }
};
""")

lesson(560, 'Prefix counts', 'Skip the empty prefix', 'freq[0] = 1', 'freq[0] = 0', None, r"""
class Solution {
public:
    int subarraySum(vector<int>& nums, int k) {
        unordered_map<int, int> freq;
        freq[0] = 1;
        int sum = 0, count = 0;
        for (int x : nums) {
            sum += x;
            count += freq[sum - k];
            freq[sum]++;
        }
        return count;
    }
};
""")

lesson(739, 'Monotonic stack', 'Accept equal temperatures', 'temperatures[i] >', 'temperatures[i] >=', 'while (!pending', r"""
class Solution {
public:
    vector<int> dailyTemperatures(vector<int>& temperatures) {
        vector<int> answer(temperatures.size());
        vector<int> pending;
        for (int i = 0; i < temperatures.size(); ++i) {
            while (!pending.empty() &&
                   temperatures[i] > temperatures[pending.back()]) {
                int day = pending.back();
                pending.pop_back();
                answer[day] = i - day;
            }
            pending.push_back(i);
        }
        return answer;
    }
};
""")

lesson(763, 'Last occurrence', 'Forget the final character', 'i - start + 1', 'i - start', None, r"""
class Solution {
public:
    vector<int> partitionLabels(string s) {
        vector<int> last(26);
        for (int i = 0; i < s.size(); ++i)
            last[s[i] - 'a'] = i;
        vector<int> out;
        int start = 0, end = 0;
        for (int i = 0; i < s.size(); ++i) {
            end = max(end, last[s[i] - 'a']);
            if (i == end) {
                out.push_back(i - start + 1);
                start = i + 1;
            }
        }
        return out;
    }
};
""")

lesson(994, 'Multi-source BFS', 'Count the first minute twice', 'minutes = 0', 'minutes = 1', 'grid[x][y] = 2', r"""
class Solution {
public:
    int orangesRotting(vector<vector<int>>& grid) {
        int m = grid.size(), n = grid[0].size();
        queue<pair<int, int>> q;
        int fresh = 0;
        for (int i = 0; i < m; ++i) {
            for (int j = 0; j < n; ++j) {
                if (grid[i][j] == 2)
                    q.push({i, j});
                if (grid[i][j] == 1)
                    ++fresh;
            }
        }
        int minutes = 0;
        vector<int> d = {-1, 0, 1, 0, -1};
        while (fresh && !q.empty()) {
            ++minutes;
            int size = q.size();
            for (int k = 0; k < size; ++k) {
                auto [r, c] = q.front();
                q.pop();
                for (int j = 0; j < 4; ++j) {
                    int x = r + d[j], y = c + d[j + 1];
                    if (x < 0 || x >= m || y < 0 || y >= n)
                        continue;
                    if (grid[x][y] != 1)
                        continue;
                    grid[x][y] = 2;
                    --fresh;
                    q.push({x, y});
                }
            }
        }
        return fresh ? -1 : minutes;
    }
};
""")

lesson(1143, 'Rolling LCS', 'Ignore character order', 'diagonal + 1', 'up + 0', None, r"""
class Solution {
public:
    int longestCommonSubsequence(string text1, string text2) {
        int n = text2.size();
        vector<int> dp(n + 1);
        for (char a : text1) {
            int diagonal = 0;
            for (int j = 1; j <= n; ++j) {
                int up = dp[j];
                if (a == text2[j - 1])
                    dp[j] = diagonal + 1;
                else
                    dp[j] = max(dp[j], dp[j - 1]);
                diagonal = up;
            }
        }
        return dp[n];
    }
};
""")


# Bind only quantities that have a well-defined meaning at the selected statement.
def check(number, statement, variable, series="answer", index=""):
    for program in PROGRAMS[number].values():
        rows = program["code"].splitlines()
        line, = [i for i, row in enumerate(rows, 1) if row.strip().startswith(statement)]
        program["check"] = dict(line=line, variable=variable, series=series, index=index)


check(3, "best = max(", "best", "prefix", "right")
check(31, "reverse(", "nums")
check(32, "best = max(", "best", "prefix", "i")
check(42, "water +=", "water", "prefix", "i")
check(45, "reach = max(", "reach", "reach", "i")
check(53, "ending = max(", "ending", "ending", "i")
check(55, "reach = max(", "reach", "reach", "i")
check(70, "current = next", "current", "ways", "step")
check(94, "return values", "values")
check(102, "return result", "result")
check(118, "out.push_back(row)", "out", "slot", "i")
check(152, "high = max(", "high", "ending", "i")
check(189, "reverse(nums.begin() + k", "nums")
check(198, "best = max(", "best", "prefix", "i")
check(199, "return answer", "answer")
check(206, "node->next =", "node", "link")
check(238, "out[i] *=", "out", "slot", "i")
check(279, "return dp[n]", "dp", "cost", "n")
for number in (54, 56, 239, 763):
    check(number, "return out", "out")
