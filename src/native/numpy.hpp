// Float64 semantics of the NumPy 2.5.3 and Python operations the reference uses,
// where they differ from the obvious C++.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdio>
#include <cstdlib>
#include <vector>

inline double radians(double degrees) { return degrees * (M_PI / 180.0); }
inline double degrees(double radians) { return radians * (180.0 / M_PI); }

// np.maximum, np.minimum and np.clip propagate NaN; std::max and std::min do not.
inline double maximum(double a, double b) { return std::isnan(a) || std::isnan(b) ? NAN : std::max(a, b); }
inline double minimum(double a, double b) { return std::isnan(a) || std::isnan(b) ? NAN : std::min(a, b); }
inline double clip(double x, double low, double high) { return minimum(maximum(x, low), high); }

// np.argmax: the first NaN, otherwise the first largest value.
inline size_t argmax(const std::vector<double>& values) {
    size_t best = 0;
    for (size_t i = 0; i < values.size(); ++i) {
        if (std::isnan(values[i])) return i;
        if (values[i] > values[best]) best = i;
    }
    return best;
}

// a % b for floats: floored, and a zero result takes the divisor's sign.
inline double floor_mod(double a, double b) {
    double mod = std::fmod(a, b);
    if (mod == 0) return std::copysign(0.0, b);
    if ((b < 0) != (mod < 0)) mod += b;
    return mod;
}

// NumPy's pairwise summation, as ndarray.sum() runs it on contiguous float64.
inline double pairwise_sum(const double* a, size_t n) {
    if (n < 8) {
        double sum = 0.;
        for (size_t i = 0; i < n; ++i) sum += a[i];
        return sum;
    }
    if (n <= 128) {
        double r[8];
        for (size_t j = 0; j < 8; ++j) r[j] = a[j];
        size_t i = 8;
        for (; i < n - n % 8; i += 8)
            for (size_t j = 0; j < 8; ++j) r[j] += a[i + j];
        double sum = ((r[0] + r[1]) + (r[2] + r[3])) + ((r[4] + r[5]) + (r[6] + r[7]));
        for (; i < n; ++i) sum += a[i];
        return sum;
    }
    size_t half = n / 2;
    half -= half % 8;
    return pairwise_sum(a, half) + pairwise_sum(a + half, n - half);
}

// a.sum() of a 1-D array: the reduction starts from 0.0.
inline double sum(const std::vector<double>& a) { return 0. + pairwise_sum(a.data(), a.size()); }

// Python's round(x, 1), which rounds the exact binary value correctly, as printf does.
inline double round1(double x) {
    char text[512];
    std::snprintf(text, sizeof text, "%.1f", x);
    return std::strtod(text, nullptr);
}

// x ** 2 on a Python or NumPy float scalar calls libm's pow, which is not
// always x * x. Calling through a volatile pointer keeps the compiler from
// rewriting it as a multiplication.
inline double scalar_square(double x) {
    static double (*volatile const libm_pow)(double, double) = std::pow;
    return libm_pow(x, 2.0);
}
