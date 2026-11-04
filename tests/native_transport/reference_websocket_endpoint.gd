extends RefCounted
## Plain loopback ingress only. Public TLS must terminate at a reverse proxy.
const MAX_PEERS: int = 32
const MAX_PACKET_BYTES: int = 16384
const MAX_MESSAGES_PER_PEER: int = 16
const HANDSHAKE_TIMEOUT_MS: int = 10000
var listener: TCPServer = TCPServer.new()
var peers: Dictionary = {}

func listen(port: int, address: String = "127.0.0.1") -> int:
	if address not in ["127.0.0.1", "::1"] or port < 1 or port > 65535:
		return ERR_INVALID_PARAMETER
	return listener.listen(port, address)

func poll() -> Array[Dictionary]:
	var events: Array[Dictionary] = []
	for _accepted in range(MAX_PEERS):
		if not listener.is_connection_available():
			break
		var stream: StreamPeerTCP = listener.take_connection()
		if peers.size() >= MAX_PEERS:
			stream.disconnect_from_host()
			continue
		var peer: WebSocketPeer = WebSocketPeer.new()
		peer.inbound_buffer_size = MAX_PACKET_BYTES + 1024
		peer.outbound_buffer_size = MAX_PACKET_BYTES * 4
		peer.max_queued_packets = MAX_MESSAGES_PER_PEER * 2
		if peer.accept_stream(stream) != OK:
			stream.disconnect_from_host()
			continue
		peers[peer.get_instance_id()] = {"peer": peer, "stream": stream, "deadline": Time.get_ticks_msec() + HANDSHAKE_TIMEOUT_MS}
	for key in peers.keys():
		var record: Dictionary = peers[key]
		var peer: WebSocketPeer = record["peer"]
		peer.poll()
		var state: int = peer.get_ready_state()
		var drop: bool = state == WebSocketPeer.STATE_CLOSED or state == WebSocketPeer.STATE_CLOSING
		if state == WebSocketPeer.STATE_CONNECTING and Time.get_ticks_msec() >= int(record["deadline"]):
			drop = true
		if state == WebSocketPeer.STATE_OPEN:
			for _message in range(MAX_MESSAGES_PER_PEER):
				if peer.get_available_packet_count() == 0:
					break
				var bytes: PackedByteArray = peer.get_packet()
				if bytes.is_empty() or bytes.size() > MAX_PACKET_BYTES:
					drop = true
					break
				events.append({"kind": "packet", "peer": peer, "bytes": bytes})
		if drop:
			peer.close(1008, "transport limit or disconnect")
			(record["stream"] as StreamPeerTCP).disconnect_from_host()
			events.append({"kind": "disconnect", "peer": peer})
			peers.erase(key)
	return events

func stop() -> void:
	listener.stop()
	for record in peers.values():
		(record["peer"] as WebSocketPeer).close()
		(record["stream"] as StreamPeerTCP).disconnect_from_host()
	peers.clear()
