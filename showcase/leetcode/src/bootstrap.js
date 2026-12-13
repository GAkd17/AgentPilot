(async () => {
  const root=document.getElementById("algorithm-atlas"),bundle=root.querySelector("[data-app]");
  async function unpack(text){
    if(text.includes(":"))return (await Promise.all(text.split(":").map(unpack))).join("\n");
    const digits="0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz!#$%&()*+-;.=/?@^_\u0060{|}~";
    const encoded=text.trim(),bytes=new Uint8Array(Math.floor(encoded.length*4/5));
    let offset=0;
    for(let i=0;i<encoded.length;i+=5){
      const size=Math.min(5,encoded.length-i);
      let value=0;
      for(let k=0;k<5;k++)value=value*85+(k<size?digits.indexOf(encoded[i+k]):84);
      for(let k=0;k<size-1;k++)bytes[offset++]=Math.floor(value/256**(3-k))&255;
    }
    return new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"))).text();
  }
  try{
    bundle.unpack=unpack;
    const script=document.createElement("script");
    script.textContent=await unpack(bundle.textContent);
    root.append(script);script.remove();
  }catch(error){
    const status=root.querySelector("[data-verdict]");
    status.dataset.status="error";status.textContent="Unable to open the debugger. "+error.message;
  }
})();
