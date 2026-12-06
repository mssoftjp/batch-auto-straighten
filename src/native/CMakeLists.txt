cmake_minimum_required(VERSION 3.20)
project(batch_auto_straighten_native LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

# The imported targets carry OpenCV's static libraries and their dependencies.
find_package(OpenCV REQUIRED COMPONENTS core imgproc imgcodecs)

# Development-only parity probe; it does not ship.
add_executable(image-analysis-probe probe.cpp segments.cpp rng.cpp)
target_include_directories(image-analysis-probe SYSTEM PRIVATE ${OpenCV_INCLUDE_DIRS})
target_link_libraries(image-analysis-probe PRIVATE ${OpenCV_LIBS})
