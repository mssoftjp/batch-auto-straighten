// Reads "seed population size" lines and prints each sample on one line.
#include <cstdint>
#include <iostream>

#include "rng.hpp"

int main() {
    uint64_t seed;
    int64_t population, size;
    while (std::cin >> seed >> population >> size) {
        const char* separator = "";
        for (int64_t value : numpy_choice(seed, population, size)) {
            std::cout << separator << value;
            separator = " ";
        }
        std::cout << '\n';
    }
    return std::cin.eof() ? 0 : 1;
}
