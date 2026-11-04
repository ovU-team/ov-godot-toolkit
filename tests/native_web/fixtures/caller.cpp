#include "allocator.hpp"
ListData* create_data(){return new(godot::DefaultAllocator{},godot::DefaultAllocator::alloc) ListData;}
