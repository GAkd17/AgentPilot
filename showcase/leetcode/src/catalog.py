"""The next fourteen Hot 100 lessons. Both interpreters share these entry contracts."""

BATCH = {}


def lesson(number, method, title, zh, sample, bounds, contract, names,
           source, change, points, *, argument="nums", k=None, check=None, slug=None):
    source = source.strip()
    before, after = change
    assert source.count(before) == 1
    programs = {}
    for key, label, code in (("reference", names[0], source), ("bug", names[1], source.replace(before, after))):
        programs[key] = {"label": label, "code": code, "points": [points]}
        if check:
            programs[key]["check"] = dict(zip(("line","variable","series","index"),check[key] if isinstance(check,dict) else check))
    entry = dict(id=number, batch=True, method=method, slug=slug or title.lower().replace(" ", "-"),
                 title=title, zh=zh, first="reference",
                 input=str(sample), bounds=bounds, contract=contract, argument=argument, programs=programs)
    if k is not None:
        entry.update(target=str(k), targetName="k", targetBounds=[-10000000,10000000])
    BATCH[number] = entry


lesson(42,"trap","Trapping Rain Water","接雨水",
       [3,0,2,0,4], [1,20000,0,100000], "int", ("Two boundaries","Use the taller boundary"), """
def trap(height):
    right = [0] * len(height)
    peak = 0
    for i in range(len(height)-1, -1, -1):
        peak = max(peak, height[i])
        right[i] = peak
    left = total = 0
    for i in range(len(height)):
        left = max(left, height[i])
        water = min(left, right[i]) - height[i]
        total += water
    return total
""", ("min(left, right[i])","max(left, right[i])"), 11, argument="height", check=(10,"water","water","i"))

lesson(45,"jump","Jump Game II","跳跃游戏 II",
       [2,3,1,1,4], [1,10000,0,1000], "int", ("Jump layers","Move the boundary one short"), """
def jump(nums):
    edge = reach = jumps = 0
    for i in range(len(nums)-1):
        reach = max(reach, i + nums[i])
        if i == edge:
            jumps += 1
            edge = reach
    return jumps
""", ("edge = reach\n","edge = reach - 1\n"), 7, check=(7,"edge","reach","i"))

lesson(53,"maxSubArray","Maximum Subarray","最大子数组和",
       [-2,1,-3,4,-1,2,1,-5,4], [1,100000,-10000,10000], "int", ("Best ending here","Always extend"), """
def maxSubArray(nums):
    ending = best = nums[0]
    for i in range(1, len(nums)):
        ending = max(nums[i], ending + nums[i])
        best = max(best, ending)
    return best
""", ("max(nums[i], ending + nums[i])","ending + nums[i]"), 5, check=(4,"ending","ending","i"))

lesson(55,"canJump","Jump Game","跳跃游戏",
       [2,0,2,0,1], [1,10000,0,100000], "bool", ("Farthest reachable","Forget earlier reach"), """
def canJump(nums):
    reach = 0
    for i in range(len(nums)):
        if i > reach:
            return False
        reach = max(reach, i + nums[i])
    return True
""", ("max(reach, i + nums[i])","i + nums[i]"), 6, check=(6,"reach","reach","i"))

lesson(75,"sortColors","Sort Colors","颜色分类",
       [1,2,0], [1,300,0,2], "inplace", ("Three pointers","Skip the swapped value"), """
def sortColors(nums):
    low = scan = 0
    high = len(nums)-1
    while scan <= high:
        if nums[scan] == 2:
            nums[scan], nums[high] = nums[high], nums[scan]
            high -= 1
        elif nums[scan] == 0:
            nums[low], nums[scan] = nums[scan], nums[low]
            low += 1
            scan += 1
        else:
            scan += 1
""", ("high -= 1","high -= 1\n            scan += 1"), 7,
       check={"reference":(11,"nums","partition","scan"),"bug":(8,"nums","partition","scan")})

lesson(128,"longestConsecutive","Longest Consecutive Sequence","最长连续序列",
       [100,4,200,1,3,2], [0,100000,-1000000000,1000000000], "int", ("Start at a run boundary","Count only the gaps"), """
def longestConsecutive(nums):
    seen = {v:i for i,v in enumerate(nums)}
    best = 0
    for value,i in seen.items():
        if value-1 not in seen:
            end = value
            while end+1 in seen:
                end += 1
            length = end-value+1
            best = max(best, length)
    return best
""", ("length = end-value+1","length = end-value"), 10, check=(9,"length","run","i"))

lesson(136,"singleNumber","Single Number","只出现一次的数字",
       [4,1,2,1,2], [1,30000,-30000,30000], "int", ("Cancel pairs with XOR","Combine with OR"), """
def singleNumber(nums):
    value = 0
    for i in range(len(nums)):
        value = value ^ nums[i]
    return value
""", ("value ^ nums[i]","value | nums[i]"), 4, check=(4,"value","xor","i"))

lesson(152,"maxProduct","Maximum Product Subarray","乘积最大子数组",
       [-2,3,-4], [1,20000,-10,10], "int", ("Track both extremes","Drop the negative product"), """
def maxProduct(nums):
    high = low = best = nums[0]
    for i in range(1, len(nums)):
        x = nums[i]
        high, low = max(x, high*x, low*x), min(x, high*x, low*x)
        best = max(best, high)
    return best
""", ("max(x, high*x, low*x)","max(x, high*x)"), 6, check=(5,"high","ending","i"))

lesson(169,"majorityElement","Majority Element","多数元素",
       [2,2,1,1,1,2,2], [1,50000,-1000000000,1000000000], "int", ("Cancel opposing votes","Elect on every mismatch"), """
def majorityElement(nums):
    votes = 0
    candidate = nums[0]
    for i, value in enumerate(nums):
        if votes == 0:
            candidate = value
        votes += 1 if value == candidate else -1
    return candidate
""", ("if votes == 0:","if votes == 1:"), 7, check=(7,"candidate","majority","i"))

lesson(198,"rob","House Robber","打家劫舍",
       [2,7,9,3,1], [1,100,0,400], "int", ("Skip or take","Add adjacent houses"), """
def rob(nums):
    earlier, best = 0, nums[0]
    for i in range(1, len(nums)):
        take = earlier + nums[i]
        earlier, best = best, max(best, take)
    return best
""", ("take = earlier + nums[i]","take = best + nums[i]"), 5, check=(5,"best","prefix","i"))

lesson(238,"productExceptSelf","Product of Array Except Self","除了自身以外数组的乘积",
       [1,2,3,4], [2,100000,-30,30], "array", ("Prefix and suffix products","Include the current factor"), """
def productExceptSelf(nums):
    out = [1]*len(nums)
    left = 1
    for i in range(len(nums)):
        out[i] = left
        left *= nums[i]
    right = 1
    for i in range(len(nums)-1, -1, -1):
        out[i] *= right
        right *= nums[i]
    return out
""", ("out[i] *= right","out[i] *= right * nums[i]"), 10, check=(9,"out","slot","i"))

lesson(300,"lengthOfLIS","Longest Increasing Subsequence","最长递增子序列",
       [2,2,1,3,3], [1,2500,-10000,10000], "int", ("Extend a smaller value","Allow equal neighbors"), """
def lengthOfLIS(nums):
    length = [1]*len(nums)
    longest = 0
    for i in range(len(nums)):
        for j in range(i):
            if nums[j] < nums[i]:
                length[i] = max(length[i], length[j]+1)
        longest = max(longest, length[i])
    return longest
""", ("nums[j] < nums[i]","nums[j] <= nums[i]"), 7, check=(8,"length","ending","i"))

lesson(416,"canPartition","Partition Equal Subset Sum","分割等和子集",
       [1,2,5], [1,200,1,100], "bool", ("Use each number once","Reuse the same number"), """
def canPartition(nums):
    total = sum(nums)
    if total % 2:
        return False
    goal = total//2
    possible = [True] + [False]*goal
    can_make_half = False
    for i, value in enumerate(nums):
        for s in range(goal, value-1, -1):
            possible[s] = possible[s] or possible[s-value]
        can_make_half = possible[goal]
    return can_make_half
""", ("range(goal, value-1, -1)","range(value, goal+1)"), 10, check=(11,"can_make_half","prefix","i"))

lesson(560,"subarraySum","Subarray Sum Equals K","和为 K 的子数组",
       [1,-1,0,1], [1,20000,-1000,1000], "int", ("Count earlier prefixes","Store the prefix too soon"), """
def subarraySum(nums, k):
    seen = {0: 1}
    prefix = count = 0
    for i in range(len(nums)):
        prefix += nums[i]
        count += seen.get(prefix-k, 0)
        seen[prefix] = seen.get(prefix, 0)+1
    return count
""", ("        count += seen.get(prefix-k, 0)\n        seen[prefix] = seen.get(prefix, 0)+1","        seen[prefix] = seen.get(prefix, 0)+1\n        count += seen.get(prefix-k, 0)"), 7, k=0, check={"reference":(6,"count","prefix","i"),"bug":(7,"count","prefix","i")})
