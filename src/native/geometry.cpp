#include "geometry.hpp"

#include <algorithm>
#include <cmath>

#include "linalg.hpp"
#include "model.hpp"
#include "numpy.hpp"

GeometryEstimate estimate_geometry(const PairSample& sample, int height, int width) {
    const size_t n = sample.segments.size();
    auto unavailable = [&](const char* reason) {
        return GeometryEstimate{"abstain", {}, {}, {}, 0, 0, static_cast<int64_t>(n), 0, reason};
    };
    if (n < static_cast<size_t>(config::min_inliers) || !sample.pairs)
        return unavailable("insufficient_vertical_segments");
    const double side = std::max(height, width);
    std::vector<double> mid_x(n), t(n), c(n), weights(n), atan_t(n);
    for (size_t i = 0; i < n; ++i) {
        const Segment& s = sample.segments[i];
        mid_x[i] = ((s.x1 + s.x2) / 2 - width / 2.0) / side;
        const double mid_y = ((s.y1 + s.y2) / 2 - height / 2.0) / side;
        t[i] = (s.x2 - s.x1) / (s.y2 - s.y1);
        c[i] = -mid_x[i] + t[i] * mid_y;
        weights[i] = std::min(sample.length[i] / side, 0.2);
        atan_t[i] = std::atan(t[i]);
    }

    // Candidate vanishing points: every sampled pair, then every single segment.
    const PairSample::Pairs& pairs = *sample.pairs;
    std::vector<double> p, q;
    const double max_p = std::tan(radians(config::max_correction_deg));
    auto add = [&](double pk, double qk) {
        if (std::abs(pk) < max_p && std::abs(qk) < config::max_inverse_vp_distance) {
            p.push_back(pk);
            q.push_back(qk);
        }
    };
    for (size_t k = 0; k < pairs.ii.size(); ++k) {
        const size_t i = pairs.ii[k], j = pairs.jj[k];
        const double qk = (t[i] - t[j]) / (c[i] - c[j]);
        add(t[i] - c[i] * qk, qk);
    }
    for (size_t i = 0; i < n; ++i) add(t[i], 0.0);
    if (p.empty()) return unavailable("no_admissible_vanishing_point");

    const double threshold = config::residual_deg;
    double best_score = -1.0, best_p = 0, best_q = 0;
    std::vector<double> scores, column(n);
    for (size_t start = 0; start < p.size(); start += 128) {
        const size_t k = std::min<size_t>(128, p.size() - start);
        scores.assign(k, 0.0);
        for (size_t j = 0; j < k; ++j) {
            for (size_t i = 0; i < n; ++i) {
                const double r =
                    degrees(atan_t[i] - std::atan(p[start + j] + c[i] * q[start + j])) / threshold;
                column[i] = weights[i] * std::max(0.0, 1 - r * r);
            }
            // sum(axis=0) adds row by row, except over a single column, which is pairwise.
            if (k == 1) {
                scores[j] = sum(column);
            } else {
                for (size_t i = 0; i < n; ++i) scores[j] += column[i];
            }
        }
        const size_t best = std::max_element(scores.begin(), scores.end()) - scores.begin();
        if (scores[best] > best_score) {
            best_score = scores[best];
            best_p = p[start + best];
            best_q = q[start + best];
        }
    }

    Matrix design(n, 2);
    for (size_t i = 0; i < n; ++i) {
        design(i, 0) = 1.0;
        design(i, 1) = c[i];
    }
    std::vector<double> params{best_p, best_q};
    auto residuals = [&] {
        std::vector<double> fit = matvec(design, params), residual(n);
        for (size_t i = 0; i < n; ++i) residual[i] = degrees(atan_t[i] - std::atan(fit[i]));
        return residual;
    };
    for (int64_t iteration = 0; iteration < config::iterations; ++iteration) {
        const std::vector<double> residual = residuals();
        Matrix weighted(n, 2);
        std::vector<double> target(n);
        for (size_t i = 0; i < n; ++i) {
            const double r = residual[i] / threshold, m = std::max(0.0, 1 - r * r);
            const double root = std::sqrt(weights[i] * (m * m));
            weighted(i, 0) = design(i, 0) * root;
            weighted(i, 1) = design(i, 1) * root;
            target[i] = t[i] * root;
        }
        if (matrix_rank(weighted) < 2) return unavailable("degenerate_spatial_support");
        params = lstsq(weighted, target);
    }
    const std::vector<double> residual = residuals();
    std::vector<double> inlier_weights;
    int64_t inliers = 0;
    double low = INFINITY, high = -INFINITY;
    for (size_t i = 0; i < n; ++i) {
        if (std::abs(residual[i]) < threshold) {
            ++inliers;
            inlier_weights.push_back(weights[i]);
            low = std::min(low, mid_x[i]);
            high = std::max(high, mid_x[i]);
        }
    }
    const double support = sum(inlier_weights) / sum(weights);
    const double span = inliers ? high - low : 0.0;
    const double angle = degrees(std::atan(params[0]));
    const bool accepted = inliers >= config::min_inliers && support >= config::min_support &&
                          span >= config::min_x_span && std::abs(angle) < config::max_correction_deg &&
                          std::abs(params[1]) < config::max_inverse_vp_distance;
    return GeometryEstimate{accepted ? "candidate" : "abstain",
                            accepted ? std::optional<double>(angle) : std::nullopt,
                            angle,
                            params[1],
                            support,
                            inliers,
                            static_cast<int64_t>(n),
                            span,
                            accepted ? "supported_geometry" : "insufficient_or_implausible_geometry"};
}
