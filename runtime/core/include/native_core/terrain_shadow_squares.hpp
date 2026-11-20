#pragma once

#include <cstddef>
#include <cstdint>
#include <vector>

namespace native_core {

/// A point or direction in world space, metres.
struct ShadowPoint {
    float x{}, y{}, z{};
};

/// A plane n . p + d = 0 whose positive side is the inside of the region it bounds (the sense testSquare 0x65a650 uses).
struct ShadowPlane {
    float normal[3]{};
    float distance{};
};

/// PlaneF::set(a, b, c) (Windows 0x402150): normal (a - b) x (c - b) normalised by Point3F::normalize (0x5ad2a0; a zero
/// length leaves (0, 0, 1)), distance -(b . n). A triangle's plane points to the side from which its corners a, b, c run
/// clockwise.
ShadowPlane plane_from_points(const ShadowPoint &a, const ShadowPoint &b, const ShadowPoint &c);

/// The plane of an object-space plane (normal, distance) in world space, as 0x5ae4d0 builds it from the object's transform rows
/// and scale: the normal through the inverse transpose of rotation * scale, normalised, and the distance from a point on the plane
/// (-d * n, scaled and moved). Computed in double precision and rounded once; the original works in x87 order.
ShadowPlane transform_plane_to_world(const float transform[3][4], const float scale[3], const float normal[3], float distance);

/// The height range of every quadtree node of one 256 x 256 terrain block.
///
/// Port of the minimum/maximum half of TerrainBlock::buildGridMap (Windows 0x604ed0): level L (0..8) holds
/// (256 >> L)^2 nodes of 2^L squares per edge, each keeping the lowest and highest height word over its
/// (2^L + 1)^2 vertices, the far edge included, indices wrapping at 256. The original's other per-node fields
/// (flags, deviation) are not stored here.
///
/// Cost: O(256^2 * 9) time to build (every vertex is read once per level through a (2^L + 1)^2 window, that is
/// O(sum over L of nodes_L * 4^L) = O(9 * 256^2)), memory 4 bytes per node over 87,381 nodes = 349,524 bytes (341 KiB).
struct TerrainHeightBounds {
    std::vector<std::uint16_t> minimum[9];
    std::vector<std::uint16_t> maximum[9];
    /// `heights`: 65536 words, index x + y * 256 (the .ter order). Returns false for null.
    bool build(const std::uint16_t *heights);
};

/// A placed object that the original treats as a static shadow caster, in the terms 0x65ac20 reads.
struct StaticShadowCaster {
    /// SceneObject::mObjBox, object space (offsets +0x148 minimum, +0x154 maximum).
    float box_minimum[3]{};
    float box_maximum[3]{};
    /// SceneObject::mObjScale (+0x13c).
    float scale[3]{1.0f, 1.0f, 1.0f};
    /// The object-to-world MatrixF (+0xbc): three rows of four, translation in the last column.
    float transform[3][4]{{1, 0, 0, 0}, {0, 1, 0, 0}, {0, 0, 1, 0}};
};

/// First half of SceneLighting::TerrainProxy::sgMarkStaticShadow (Windows 0x65ac20): the convex region that the
/// caster's box shades under the sun, as planes with the inside on the positive side.
///
/// Up to three of the box's six faces are used: the first three, in the order +x -x +y -y +z -z, whose world normal
/// n satisfies n . light < 0.01 (the constant at 0x7f62d4; faces are taken even when almost edge-on). Each face
/// becomes a quad (corner table 0x7f6638) whose volume (buildPolyVolume 0x5d9fe0) holds one plane per edge through
/// the edge and the point 10 units along `light` past the edge's end; an edge shared with another used face
/// (adjacency table 0x7f6698) is dropped. With exactly two faces the first two planes are compared pairwise and a
/// near-duplicate (dot > 0.999, distances within 0.001, constants 0x7f62d8 / 0x7f62dc) is removed, a loop the
/// original bounds by the face count and not by the plane count; this port keeps that. The used faces' own planes,
/// pointing into the box, follow last.
///
/// Known difference: the world plane of a face is computed as the inverse-transpose of the object's scaled
/// transform (what 0x5ae4d0 does) in double precision and rounded once, not in the original's x87 order.
/// Returns false, leaving `out` empty, when no face faces the sun. Cost: O(1).
bool static_shadow_planes(const StaticShadowCaster &caster, const float light[3], std::vector<ShadowPlane> &out);

/// Windows 0x65a7c0 (getShadowedSquares) with testSquare 0x65a650: sets bit y * 256 + x of `bitmap` (8192 bytes, bit
/// order of 0x65a9f0: byte index >> 3, bit index & 7) for every terrain square whose bounding box (lowest and
/// highest height of the square) is not wholly outside one of `planes`.
///
/// The walk starts at level 8 with the first eight planes only (initial mask 0xff), so a ninth plane never
/// prunes anything. A node wholly inside all remaining planes marks every square below it without further tests.
/// `origin` is the world position of the block's corner (the block's +0xc8 / +0xd8). Returns true when at least one
/// square was marked.
///
/// Cost: O(K * P) in K visited nodes and P <= 8 planes; K <= 4/3 * 4^L_max in the worst case (every node), in
/// practice the nodes along the prism's boundary, O(prism perimeter in squares).
bool mark_shadowed_squares(const TerrainHeightBounds &bounds, float origin_x, float origin_y, int square_size,
                           const std::vector<ShadowPlane> &planes, std::uint8_t *bitmap);

/// SceneLighting::TerrainProxy::light's marking for an interior proxy (Windows 0x65a9f0): the planes are the proxy's own plane vector
/// (+0x28 / +0x30) followed by the plane of every polygon in its polygon vector (+0x10 / +0x18, the plane at +0x304 of each),
/// then getShadowedSquares marks the squares. The lists are inputs because their builder is not known: no code in the 2015 client
/// that was read or searched (every 16-byte vector growth in 0x640000..0x670000, the InteriorProxy constructor 0x656af0, its
/// virtual slots, onAdd 0x592a70) appends to them, so a proxy hands over empty lists. With no plane getShadowedSquares keeps every
/// node (0x65a650 returns 0 with no plane to test) and marks all 65536 squares. Returns true when a square was marked.
bool mark_interior_proxy_squares(const TerrainHeightBounds &bounds, float origin_x, float origin_y, int square_size,
                                 const std::vector<ShadowPlane> &proxy_planes, const std::vector<ShadowPlane> &proxy_polygon_planes, std::uint8_t *bitmap);

constexpr std::size_t shadow_square_bitmap_bytes = 65536 / 8;

} // namespace native_core
