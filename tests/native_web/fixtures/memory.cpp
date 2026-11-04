#include "allocator.hpp"
void* operator new(size_t n,godot::DefaultAllocator){return godot_alloc(n,false);}
void* operator new(size_t n,godot::DefaultAllocator,void*(*fn)(size_t)){return fn(n);}
