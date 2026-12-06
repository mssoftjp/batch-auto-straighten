#pragma once

#include <cstdint>
#include <vector>

#include "linalg.hpp"
#include "segments.hpp"

// One entry of image_features.horizontal_families: a horizontal vanishing point
// in homogeneous coordinates and the segments that support it.
struct Family {
    Vector3 vp;  // unit length; its sign is LAPACK's choice
    double weight;
    int64_t n;
    double span;
};

// image_features.horizontal_families, continuing from horizontal_pairs(segments, height, width).
std::vector<Family> horizontal_families(const PairSample& sample);
