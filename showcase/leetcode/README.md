# Visual Debugging Harness for LeetCode Hot 100

**[Open the debugger](https://hkuds.github.io/AgentPilot/showcase/leetcode/)**  |  [Watch the 4K demo](https://hkuds.github.io/AgentPilot/media/leetcode-hot-100-4k.mp4)

Choose any of the 100 problems and write your own **Python** or **C++** solution. Both languages run in your browser. No installation is required. The C++ compiler downloads the first time you select C++.

## Try a wrong answer

1. Open [Container With Most Water in C++](https://hkuds.github.io/AgentPilot/showcase/leetcode/?problem=11&runtime=cpp&lang=en) and select **Inclusive width**.
2. Click **Continue** (F5) to reach walls 1 and 8, then **Step over** (F10). The walls are 7 units apart. The extra `+ 1` makes the code count 8 and compute 56 instead of 49.
3. Remove `+ 1` and run again. Follow the diagram and variable history to see the result change.

Click a line number to toggle a breakpoint. Use the trace slider to revisit any recorded step. If an edit fails to compile or parse, the editor flags the error and labels the last valid visualization. A verdict applies to the current input.

## How it runs

Both languages run in browser workers. Depending on browser support, the debugger pauses a running program or lets you step through a recorded execution. Traces are limited to 1,200 stops and large collections are sampled. C++ targets 32-bit WASI without threads or exception handling.

<details>
<summary>Build, verify and publish the site</summary>

Use Python 3.9+, Node.js 22 and npm. From this directory, run

```sh
python3 build.py
```

The first build downloads checksum-verified Python runtimes and installs the locked npm dependencies. Use `--cache DIRECTORY` to reuse previously downloaded Python runtimes.

With Python Playwright and its Chromium browser installed, run `python3 verify.py` after building. The check starts and stops its own local file server. It covers breakpoints, forward and backward stepping, a Python stack bug, offline C++ compilation, and recovery from a syntax error.

The published site uses the `gh-pages` branch. Copy the contents of `dist/atlas-pages/` to `showcase/leetcode/` on that branch, keeping `index.html` and `cpp/` together. Preserve the root `.nojekyll` file and the `media/` directory used by the project README. The build also produces `dist/atlas-pages.zip` for other static hosts.

### Problem statements

By default, the title links to the official English or Chinese problem. To embed a collection you have permission to publish, run `python3 build.py --statements PATH`. The folder must contain `<id>.en.js` and `<id>.zh.js` for every problem. Each file contains `document.currentScript.statement = <JSON>;` followed by a newline. The JSON fields are `id`, `slug`, `language`, `title`, `difficulty`, `content` (HTML) and `images` (a map from diagram URLs to base64 image data URLs).

</details>
