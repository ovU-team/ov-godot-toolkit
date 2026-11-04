extends SceneTree

const RuntimeExtension: GDExtension = preload("res://addons/ov_toolkit/ov_toolkit.gdextension")

var failures: Array[String] = []

func _initialize() -> void:
    call_deferred("_run")

func _run() -> void:
    _check_class("OVGuiCheckbox", "CheckBox")
    _check_class("OVGuiNumericEdit", "LineEdit")
    _check_class("OVGuiCommands", "Node")
    _check_class("OVGuiSlider", "HSlider")
    _check_class("OVGuiWindowFrame", "Control")
    _check_class("OVGuiScrollbar", "Range")
    _check_class("OVGuiScroll", "Control")
    _check_class("OVGuiTabs", "Control")
    _check_class("OVGuiTextList", "Control")
    _check_class("OVGuiMLText", "Control")
    _check_class("OVGuiRuntime", "Node")
    _check_commands()
    await _check_numeric_edit()
    _check_properties()
    _check_layout_controls()
    await _check_rich_text()
    _check_runtime()
    if failures.is_empty():
        print("NATIVE_CONTROLS_OK")
        quit(0)
        return
    for failure: String in failures:
        push_error(failure)
    quit(1)

func _check_class(native_name: String, expected_parent: String) -> void:
    if not ClassDB.class_exists(native_name):
        failures.append("missing native class: " + native_name)
        return
    if not ClassDB.is_parent_class(native_name, expected_parent):
        failures.append(native_name + " must inherit " + expected_parent)

func _check_commands() -> void:
    var commands: Object = ClassDB.instantiate("OVGuiCommands")
    if commands.invoke("missing"):
        failures.append("missing command unexpectedly invoked")
    if commands.has_handler(""):
        failures.append("empty command unexpectedly registered")
    var receiver := RefCounted.new()
    receiver.set_meta("count", 0)
    var handler := func() -> void: receiver.set_meta("count", int(receiver.get_meta("count")) + 1)
    var registrations: Array[String] = []
    commands.handler_registered.connect(func(key: String) -> void: registrations.append(key))
    commands.register_handler("increment", handler)
    if not commands.has_handler("increment") or not commands.invoke("increment"):
        failures.append("registered command did not invoke")
    if int(receiver.get_meta("count")) != 1:
        failures.append("command handler did not run exactly once")
    if registrations != ["increment"]:
        failures.append("handler_registered did not emit the registered key")
    commands.free()

func _check_numeric_edit() -> void:
    var edit: Object = ClassDB.instantiate("OVGuiNumericEdit")
    root.add_child(edit)
    edit.text = "12a3"
    edit.caret_column = 3
    edit.emit_signal("text_changed", edit.text)
    await process_frame
    if edit.text != "123":
        failures.append("numeric edit did not filter non-ASCII digits")
    if edit.caret_column != 2:
        failures.append("numeric edit did not preserve the caret across filtered input")
    edit.text = ""
    edit.emit_signal("text_changed", edit.text)
    await process_frame
    if edit.text != "":
        failures.append("numeric edit rejected the empty editing state")
    edit.queue_free()
    await process_frame

func _check_properties() -> void:
    var slider: Object = ClassDB.instantiate("OVGuiSlider")
    var frame: Object = ClassDB.instantiate("OVGuiWindowFrame")
    for property_name: String in ["atlas_texture", "rectangles"]:
        if not _has_property(slider, property_name):
            failures.append("OVGuiSlider missing property: " + property_name)
    for property_name: String in ["atlas_texture", "rectangles", "fill_colors", "active_title", "inactive_title", "borders", "expected_rectangles", "active"]:
        if not _has_property(frame, property_name):
            failures.append("OVGuiWindowFrame missing property: " + property_name)
    if not _has_method(slider, "set_value"):
        failures.append("OVGuiSlider lost inherited Range methods")
    var checkbox: Object = ClassDB.instantiate("OVGuiCheckbox")
    var edit: Object = ClassDB.instantiate("OVGuiNumericEdit")
    if not _has_method(checkbox, "set_pressed"):
        failures.append("OVGuiCheckbox lost inherited BaseButton methods")
    if not _has_method(edit, "set_text"):
        failures.append("OVGuiNumericEdit lost inherited LineEdit methods")
    checkbox.free()
    edit.free()
    slider.free()
    frame.free()

func _check_layout_controls() -> void:
    var scroll: Control = ClassDB.instantiate("OVGuiScroll") as Control
    for property_name: String in ["atlas_texture", "rectangles", "vertical_roles", "horizontal_roles", "child_margin", "horizontal_mode", "vertical_mode", "left_scroll", "stick_bottom", "auto_bottom", "will_first_respond", "vertical_thickness", "horizontal_thickness", "scroll_vertical", "scroll_horizontal"]:
        if not _has_property(scroll, property_name):
            failures.append("OVGuiScroll missing property: " + property_name)
    var content := Control.new()
    content.position = Vector2(5, 7)
    content.size = Vector2(200, 300)
    scroll.size = Vector2(100, 100)
    root.add_child(scroll)
    scroll.add_child(content)
    await process_frame
    if not scroll.has_method("refresh_scroll") or not scroll.has_signal("client_rect_changed"):
        failures.append("OVGuiScroll is missing refresh or client rect contract")
    if not scroll.has_method("get_v_scroll_bar") or scroll.get_v_scroll_bar() == null:
        failures.append("OVGuiScroll did not create a vertical Range")
    if not scroll.has_meta("missing") and content.position != Vector2(5, 7):
        failures.append("OVGuiScroll moved content without a scroll offset")
    scroll.set_content_origin(content, Vector2(5, 7))
    scroll.scroll_vertical = 12
    await process_frame
    if content.position.y != -5:
        failures.append("OVGuiScroll did not apply vertical offset from saved origin")
    scroll.queue_free()

    var tabs: Control = ClassDB.instantiate("OVGuiTabs") as Control
    var first := Control.new()
    var second := Control.new()
    first.name = "First"
    second.name = "Second"
    root.add_child(tabs)
    tabs.add_child(first)
    tabs.add_child(second)
    tabs.refresh_tabs()
    var tab_changes: Array[int] = []
    tabs.tab_changed.connect(func(index: int) -> void: tab_changes.append(index))
    tabs.current_tab = 1
    if tabs.get_tab_count() != 2 or tabs.get_current_tab_control() != second:
        failures.append("OVGuiTabs did not maintain page selection")
    tabs.set_tab_title(1, "Other")
    if tabs.get_tab_title(1) != "Other" or tabs.get_tab_rect(1).size.x != 64:
        failures.append("OVGuiTabs title or default geometry mismatch")
    if tab_changes != [1]:
        failures.append("OVGuiTabs did not emit tab_changed after selection")
    tabs.queue_free()

    var list: Control = ClassDB.instantiate("OVGuiTextList") as Control
    root.add_child(list)
    var row: int = list.add_item("left\tright")
    list.select(row)
    if list.get_item_count() != 1 or list.get_item_text(row) != "left\tright" or list.get_selected_items() != PackedInt32Array([0]):
        failures.append("OVGuiTextList item contract mismatch")
    list.clear()
    if list.get_item_count() != 0 or not list.get_selected_items().is_empty():
        failures.append("OVGuiTextList clear did not reset items and selection")
    list.queue_free()

func _check_rich_text() -> void:
    var rich: Control = ClassDB.instantiate("OVGuiMLText") as Control
    var finished_count := [0]
    rich.finished.connect(func() -> void: finished_count[0] += 1)
    if not _has_property(rich, "paragraphs") or not rich.has_method("get_line_offsets"):
        failures.append("OVGuiMLText is missing its converted paragraph API")
    rich.paragraphs = [{"text": "Converted paragraph", "shadow_offset": [0, 0], "shadow_color": "#000000"}]
    root.add_child(rich)
    await process_frame
    if rich.get_child_count() != 1 or rich.get_content_height() < 0:
        failures.append("OVGuiMLText did not build its paragraph label")
    if finished_count[0] == 0:
        failures.append("OVGuiMLText did not emit finished after layout")
    rich.queue_free()

func _check_runtime() -> void:
    var scope := Control.new()
    scope.name = "RuntimeScope"
    root.add_child(scope)
    var label := Label.new()
    label.name = "Status"
    scope.add_child(label)
    var commands: Object = ClassDB.instantiate("OVGuiCommands")
    commands.name = "ConvertedGuiCommands"
    scope.add_child(commands)
    var runtime: Object = ClassDB.instantiate("OVGuiRuntime")
    scope.add_child(runtime)
    if not runtime.set_control_text("Status", "Updated") or label.text != "Updated":
        failures.append("OVGuiRuntime did not resolve and update a text control")
    if not runtime.set_control_visible("Status", false) or label.visible:
        failures.append("OVGuiRuntime did not set control visibility")
    if not runtime.attach_child("RuntimeScope", "Status") or label.get_parent() != scope:
        failures.append("OVGuiRuntime attach_child did not preserve the parent relation")
    if not runtime.show_control("Status") or not label.visible:
        failures.append("OVGuiRuntime show_control wrapper failed")
    scope.queue_free()
    await process_frame

func _has_property(object: Object, property_name: String) -> bool:
    for property: Dictionary in object.get_property_list():
        if String(property.name) == property_name:
            return true
    return false

func _has_method(object: Object, method_name: String) -> bool:
    return object.has_method(method_name)
