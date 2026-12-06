#pragma once

#include <array>
#include <vector>

#include "segments.hpp"

// The weighted angle statistics of image_features.line_distributions for one
// axis and cap; all zero when no segment is within the cap.
struct AngleStatistics {
    double mean, median, mode, support;
};

inline constexpr std::array<int, 4> kDistributionCaps = {5, 10, 20, 30};

// image_features.line_distributions; each array follows kDistributionCaps.
struct LineDistributions {
    std::array<AngleStatistics, 4> horizontal, vertical;
};

LineDistributions line_distributions(const std::vector<Segment>& segments, int height, int width);
