#include "register_motion.hpp"
#include "camera_rig.hpp"
#include "touch_input.hpp"
#include "control_admission.hpp"
#include "motion_state.hpp"
#include "peer_motion_context.hpp"
#include "prediction_replay.hpp"
#include "support_presentation.hpp"
#include "player_contacts.hpp"
#include "motion_certifier.hpp"
#include "world_movement_step.hpp"
#include "movement_step.hpp"

#include <godot_cpp/core/class_db.hpp>

void register_motion() {
    register_control_admission();
    godot::ClassDB::register_class<godot::OVTouchInput>();
    godot::ClassDB::register_class<godot::OVMotionState>();
    godot::ClassDB::register_class<godot::OVAuthoritativeCheckpoint>();
    godot::ClassDB::register_class<godot::OVPredictionReplay>();
    godot::ClassDB::register_class<godot::OVPeerMotionContext>();
    godot::ClassDB::register_class<godot::OVSupportPresentation>();
    godot::ClassDB::register_class<godot::OVPlayerContacts>();
    godot::ClassDB::register_class<godot::OVWorldMovementStep>();
    godot::ClassDB::register_class<godot::OVMovementStep>();
    godot::ClassDB::register_class<godot::OVMotionCertifier>();
    godot::ClassDB::register_class<godot::OVCameraRig>();
}
