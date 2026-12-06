// Development only: prints each image's pipeline stages as one JSON line for
// scripts/native-parity.py, in the same encoding as its reference records.
#include <CommonCrypto/CommonDigest.h>

#include <cstdio>
#include <initializer_list>
#include <iostream>
#include <string>

#include "families.hpp"
#include "geometry.hpp"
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

std::string quoted(const std::string& text) {
    std::string json = "\"";
    for (unsigned char c : text) {
        if (c == '"' || c == '\\') {
            json += '\\';
            json += static_cast<char>(c);
        } else if (c < 0x20) {
            char escape[7];
            std::snprintf(escape, sizeof escape, "\\u%04x", c);
            json += escape;
        } else {
            json += static_cast<char>(c);
        }
    }
    return json + "\"";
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
    return "{\"status\": " + quoted(g.status) + ", \"angle_deg\": " + optional_number(g.angle_deg) +
           ", \"diagnostic_angle_deg\": " + optional_number(g.diagnostic_angle_deg) +
           ", \"inverse_vp_distance\": " + optional_number(g.inverse_vp_distance) +
           ", \"support\": " + number(g.support) + ", \"inliers\": " + std::to_string(g.inliers) +
           ", \"vertical_segments\": " + std::to_string(g.vertical_segments) +
           ", \"x_span\": " + number(g.x_span) + ", \"reason\": " + quoted(g.reason) + "}";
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
           std::to_string(image.cols) + ", \"sha256\": " + quoted(hex(digest, sizeof digest)) + "}";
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

}  // namespace

int main(int argc, char** argv) {
    if (argc < 2) {
        std::cerr << "usage: image-analysis-probe IMAGE...\n";
        return 2;
    }
    try {
        for (int i = 1; i < argc; ++i) {
            const cv::Mat image = read_grayscale(argv[i]);
            const Detection detection = detect_segments(image);
            const int height = detection.image.rows, width = detection.image.cols;
            const PairSample vertical = vertical_pairs(detection.segments, height, width);
            const PairSample horizontal = horizontal_pairs(detection.segments, height, width);
            std::cout << "{\"image\": " << quoted(argv[i])
                      << ", \"decode\": " << image_stage(image)
                      << ", \"resize\": " << image_stage(detection.image)
                      << ", \"segments\": " << segments_array(detection.segments)
                      << ", \"geometry_sample\": " << sample_stage(vertical)
                      << ", \"features_sample\": " << sample_stage(horizontal)
                      << ", \"geometry\": " << geometry_stage(estimate_geometry(vertical, height, width))
                      << ", \"families\": " << families_stage(horizontal_families(horizontal))
                      << "}\n";
        }
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
    return 0;
}
