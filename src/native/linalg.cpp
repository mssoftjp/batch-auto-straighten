// Each call mirrors numpy/_core/src/umath/matmul.cpp.src or
// numpy/linalg/umath_linalg.cpp in NumPy 2.5.3: the same BLAS or LAPACK
// routine (NumPy links the ILP64 interface), arguments, layout and workspace query.
#include "linalg.hpp"

#include <Accelerate/Accelerate.h>

#include <algorithm>
#include <limits>
#include <stdexcept>

namespace {

using Int = __LAPACK_int;

// NumPy passes LAPACK a column-major copy.
std::vector<double> fortran(const Matrix& a) {
    std::vector<double> copy(a.rows * a.cols);
    for (size_t i = 0; i < a.rows; ++i)
        for (size_t j = 0; j < a.cols; ++j) copy[i + j * a.rows] = a(i, j);
    return copy;
}

// dgesdd with JOBZ 'N' or 'S'; returns the singular values and fills vt when 'S'.
std::vector<double> gesdd(const Matrix& a, char jobz, std::vector<double>* vt, Int* ldvt) {
    Int m = static_cast<Int>(a.rows), n = static_cast<Int>(a.cols);
    Int k = std::min(m, n), lda = std::max<Int>(m, 1), ldu = std::max<Int>(m, 1), info = 0;
    *ldvt = std::max<Int>(jobz == 'S' ? k : 0, 1);
    std::vector<double> f = fortran(a), s(k), u(jobz == 'S' ? m * k : 1);
    vt->assign(jobz == 'S' ? k * n : 1, 0.0);
    std::vector<Int> iwork(8 * static_cast<size_t>(k));
    double query = 0;
    Int lwork = -1;
    dgesdd_(&jobz, &m, &n, f.data(), &lda, s.data(), u.data(), &ldu, vt->data(), ldvt, &query,
            &lwork, iwork.data(), &info);
    if (info == 0) {
        lwork = std::max<Int>(static_cast<Int>(query), 1);
        std::vector<double> work(lwork);
        dgesdd_(&jobz, &m, &n, f.data(), &lda, s.data(), u.data(), &ldu, vt->data(), ldvt,
                work.data(), &lwork, iwork.data(), &info);
    }
    if (info < 0) throw std::logic_error("dgesdd rejected an argument");
    if (info > 0) throw std::runtime_error("SVD did not converge");
    return s;
}

}  // namespace

Matrix matmul_transposed(const Matrix& a, const Matrix& b) {
    if (a.cols != b.cols) throw std::invalid_argument("matmul: shapes do not align");
    Matrix out(a.rows, b.rows);
    const Int n = static_cast<Int>(a.rows), k = static_cast<Int>(b.rows), m = static_cast<Int>(a.cols);
    if (k == 1)  // matrix @ vector: NumPy switches to gemv
        cblas_dgemv(CblasColMajor, CblasTrans, m, n, 1.0, a.data.data(), m, b.data.data(), 1, 0.0,
                    out.data.data(), 1);
    else
        cblas_dgemm(CblasRowMajor, CblasNoTrans, CblasTrans, n, k, m, 1.0, a.data.data(), m,
                    b.data.data(), m, 0.0, out.data.data(), k);
    return out;
}

std::vector<double> matvec(const Matrix& a, const std::vector<double>& x) {
    if (a.cols != x.size()) throw std::invalid_argument("matmul: shapes do not align");
    std::vector<double> out(a.rows);
    const Int n = static_cast<Int>(a.rows), m = static_cast<Int>(a.cols);
    cblas_dgemv(CblasColMajor, CblasTrans, m, n, 1.0, a.data.data(), m, x.data(), 1, 0.0,
                out.data(), 1);
    return out;
}

double dot(const Vector3& p, const Vector3& q) { return 0. + cblas_ddot(3, p.data(), 1, q.data(), 1); }

int64_t matrix_rank(const Matrix& a) {
    std::vector<double> vt;
    Int ldvt;
    const std::vector<double> s = gesdd(a, 'N', &vt, &ldvt);
    const double rtol = std::max(a.rows, a.cols) * std::numeric_limits<double>::epsilon();
    const double tol = std::max(0.0, *std::max_element(s.begin(), s.end())) * rtol;
    return std::count_if(s.begin(), s.end(), [&](double value) { return value > tol; });
}

std::vector<double> lstsq(const Matrix& a, const std::vector<double>& b) {
    if (a.rows != b.size()) throw std::invalid_argument("Incompatible dimensions");
    Int m = static_cast<Int>(a.rows), n = static_cast<Int>(a.cols), nrhs = 1;
    Int lda = std::max<Int>(m, 1), ldb = std::max<Int>(std::max(m, n), 1), rank = 0, info = 0;
    std::vector<double> f = fortran(a), x(ldb, 0.0), s(std::min(m, n));
    std::copy(b.begin(), b.end(), x.begin());
    double rcond = std::numeric_limits<double>::epsilon() * std::max(m, n);
    double query = 0;
    Int iquery = 0, lwork = -1;
    dgelsd_(&m, &n, &nrhs, f.data(), &lda, x.data(), &ldb, s.data(), &rcond, &rank, &query, &lwork,
            &iquery, &info);
    if (info == 0) {
        lwork = static_cast<Int>(query);
        std::vector<double> work(lwork);
        std::vector<Int> iwork(iquery);
        dgelsd_(&m, &n, &nrhs, f.data(), &lda, x.data(), &ldb, s.data(), &rcond, &rank,
                work.data(), &lwork, iwork.data(), &info);
    }
    if (info < 0) throw std::logic_error("dgelsd rejected an argument");
    if (info > 0) throw std::runtime_error("SVD did not converge in Linear Least Squares");
    x.resize(n);
    return x;
}

Vector3 last_right_singular_vector(const Matrix& a) {
    if (a.cols != 3 || a.rows < 3) throw std::invalid_argument("Expected an (n, 3) matrix, n >= 3");
    std::vector<double> vt;
    Int ldvt;
    gesdd(a, 'S', &vt, &ldvt);
    return {vt[2], vt[2 + ldvt], vt[2 + 2 * ldvt]};
}
