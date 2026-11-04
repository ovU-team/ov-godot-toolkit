#include "allocator.hpp"
ListData* create_data();
extern "C" __attribute__((visibility("default"))) ListData* entry(){return create_data();}
extern "C" __attribute__((visibility("default"))) void* alloc_from_template(unsigned n){return new(godot::DefaultAllocator{},godot::DefaultAllocator::alloc) unsigned(n);}
