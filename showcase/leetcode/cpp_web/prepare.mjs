// Build a matching precompiled header on the build machine with the exact
// wasm32 compiler and library headers that the user's browser will load.
import {readFileSync as read, writeFileSync as write, existsSync} from "node:fs";
import {createHash} from "node:crypto";
import {build} from "esbuild";
import {files,precompile} from "./compiler.js";

const root="node_modules/browsercc/dist/";
const clang=read(root+"clang.wasm"), sysroot=read(root+"sysroot.tar");
const header=read("../cpp_debug/trace.hpp","utf8");
const key=createHash("sha256").update(clang).update(sysroot).update(header)
  .update(read("compiler.js")).digest("hex");
const cache="../.atlas-tools/web/";
if (!existsSync(cache+key+".pch")) {
  write(cache+key+".pch",await precompile(await WebAssembly.compile(clang),files(sysroot),header));
}
write(cache+"pch-name",key+".pch");
await build({
  entryPoints:["worker.js"], outfile:cache+"worker.js", bundle:true, format:"iife",
  platform:"browser", target:"es2022", minify:true,
  define:{"import.meta.url":"self.location.href"},
  external:["node:fs","node:module","node:fs/promises","module","fs","fs/promises","path"]
});
