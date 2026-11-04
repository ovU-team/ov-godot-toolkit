#include "register_controls.hpp"

#include "checkbox.hpp"
#include "console_command_parser.hpp"
#include "commands.hpp"
#include "ml_text.hpp"
#include "numeric_edit.hpp"
#include "runtime.hpp"
#include "scroll.hpp"
#include "scrollbar.hpp"
#include "slider.hpp"
#include "tabs.hpp"
#include "text_list.hpp"
#include "window_frame.hpp"
#include <godot_cpp/core/class_db.hpp>

void register_controls() {
  using namespace godot;
  ClassDB::register_class<OVGuiCheckbox>();
  ClassDB::register_class<OVGuiNumericEdit>();
  ClassDB::register_class<OVGuiCommands>();
  ClassDB::register_class<OVGuiSlider>();
  ClassDB::register_class<OVGuiWindowFrame>();
  ClassDB::register_class<OVGuiScrollbar>();
  ClassDB::register_class<OVGuiScroll>();
  ClassDB::register_class<OVGuiTabs>();
  ClassDB::register_class<OVGuiTextList>();
  ClassDB::register_class<OVGuiMLText>();
  ClassDB::register_class<OVGuiRuntime>();
  ClassDB::register_class<OVConsoleCommandParser>();
}
