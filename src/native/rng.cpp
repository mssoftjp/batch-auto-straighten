// Port of NumPy 2.5.3 numpy/random: bit_generator.pyx (SeedSequence),
// src/pcg64/pcg64.{h,c}, src/distributions/distributions.c
// (random_bounded_uint64) and _generator.pyx (choice, _shuffle_int).
// Notices: licenses/numpy-random-LICENSE.txt
#include "rng.hpp"

#include <algorithm>
#include <array>
#include <stdexcept>

namespace {

using uint128 = unsigned __int128;

constexpr uint32_t kInitA = 0x43b0d7e5, kMultA = 0x931e8875;
constexpr uint32_t kInitB = 0x8b51f9dd, kMultB = 0x58f38ded;
constexpr uint32_t kMixMultL = 0xca01f9dd, kMixMultR = 0x4973f715;
constexpr int kXShift = 16;
constexpr size_t kPoolSize = 4;

uint32_t hashmix(uint32_t value, uint32_t& hash_const) {
    value ^= hash_const;
    hash_const *= kMultA;
    value *= hash_const;
    value ^= value >> kXShift;
    return value;
}

uint32_t mix(uint32_t x, uint32_t y) {
    uint32_t result = kMixMultL * x - kMixMultR * y;
    result ^= result >> kXShift;
    return result;
}

// SeedSequence(seed) without a spawn key: pool mixing, then generate_state.
std::vector<uint32_t> seed_state(uint64_t seed, size_t words) {
    std::vector<uint32_t> entropy{static_cast<uint32_t>(seed)};
    if (seed >> 32) entropy.push_back(static_cast<uint32_t>(seed >> 32));
    std::array<uint32_t, kPoolSize> pool{};
    uint32_t hash_const = kInitA;
    for (size_t i = 0; i < kPoolSize; ++i)
        pool[i] = hashmix(i < entropy.size() ? entropy[i] : 0, hash_const);
    for (size_t src = 0; src < kPoolSize; ++src)
        for (size_t dst = 0; dst < kPoolSize; ++dst)
            if (src != dst) pool[dst] = mix(pool[dst], hashmix(pool[src], hash_const));
    for (size_t src = kPoolSize; src < entropy.size(); ++src)
        for (size_t dst = 0; dst < kPoolSize; ++dst)
            pool[dst] = mix(pool[dst], hashmix(entropy[src], hash_const));

    std::vector<uint32_t> state(words);
    hash_const = kInitB;
    for (size_t i = 0; i < words; ++i) {
        uint32_t value = pool[i % kPoolSize];
        value ^= hash_const;
        hash_const *= kMultB;
        value *= hash_const;
        value ^= value >> kXShift;
        state[i] = value;
    }
    return state;
}

class Pcg64 {
public:
    explicit Pcg64(uint64_t seed) {
        // generate_state(4, np.uint64): little-endian pairs of 32-bit words.
        const std::vector<uint32_t> words = seed_state(seed, 8);
        uint64_t value[4];
        for (int i = 0; i < 4; ++i)
            value[i] = words[2 * i] | static_cast<uint64_t>(words[2 * i + 1]) << 32;
        const uint128 initstate = static_cast<uint128>(value[0]) << 64 | value[1];
        const uint128 initseq = static_cast<uint128>(value[2]) << 64 | value[3];
        state_ = 0;
        inc_ = initseq << 1 | 1;
        step();
        state_ += initstate;
        step();
    }

    uint64_t next64() {
        step();
        const uint64_t high = static_cast<uint64_t>(state_ >> 64);
        const unsigned rotation = static_cast<unsigned>(high >> 58);
        const uint64_t value = high ^ static_cast<uint64_t>(state_);
        return value >> rotation | value << (-rotation & 63);
    }

    uint32_t next32() {
        if (has_uint32_) {
            has_uint32_ = false;
            return uinteger_;
        }
        const uint64_t next = next64();
        has_uint32_ = true;
        uinteger_ = static_cast<uint32_t>(next >> 32);
        return static_cast<uint32_t>(next);
    }

private:
    static constexpr uint128 kMultiplier =
        static_cast<uint128>(2549297995355413924ULL) << 64 | 4865540595714422341ULL;

    void step() { state_ = state_ * kMultiplier + inc_; }

    uint128 state_ = 0, inc_ = 0;
    bool has_uint32_ = false;
    uint32_t uinteger_ = 0;
};

uint32_t bounded_lemire_uint32(Pcg64& rng, uint32_t max) {
    const uint32_t excl = max + 1;
    uint64_t m = static_cast<uint64_t>(rng.next32()) * excl;
    uint32_t leftover = static_cast<uint32_t>(m);
    if (leftover < excl) {
        const uint32_t threshold = (UINT32_MAX - max) % excl;
        while (leftover < threshold) {
            m = static_cast<uint64_t>(rng.next32()) * excl;
            leftover = static_cast<uint32_t>(m);
        }
    }
    return static_cast<uint32_t>(m >> 32);
}

uint64_t bounded_lemire_uint64(Pcg64& rng, uint64_t max) {
    const uint64_t excl = max + 1;
    uint128 m = static_cast<uint128>(rng.next64()) * excl;
    uint64_t leftover = static_cast<uint64_t>(m);
    if (leftover < excl) {
        const uint64_t threshold = (UINT64_MAX - max) % excl;
        while (leftover < threshold) {
            m = static_cast<uint128>(rng.next64()) * excl;
            leftover = static_cast<uint64_t>(m);
        }
    }
    return static_cast<uint64_t>(m >> 64);
}

// random_bounded_uint64(bitgen, 0, max, 0, use_masked=false): a value in [0, max].
uint64_t bounded(Pcg64& rng, uint64_t max) {
    if (max == 0) return 0;
    if (max <= UINT32_MAX) {
        if (max == UINT32_MAX) return rng.next32();
        return bounded_lemire_uint32(rng, static_cast<uint32_t>(max));
    }
    if (max == UINT64_MAX) return rng.next64();
    return bounded_lemire_uint64(rng, max);
}

// Shuffles data[n-1], data[n-2], ..., data[first].
void shuffle_int(Pcg64& rng, int64_t n, int64_t first, int64_t* data) {
    for (int64_t i = n - 1; i >= first; --i)
        std::swap(data[bounded(rng, static_cast<uint64_t>(i))], data[i]);
}

uint64_t gen_mask(uint64_t max) {
    uint64_t mask = max;
    for (int shift : {1, 2, 4, 8, 16, 32}) mask |= mask >> shift;
    return mask;
}

}  // namespace

std::vector<int64_t> numpy_choice(uint64_t seed, int64_t population, int64_t size) {
    if (size > population)
        throw std::invalid_argument("Cannot take a larger sample than population");
    if (size < 0) throw std::invalid_argument("negative dimensions are not allowed");
    Pcg64 rng(seed);
    constexpr int64_t kCutoff = 50;  // shuffle=True
    if (population > 10000 && size > population / kCutoff) {
        std::vector<int64_t> index(static_cast<size_t>(population));
        for (int64_t i = 0; i < population; ++i) index[i] = i;
        shuffle_int(rng, population, std::max<int64_t>(population - size, 1), index.data());
        return {index.end() - size, index.end()};
    }
    // Floyd's algorithm with an open-addressing set, then a full shuffle.
    constexpr uint64_t kEmpty = UINT64_MAX;
    const uint64_t mask = gen_mask(static_cast<uint64_t>(1.2 * static_cast<double>(size)));
    std::vector<uint64_t> hash_set(mask + 1, kEmpty);
    std::vector<int64_t> index(static_cast<size_t>(size));
    for (int64_t j = population - size; j < population; ++j) {
        const uint64_t value = bounded(rng, static_cast<uint64_t>(j));
        uint64_t loc = value & mask;
        while (hash_set[loc] != kEmpty && hash_set[loc] != value) loc = (loc + 1) & mask;
        if (hash_set[loc] == kEmpty) {
            hash_set[loc] = value;
            index[j - population + size] = static_cast<int64_t>(value);
        } else {
            loc = static_cast<uint64_t>(j) & mask;
            while (hash_set[loc] != kEmpty) loc = (loc + 1) & mask;
            hash_set[loc] = static_cast<uint64_t>(j);
            index[j - population + size] = j;
        }
    }
    shuffle_int(rng, size, 1, index.data());
    return index;
}
