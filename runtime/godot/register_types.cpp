#include "register_types.h"
#include <godot_cpp/godot.hpp>

#include "register_controls.hpp"
#include "register_core.hpp"
#include "register_network.hpp"
#include "register_content.hpp"
#include "register_motion.hpp"
#include "register_rendering.hpp"

void initialize_ov_toolkit(godot::ModuleInitializationLevel level) {
    if (level != godot::MODULE_INITIALIZATION_LEVEL_SCENE) return;
    register_controls();
    register_core();
    register_network();
    register_content();
    register_motion();
    register_rendering();
}

void uninitialize_ov_toolkit(godot::ModuleInitializationLevel) {}

extern "C" GDExtensionBool GDE_EXPORT ov_toolkit_library_init(
    GDExtensionInterfaceGetProcAddress get_proc_address,
    GDExtensionClassLibraryPtr library,
    GDExtensionInitialization *initialization) {
    godot::GDExtensionBinding::InitObject init(get_proc_address, library, initialization);
    init.register_initializer(initialize_ov_toolkit);
    init.register_terminator(uninitialize_ov_toolkit);
    init.set_minimum_library_initialization_level(godot::MODULE_INITIALIZATION_LEVEL_SCENE);
    return init.init();
}
