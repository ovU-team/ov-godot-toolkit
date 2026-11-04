extends SceneTree

const Reference = preload("res://tests/native_content/reference_json_line_journal.gd")

var checks: int = 0
var failures: int = 0
var fixture_counter: int = 0

func _initialize() -> void:
	_run.call_deferred()

func _check(condition: bool, description: String) -> void:
	checks += 1
	if not condition:
		failures += 1
		print("[FAIL] " + description)
	else:
		print("[PASS] " + description)

func _finish() -> void:
	print("CHECKS: " + str(checks) + ", FAILURES: " + str(failures))
	if failures > 0:
		quit(1)
	else:
		print("NATIVE_JSON_LINE_JOURNAL_OK")
		quit(0)

func _make_temp_path(prefix: String) -> String:
	fixture_counter += 1
	var base_dir := OS.get_cache_dir().path_join("ov_journal_tests")
	DirAccess.make_dir_recursive_absolute(base_dir)
	return base_dir.path_join(prefix + "_" + str(Time.get_ticks_usec()) + "_" + str(fixture_counter) + ".jsonl")

func _cleanup_path(path: String) -> void:
	if FileAccess.file_exists(path):
		DirAccess.remove_absolute(path)

func _write_file(path: String, content: String) -> void:
	var handle := FileAccess.open(path, FileAccess.WRITE)
	if handle != null:
		handle.store_string(content)
		handle.close()

func _run() -> void:
	var manager: Object = Engine.get_singleton("GDExtensionManager")
	var load_result: int = manager.call("load_extension", "res://addons/ov_toolkit/ov_toolkit.gdextension")
	_check(load_result == 0 or load_result == 2, "extension_loaded")
	if not ClassDB.class_exists("OVJsonLineJournal"):
		_check(false, "native_class_registered")
		_finish()
		return
	_check(true, "native_class_registered")

	_test_append_line_differential()
	_test_load_journal_differential()
	_test_events_window_differential()

	_finish()

func _test_append_line_differential() -> void:

	# 1. Empty path handling
	var empty_path_ref: bool = Reference.append_line("", {"seq": 1})
	var empty_path_native: bool = OVJsonLineJournal.append_line("", {"seq": 1})
	_check(empty_path_ref == false and empty_path_native == false, "append_empty_path_returns_false")

	# 2. Append to non-existent file creates file and writes line
	var path_ref: String = _make_temp_path("append_create_ref")
	var path_nat: String = _make_temp_path("append_create_nat")
	var event1: Dictionary = {"seq": 1, "action": "place", "world_id": "Hub2012"}
	var ok_ref1: bool = Reference.append_line(path_ref, event1)
	var ok_nat1: bool = OVJsonLineJournal.append_line(path_nat, event1)
	_check(ok_ref1 == true and ok_nat1 == true, "append_creates_file_succeeds")
	_check(FileAccess.get_file_as_string(path_ref) == FileAccess.get_file_as_string(path_nat), "append_creates_file_content_identical")

	# 3. Append to existing file appends second line
	var event2: Dictionary = {"seq": 2, "action": "remove", "world_id": "Hub2012"}
	var ok_ref2: bool = Reference.append_line(path_ref, event2)
	var ok_nat2: bool = OVJsonLineJournal.append_line(path_nat, event2)
	_check(ok_ref2 == true and ok_nat2 == true, "append_second_line_succeeds")
	_check(FileAccess.get_file_as_string(path_ref) == FileAccess.get_file_as_string(path_nat), "append_second_line_content_identical")

	_cleanup_path(path_ref)
	_cleanup_path(path_nat)

func _test_load_journal_differential() -> void:
	# 1. Missing file returns ""
	var missing_path: String = _make_temp_path("missing_file")
	var cb_noop: Callable = func(_e: Dictionary) -> void: pass
	var res_ref_missing: String = Reference.load_journal(missing_path, cb_noop)
	var res_nat_missing: String = OVJsonLineJournal.load_journal(missing_path, cb_noop)
	_check(res_ref_missing == "" and res_nat_missing == "", "load_missing_file_returns_empty_string")

	# 2. Valid multi-line JSONL
	var valid_path: String = _make_temp_path("valid_journal")
	var valid_content: String = '{"seq": 1, "action": "place"}\n\n  {"seq": 2, "action": "remove"}  \n[{"seq": 3}, {"seq": 4}]\n'
	_write_file(valid_path, valid_content)

	var events_ref: Array[Dictionary] = []
	var events_nat: Array[Dictionary] = []
	var cb_ref: Callable = func(e: Dictionary) -> void: events_ref.append(e)
	var cb_nat: Callable = func(e: Dictionary) -> void: events_nat.append(e)

	var res_ref_valid: String = Reference.load_journal(valid_path, cb_ref)
	var res_nat_valid: String = OVJsonLineJournal.load_journal(valid_path, cb_nat)
	_check(res_ref_valid == "" and res_nat_valid == "", "load_valid_journal_returns_empty_string")
	_check(events_ref == events_nat and events_ref.size() == 4, "load_valid_journal_collects_identical_events")

	_cleanup_path(valid_path)

	# 2a. CRLF and whitespace-only lines interleaved with objects and arrays of objects
	var crlf_path: String = _make_temp_path("crlf_journal")
	var crlf_content: String = "{\"seq\": 10, \"action\": \"place\"}\r\n   \r\n\t  \r\n{\"seq\": 11, \"action\": \"remove\"}\r\n[{\"seq\": 12}, {\"seq\": 13}]\r\n\r\n"
	_write_file(crlf_path, crlf_content)
	var events_crlf_ref: Array[Dictionary] = []
	var events_crlf_nat: Array[Dictionary] = []
	var cb_crlf_ref: Callable = func(e: Dictionary) -> void: events_crlf_ref.append(e)
	var cb_crlf_nat: Callable = func(e: Dictionary) -> void: events_crlf_nat.append(e)
	var res_ref_crlf: String = Reference.load_journal(crlf_path, cb_crlf_ref)
	var res_nat_crlf: String = OVJsonLineJournal.load_journal(crlf_path, cb_crlf_nat)
	_check(res_ref_crlf == "" and res_nat_crlf == "", "load_crlf_journal_returns_empty_string")
	_check(events_crlf_ref == events_crlf_nat and events_crlf_nat.size() == 4, "load_crlf_journal_events_match")
	_cleanup_path(crlf_path)

	# 3. Corrupt JSON line
	var corrupt_syntax_path: String = _make_temp_path("corrupt_syntax")
	_write_file(corrupt_syntax_path, '{"seq": 1}\nnot valid json\n')
	var res_ref_cs: String = Reference.load_journal(corrupt_syntax_path, cb_noop)
	var res_nat_cs: String = OVJsonLineJournal.load_journal(corrupt_syntax_path, cb_noop)
	_check(res_ref_cs == "overlay_journal_corrupt" and res_nat_cs == "overlay_journal_corrupt", "load_corrupt_syntax_returns_corrupt")
	_cleanup_path(corrupt_syntax_path)

	# 4. Parsed data not Dictionary or Array (e.g. number or string line)
	var scalar_path: String = _make_temp_path("scalar_json")
	_write_file(scalar_path, '12345\n')
	var res_ref_sc: String = Reference.load_journal(scalar_path, cb_noop)
	var res_nat_sc: String = OVJsonLineJournal.load_journal(scalar_path, cb_noop)
	_check(res_ref_sc == "overlay_journal_corrupt" and res_nat_sc == "overlay_journal_corrupt", "load_scalar_json_returns_corrupt")
	_cleanup_path(scalar_path)

	# 5. Array containing non-Dictionary item
	var bad_array_path: String = _make_temp_path("bad_array")
	_write_file(bad_array_path, '[{"seq": 1}, "not-a-dict"]\n')
	var res_ref_ba: String = Reference.load_journal(bad_array_path, cb_noop)
	var res_nat_ba: String = OVJsonLineJournal.load_journal(bad_array_path, cb_noop)
	_check(res_ref_ba == "overlay_journal_corrupt" and res_nat_ba == "overlay_journal_corrupt", "load_bad_array_item_returns_corrupt")
	_cleanup_path(bad_array_path)

	# 6. Callback rejection preserves earlier side effects
	var reject_path: String = _make_temp_path("reject_journal")
	_write_file(reject_path, '{"seq": 1}\n{"seq": 2}\n{"seq": 3}\n')
	var applied_ref: Array[int] = []
	var applied_nat: Array[int] = []
	var cb_reject_ref: Callable = func(e: Dictionary) -> bool:
		var s: int = int(e.get("seq", 0))
		applied_ref.append(s)
		return s < 2
	var cb_reject_nat: Callable = func(e: Dictionary) -> bool:
		var s: int = int(e.get("seq", 0))
		applied_nat.append(s)
		return s < 2

	var res_ref_rej: String = Reference.load_journal(reject_path, cb_reject_ref)
	var res_nat_rej: String = OVJsonLineJournal.load_journal(reject_path, cb_reject_nat)
	_check(res_ref_rej == "overlay_journal_corrupt" and res_nat_rej == "overlay_journal_corrupt", "callback_false_returns_corrupt")
	_check(applied_ref == applied_nat and applied_nat == [1, 2], "callback_rejection_preserves_earlier_side_effects")
	_cleanup_path(reject_path)

	# 7. Callback string error rejection
	var str_err_path: String = _make_temp_path("str_err_journal")
	_write_file(str_err_path, '{"seq": 10}\n{"seq": 20}\n')
	var cb_str_ref: Callable = func(e: Dictionary) -> String:
		return "failed" if int(e.get("seq", 0)) == 20 else ""
	var cb_str_nat: Callable = func(e: Dictionary) -> String:
		return "failed" if int(e.get("seq", 0)) == 20 else ""
	var res_ref_str: String = Reference.load_journal(str_err_path, cb_str_ref)
	var res_nat_str: String = OVJsonLineJournal.load_journal(str_err_path, cb_str_nat)
	_check(res_ref_str == "overlay_journal_corrupt" and res_nat_str == "overlay_journal_corrupt", "callback_error_string_returns_corrupt")
	_cleanup_path(str_err_path)

func _test_events_window_differential() -> void:
	var raw_events: Array = [
		{"seq": 1, "action": "place", "world_id": "Hub2012"},
		"not-a-dict-skipped",
		{"seq": 2, "action": "place", "world_id": "Hub2012"},
		{"seq": 3, "action": "remove", "world_id": "Hub2012"},
		{"seq": 4, "action": "place", "world_id": "Hub2012"},
		{"seq": 5, "action": "remove", "world_id": "Hub2012"}
	]

	# 1. Full window within budget
	var win_ref_all: Dictionary = Reference.events_window(raw_events, 0, 10000, 5)
	var win_nat_all: Dictionary = OVJsonLineJournal.events_window(raw_events, 0, 10000, 5)
	_check(win_ref_all == win_nat_all, "window_all_events_match")
	_check(win_nat_all["complete"] == true and win_nat_all["events"].size() == 5, "window_all_complete")

	# 2. Window after_seq filter
	var win_ref_after: Dictionary = Reference.events_window(raw_events, 2, 10000, 5)
	var win_nat_after: Dictionary = OVJsonLineJournal.events_window(raw_events, 2, 10000, 5)
	_check(win_ref_after == win_nat_after, "window_after_seq_match")
	_check(win_nat_after["events"].size() == 3 and win_nat_after["through_seq"] == 5, "window_after_seq_counts")

	# 3. Small byte budget - must always include at least the first event!
	var win_ref_tiny: Dictionary = Reference.events_window(raw_events, 0, 1, 5)
	var win_nat_tiny: Dictionary = OVJsonLineJournal.events_window(raw_events, 0, 1, 5)
	_check(win_ref_tiny == win_nat_tiny, "window_tiny_budget_match")
	_check(win_nat_tiny["events"].size() == 1 and win_nat_tiny["complete"] == false, "window_tiny_budget_includes_first_event_incomplete")

	# 4. Intermediate byte budget
	# Calculate size of 2 events
	var ev1_size: int = JSON.stringify(raw_events[0]).to_utf8_buffer().size() + 1
	var ev2_size: int = JSON.stringify(raw_events[2]).to_utf8_buffer().size() + 1
	var budget_two: int = ev1_size + ev2_size
	var win_ref_two: Dictionary = Reference.events_window(raw_events, 0, budget_two, 5)
	var win_nat_two: Dictionary = OVJsonLineJournal.events_window(raw_events, 0, budget_two, 5)
	_check(win_ref_two == win_nat_two, "window_exact_budget_two_events_match")
	_check(win_nat_two["events"].size() == 2 and win_nat_two["complete"] == false, "window_exact_budget_incomplete")

	# 5. Empty raw events or no events matching after_seq
	var win_ref_none: Dictionary = Reference.events_window(raw_events, 10, 1000, 5)
	var win_nat_none: Dictionary = OVJsonLineJournal.events_window(raw_events, 10, 1000, 5)
	_check(win_ref_none == win_nat_none, "window_no_events_matching_match")
	_check(win_nat_none["events"].is_empty() and win_nat_none["complete"] == true and win_nat_none["through_seq"] == 10, "window_none_through_seq_preserved")

	# 6. First event after after_seq exceeds byte_budget:
	# 6a. Followed by another event -> complete == false
	var win_ref_first_exceeds_multi: Dictionary = Reference.events_window(raw_events, 0, 1, 5)
	var win_nat_first_exceeds_multi: Dictionary = OVJsonLineJournal.events_window(raw_events, 0, 1, 5)
	_check(win_ref_first_exceeds_multi == win_nat_first_exceeds_multi, "first_exceeds_budget_multi_matches")
	_check(win_nat_first_exceeds_multi["events"].size() == 1 and win_nat_first_exceeds_multi["complete"] == false, "first_exceeds_budget_multi_incomplete")

	# 6b. Single event (last event) -> complete == true
	var single_event_array: Array = [{"seq": 5, "action": "remove", "world_id": "Hub2012"}]
	var win_ref_first_exceeds_last: Dictionary = Reference.events_window(single_event_array, 0, 1, 5)
	var win_nat_first_exceeds_last: Dictionary = OVJsonLineJournal.events_window(single_event_array, 0, 1, 5)
	_check(win_ref_first_exceeds_last == win_nat_first_exceeds_last, "first_exceeds_budget_last_matches")
	_check(win_nat_first_exceeds_last["events"].size() == 1 and win_nat_first_exceeds_last["complete"] == true, "first_exceeds_budget_last_complete")
