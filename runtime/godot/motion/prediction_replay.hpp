#pragma once

#include <godot_cpp/classes/node3d.hpp>
#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/string.hpp>
#include <native_core/motion_diagnostics.hpp>

namespace godot {

/** Bounded command history with transactional authoritative reconciliation. */
class OVPredictionReplay : public RefCounted {
    GDCLASS(OVPredictionReplay, RefCounted)
    Array records;
    Dictionary pending_snapshot;
    Array identity;
    int64_t last_state_tick = -1;
    int64_t last_resolved_sequence = -1;
    String diagnostic;
    bool history_evicted = false;
    Dictionary last_cursor;
    native_core::ReconciliationDiagnostics reconciliation;
    String cursor_error(const Dictionary &cursor) const;
protected:
    static void _bind_methods();
public:
    static constexpr int64_t MAX_RECORDS = 256;
    OVPredictionReplay();
    void clear();
    void record(const Dictionary &command, const Dictionary &checkpoint);
    bool accepts_identity(const Dictionary &snapshot) const;
    void require_baseline();
    Dictionary validate_snapshot(const Dictionary &snapshot, const Dictionary &player,
                                 Node3D *body) const;
    Dictionary apply_snapshot(const Dictionary &snapshot, const Dictionary &player,
                              Node3D *body);
    Dictionary retry_pending(Node3D *body);
    void mark_sent(int64_t sequence);
    Dictionary reconcile(Node3D *body, const Dictionary &checkpoint,
                         int64_t state_tick, int64_t resolved_sequence,
                         const Dictionary &cursor);
    Array get_records() const { return records; }
    Dictionary get_pending_snapshot() const { return pending_snapshot; }
    int64_t get_last_state_tick() const { return last_state_tick; }
    int64_t get_last_resolved_sequence() const { return last_resolved_sequence; }
    String get_diagnostic() const { return diagnostic; }
    /** Predicted, authority and corrected positions and the replayed path of
     * the most recent applied reconciliation (reconciliation_diagnostics_dictionary). */
    Dictionary get_reconciliation_diagnostics() const;
};

} // namespace godot
