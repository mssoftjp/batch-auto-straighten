#pragma once

#include <charconv>
#include <cmath>
#include <cstdio>
#include <stdexcept>
#include <string>

// A JSON string; bytes outside ASCII pass through unchanged.
inline std::string json_string(const std::string& text) {
    std::string json = "\"";
    for (unsigned char c : text) {
        if (c == '"' || c == '\\') {
            json += '\\';
            json += static_cast<char>(c);
        } else if (c < 0x20) {
            char escape[7];
            std::snprintf(escape, sizeof escape, "\\u%04x", c);
            json += escape;
        } else {
            json += static_cast<char>(c);
        }
    }
    return json + "\"";
}

// The shortest text that reads back as the same double; JSON has no NaN or infinity.
inline std::string json_number(double value) {
    if (!std::isfinite(value)) throw std::domain_error("Out of range float values are not JSON compliant");
    char text[32];
    return std::string(text, std::to_chars(text, text + sizeof text, value).ptr);
}
