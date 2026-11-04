extends RefCounted

## Test-only byte-feed reference for the former main-loop framed read contract.
## Each header or payload read consumes one budget step; admission is synchronous.
var incoming: PackedByteArray = PackedByteArray()
var length: int = 0
var max_bytes: int = 65536
var closed: bool = false
var failure: String = ""

func feed(bytes: PackedByteArray, admit: Callable) -> Array[Dictionary]:
	var emitted: Array[Dictionary] = []
	if closed:
		return emitted
	incoming.append_array(bytes)
	for _step in range(64):
		var needed: int = 4 if length == 0 else length
		if incoming.size() < needed:
			break
		var chunk: PackedByteArray = incoming.slice(0, needed)
		incoming = incoming.slice(needed)
		if length == 0:
			length = (chunk[0] << 24) | (chunk[1] << 16) | (chunk[2] << 8) | chunk[3]
			if length < 1 or length > max_bytes:
				closed = true
				failure = "frame_length"
				incoming.clear()
				return []
			continue
		length = 0
		var decision: Variant = admit.call(chunk)
		if not decision is Dictionary or not decision.get("ok", false):
			closed = true
			failure = str(decision.get("error", "invalid_frame")) if decision is Dictionary else "invalid_admission"
			incoming.clear()
			return []
		if decision.get("emit", false):
			if not decision.get("frame") is Dictionary:
				closed = true
				failure = "invalid_admission"
				incoming.clear()
				return []
			emitted.append(decision["frame"])
	return emitted

static func encode(payload: PackedByteArray) -> PackedByteArray:
	var size: int = payload.size()
	var bytes: PackedByteArray = PackedByteArray([(size >> 24) & 255, (size >> 16) & 255, (size >> 8) & 255, size & 255])
	bytes.append_array(payload)
	return bytes
