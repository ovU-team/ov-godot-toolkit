#pragma once

#include <cstdint>
#include <vector>

namespace native_core {

/// The binary space partition of one interior detail level as Interior::castRay_r (Windows 0x588400) walks it.
///
/// Each node is a plane word (a plane index, with bit 0x8000 when the stored plane is flipped) and two children: the one on the plane's front and the one behind
/// it. A child is a leaf when bit 0x8000 is set below version 14, bit 0x80000 from version 14; a leaf is solid when bit 0x4000 (0x40000) is set.
struct InteriorBsp {
    std::uint32_t version{};
    std::vector<std::uint32_t> plane_word, front, back;  ///< per node
    std::vector<float> planes;                           ///< normal x, y, z and d per plane index, 4 floats each (n . p + d = 0)
};

struct InteriorRayHit {
    float point[3]{};
    float normal[3]{};  ///< unit-length only when the start lay inside solid (then it is the normalised start - end); otherwise the plane's, facing the start
    double t{};         ///< fraction along start -> end (0x588a10: the hit's distance over the segment's length)
};

/// Interior::castRay (Windows 0x588a10 over castRay_r 0x588400): the first solid leaf the segment from `start` to `end` (interior space) enters, or the start
/// itself when it lies in one. Sides of a point to a node's plane are the original's: distance above 0.005 front, below -0.005 back, else on (0x405f10, constants 0x7532c8 and 0x7532c4).
/// A segment from the back to the front of a plane splits at t = -(n . s + d) / (n . (e - s)) (0x434800) and is cast back first, front second; from front to back the other way;
/// on the plane at both ends it tries the back child (skipped when a leaf), then the front child (a leaf there ends the search with no hit); a segment lying on one side
/// continues into that side's child. A leaf hits only when solid.
///
/// Known difference: castRay_r ends with a test of the flag DAT_0082bdaf (set while SceneLighting runs, 0x64d430) that refuses a solid leaf all of whose surfaces carry
/// flag 0x20; surfaces are not modelled, so a solid leaf always hits (the value of the flag during CreateShapes is not settled).
/// `flip_node_planes` chooses whether a node's plane is used flipped (negated) when its plane word has 0x8000 for the side tests: the decompile of 0x588400 does not show
/// which plane 0x405f10 receives.
/// Cost: O(depth of the tree) per segment.
bool interior_cast(const InteriorBsp &bsp, const float start[3], const float end[3], InteriorRayHit &hit, bool flip_node_planes = true);

}  // namespace native_core
