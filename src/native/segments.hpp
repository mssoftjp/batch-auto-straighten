#pragma once

#include <cstdint>
#include <optional>
#include <string>
#include <vector>

#include <opencv2/core.hpp>

struct Segment {
    double x1, y1, x2, y2;
};

// image_geometry.detect_segments: the analysed image and its LSD segments.
struct Detection {
    cv::Mat image;                  // CV_8UC1, resized when the long side exceeds 1600
    std::vector<Segment> segments;  // at least 2.5% of the analysed long side
};

cv::Mat read_grayscale(const std::string& path);
Detection detect_segments(const cv::Mat& image);

// What a reference estimator holds right after default_rng(0).choice(pairs, size, replace=False).
struct PairSample {
    struct Pairs {
        int64_t filtered;                            // pairs that pass the separation test
        std::optional<std::vector<int64_t>> chosen;  // drawn indices, when filtered > size
        std::vector<int64_t> ii, jj;                 // pairs after sampling
    };
    size_t candidates;              // segments passing the orientation filter, before the cap
    std::vector<Segment> segments;  // longest first, capped
    std::vector<double> length;     // of each capped segment
    std::optional<Pairs> pairs;     // absent when the reference returns before pairing
};

// image_geometry.estimate_segments: near-vertical segments in pixel units.
PairSample vertical_pairs(const std::vector<Segment>& segments, int height, int width);
// image_features.horizontal_families: near-horizontal segments, centred and scaled by the long side.
PairSample horizontal_pairs(const std::vector<Segment>& segments, int height, int width);
