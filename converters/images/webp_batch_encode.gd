extends SceneTree
## Headless batch encoder converting 8-bit raster images to lossless WebP via
## Godot 4.7 Image.save_webp(..., false). Rejects HDR/float/compressed formats
## and dimensions outside WebP's 1..16383 contract.

const WEBP_MAX_DIMENSION: int = 16383

func _initialize() -> void:
	call_deferred("_run")

func _run() -> void:
	var args: PackedStringArray = OS.get_cmdline_user_args()
	if args.size() != 1:
		push_error("expected <jobs-json-path>")
		quit(2)
		return
	var jobs_file: FileAccess = FileAccess.open(args[0], FileAccess.READ)
	if jobs_file == null:
		push_error("unable to read jobs file: " + args[0])
		quit(2)
		return
	var parsed: Variant = JSON.parse_string(jobs_file.get_as_text())
	if not (parsed is Array):
		push_error("jobs payload must be a JSON array")
		quit(2)
		return
	var jobs: Array = parsed as Array
	for raw_job: Variant in jobs:
		if not (raw_job is Dictionary):
			push_error("invalid job record")
			quit(2)
			return
		var job: Dictionary = raw_job as Dictionary
		var src: String = str(job.get("src", ""))
		var dst: String = str(job.get("dst", ""))
		if src.is_empty() or dst.is_empty():
			push_error("job missing src or dst")
			quit(2)
			return
		var image: Image = Image.new()
		var load_err: Error = image.load(src)
		if load_err != OK or image.is_empty():
			push_error("image load failed (%s): %s" % [error_string(load_err), src])
			quit(1)
			return
		var width: int = image.get_width()
		var height: int = image.get_height()
		if width <= 0 or height <= 0 or width > WEBP_MAX_DIMENSION or height > WEBP_MAX_DIMENSION:
			push_error("oversized_webp_dimensions %dx%d: %s" % [width, height, src])
			quit(3)
			return
		var fmt: Image.Format = image.get_format()
		if int(fmt) < 0 or int(fmt) >= int(Image.FORMAT_RF):
			push_error("unsupported_hdr_or_float_precision format=%d: %s" % [int(fmt), src])
			quit(4)
			return
		if not bool(job.get("verify_only", false)):
			var save_err: Error = image.save_webp(dst, false)
			if save_err != OK:
				push_error("save_webp lossless failed (%s): %s" % [error_string(save_err), dst])
				quit(1)
				return
		var decoded: Image = Image.new()
		if decoded.load(dst) != OK:
			push_error("WebP read-back failed: " + dst)
			quit(1)
			return
		image.convert(Image.FORMAT_RGBA8)
		decoded.convert(Image.FORMAT_RGBA8)
		if image.get_size() != decoded.get_size() or image.get_data() != decoded.get_data():
			push_error("alpha_or_pixel_corruption: " + src)
			quit(1)
			return
	print("WEBP_BATCH_OK count=%d" % jobs.size())
	quit(0)
