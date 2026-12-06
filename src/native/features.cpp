#include "features.hpp"

#include <algorithm>
#include <cmath>
#include <optional>
#include <stdexcept>

#include "model.hpp"
#include "numpy.hpp"

namespace {

// The horizon angle implied by two horizontal families, weighted by their
// support, their separation and their agreement with the vertical estimate v.
std::optional<std::pair<double, double>> horizon_candidate(const Family& a, const Family& b, double v) {
    const double separation = degrees(std::acos(std::min(std::max(std::abs(dot(a.vp, b.vp)), 0.0), 1.0)));
    if (separation < 15) return std::nullopt;
    const Vector3& p = a.vp;
    const Vector3& q = b.vp;
    const double horizon_x = p[1] * q[2] - p[2] * q[1], horizon_y = p[2] * q[0] - p[0] * q[2];
    const double angle = floor_mod(degrees(std::atan2(horizon_x, horizon_y)) + 90, 180) - 90;
    if (std::abs(angle) > 15) return std::nullopt;
    double weight = std::sqrt(a.weight * b.weight);
    weight *= scalar_square(std::sin(radians(round1(separation))));
    weight *= std::exp(-0.5 * scalar_square((angle - v) / 2.0));
    return std::make_pair(weight, angle);
}

const AngleStatistics& at_cap(const std::array<AngleStatistics, 4>& statistics, int cap) {
    const auto found = std::find(kDistributionCaps.begin(), kDistributionCaps.end(), cap);
    if (found == kDistributionCaps.end()) throw std::invalid_argument("Unsupported orientation cap");
    return statistics[found - kDistributionCaps.begin()];
}

}  // namespace

const double* feature(const Features& features, const std::string& name) {
    for (const auto& [key, value] : features)
        if (key == name) return &value;
    return nullptr;
}

Features analysis_features(const GeometryEstimate& geometry, const std::vector<Family>& families,
                           const LineDistributions& distributions) {
    const double v = geometry.diagnostic_angle_deg.value();
    std::optional<std::pair<double, double>> best;  // the largest (weight, angle)
    for (size_t i = 0; i < families.size(); ++i)
        for (size_t j = i + 1; j < families.size(); ++j) {
            const auto candidate = horizon_candidate(families[i], families[j], v);
            if (candidate && (!best || *candidate > *best)) best = candidate;
        }
    const double h = best ? best->second : v;
    Features features{{"vertical_deg", v},
                      {"inverse_vp_distance", geometry.inverse_vp_distance.value()},
                      {"horizontal_delta_deg", h - v}};
    for (int cap : model::orientation_caps_deg) {
        const AngleStatistics& hs = at_cap(distributions.horizontal, cap);
        const AngleStatistics& vs = at_cap(distributions.vertical, cap);
        const std::string suffix = std::to_string(cap) + "_";
        const std::pair<const char*, double AngleStatistics::*> statistics[] = {
            {"mean", &AngleStatistics::mean}, {"median", &AngleStatistics::median},
            {"mode", &AngleStatistics::mode}};
        for (const auto& [name, field] : statistics) {
            features.emplace_back("h" + suffix + name + "_joint_support",
                                  (hs.*field - v) * hs.support * (1 - geometry.support));
            features.emplace_back("v" + suffix + name, vs.*field - v);
        }
    }
    for (const auto& feature : features)
        if (!std::isfinite(feature.second)) throw std::domain_error("Non-finite image features");
    return features;
}
