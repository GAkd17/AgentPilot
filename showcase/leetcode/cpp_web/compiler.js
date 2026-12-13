// A fresh compiler and linker filesystem for each translation unit.
// Both the build-time PCH and browser codegen use the same pinned Clang.
import {Clang, LLD, tarContents} from "browsercc";

const cc1 = [
  "-cc1", "-triple", "wasm32-unknown-wasi", "-disable-free", "-discard-value-names",
  "-fvisibility=hidden", "-resource-dir", "/lib/clang/20",
  ...["/include/c++/v1", "/lib/clang/20/include", "/include/wasm32-wasi", "/include"]
    .flatMap(path=>["-internal-isystem",path]),
  "-O0", "-std=c++23", "-ferror-limit", "3", "-fgnuc-version=4.2.1",
  "-D_LIBCPP_HARDENING_MODE=_LIBCPP_HARDENING_MODE_EXTENSIVE",
  "-Wno-unqualified-std-cast-call", "-Wno-unknown-pragmas",
];
const link = ["-m","wasm32","-L/lib/wasm32-wasi","/lib/wasm32-wasi/crt1-command.o",
  "solution.o","--max-memory=134217728","-z","stack-size=4194304","--strip-all",
  "-lc++","-lc++abi","-lc","/lib/clang/20/lib/wasm32-unknown-wasi/libclang_rt.builtins.a",
  "-o","result.wasm"];

export function files(tar) {
  return Array.from(tarContents(tar)).filter(({name})=>!name.endsWith("/"));
}

async function invoke(tool, module, sysroot, sources, args, destination) {
  let error="";
  const compiler=await tool({
    thisProgram:tool===Clang?"clang++":"wasm-ld",
    printErr(line){if(error.length<16000)error+=line+"\n";},
    instantiateWasm(imports, ready) {
      const instance=new WebAssembly.Instance(module,imports);
      ready(instance,module);
      return instance.exports;
    }
  });
  const fs=compiler.FS;
  const dirs=new Set();
  for (const {name,content} of sysroot) {
    if (tool===LLD ? !name.endsWith(".a") && !name.endsWith(".o") : name.endsWith(".a") || name.endsWith(".o")) continue;
    const dir=name.slice(0,name.lastIndexOf("/"));
    if(!dirs.has(dir)){fs.mkdirTree(dir);dirs.add(dir);}
    fs.writeFile(name,content);
  }
  for(const [path,contents] of Object.entries(sources)) fs.writeFile(path,contents);
  const code=compiler.callMain([...args]);
  if(code!==0) throw new Error(error.trim()||"The WebAssembly compiler stopped.");
  return fs.readFile(destination);
}

export function precompile(clang,sysroot,header) {
  return invoke(Clang,clang,sysroot,{"atlas.hpp":header},[...cc1,
    "-emit-pch","-fno-pch-timestamp","-o","atlas.pch","-x","c++-header","atlas.hpp"],"atlas.pch");
}
export async function compile({clang,lld,sysroot,pch,header},source) {
  const object=await invoke(Clang,clang,sysroot,{"solution.cpp":source,"atlas.pch":pch,"atlas.hpp":header},
    [...cc1,"-include-pch","atlas.pch","-fno-validate-pch","-emit-obj",
     "-o","solution.o","-x","c++","solution.cpp"],"solution.o");
  return invoke(LLD,lld,sysroot,{"solution.o":object},link,"result.wasm");
}
