extends RefCounted
## Test reference extracted from auth_store.gd SHA-256 2be3150810275360ec3ddf423e0aa1f9d4703435cd6c72dffa8c47816e6ddab0

static func pbkdf2_sha256(password: PackedByteArray, salt: PackedByteArray, iterations: int, output_bytes: int) -> PackedByteArray:
	var result: PackedByteArray = PackedByteArray()
	var block_index: int = 1
	var crypto: Crypto = Crypto.new()
	while result.size() < output_bytes:
		var suffix: PackedByteArray = PackedByteArray([0, 0, 0, block_index & 255])
		var u: PackedByteArray = crypto.hmac_digest(HashingContext.HASH_SHA256, password, salt + suffix)
		var accumulator: PackedByteArray = u.duplicate()
		for _round in range(1, iterations):
			u = crypto.hmac_digest(HashingContext.HASH_SHA256, password, u)
			for i in range(accumulator.size()):
				accumulator[i] = accumulator[i] ^ u[i]
		result.append_array(accumulator)
		block_index += 1
	return result.slice(0, output_bytes)
