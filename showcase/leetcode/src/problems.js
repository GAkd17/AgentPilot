  const twoPointer=[
    "class Solution:", "    def maxArea(self, height):", "        lo, hi = 0, len(height) - 1",
    "        best = 0", "        while lo < hi:", "            h = min(height[lo], height[hi])",
    "            area = (hi - lo) * h", "            best = max(best, area)",
    "            if height[lo] <= height[hi]:", "                lo += 1",
    "            else:", "                hi -= 1", "        return best"
  ].join("\n");
  const containerSources={
    two:twoPointer, wrong:twoPointer.replace("height[lo] <= height[hi]","height[lo] >= height[hi]"),
    brute:["class Solution:","    def maxArea(self, height):","        best = 0","        for a in range(len(height)):","            for b in range(a + 1, len(height)):","                h = min(height[a], height[b])","                area = (b - a) * h","                best = max(best, area)","        return best"].join("\n"),
    width:["def solve(series):","    answer = 0","    for u in range(len(series)):","        for v in range(u + 1, len(series)):","            units = (v - u + 1) * min(series[u], series[v])","            answer = max(answer, units)","    return answer"].join("\n"),
    bounds:["class Solution:","    def maxArea(self, height):","        end = len(height)","        return height[end]"].join("\n")
  };
  const containerLabels={two:"Two pointers",brute:"Brute force",width:"Inclusive width",wrong:"Wrong pointer",bounds:"Out of bounds"};
  const containerPrograms=Object.fromEntries(Object.entries(containerLabels).map(([id,label])=>[id,{label,code:containerSources[id],points:id==="two"?[12]:[]}]));
// Each lesson supplies the Python entry point, examples and its output contract.
const hashSolution = [
  "class Solution:", "    def twoSum(self, nums, target):", "        seen = {}",
  "        for i, value in enumerate(nums):", "            need = target - value",
  "            if need in seen:", "                return [seen[need], i]",
  "            seen[value] = i",
].join("\n");
const swapSolution = [
  "class Solution:", "    def moveZeroes(self, nums):", "        write = 0",
  "        for read in range(len(nums)):", "            if nums[read] != 0:",
  "                nums[write], nums[read] = nums[read], nums[write]", "                write += 1",
].join("\n");
const insertionSearch = [
  "def searchInsert(nums, target):", "    lo, hi = 0, len(nums)", "    while lo < hi:",
  "        mid = (lo + hi) // 2", "        if nums[mid] < target:", "            lo = mid + 1",
  "        else:", "            hi = mid", "    return lo",
].join("\n");
const dailyWaits = [
  "def dailyTemperatures(temperatures):", "    waits = [0] * len(temperatures)", "    pending = []",
  "    for day in range(len(temperatures)):", "        while pending and temperatures[pending[-1]] < temperatures[day]:",
  "            previous = pending.pop()", "            waits[previous] = day - previous",
  "        pending.append(day)", "    return waits",
].join("\n");

const lessons = {
  1: {
    id:1, slug:"two-sum", title:"Two Sum", zh:"两数之和", method:"twoSum",
    first:"hash", input:"[3, 2, 4]", argument:"nums", bounds:[2,10000,-1e9,1e9], target:"6",
    programs:{
      hash:{label:"Hash lookup",code:hashSolution,points:[7]},
      early:{label:"Insert too early",code:hashSolution.replace("            if need in seen:", "            seen[value] = i\n            if need in seen:").split("\n").slice(0,-1).join("\n"),points:[8]},
      pairs:{label:"Pair scan",code:[
        "def twoSum(nums, target):", "    for first in range(len(nums)):", "        for second in range(first + 1, len(nums)):",
        "            if nums[first] + nums[second] == target:", "                return [first, second]",
      ].join("\n"),points:[5]},
    },
  },
  11: {
    id:11, slug:"container-with-most-water", title:"Container With Most Water", zh:"盛最多水的容器", method:"maxArea",
    first:"two", input:"[1, 8, 6, 2, 5, 4, 8, 3, 7]", argument:"height", bounds:[2,100000,0,10000],
    programs:containerPrograms,
  },
  121: {
    id:121, slug:"best-time-to-buy-and-sell-stock", title:"Best Time to Buy and Sell Stock", zh:"买卖股票的最佳时机", method:"maxProfit",
    first:"minimum", input:"[7, 1, 5, 3, 6, 4]", argument:"prices", bounds:[1,100000,0,10000],
    programs:{
      minimum:{label:"Lowest price so far",code:[
        "def maxProfit(prices):", "    low = 0", "    best = 0", "    for day in range(1, len(prices)):",
        "        if prices[day] < prices[low]:", "            low = day", "        else:",
        "            gain = prices[day] - prices[low]", "            best = max(best, gain)", "    return best",
      ].join("\n"),points:[9]},
      extremes:{label:"Ignore day order",code:[
        "def solve(values):", "    low = values.index(min(values))", "    high = values.index(max(values))",
        "    gain = values[high] - values[low]", "    return gain",
      ].join("\n"),points:[5]},
      rises:{label:"Add every rise",code:[
        "def maxProfit(prices):", "    balance = 0", "    for day in range(1, len(prices)):",
        "        change = prices[day] - prices[day - 1]", "        balance += max(0, change)", "    return balance",
      ].join("\n"),points:[5]},
    },
  },
  35: {
    id:35, slug:"search-insert-position", title:"Search Insert Position", zh:"搜索插入位置", method:"searchInsert",
    first:"lower", input:"[1, 3, 5, 6, 9]", argument:"nums", bounds:[1,10000,-10000,10000], target:"5",
    programs:{
      lower:{label:"Lower bound",code:insertionSearch,points:[8]},
      upper:{label:"Skip an equal value",code:insertionSearch.replace("nums[mid] < target","nums[mid] <= target"),points:[6]},
    },
  },
  283: {
    id:283, slug:"move-zeroes", title:"Move Zeroes", zh:"移动零", method:"moveZeroes",
    first:"swap", input:"[0, 1, 0, 3, 12]", argument:"nums", bounds:[1,10000,-2147483648,2147483647],
    programs:{
      swap:{label:"Swap in place",code:swapSolution,points:[7]},
      overwrite:{label:"Overwrite only",code:swapSolution.replace("nums[write], nums[read] = nums[read], nums[write]","nums[write] = nums[read]"),points:[7]},
      fill:{label:"Compact and fill",code:[
        "def moveZeroes(nums):", "    end = 0", "    for value in nums:", "        if value != 0:",
        "            nums[end] = value", "            end += 1", "    for i in range(end, len(nums)):", "        nums[i] = 0",
      ].join("\n"),points:[8]},
      rebind:{label:"Rebind the name",code:[
        "def moveZeroes(nums):", "    kept = [n for n in nums if n != 0]", "    nums = kept + [0] * (len(nums) - len(kept))", "    return nums",
      ].join("\n"),points:[4]},
    },
  },
  739: {
    id:739, slug:"daily-temperatures", title:"Daily Temperatures", zh:"每日温度", method:"dailyTemperatures",
    first:"stack", input:"[73, 73, 71, 75, 72]", argument:"temperatures", bounds:[1,100000,30,100],
    programs:{
      stack:{label:"Pending days",code:dailyWaits,points:[7]},
      equal:{label:"Count equal as warmer",code:dailyWaits.replace("]] < temperatures","]] <= temperatures"),points:[7]},
    },
  },
};

function solutionPair(nums,target){
  const seen=new Map();
  for(let i=0;i<nums.length;i++){
    const other=seen.get(target-nums[i]);
    if(other!==undefined)return [other,i];
    seen.set(nums[i],i);
  }
  return null;
}

// Both Python runtimes report real output. Grade that output against the original test case.
function evaluateLesson(problem,nums,target,result){
  if(result.status!=="submitted")return result;
  if(lessons[problem]?.structured)return gradeStructure(result);
  if(lessons[problem]?.batch)return gradeBatch(lessons[problem],batchRef,result);
  if(problem===35){
    const at=nums.findIndex(v=>v>=target),expected=at===-1?nums.length:at;
    const fact=nums[expected]===target?"Target "+target+" is at index "+expected+".":
      expected===nums.length?"All values are smaller. Insert at index "+expected+".":
      "Insert "+target+" before "+nums[expected]+" at index "+expected+".";
    return {...result,expected,status:result.returnType==="int" && result.actual===expected?"pass":"wrong",
      feedback:(result.returnType==="int"?"":"Return an integer index. ")+fact};
  }
  if(problem===739){
    const expected=Array(nums.length).fill(0),days=[];
    for(let day=0;day<nums.length;day++){
      while(days.length && nums[days.at(-1)]<nums[day]){
        const previous=days.pop();expected[previous]=day-previous;
      }
      days.push(day);
    }
    let mismatch=-1,feedback="";
    if(result.outputLength===undefined)feedback="Return an array of integer waits.";
    else if(result.outputLength!==nums.length)feedback="Returned "+result.outputLength+" waits for "+nums.length+" days.";
    else{
      mismatch=expected.findIndex((v,i)=>result.outputValues[i]!==v || result.nonInteger===i);
      if(mismatch>=0){
        const wait=expected[mismatch],next=mismatch+wait;
        const actual=fmt(result.outputValues[mismatch],24)+(result.nonInteger===mismatch?" ("+result.nonIntegerType+")":"");
        feedback="Day "+mismatch+" returned "+actual+". "+(wait?"First warmer is day "+next+" ("+nums[next]+"°). Expected "+wait+".":
          "No later day is warmer. Expected 0.");
      }
    }
    return {...result,expected,mismatch,feedback,status:feedback?"wrong":"pass"};
  }
  if(problem===121){
    let lowest=0,expected=0,optimal=null;
    for(let sell=1;sell<nums.length;sell++){
      const profit=nums[sell]-nums[lowest];
      if(profit>expected){expected=profit;optimal={buy:[lowest,nums[lowest]],sell:[sell,nums[sell]],profit};}
      if(nums[sell]<nums[lowest])lowest=sell;
    }
    const feedback=optimal?"On the input, buy at index "+optimal.buy[0]+" and sell at index "+optimal.sell[0]+" for a profit of "+expected+".":
      "No later price is higher. The maximum profit is 0.";
    return {...result,expected,optimal,status:result.returnType==="int" && result.actual===expected?"pass":"wrong",
      feedback:result.returnType==="int"?feedback:"Return an integer profit. "+feedback};
  }
  if(problem===1){
    if(!solutionPair(nums,target))return {...result,status:"ungraded",message:"Returned "+fmt(result.actual)+". No distinct pair sums to "+target+" on this input."};
    const pair=result.actual;
    let message="";
    if(!result.indexPair)message="Return two integer indices.";
    else if(pair.some(i=>i<0 || i>=nums.length))message="Returned indices must be between 0 and "+(nums.length-1)+".";
    else if(pair[0]===pair[1])message="Index "+pair[0]+" was returned twice. The indices must be distinct.";
    else if(nums[pair[0]]+nums[pair[1]]!==target)message="On the input, "+nums[pair[0]]+" + "+nums[pair[1]]+" = "+(nums[pair[0]]+nums[pair[1]])+". Target is "+target+".";
    return {...result,status:message?"wrong":"pass",feedback:message};
  }
  const expected=nums.filter(v=>v!==0);
  while(expected.length<nums.length)expected.push(0);
  const actual=result.finalValues;
  let mismatch=actual.findIndex((value,i)=>value!==expected[i] || i===result.nonInteger);
  if(mismatch<0 && result.finalLength!==expected.length)mismatch=Math.min(result.finalLength,expected.length);
  const sizeChanged=result.finalLength!==expected.length;
  const message=sizeChanged?"The input now has "+result.finalLength+" elements. It started with "+expected.length+".":
    mismatch===result.nonInteger && mismatch>=0?"Index "+mismatch+" holds a "+result.nonIntegerType+". Expected the integer "+expected[mismatch]+".":
    mismatch>=0?"At index "+mismatch+" the input holds "+fmt(actual[mismatch])+". Expected "+expected[mismatch]+".":"";
  return {...result,status:message?"wrong":"pass",feedback:message,mismatch,expected};
}
