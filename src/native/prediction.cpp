#include "prediction.hpp"

#include <cmath>
#include <stdexcept>

#include "model.hpp"

namespace {

// Python's sum() over floats, which compensates with Neumaier's algorithm.
class PythonSum {
public:
    void add(double x) {
        if (empty_) {
            sum_ = 0 + x;
            empty_ = false;
            return;
        }
        const double t = sum_ + x;
        compensation_ += std::abs(sum_) >= std::abs(x) ? (sum_ - t) + x : (x - t) + sum_;
        sum_ = t;
    }
    double value() const {
        return compensation_ != 0 && std::isfinite(compensation_) ? sum_ + compensation_ : sum_;
    }

private:
    double sum_ = 0, compensation_ = 0;
    bool empty_ = true;
};

}  // namespace

double predict_features(const Features& features) {
    PythonSum terms;
    for (const model::Coefficient& coefficient : model::coefficients) {
        const double* value = feature(features, coefficient.feature);
        if (!value || !std::isfinite(*value)) throw std::domain_error("Missing or non-finite model feature");
        terms.add(coefficient.value * *value);
    }
    const double angle = *feature(features, "vertical_deg") + model::intercept + terms.value();
    if (!std::isfinite(angle)) throw std::domain_error("Non-finite model prediction");
    return angle;
}

Prediction predict_image(const Detection& detection) {
    const int height = detection.image.rows, width = detection.image.cols;
    GeometryEstimate geometry =
        estimate_geometry(vertical_pairs(detection.segments, height, width), height, width);
    if (!geometry.diagnostic_angle_deg) return {geometry, std::nullopt, std::nullopt, false};
    const std::vector<Family> families = horizontal_families(horizontal_pairs(detection.segments, height, width));
    Features features =
        analysis_features(geometry, families, line_distributions(detection.segments, height, width));
    const double angle = predict_features(features);
    return {geometry, std::move(features), angle, std::abs(angle) <= 15};
}
