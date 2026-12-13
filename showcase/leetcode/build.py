"""Build the Python and C++ visual debugger for static hosting."""
import argparse
import base64
import gzip
import hashlib
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen

BASE = Path(__file__).resolve().parent
sys.path.insert(0,str(BASE/"src"))
from catalog import BATCH
from extended import EXTENDED

VERSION = "3.13.2"
SKULPT_VERSION = "1.2.0"
HASHES = {
    "brython.js": "83d453b22a7836ca0a6456a517ca84d424c9ef604cf49b7954c6802f4e1959b3",
    "brython_stdlib.js": "7219bcdb78dca0908ee9ffa306ad0fc7480983f7b0a9f3477c18a3951818aad8",
    "skulpt-min.js": "1a319d8eedf314dba5af2444313e3cf2ac072a335df0f5100277e8f49b64eae9",
    "sk-stdlib.js": "e3ecccbc17c6164d19ed3c5561aaaeb752c38c8efa2d88b62b5fb7a7e1b086a7",
}
MODULES = """
sys json json.encoder _json warnings browser __future__ typing _typing types abc
_collections_abc _collections collections collections.abc functools _functools
operator _operator itertools heapq _heapq bisect _bisect math array
weakref _weakrefset _weakref _py_abc copy copyreg contextlib keyword reprlib enum re python_re
ast _ast inspect dis opcode _opcode tokenize token linecache textwrap
os posix posixpath genericpath stat io _io codecs _codecs _thread builtins
importlib importlib.util importlib.machinery importlib._bootstrap importlib._bootstrap_external
string _string _sre stringprep _stat traceback unicodedata random _random
""".split()


def pack(source):
    # RFC 1924 base85 with the angle brackets remapped for raw HTML script data.
    return base64.b85encode(gzip.compress(source.encode(), compresslevel=9, mtime=0)).decode().translate(str.maketrans("<>", "./"))


def before_loop_tests(core):
    """Move Skulpt 1.2's iteration breakpoint before the test or iterator advance."""
    for method, hook in [("cwhile", "While"), ("cfor", "For")]:
        start = core.index(f".prototype.{method}=function(")
        end = core.index(".prototype.", start + 1)
        body = core[start:end]
        begin_hook = body.index(f"(Sk.debugging||Sk.killable{hook})")
        end_marker = "this.u.doesSuspend=!0);"
        end_hook = body.index(end_marker, begin_hook) + len(end_marker)
        body = body[:begin_hook] + body[end_hook:]
        marker = "this.setBlock(b);"
        if body.count(marker) != 1:
            raise ValueError(f"Unexpected {method} compiler structure")
        body = body.replace(marker, marker + "Sk.atlasLoopHook(this,a,l);")
        core = core[:start] + body + core[end:]
    return core


def engines(cache):
    cache.mkdir(exist_ok=True,parents=True)
    for name, checksum in HASHES.items():
        path = cache / name
        if not path.exists():
            sk_files = {"skulpt-min.js":"skulpt.min.js", "sk-stdlib.js":"skulpt-stdlib.js"}
            package = f"skulpt@{SKULPT_VERSION}/dist/{sk_files[name]}" if name in sk_files else f"brython@{VERSION}/{name}"
            with urlopen(f"https://cdn.jsdelivr.net/npm/{package}", timeout=60) as response:
                data = response.read()
            if hashlib.sha256(data).hexdigest() != checksum:
                raise ValueError("Runtime checksum mismatch for " + name)
            path.write_bytes(data)
        if hashlib.sha256(path.read_bytes()).hexdigest() != checksum:
            raise ValueError("Runtime checksum mismatch for cached " + name)
    stdlib=(cache / "brython_stdlib.js").read_text()
    modules=json.loads(stdlib[stdlib.index("{"):stdlib.rindex("}")+1])
    subset={key:modules[key] for key in MODULES + ["$timestamp"] if key in modules}
    source=(cache / "brython.js").read_text()+"\n__BRYTHON__.use_VFS=true;__BRYTHON__.update_VFS("+js(subset)+");"
    sk_stdlib = (cache / "sk-stdlib.js").read_text()
    libraries = json.loads(sk_stdlib[sk_stdlib.index("{"):sk_stdlib.rindex("}")+1])["files"]
    live_modules = ["math.js", "itertools.js", "bisect.py", "collections.js", "keyword.py", "operator.js", "random.js"]
    selected = {f"src/lib/{m}": libraries[f"src/lib/{m}"] for m in live_modules}
    selected["src/builtin/sys.js"] = libraries["src/builtin/sys.js"]
    live = before_loop_tests((cache / "skulpt-min.js").read_text()) + "\nSk.builtinFiles=" + js({"files":selected}) + ";"
    return live, source


def js(value):
    return json.dumps(value,ensure_ascii=False,separators=(",",":")).replace("<","\\u003c")


def fonts():
    result=[]
    for file, family, style, weight in [
        ("p052-regular","AA P052","normal","400"),
        ("outfit","AA Outfit","normal","200 600"),("dm-mono","AA DM Mono","normal","400"),
        ("problem-zh","AA Chinese","normal","400"),
    ]:
        encoded=base64.b64encode((BASE/"assets"/"fonts"/(file+".woff2")).read_bytes()).decode()
        result.append(f"@font-face{{font-family:'{family}';font-style:{style};font-weight:{weight};font-display:swap;src:url(data:font/woff2;base64,{encoded}) format('woff2')}}")
    return "\n".join(result)


class ImageSources(HTMLParser):
    def __init__(self, markup):
        super().__init__()
        self.urls = set()
        self.feed(markup)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag == "img":
            self.urls.add(dict(attrs)["src"])


def embed_statements(page, folder):
    """Accept a complete bilingual collection, reading only the JSON payloads."""
    slugs = {
        1: "two-sum",
        11: "container-with-most-water",
        35: "search-insert-position",
        121: "best-time-to-buy-and-sell-stock",
        283: "move-zeroes",
        739: "daily-temperatures",
        **{i: item["slug"] for i, item in {**BATCH, **EXTENDED}.items()},
    }
    prefix = b"document.currentScript.statement = "
    records = []
    for number, slug in sorted(slugs.items()):
        for language in ('en', 'zh'):
            key = f"{number}.{language}"
            path = folder / (key + ".js")
            if not path.is_file():
                raise SystemExit(f"Missing statement file {path}")
            raw = path.read_bytes()
            if not raw.startswith(prefix) or not raw.endswith(b";\n"):
                raise ValueError(f"Unexpected cache format in {path.name}")
            data = json.loads(raw[len(prefix):-2])
            if (data["id"] != number or data["slug"] != slug or data["language"] != language
                    or not data["title"] or not data["content"]
                    or set(data["images"]) != ImageSources(data["content"]).urls
                    or any(not re.fullmatch(r"data:image/(?:png|jpeg|gif);base64,[a-zA-Z0-9+/]+=*", src)
                           for src in data["images"].values())):
                raise ValueError(f"Invalid statement or missing diagrams in {path.name}")
            fields = ("id", "slug", "language", "title", "difficulty", "content", "images")
            packed = pack(js({name: data[name] for name in fields}))
            records.append(f'<script type="text/plain" data-statement-key="{key}">{packed}</script>')
    # Only the selected problem is decompressed at runtime. Nothing from a
    # cached script wrapper is executed or included as executable JavaScript.
    return page.replace("</main>", "\n".join(records) + "\n</main>", 1)


def build(cache, statements=None):
    from cpp_web.bundle import write_site

    src=BASE/"src"
    # The bootstrap leaves the real status visible while unpacking the offline editor.
    styles="#algorithm-atlas{\n"+(src/"styles.css").read_text().replace("#algorithm-atlas","&")+"\n}"
    loading="#algorithm-atlas:not([data-ready]) :is(.aa-page>:not(.aa-workspace),.aa-workspace>:not(.aa-toolbar),.aa-actions){display:none}"
    template=(src/"template.html").read_text()
    fragment="\n".join(line.lstrip(" ") for line in template.splitlines()).replace("/*STYLES*/",loading)+"\n"
    live,compat=engines(cache)
    contracts={i:{k:v for k,v in lesson.items() if k in ("method","argument","bounds","contract","targetName","targetBounds")} for i,lesson in BATCH.items()}
    live=pack(live)+":"+pack("const batchContracts="+js(contracts)+";\n"+(src/"observations.js").read_text()+"\n"+(src/"debugger.js").read_text())
    def worker_module(name):
        code=(src/(name+".py")).read_text()
        return re.sub(r"^ *(?:from (?:measure|observations|structure_trace|structures|answers) import .*?)$", "", code, flags=re.M)
    script="\n".join(worker_module(name) for name in ("measure","observations","structures","answers","structure_trace","tracer"))
    script=script.replace("from catalog import BATCH","BATCH="+repr(contracts))
    extended={i:{k:item[k] for k in ("id","params","fields","method")} for i,item in EXTENDED.items()}
    runner=js(script.replace("from extended import EXTENDED","EXTENDED="+repr(extended)))
    compat=pack(compat)+":"+pack("const atlasRunner="+runner+";\n"+(src/"worker.js").read_text())
    fragment=fragment.replace("__LIVE__",live).replace("__COMPAT__",compat)
    modules = ["problems.js", "batch-oracles.js", "batch-scene.js", "structure-scene.js", "brackets.js", "scene.js", "array-scene.js", "price-scene.js", "step-scene.js", "reader.js", "history.js", "wasm.js", "interface.js"]
    controller = "(() => {\nconst root=document.getElementById('algorithm-atlas');\nconst get=name=>root.querySelector('[data-'+name+']');\n"
    controller += "get('fonts').textContent="+js(fonts()+"\n"+styles)+";root.dataset.ready='';\n"
    controller += "const batchLessons="+js({**BATCH, **EXTENDED})+";\n"
    controller += "\n".join((src/file).read_text() for file in modules) + "\n})();"
    fragment=fragment.replace("__APP__",pack(controller)).replace("/*BOOT*/",(src/"bootstrap.js").read_text())
    notices="\n\n".join(f.name+"\n"+f.read_text() for f in sorted((BASE/"licenses").glob("*.txt")))
    fragment+='\n<script type="text/plain" data-atlas-licenses data-encoding="gzip-base85">'+pack(notices)+'</script>\n'
    page='<!doctype html>\n<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="theme-color" content="#f8f7f3"><title>LeetCode Hot 100 | Algorithm Atlas</title><style>html,body{margin:0;min-height:100%;background:#f8f7f3}body{min-width:0}</style></head><body>\n'+fragment+'</body></html>\n'
    icon = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
            '<rect width="32" height="32" rx="7" fill="#155d50"/>'
            '<path stroke="#f8f7f3" stroke-width="4" d="M9 23V13m7 10V7m7 16v-7"/></svg>')
    page = page.replace("</head>", f'<link rel="icon" href="data:image/svg+xml,{quote(icon)}"></head>', 1)
    if statements is not None:
        page = embed_statements(page, statements)
    destination = BASE / "dist" / "atlas-pages" / "index.html"
    write_site(page, destination, pack, js)
    print(f"Static site: {destination.parent}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=BASE / ".atlas-tools" / "python",
                        help="Directory for the checksum-verified Python runtimes.")
    parser.add_argument("--statements", type=Path, metavar="PATH",
                        help="Embed a local collection of English and Chinese statements.")
    args = parser.parse_args()
    build(args.cache, args.statements)
