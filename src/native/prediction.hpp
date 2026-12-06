#pragma once

#include <optional>

#include "features.hpp"
#include "geometry.hpp"
#include "segments.hpp"

// image_analysis.predict_features: the bundled linear model's angle.
double predict_features(const Features& features);

// image_analysis.predict_image without timing.
struct Prediction {
    GeometryEstimate geometry;
    std::optional<Features> features;  // absent when the estimate has no diagnostic angle
    std::optional<double> angle;       // the model's angle, its diagnostic_angle_deg
    bool accepted;                     // status "prediction": |angle| <= 15
};

Prediction predict_image(const Detection& detection);
