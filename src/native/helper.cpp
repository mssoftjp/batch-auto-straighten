// image-analysis-helper --id ID --image PATH --output PATH
//
// Analyses one rendered preview and writes the JSON payload Lightroom reads
// (src/lightroom/HelperProtocol.lua) to PATH. Every analysis failure is an
// error payload with exit status 0; only invalid arguments and an unwritable
// output exit non-zero. SIGALRM's default action ends a run after 15 seconds,
// which Lightroom reports as a timeout.
#include <signal.h>
#include <unistd.h>

#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <map>
#include <string>
#include <system_error>

#include "payload.hpp"

namespace {

namespace fs = std::filesystem;

constexpr unsigned kProcessLimitSeconds = 15;

// Path.resolve(): absolute, with every existing symbolic link followed.
fs::path resolved(const fs::path& path) {
    std::error_code error;
    const fs::path absolute = fs::absolute(path, error);
    const fs::path canonical = fs::weakly_canonical(absolute, error);
    return error ? absolute.lexically_normal() : canonical;
}

// Creates a new file beside output, then renames it over output, so a link at
// output is replaced rather than followed and readers never see a partial file.
void write_replacing(const fs::path& output, const std::string& text) {
    const fs::path directory = output.has_parent_path() ? output.parent_path() : fs::path(".");
    std::string temporary = (directory / ".image-analysis-XXXXXX").string();
    const int fd = mkstemp(temporary.data());
    if (fd < 0) throw std::system_error(errno, std::generic_category(), directory.string());
    size_t written = 0;
    while (written < text.size()) {
        const ssize_t n = write(fd, text.data() + written, text.size() - written);
        if (n < 0 && errno == EINTR) continue;
        if (n < 0) break;
        written += static_cast<size_t>(n);
    }
    const int saved = written < text.size() ? errno : 0;
    if (close(fd) != 0 || saved != 0 || rename(temporary.c_str(), output.c_str()) != 0) {
        const int code = saved ? saved : errno;
        unlink(temporary.c_str());
        throw std::system_error(code, std::generic_category(), output.string());
    }
}

int usage(const char* message) {
    std::fprintf(stderr, "usage: image-analysis-helper --id ID --image PATH --output PATH\n%s\n", message);
    return 2;
}

}  // namespace

int main(int argc, char** argv) {
    // The deadline comes first and keeps the default action, even when the
    // parent ignored or blocked SIGALRM.
    signal(SIGALRM, SIG_DFL);
    sigset_t alarm_only;
    sigemptyset(&alarm_only);
    sigaddset(&alarm_only, SIGALRM);
    sigprocmask(SIG_UNBLOCK, &alarm_only, nullptr);
    alarm(kProcessLimitSeconds);

    std::map<std::string, std::string> options;
    for (int i = 1; i < argc; i += 2) {
        const std::string name = argv[i];
        if (name != "--id" && name != "--image" && name != "--output") return usage("unknown argument");
        if (i + 1 >= argc) return usage("missing value");
        if (!options.emplace(name, argv[i + 1]).second) return usage("repeated argument");
    }
    if (options.size() != 3) return usage("missing argument");
    const std::string& id = options["--id"];
    const std::string& image = options["--image"];
    const fs::path output = options["--output"];
    if (resolved(output) == resolved(fs::path(image))) {
        std::fputs("Output must not overwrite an input\n", stderr);
        return 1;
    }
    const std::string payload =
        analyze(id, [&] { return detect_segments(read_grayscale(image)); }) + "\n";
    try {
        write_replacing(output, payload);
    } catch (const std::exception& error) {
        std::fprintf(stderr, "Cannot write the result: %s\n", error.what());
        return 1;
    }
    alarm(0);
    return 0;
}
