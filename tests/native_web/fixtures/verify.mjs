import fs from 'node:fs';
import assert from 'node:assert/strict';
const dir=process.argv[2] + '/';
const table=new WebAssembly.Table({element:'anyfunc',initial:32});
const memory=new WebAssembly.Memory({initial:4});
const asm=await WebAssembly.instantiate(fs.readFileSync(dir+'hidden-entry-first.wasm'),{env:{memory,__indirect_function_table:table,__table_base:new WebAssembly.Global({value:'i32'},1),godot_alloc:n=>4096},'GOT.func':{_ZN5godot16DefaultAllocator5allocEm:new WebAssembly.Global({value:'i32',mutable:true},10)}});
table.set(10,asm.instance.exports._ZN5godot16DefaultAllocator5allocEm);
let hidden;
try {hidden={result:asm.instance.exports.entry()}} catch(e) {hidden={error:String(e)}}
const visible=await WebAssembly.instantiate(fs.readFileSync(dir+'visible-entry-first.wasm'),{env:{memory,__indirect_function_table:table,__table_base:new WebAssembly.Global({value:'i32'},1),godot_alloc:n=>4096},'GOT.func':{_ZN5godot16DefaultAllocator5allocEm:new WebAssembly.Global({value:'i32',mutable:true},10)}});
table.set(10,visible.instance.exports._ZN5godot16DefaultAllocator5allocEm);
const result={hidden,visible:{result:visible.instance.exports.entry()},hiddenTemplate:{result:asm.instance.exports.alloc_from_template(4)}};
assert.match(result.hidden.error,/function signature mismatch/);
assert.equal(result.visible.result,4096);
assert.equal(result.hiddenTemplate.result,4096);
console.log(JSON.stringify(result,null,2));
