#pragma once

#include "native_core/terrain_shadow_squares.hpp"

#include <vector>

namespace native_core {

/// A convex polygon in world space with the plane the original keeps beside it (SVPoly of the 0x324-byte records of
/// ShadowVolumeBSP::createPoly 0x5d97a0). `plane` has the inside of the shadow it casts on the positive side, so it is
/// the negation of the plane that faces the sun. `volume` is the shadow volume built from it, -1 before
/// ShadowVolumeBsp::build_poly_volume. The original's surface and parent fields (+0x314, +0x320) are only used by the
/// interior lightmap path and stay null for terrain statics, so they are not modelled.
struct ShadowPoly {
    std::vector<ShadowPoint> vertices;
    ShadowPlane plane;
    int volume{-1};
};

/// The shadow volume tree the original builds for one terrain block and one sun (ShadowVolumeBSP, ctor 0x5da5a0).
///
/// Each volume is the convex region behind a polygon of a caster that faces the sun, bounded by one plane per edge
/// (through the edge and 10 units along the light) and by the polygon's own plane (buildPolyVolume 0x5d9fe0). A node
/// holds a plane id; its front child continues the volume's plane chain, its back child is the next alternative
/// volume. insert_poly (0x5da7e0, insertPolyFront 0x5da770, insertPolyBack 0x5da8e0, insertShadowVolume 0x5d99b0) adds
/// a polygon's volume where the tree does not yet hold it: a polygon wholly inside the tree is dropped, split
/// (splitPoly 0x5d9a00) where it straddles a plane.
/// Classification uses the thresholds +-0.005 (0x7532c8, 0x7532c4): a vertex within them lies on the plane.
///
/// lit_area (getIntersection chain 0x5da300 -> 0x5da150, classify 0x5d91a0) clips a polygon through the same tree
/// and returns the area that is outside every volume. Known original behaviours kept: a polygon that straddles the
/// last plane of a volume chain loses its part in front of that plane (0x5da150 case 3 returns without it), an empty
/// tree returns 0, and a polygon coplanar with a node plane is treated as outside (lit) by the query but as inside by
/// the insertion.
///
/// Cost: insert O(P * D) for P polygons and tree depth D (a split adds polygons); lit_area O(D + splits) per query;
/// memory O(sum of volume chain lengths) = about 5 nodes per inserted triangle of 4 floats of plane plus 16 bytes of node.
class ShadowVolumeBsp {
public:
    /// buildPolyVolume 0x5d9fe0 for a sun light: `light` is the direction the light travels. Sets poly.volume.
    void build_poly_volume(ShadowPoly &poly, const float light[3]);
    /// Insert a polygon whose volume was built, at the root (the call sites pass &root, 0x65ac20, 0x653160).
    void insert_poly(ShadowPoly poly);
    /// Area of `poly` outside every volume, in square metres (0x5da300).
    float lit_area(const ShadowPoly &poly) const;
    /// Number of volumes built and of tree nodes.
    std::size_t volume_count() const { return volumes_.size(); }
    std::size_t node_count() const { return nodes_.size(); }

    /// getPolySurfaceArea 0x5d92e0 for one polygon: |plane normal . sum of (v[i] x v[i+1])| / 2.
    static float polygon_area(const ShadowPoly &poly);

private:
    struct Node {
        int front{-1}, back{-1}, plane{-1};
    };
    std::vector<ShadowPlane> planes_;
    std::vector<std::vector<int>> volumes_;  // plane ids of each chain, face plane last
    std::vector<Node> nodes_;
    int root_{-1};

    int classify(const ShadowPoly &poly, const ShadowPlane &plane) const;  // 0 front, 1 back, 2 coplanar, 3 straddles
    void query(int node, ShadowPoly poly, std::vector<ShadowPoly> &lit) const;
};

/// Splits `poly` by `plane` as splitPoly 0x5d9a00 does (vertices on the plane go to both parts, an edge between a
/// front and a back vertex gets one new vertex, PlaneF::intersect 0x434800 and the interpolation at 0x5ad390).
void split_shadow_poly(const ShadowPoly &poly, const ShadowPlane &plane, ShadowPoly &front, ShadowPoly &back);

} // namespace native_core
