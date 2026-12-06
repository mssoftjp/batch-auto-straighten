// Development only: prints the pipeline stages of each image, or of each case of
// segments, as one JSON line for scripts/native-parity.py, in the same encoding
// as its reference records. A stage that throws prints {"error": what()}.
#include <CommonCrypto/CommonDigest.h>

#include <cstdlib>
#include <fstream>
#include <functional>
#include <initializer_list>
#include <iostream>
#include <string>

#include "json.hpp"
#include "payload.hpp"
#include "segments.hpp"

namespace {

static_assert(sizeof(Segment) == 4 * sizeof(double));

std::string hex(const void* data, size_t size) {
    static const char digits[] = "0123456789abcdef";
    const auto* bytes = static_cast<const unsigned char*>(data);
    std::string text(2 * size, '0');
    for (size_t i = 0; i < size; ++i) {
        text[2 * i] = digits[bytes[i] >> 4];
        text[2 * i + 1] = digits[bytes[i] & 15];
    }
    return text;
}

// arm64 is little-endian, so raw bytes are the '<f8' and '<i8' encodings.
std::string array(const char* dtype, std::initializer_list<size_t> shape, const void* data,
                  size_t bytes) {
    std::string dims;
    for (size_t dim : shape) dims += (dims.empty() ? "" : ", ") + std::to_string(dim);
    return std::string("{\"dtype\": \"") + dtype + "\", \"shape\": [" + dims +
           "], \"hex\": \"" + hex(data, bytes) + "\"}";
}

std::string segments_array(const std::vector<Segment>& segments) {
    return array("<f8", {segments.size(), 4}, segments.data(), segments.size() * sizeof(Segment));
}

std::string values_array(const std::vector<double>& values) {
    return array("<f8", {values.size()}, values.data(), values.size() * sizeof(double));
}

std::string indices_array(const std::vector<int64_t>& values) {
    return array("<i8", {values.size()}, values.data(), values.size() * sizeof(int64_t));
}

std::string number(double value) { return array("<f8", {}, &value, sizeof value); }

std::string optional_number(const std::optional<double>& value) {
    return value ? number(*value) : "null";
}

std::string geometry_stage(const GeometryEstimate& g) {
    return "{\"status\": " + json_string(g.status) + ", \"angle_deg\": " + optional_number(g.angle_deg) +
           ", \"diagnostic_angle_deg\": " + optional_number(g.diagnostic_angle_deg) +
           ", \"inverse_vp_distance\": " + optional_number(g.inverse_vp_distance) +
           ", \"support\": " + number(g.support) + ", \"inliers\": " + std::to_string(g.inliers) +
           ", \"vertical_segments\": " + std::to_string(g.vertical_segments) +
           ", \"x_span\": " + number(g.x_span) + ", \"reason\": " + json_string(g.reason) + "}";
}

std::string families_stage(const std::vector<Family>& families) {
    std::string json;
    for (const Family& f : families)
        json += (json.empty() ? "" : ", ") + std::string("{\"vp\": ") +
                array("<f8", {3}, f.vp.data(), sizeof f.vp) + ", \"weight\": " + number(f.weight) +
                ", \"n\": " + std::to_string(f.n) + ", \"span\": " + number(f.span) + "}";
    return "[" + json + "]";
}

std::string image_stage(const cv::Mat& image) {
    CV_Assert(image.type() == CV_8UC1 && image.isContinuous());
    unsigned char digest[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256(image.data, static_cast<CC_LONG>(image.total()), digest);
    return "{\"height\": " + std::to_string(image.rows) + ", \"width\": " +
           std::to_string(image.cols) + ", \"sha256\": " + json_string(hex(digest, sizeof digest)) + "}";
}

std::string sample_stage(const PairSample& sample) {
    std::string json = "{\"candidates\": " + std::to_string(sample.candidates) +
                       ", \"segments\": " + segments_array(sample.segments) +
                       ", \"length\": " + values_array(sample.length);
    if (!sample.pairs) return json + ", \"pairs\": null, \"chosen\": null, \"ii\": null, \"jj\": null}";
    const PairSample::Pairs& pairs = *sample.pairs;
    return json + ", \"pairs\": " + std::to_string(pairs.filtered) +
           ", \"chosen\": " + (pairs.chosen ? indices_array(*pairs.chosen) : "null") +
           ", \"ii\": " + indices_array(pairs.ii) + ", \"jj\": " + indices_array(pairs.jj) + "}";
}

std::string distributions_stage(const LineDistributions& distributions) {
    std::string json;
    for (const auto& [axis, statistics] : {std::pair{"h", &distributions.horizontal},
                                           std::pair{"v", &distributions.vertical}})
        for (size_t c = 0; c < kDistributionCaps.size(); ++c) {
            const std::string name = axis + std::to_string(kDistributionCaps[c]) + "_";
            const AngleStatistics& s = (*statistics)[c];
            json += (json.empty() ? "" : ", ") + json_string(name + "mean") + ": " + number(s.mean) +
                    ", " + json_string(name + "median") + ": " + number(s.median) + ", " +
                    json_string(name + "mode") + ": " + number(s.mode) + ", " +
                    json_string(name + "support") + ": " + number(s.support);
        }
    return "{" + json + "}";
}

// image_features.analysis_features: null without a diagnostic angle.
std::string features_stage(const Detection& d) {
    const int height = d.image.rows, width = d.image.cols;
    const GeometryEstimate geometry =
        estimate_geometry(vertical_pairs(d.segments, height, width), height, width);
    if (!geometry.diagnostic_angle_deg) return "null";
    std::string json;
    for (const auto& [name, value] :
         analysis_features(geometry, horizontal_families(horizontal_pairs(d.segments, height, width)),
                           line_distributions(d.segments, height, width)))
        json += (json.empty() ? "" : ", ") + json_string(name) + ": " + number(value);
    return "{" + json + "}";
}

std::string prediction_stage(const Detection& d) {
    const Prediction prediction = predict_image(d);
    return std::string("{\"status\": ") + (prediction.accepted ? "\"prediction\"" : "\"abstain\"") +
           ", \"angle\": " + optional_number(prediction.angle) + ", \"conflicting_weak_geometry\": " +
           (conflicting_weak_geometry(prediction) ? "true" : "false") + "}";
}

std::string stage(const std::function<std::string()>& run) {
    try {
        return run();
    } catch (const std::exception& error) {
        return "{\"error\": " + json_string(error.what()) + "}";
    }
}

// Every stage after segment detection, keyed by name.
std::string analysis_stages(const std::string& id, const Detection& d) {
    const int height = d.image.rows, width = d.image.cols;
    const auto vertical = [&] { return vertical_pairs(d.segments, height, width); };
    const auto horizontal = [&] { return horizontal_pairs(d.segments, height, width); };
    return "\"geometry_sample\": " + stage([&] { return sample_stage(vertical()); }) +
           ", \"features_sample\": " + stage([&] { return sample_stage(horizontal()); }) +
           ", \"geometry\": " +
           stage([&] { return geometry_stage(estimate_geometry(vertical(), height, width)); }) +
           ", \"families\": " + stage([&] { return families_stage(horizontal_families(horizontal())); }) +
           ", \"distributions\": " +
           stage([&] { return distributions_stage(line_distributions(d.segments, height, width)); }) +
           ", \"features\": " + stage([&] { return features_stage(d); }) +
           ", \"prediction\": " + stage([&] { return prediction_stage(d); }) +
           ", \"payload\": " + analyze(id, [&] { return d; });
}

std::string image_record(const std::string& path) {
    const std::string id = path.substr(path.find_last_of('/') + 1);
    std::string json = "{\"image\": " + json_string(path) + ", \"decode\": ";
    cv::Mat image;
    try {
        image = read_grayscale(path);
    } catch (const std::exception& error) {
        return json + "{\"error\": " + json_string(error.what()) + "}, \"payload\": " +
               analyze(id, [&] { return detect_segments(read_grayscale(path)); }) + "}";
    }
    const Detection detection = detect_segments(image);
    return json + image_stage(image) + ", \"resize\": " + image_stage(detection.image) +
           ", \"segments\": " + segments_array(detection.segments) + ", " +
           analysis_stages(id, detection) + "}";
}

// Cases of "name height width count" followed by count lines of x1 y1 x2 y2,
// written with float.hex() so that they read back exactly.
std::string segment_records(const char* path) {
    std::ifstream in(path);
    std::string records, name, token;
    int height, width;
    size_t count;
    while (in >> name >> height >> width >> count) {
        Detection detection{cv::Mat(height, width, CV_8UC1), {}};
        for (size_t i = 0; i < count; ++i) {
            double values[4];
            for (double& value : values) {
                in >> token;
                value = std::strtod(token.c_str(), nullptr);
            }
            detection.segments.push_back({values[0], values[1], values[2], values[3]});
        }
        records += "{\"case\": " + json_string(name) + ", " + analysis_stages(name, detection) + "}\n";
    }
    if (!in.eof()) throw std::runtime_error(std::string("Malformed segment cases: ") + path);
    return records;
}

}  // namespace

int main(int argc, char** argv) {
    if (argc < 2 || (std::string(argv[1]) == "--segments" && argc != 3)) {
        std::cerr << "usage: image-analysis-probe IMAGE...\n"
                     "       image-analysis-probe --segments CASES\n";
        return 2;
    }
    try {
        if (std::string(argv[1]) == "--segments") {
            std::cout << segment_records(argv[2]);
            return 0;
        }
        for (int i = 1; i < argc; ++i) std::cout << image_record(argv[i]) << "\n";
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
    return 0;
}
