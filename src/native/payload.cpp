#include "payload.hpp"

#include <chrono>
#include <cmath>
#include <exception>
#include <stdexcept>

#include "json.hpp"
#include "model.hpp"

namespace {

// Weak vanishing-point fits must agree with the robust vertical-line center.
constexpr double kWeakGeometryMaxMedianDisagreementDeg = 2.0;

}  // namespace

bool conflicting_weak_geometry(const Prediction& prediction) {
    if (prediction.geometry.status != "abstain") return false;
    if (!prediction.features) return true;
    // v20_median is stored relative to the vanishing-point diagnostic angle.
    const double* median = feature(*prediction.features, "v20_median");
    if (!median) throw std::out_of_range("'v20_median'");
    return std::abs(*median) > kWeakGeometryMaxMedianDisagreementDeg;
}

std::string analyze(const std::string& id, const std::function<Detection()>& detect) {
    const auto started = std::chrono::steady_clock::now();
    const auto seconds = [&] {
        return std::chrono::duration<double>(std::chrono::steady_clock::now() - started).count();
    };
    std::string result;
    try {
        const Prediction prediction = predict_image(detect());
        result = ", \"model_id\": " + json_string(model::name);
        if (!prediction.accepted) {
            result += ", \"kind\": \"none\", \"detail\": \"insufficient_image_analysis_evidence\"";
        } else if (conflicting_weak_geometry(prediction)) {
            result += ", \"kind\": \"none\", \"detail\": \"conflicting_weak_geometry\"";
        } else {
            // The model predicts the UI correction of this already-upright preview.
            result += ", \"kind\": \"horizon\", \"correction_degrees\": " +
                      json_number(*prediction.angle) + ", \"elapsed_seconds\": " + json_number(seconds());
        }
    } catch (const std::exception& error) {
        result = ", \"kind\": \"error\", \"detail\": \"image_analysis_failed\", \"error\": " +
                 json_string(error.what());
    } catch (...) {
        result = ", \"kind\": \"error\", \"detail\": \"image_analysis_failed\", \"error\": \"unknown\"";
    }
    return "{\"schema\": \"batch-auto-straighten.horizon.v2\", \"id\": " + json_string(id) +
           ", \"source\": \"image_analysis\"" + result + ", \"timing\": {\"total_seconds\": " +
           json_number(seconds()) + "}}";
}
