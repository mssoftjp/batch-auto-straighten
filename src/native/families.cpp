#include "families.hpp"

#include <algorithm>
#include <cmath>

#include "numpy.hpp"

namespace {

constexpr double kThreshold = .7;

double norm3(double x, double y, double z) { return std::sqrt(x * x + y * y + z * z); }

struct Lines {
    Matrix lines;  // homogeneous, scaled so the first two components have unit length
    std::vector<double> mid_x, mid_y;

    // residual(v): the angle between each segment and the direction to each vanishing point.
    Matrix residual(const Matrix& vps) const {
        Matrix angle = matmul_transposed(lines, vps);
        for (size_t i = 0; i < angle.rows; ++i)
            for (size_t j = 0; j < angle.cols; ++j) {
                const double dx = vps(j, 0) - mid_x[i] * vps(j, 2);
                const double dy = vps(j, 1) - mid_y[i] * vps(j, 2);
                const double denominator = std::max(std::sqrt(dx * dx + dy * dy), 1e-9);
                const double ratio = std::min(std::max(std::abs(angle(i, j)) / denominator, 0.0), 1.0);
                angle(i, j) = degrees(std::asin(ratio));
            }
        return angle;
    }
};

double robust_term(double residual) {
    const double r = residual / kThreshold;
    return std::max(0.0, 1 - r * r);
}

Matrix row(const Vector3& v) {
    Matrix m(1, 3);
    std::copy(v.begin(), v.end(), m.data.begin());
    return m;
}

}  // namespace

std::vector<Family> horizontal_families(const PairSample& sample) {
    const size_t n = sample.segments.size();
    if (n < 8 || !sample.pairs) return {};
    Lines l{Matrix(n, 3), std::vector<double>(n), std::vector<double>(n)};
    std::vector<double> weights(n);
    for (size_t i = 0; i < n; ++i) {
        const Segment& s = sample.segments[i];
        // np.cross((x1, y1, 1), (x2, y2, 1)), then divided by the norm of its first two components.
        const double a = s.y1 - s.y2, b = s.x2 - s.x1, c = s.x1 * s.y2 - s.y1 * s.x2;
        const double scale = std::sqrt(a * a + b * b);
        l.lines(i, 0) = a / scale;
        l.lines(i, 1) = b / scale;
        l.lines(i, 2) = c / scale;
        l.mid_x[i] = (s.x1 + s.x2) / 2;
        l.mid_y[i] = (s.y1 + s.y2) / 2;
        weights[i] = std::min(sample.length[i], .2);
    }

    // Each sampled pair of segments meets at a candidate vanishing point.
    std::vector<Vector3> candidates;
    const PairSample::Pairs& pairs = *sample.pairs;
    for (size_t k = 0; k < pairs.ii.size(); ++k) {
        const size_t i = pairs.ii[k], j = pairs.jj[k];
        const double x = l.lines(i, 1) * l.lines(j, 2) - l.lines(i, 2) * l.lines(j, 1);
        const double y = l.lines(i, 2) * l.lines(j, 0) - l.lines(i, 0) * l.lines(j, 2);
        const double z = l.lines(i, 0) * l.lines(j, 1) - l.lines(i, 1) * l.lines(j, 0);
        const double length = norm3(x, y, z);
        const Vector3 vp{x / length, y / length, z / length};
        // Most plausible horizon band for a near-upright street photo.
        if (std::abs(vp[1]) < .5 * std::abs(vp[2]) + .3 * std::abs(vp[0])) candidates.push_back(vp);
    }

    std::vector<bool> active(n, true);
    std::vector<Family> out;
    std::vector<double> column(n);
    for (int iteration = 0; iteration < 4; ++iteration) {
        std::vector<double> scores;
        for (size_t start = 0; start < candidates.size(); start += 128) {
            const size_t k = std::min<size_t>(128, candidates.size() - start);
            Matrix chunk(k, 3);
            for (size_t j = 0; j < k; ++j)
                std::copy(candidates[start + j].begin(), candidates[start + j].end(), &chunk(j, 0));
            const Matrix res = l.residual(chunk);
            for (size_t j = 0; j < k; ++j) {
                for (size_t i = 0; i < n; ++i)
                    column[i] = weights[i] * (active[i] ? 1.0 : 0.0) * robust_term(res(i, j));
                // sum(axis=0) adds row by row, except over a single column, which is pairwise.
                double score = 0;
                if (k == 1) {
                    score = sum(column);
                } else {
                    for (size_t i = 0; i < n; ++i) score += column[i];
                }
                scores.push_back(score);
            }
        }
        if (scores.empty()) break;
        Vector3 v = candidates[std::max_element(scores.begin(), scores.end()) - scores.begin()];
        for (int refit = 0; refit < 5; ++refit) {
            const Matrix res = l.residual(row(v));
            Matrix weighted(n, 3);
            for (size_t i = 0; i < n; ++i) {
                const double m = robust_term(res(i, 0));
                const double root = std::sqrt(weights[i] * (active[i] ? 1.0 : 0.0) * (m * m));
                for (size_t j = 0; j < 3; ++j) weighted(i, j) = l.lines(i, j) * root;
            }
            v = last_right_singular_vector(weighted);
        }
        const Matrix res = l.residual(row(v));
        std::vector<double> family_weights;
        double low = INFINITY, high = -INFINITY;
        std::vector<size_t> members;
        for (size_t i = 0; i < n; ++i)
            if (res(i, 0) < kThreshold && active[i]) {
                members.push_back(i);
                family_weights.push_back(weights[i]);
                low = std::min(low, l.mid_x[i]);
                high = std::max(high, l.mid_x[i]);
            }
        if (members.size() < 6) break;
        out.push_back({v, sum(family_weights), static_cast<int64_t>(members.size()), high - low});
        for (size_t i : members) active[i] = false;
    }
    return out;
}
