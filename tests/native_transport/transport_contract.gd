extends SceneTree

## Smoke contracts that require no network service, certificate, or credentials.
func _initialize() -> void:
	var checks: Array[Dictionary] = []
	var client: Object = ClassDB.instantiate("OVClientTransport")
	checks.append({"name": "native_closed_initially", "ok": client.get_transport_state() == "closed"})
	checks.append({"name": "native_invalid_config_rejected", "ok": not client.connect_pinned("", 0, "").get("ok", true)})
	checks.append({"name": "native_invalid_config_remains_closed", "ok": client.get_transport_state() == "closed"})
	checks.append({"name": "native_closed_send_rejected", "ok": not client.authenticate("pilot", "secret")})
	client.close()
	checks.append({"name": "native_close_idempotent", "ok": client.get_transport_state() == "closed"})

	var websocket: Object = ClassDB.instantiate("OVWebSocketTransport")
	checks.append({"name": "websocket_plaintext_public_rejected", "ok": not websocket.connect_url("ws://example.com/socket").get("ok", true)})
	checks.append({"name": "websocket_loopback_lookalike_rejected", "ok": not websocket.connect_url("ws://localhost.example.com/socket").get("ok", true)})
	checks.append({"name": "websocket_invalid_url_stays_closed", "ok": websocket.get_transport_state() == "closed"})
	checks.append({"name": "websocket_closed_send_rejected", "ok": not websocket.send_chat("test")})
	websocket.close()
	checks.append({"name": "websocket_close_idempotent", "ok": websocket.get_transport_state() == "closed"})

	var ok: bool = true
	for check: Dictionary in checks:
		ok = ok and bool(check["ok"])
	print(JSON.stringify({"ok": ok, "fixture": "native_transport_contract", "checks": checks}))
	quit(0 if ok else 1)
