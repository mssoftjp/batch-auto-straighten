#pragma once

#include <string>
#include <utility>
#include <vector>

#include "distributions.hpp"
#include "families.hpp"
#include "geometry.hpp"

// Named features in the insertion order of image_features.analysis_features.
using Features = std::vector<std::pair<std::string, double>>;

// The named feature's value, or nullptr.
const double* feature(const Features& features, const std::string& name);

// The features image_features.analysis_features derives once the estimate has a
// diagnostic angle, for the model's orientation caps.
Features analysis_features(const GeometryEstimate& geometry, const std::vector<Family>& families,
                           const LineDistributions& distributions);
