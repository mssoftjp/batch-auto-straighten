#pragma once

#include <functional>
#include <string>

#include "prediction.hpp"
#include "segments.hpp"

// image_analysis_helper.conflicting_weak_geometry
bool conflicting_weak_geometry(const Prediction& prediction);

// image_analysis_helper.analyze: one photo's helper payload as a JSON object.
// Any failure while detecting or predicting becomes an error payload.
std::string analyze(const std::string& id, const std::function<Detection()>& detect);
