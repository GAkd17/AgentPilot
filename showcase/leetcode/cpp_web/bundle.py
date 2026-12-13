"""Prepare a standalone, subdirectory-safe static site with a lazy C++ compiler."""
import ast
import gzip
import hashlib
import subprocess
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from cpp_debug.contracts import SPECS
from cpp_debug.examples import PROGRAMS


BASE = Path(__file__).resolve().parent
DEBUG = BASE.parent / "cpp_debug"
CACHE = BASE.parent / ".atlas-tools" / "web"
PACKAGES = BASE / "node_modules"


def shared_module(name, exclude=()):
    """Collect definitions for the single Python scope inside the Brython worker."""
    text = (DEBUG / (name + ".py")).read_text()
    lines = text.splitlines(keepends=True)
    return "\n".join(
        "".join(lines[node.lineno - 1:node.end_lineno])
        for node in ast.parse(text).body
        if isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.Assign))
        and getattr(node, "name", None) not in exclude
        and (not isinstance(node, ast.Assign) or isinstance(node.targets[0], ast.Name)
             and node.targets[0].id not in exclude)
    )


def bridge():
    specs = {n: (s.method, s.params, s.result, s.names) for n, s in SPECS.items()}
    return "\n".join([
        shared_module("contracts", {"SPECS", "Spec", "spec", "argtype", "BASIC", "RETURNS"}),
        """class BrowserSpec:
    def __init__(self, number, data):
        self.number = number
        self.method, self.params, self.result, self.names = data
""",
        "SPECS = {k: BrowserSpec(k, v) for k, v in " + repr(specs) + ".items()}",
        shared_module("instrument"),
        shared_module("driver"),
        shared_module("runner"),
        (BASE / "bridge.py").read_text(),
    ])


def write_site(page, destination, pack, js):
    CACHE.mkdir(exist_ok=True, parents=True)
    if not (PACKAGES / "browsercc").exists():
        subprocess.run(["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=BASE, check=True)
    subprocess.run(["node", "prepare.mjs"], cwd=BASE, check=True)
    assets = destination.parent / "cpp"
    assets.mkdir(exist_ok=True, parents=True)
    manifest = {}
    compiler = PACKAGES / "browsercc" / "dist"
    for key, path in {
        "clang": compiler / "clang.wasm",
        "lld": compiler / "lld.wasm",
        "sysroot": compiler / "sysroot.tar",
        "pch": CACHE / (CACHE / "pch-name").read_text(),
        "parser": PACKAGES / "web-tree-sitter" / "tree-sitter.wasm",
        "grammar": PACKAGES / "tree-sitter-cpp" / "tree-sitter-cpp.wasm",
    }.items():
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        name = key + "-" + digest[:12] + ".bin"
        path = assets / name
        if not path.exists():
            path.write_bytes(gzip.compress(raw, compresslevel=6, mtime=0))
        manifest[key] = {"file": "cpp/" + name, "bytes": path.stat().st_size}
    worker = ("const cppBridge=" + js(bridge()) + ", atlasHeader=" +
              js((DEBUG / "trace.hpp").read_text()) + ";\n" + (CACHE / "worker.js").read_text())
    config = js(dict(programs=PROGRAMS, compiler="Clang 20 / C++23 (WebAssembly)", wasm=manifest))
    page = page.replace("data-cpp>{}</script>", "data-cpp>" + config + "</script>", 1)
    licenses = ["browsercc/LICENSE", "@bjorn3/browser_wasi_shim/LICENSE-MIT",
                "web-tree-sitter/LICENSE", "tree-sitter-cpp/LICENSE"]
    notices = "\n\n".join(name + "\n" + (PACKAGES / name).read_text() for name in licenses)
    for path in sorted((BASE / "notices").glob("*.txt")):
        notices += "\n\n" + path.stem + "\n" + path.read_text()
    (assets / "NOTICE.txt").write_text(notices)
    page = page.replace("</main>", '<script type="text/plain" data-wasm>' + pack(worker) + '</script>\n</main>', 1)
    destination.write_text(page, encoding="utf-8")
    site = destination.parent
    (site / ".nojekyll").write_bytes(b"")
    # Only include assets named by this build, even if the directory also
    # holds older content-addressed files from previous compiler versions.
    archive = site.with_suffix(".zip")
    with ZipFile(archive, "w") as release:
        for name in ("index.html", ".nojekyll", "cpp/NOTICE.txt"):
            release.write(site / name, name, compress_type=ZIP_DEFLATED)
        for item in manifest.values():
            release.write(site / item["file"], item["file"])
    print(f"GitHub Pages archive: {archive} ({archive.stat().st_size:,} bytes)")
