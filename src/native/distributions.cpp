#include "distributions.hpp"

#include <algorithm>
#include <cmath>
#include <numeric>
#include <stdexcept>
#include <string>

#include "numpy.hpp"

namespace {

// np.arange(-cap, cap + .025, .05): NumPy stores start and start + step, then
// fills start + i * delta with a fused multiply-add.
std::vector<double> grid(int cap) {
    const double start = -cap, stop = cap + .025, step = .05;
    const size_t length = static_cast<size_t>(std::ceil((stop - start) / step));
    std::vector<double> values{start, start + step};
    const double delta = values[1] - start;
    for (size_t i = 2; i < length; ++i) values.push_back(std::fma(static_cast<double>(i), delta, start));
    return values;
}

AngleStatistics statistics(const std::vector<double>& angles, const std::vector<double>& length,
                           int cap) {
    std::vector<double> a, weight;
    for (size_t i = 0; i < angles.size(); ++i)
        if (std::abs(angles[i]) < cap) {
            a.push_back(angles[i]);
            weight.push_back(minimum(length[i], .2));
        }
    if (a.empty()) return {0., 0., 0., 0.};
    const size_t m = a.size();
    const double total = sum(weight);

    std::vector<double> products(m);
    for (size_t i = 0; i < m; ++i) products[i] = a[i] * weight[i];
    const double mean = sum(products) / total;

    // NumPy's default argsort is not stable. Reordering equal angles changes only the
    // rounding of the cumulative weights, so the median can differ only when half the
    // total falls within that rounding of a cumulative weight.
    std::vector<size_t> order(m);
    std::iota(order.begin(), order.end(), 0);
    std::stable_sort(order.begin(), order.end(), [&](size_t i, size_t j) { return a[i] < a[j]; });
    const double half = total / 2;
    double cumulative = 0;
    size_t index = 0;
    while (index < m && (cumulative += weight[order[index]]) < half) ++index;
    if (index == m)
        throw std::out_of_range("index " + std::to_string(m) + " is out of bounds for axis 0 with size " +
                                std::to_string(m));
    const double median = a[order[index]];

    const std::vector<double> g = grid(cap);
    std::vector<double> score(g.size(), 0.0);
    for (size_t i = 0; i < m; ++i)
        for (size_t k = 0; k < g.size(); ++k) {
            const double r = (a[i] - g[k]) / .5;
            score[k] += std::exp(-.5 * (r * r)) * weight[i];
        }
    const double mode = g[argmax(score)];
    std::vector<double> near;
    for (size_t i = 0; i < m; ++i)
        if (std::abs(a[i] - mode) < .5) near.push_back(weight[i]);
    return {mean, median, mode, sum(near) / total};
}

}  // namespace

LineDistributions line_distributions(const std::vector<Segment>& segments, int height, int width) {
    const double side = std::max(height, width);
    std::vector<double> length, horizontal, vertical;
    for (const Segment& s : segments) {
        const double dx = s.x2 - s.x1, dy = s.y2 - s.y1;
        length.push_back(std::sqrt(dx * dx + dy * dy) / side);
        const double raster = floor_mod(degrees(std::atan2(dy, dx)) + 90, 180) - 90;
        horizontal.push_back(-raster);
        vertical.push_back(raster > 0 ? 90 - raster : -90 - raster);
    }
    LineDistributions out{};
    for (size_t c = 0; c < kDistributionCaps.size(); ++c) {
        out.horizontal[c] = statistics(horizontal, length, kDistributionCaps[c]);
        out.vertical[c] = statistics(vertical, length, kDistributionCaps[c]);
    }
    return out;
}
