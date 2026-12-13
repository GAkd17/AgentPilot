# Build, verify and publish the site

Use Python 3.9+, Node.js 22 and npm. From this directory, run

```sh
python3 build.py
```

The first build downloads checksum-verified Python runtimes and installs the locked npm dependencies. Use `--cache DIRECTORY` to reuse previously downloaded Python runtimes.

With Python Playwright and its Chromium browser installed, run `python3 verify.py` after building. The check starts and stops its own local file server. It covers breakpoints, forward and backward stepping, a Python stack bug, offline C++ compilation, and recovery from a syntax error.

The published site uses the `gh-pages` branch. Copy the contents of `dist/atlas-pages/` to `showcase/leetcode/` on that branch, keeping `index.html` and `cpp/` together. Preserve the root `.nojekyll` file and the `media/` directory used by the project README. The build also produces `dist/atlas-pages.zip` for other static hosts.

## Problem statements

By default, the title links to the official English or Chinese problem. To embed a collection you have permission to publish, run `python3 build.py --statements PATH`. The folder must contain `<id>.en.js` and `<id>.zh.js` for every problem. Each file contains `document.currentScript.statement = <JSON>;` followed by a newline. The JSON fields are `id`, `slug`, `language`, `title`, `difficulty`, `content` (HTML) and `images` (a map from diagram URLs to base64 image data URLs).

## Browser runtime

Python and C++ run in browser workers. The browser downloads the C++ compiler on first use. Depending on browser support, users can pause a running program or step through a recorded execution. Traces are limited to 1,200 stops and large collections are sampled. C++ targets 32-bit WASI without threads or exception handling.
