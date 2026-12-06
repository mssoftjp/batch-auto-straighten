#pragma once

#include <cstdint>
#include <optional>
#include <string>

#include "segments.hpp"

// image_geometry.GeometryEstimate
struct GeometryEstimate {
    std::string status;  // "candidate" or "abstain"
    std::optional<double> angle_deg;
    std::optional<double> diagnostic_angle_deg;
    std::optional<double> inverse_vp_distance;
    double support;
    int64_t inliers;
    int64_t vertical_segments;
    double x_span;
    std::string reason;
};

// image_geometry.estimate_segments, continuing from vertical_pairs(segments, height, width).
GeometryEstimate estimate_geometry(const PairSample& sample, int height, int width);
