#pragma once

#include <cstdint>
#include <vector>

// numpy.random.default_rng(seed).choice(population, size, replace=False) as
// NumPy 2.5.3 computes it: SeedSequence, PCG64 and Generator.choice.
std::vector<int64_t> numpy_choice(uint64_t seed, int64_t population, int64_t size);
