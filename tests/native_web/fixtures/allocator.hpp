#pragma once
using size_t=__SIZE_TYPE__;
extern "C" void* godot_alloc(size_t,bool);
namespace godot {struct DefaultAllocator {static inline void* alloc(size_t n){return godot_alloc(n,false);}};}
void* operator new(size_t,godot::DefaultAllocator);
void* operator new(size_t,godot::DefaultAllocator,void*(*)(size_t));
struct ListData {void* first=nullptr;void* last=nullptr;unsigned count=0;};
