// Mirrors the float64 operations of image_geometry.py and image_features.py
// one NumPy operation at a time; build with -ffp-contract=off.
#include "segments.hpp"

#include <algorithm>
#include <cmath>
#include <numeric>
#include <stdexcept>

#include <opencv2/imgcodecs.hpp>
#include <opencv2/imgproc.hpp>

#include "model.hpp"
#include "numpy.hpp"
#include "rng.hpp"

namespace {

double norm(double x, double y) { return std::sqrt(x * x + y * y); }

// np.argsort(-length, kind="stable")[:cap]
std::vector<size_t> longest_first(const std::vector<double>& length, size_t cap) {
    std::vector<size_t> order(length.size());
    std::iota(order.begin(), order.end(), 0);
    std::stable_sort(order.begin(), order.end(),
                     [&](size_t a, size_t b) { return -length[a] < -length[b]; });
    order.resize(std::min(cap, order.size()));
    return order;
}

// np.triu_indices(n, 1) filtered by separated(i, j), then sampled when too many remain.
template <class Separated>
PairSample::Pairs sample_pairs(size_t n, Separated separated, int64_t size) {
    PairSample::Pairs pairs{};
    for (size_t i = 0; i < n; ++i)
        for (size_t j = i + 1; j < n; ++j)
            if (separated(i, j)) {
                pairs.ii.push_back(static_cast<int64_t>(i));
                pairs.jj.push_back(static_cast<int64_t>(j));
            }
    pairs.filtered = static_cast<int64_t>(pairs.ii.size());
    if (pairs.filtered > size) {
        std::vector<int64_t> chosen = numpy_choice(config::seed, pairs.filtered, size);
        std::vector<int64_t> ii, jj;
        for (int64_t k : chosen) {
            ii.push_back(pairs.ii[k]);
            jj.push_back(pairs.jj[k]);
        }
        pairs.ii = std::move(ii);
        pairs.jj = std::move(jj);
        pairs.chosen = std::move(chosen);
    }
    return pairs;
}

PairSample capped(const std::vector<Segment>& kept, const std::vector<double>& length,
                  size_t cap) {
    PairSample sample{kept.size(), {}, {}, std::nullopt};
    for (size_t i : longest_first(length, cap)) {
        sample.segments.push_back(kept[i]);
        sample.length.push_back(length[i]);
    }
    return sample;
}

}  // namespace

cv::Mat read_grayscale(const std::string& path) {
    cv::Mat image = cv::imread(path, cv::IMREAD_GRAYSCALE);
    if (image.empty()) throw std::runtime_error("Cannot read image: " + path);
    return image;
}

Detection detect_segments(const cv::Mat& image) {
    if (image.empty() || image.type() != CV_8UC1)
        throw std::invalid_argument("Expected a nonempty grayscale image");
    const int height = image.rows, width = image.cols;
    const double scale = std::min(1.0, static_cast<double>(config::long_side) / std::max(height, width));
    Detection detection{image, {}};
    if (scale < 1) {
        // Python's round() is half-to-even, like nearbyint in the default rounding mode.
        const cv::Size size(static_cast<int>(std::nearbyint(width * scale)),
                            static_cast<int>(std::nearbyint(height * scale)));
        cv::resize(image, detection.image, size, 0, 0, cv::INTER_AREA);
    }
    // The Python binding requests every optional output; do the same.
    std::vector<cv::Vec4f> lines;
    cv::Mat line_width, precision, nfa;
    cv::createLineSegmentDetector(cv::LSD_REFINE_STD)
        ->detect(detection.image, lines, line_width, precision, nfa);
    const double min_length =
        std::max(detection.image.rows, detection.image.cols) * config::min_length_fraction;
    for (const cv::Vec4f& line : lines) {
        const Segment segment{line[0], line[1], line[2], line[3]};
        if (norm(segment.x2 - segment.x1, segment.y2 - segment.y1) >= min_length)
            detection.segments.push_back(segment);
    }
    return detection;
}

PairSample vertical_pairs(const std::vector<Segment>& segments, int height, int width) {
    if (height <= 0 || width <= 0 ||
        !std::all_of(segments.begin(), segments.end(), [](const Segment& s) {
            return std::isfinite(s.x1) && std::isfinite(s.y1) && std::isfinite(s.x2) &&
                   std::isfinite(s.y2);
        }))
        throw std::invalid_argument("Invalid image shape or line segments");
    const double side = std::max(height, width);
    const double min_length = side * config::min_length_fraction;
    const double max_slope = std::tan(radians(config::near_vertical_deg));
    std::vector<Segment> kept;
    std::vector<double> length;
    for (const Segment& s : segments) {
        const double dx = s.x2 - s.x1, dy = s.y2 - s.y1, l = norm(dx, dy);
        if (l >= min_length && std::abs(dx) < std::abs(dy) * max_slope) {
            kept.push_back(s);
            length.push_back(l);
        }
    }
    PairSample sample = capped(kept, length, config::max_segments);
    const size_t n = sample.segments.size();
    if (n < static_cast<size_t>(config::min_inliers)) return sample;
    std::vector<double> c(n);
    for (size_t i = 0; i < n; ++i) {
        const Segment& s = sample.segments[i];
        const double mid_x = ((s.x1 + s.x2) / 2 - width / 2.0) / side;
        const double mid_y = ((s.y1 + s.y2) / 2 - height / 2.0) / side;
        const double t = (s.x2 - s.x1) / (s.y2 - s.y1);
        c[i] = -mid_x + t * mid_y;
    }
    sample.pairs = sample_pairs(
        n, [&](size_t i, size_t j) { return std::abs(c[i] - c[j]) > config::pair_min_separation; },
        config::max_pairs);
    return sample;
}

PairSample horizontal_pairs(const std::vector<Segment>& segments, int height, int width) {
    const double side = std::max(height, width);
    const double max_slope = std::tan(radians(45.0));
    std::vector<Segment> kept;
    std::vector<double> length;
    for (const Segment& raw : segments) {
        const Segment s{(raw.x1 - width / 2.0) / side, (raw.y1 - height / 2.0) / side,
                        (raw.x2 - width / 2.0) / side, (raw.y2 - height / 2.0) / side};
        const double dx = s.x2 - s.x1, dy = s.y2 - s.y1;
        if (std::abs(dy) < std::abs(dx) * max_slope) {
            kept.push_back(s);
            length.push_back(norm(dx, dy));
        }
    }
    PairSample sample = capped(kept, length, 1200);
    const size_t n = sample.segments.size();
    if (n < 8) return sample;
    std::vector<double> mid_x(n), mid_y(n);
    for (size_t i = 0; i < n; ++i) {
        const Segment& s = sample.segments[i];
        mid_x[i] = (s.x1 + s.x2) / 2;
        mid_y[i] = (s.y1 + s.y2) / 2;
    }
    sample.pairs = sample_pairs(
        n, [&](size_t i, size_t j) { return norm(mid_x[i] - mid_x[j], mid_y[i] - mid_y[j]) > .1; },
        4096);
    return sample;
}
