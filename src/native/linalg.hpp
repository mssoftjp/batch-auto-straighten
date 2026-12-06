// NumPy 2.5.3's float64 matmul and linalg calls, made the way NumPy makes them
// through Accelerate, so that results agree bit for bit on the same macOS.
#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <vector>

// A C-contiguous float64 array of shape (rows, cols).
struct Matrix {
    size_t rows, cols;
    std::vector<double> data;
    Matrix(size_t rows, size_t cols) : rows(rows), cols(cols), data(rows * cols) {}
    double& operator()(size_t i, size_t j) { return data[i * cols + j]; }
    double operator()(size_t i, size_t j) const { return data[i * cols + j]; }
};

using Vector3 = std::array<double, 3>;

// a @ b.T for a of shape (n, m) and b of shape (k, m): an (n, k) matrix.
Matrix matmul_transposed(const Matrix& a, const Matrix& b);
// a @ x for a of shape (n, m) and x of length m.
std::vector<double> matvec(const Matrix& a, const std::vector<double>& x);
// p @ q for two 1-D arrays of length 3.
double dot(const Vector3& p, const Vector3& q);
// np.linalg.matrix_rank(a)
int64_t matrix_rank(const Matrix& a);
// np.linalg.lstsq(a, b, rcond=None)[0]
std::vector<double> lstsq(const Matrix& a, const std::vector<double>& b);
// np.linalg.svd(a, full_matrices=False)[2][-1] for a of shape (n, 3), n >= 3.
Vector3 last_right_singular_vector(const Matrix& a);
