extends SceneTree

## Protects: a native-v2 client puts `client_version` (when the product set one), `format_version` and `runtime_version` into
## the join and travel packets it really sends, and a client that never set a version sends the other two and no
## `client_version`, so an instance that requires one can tell it to update. The identity is not added to any other packet.
## Truth: the bytes an ENet/DTLS loopback server receives, decoded with the codec's wire format; the expected runtime
## version is the toolkit VERSION file the test reads itself and the expected format is hand-written (1).
## Run: through tools/native/run_fixture.py in a project that has the packaged addon, with OV_EXPECT_RUNTIME_VERSION set to
## the contents of VERSION.

const MARKER: String = "NATIVE_CLIENT_IDENTITY_WIRE_COMPLETE"
const PORT: int = 47931
var failures: Array[String] = []
var checks: int = 0

func _check(condition: bool, label: String) -> void:
	checks += 1
	if not condition:
		failures.append(label)

func _initialize() -> void:
	for name: String in ["OVNativeV2Transport"]:
		if not ClassDB.class_exists(name):
			failures.append(name + " is not registered")
			_finish()
			return
	var expected_runtime: String = OS.get_environment("OV_EXPECT_RUNTIME_VERSION")
	if expected_runtime.is_empty():
		print("SKIP: set OV_EXPECT_RUNTIME_VERSION to the toolkit VERSION")
		quit(0)
		return
	_run.call_deferred(expected_runtime)

func _run(expected_runtime: String) -> void:
	var crypto: Crypto = Crypto.new()
	var key: CryptoKey = crypto.generate_rsa(2048)
	var certificate: X509Certificate = crypto.generate_self_signed_certificate(key, "CN=localhost,O=ov,C=US")
	var server: ENetConnection = ENetConnection.new()
	_check(server.create_host_bound("127.0.0.1", PORT, 4, 3) == OK, "loopback host bound")
	_check(server.dtls_server_setup(TLSOptions.server(key, certificate)) == OK, "dtls server")

	var first: Array = await _session(server, certificate, "0.53.0", expected_runtime)
	await _session_finish(first)
	var anonymous: Array = await _session(server, certificate, "", expected_runtime)
	await _session_finish(anonymous)
	var too_long: RefCounted = ClassDB.instantiate("OVNativeV2Transport")
	_check(not too_long.set_client_version("1".repeat(65)), "a version over 64 characters is refused")
	_check(too_long.get_client_version() == "", "the refused version is not kept")
	_finish()

func _session_finish(_session_result: Array) -> void:
	await process_frame

## Drives one client through auth, join and travel against the loopback server; returns the join and travel bodies.
func _session(server: ENetConnection, certificate: X509Certificate, client_version: String, expected_runtime: String) -> Array:
	var client: RefCounted = ClassDB.instantiate("OVNativeV2Transport")
	if not client_version.is_empty():
		_check(client.set_client_version(client_version), "set_client_version accepts %s" % client_version)
	_check(client.client_identity().get("format_version", -1) == 1 and client.client_identity().get("runtime_version", "") == expected_runtime, "client_identity() reports format 1 and the runtime version")
	var connected: Dictionary = client.connect_pinned_certificate("127.0.0.1", PORT, certificate, "localhost")
	_check(bool(connected.get("ok", false)), "client connects: %s" % connected)
	_check(client.authenticate("fixture", "fixture-pass"), "auth queues")
	var peer: ENetPacketPeer = null
	var bodies: Dictionary = {}
	var deadline: int = Time.get_ticks_msec() + 15000
	var sent_join: bool = false
	var sent_travel: bool = false
	while Time.get_ticks_msec() < deadline and bodies.size() < 3:
		client.poll()
		var event: Array = server.service(0)
		while not event.is_empty() and int(event[0]) != ENetConnection.EVENT_NONE:
			if int(event[0]) == ENetConnection.EVENT_RECEIVE:
				peer = event[1]
				var decoded: Dictionary = ClassDB.class_call_static("OVNativeCodec", "decode_packet", peer.get_packet(), false)
				if bool(decoded.get("ok", false)):
					var kind: String = str(decoded["type"])
					bodies[kind] = decoded["body"]
					if kind == "auth":
						var auth_response: Dictionary = {"kind": "auth_response", "body": {"ok": true, "session_id": "s1", "session_token": "t1",
							"expires_at": int(Time.get_unix_time_from_system()) + 600, "last_input_sequence": 0, "connection_binding": "0000000000000001"}}
						var packet: PackedByteArray = ClassDB.class_call_static("OVNativeCodec", "encode_packet", "response", auth_response, 1, 0)
						peer.send(0, packet, ENetPacketPeer.FLAG_RELIABLE)
						server.flush()
			event = server.service(0)
		if client.is_authenticated() and not sent_join:
			sent_join = client.join("Hub2012", "")
			_check(sent_join, "join sends")
		if sent_join and bodies.has("join") and not sent_travel:
			sent_travel = client.travel("Hub2012", "")
			_check(sent_travel, "travel sends")
		await process_frame
	_check(bodies.has("join") and bodies.has("travel"), "the server received a join and a travel: %s" % [bodies.keys()])
	var expected_keys: Array = ["format_version", "poi_id", "runtime_version", "world_id"] + (["client_version"] if not client_version.is_empty() else [])
	for kind: String in ["join", "travel"]:
		var body: Dictionary = bodies.get(kind, {})
		var keys: Array = body.keys()
		keys.sort()
		var want: Array = expected_keys + (["after_input_sequence"] if kind == "travel" else [])
		want.sort()
		_check(keys == want, "%s carries %s, got %s" % [kind, want, keys])
		_check(body.get("format_version", -1) == 1, "%s format_version is 1" % kind)
		_check(body.get("runtime_version", "") == expected_runtime, "%s runtime_version is %s" % [kind, expected_runtime])
		_check(body.get("client_version", "") == client_version, "%s client_version is %s" % [kind, JSON.stringify(client_version)])
	_check(not bodies.get("auth", {}).has("client_version"), "auth does not carry the identity")
	client.close()
	return [bodies]

func _finish() -> void:
	print(MARKER, " ", JSON.stringify({"ok": failures.is_empty(), "checks": checks, "failures": failures}))
	quit(0 if failures.is_empty() else 1)
