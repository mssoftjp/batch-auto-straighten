cmake_minimum_required(VERSION 3.20)
project(batch_auto_straighten_native LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

# The imported targets carry OpenCV's static libraries and their dependencies.
find_package(OpenCV REQUIRED COMPONENTS core imgproc imgcodecs)
find_package(Python3 REQUIRED COMPONENTS Interpreter)

# The model JSON is the only source of the coefficients and the geometry configuration.
set(REFERENCE ${CMAKE_CURRENT_SOURCE_DIR}/../batch_auto_straighten)
set(GENERATOR ${CMAKE_CURRENT_SOURCE_DIR}/../../scripts/generate-native-model.py)
set(GENERATED ${CMAKE_CURRENT_BINARY_DIR}/generated)
add_custom_command(
    OUTPUT ${GENERATED}/model.hpp
    COMMAND Python3::Interpreter ${GENERATOR} ${GENERATED}/model.hpp
    DEPENDS ${GENERATOR} ${REFERENCE}/models/image-analysis-v1.json ${REFERENCE}/image_analysis.py
            ${REFERENCE}/image_features.py ${REFERENCE}/image_geometry.py
    VERBATIM)

add_library(image-analysis STATIC segments.cpp rng.cpp linalg.cpp geometry.cpp families.cpp
            distributions.cpp features.cpp prediction.cpp payload.cpp ${GENERATED}/model.hpp)
target_include_directories(image-analysis PUBLIC ${GENERATED})
target_include_directories(image-analysis SYSTEM PUBLIC ${OpenCV_INCLUDE_DIRS})
# NumPy calls Accelerate's BLAS and LAPACK through the ILP64 interface; so does the port.
target_compile_definitions(image-analysis PRIVATE ACCELERATE_NEW_LAPACK ACCELERATE_LAPACK_ILP64)
target_link_libraries(image-analysis PUBLIC ${OpenCV_LIBS} "-framework Accelerate")

# Development-only parity probe; it does not ship.
add_executable(image-analysis-probe probe.cpp)
target_link_libraries(image-analysis-probe PRIVATE image-analysis)

# The helper Lightroom runs. Unused code, the debug map, which records build
# paths, and frameworks it never calls (OpenCV adds AppKit) are left out.
add_executable(image-analysis-helper helper.cpp)
target_link_libraries(image-analysis-helper PRIVATE image-analysis)
target_link_options(image-analysis-helper PRIVATE -dead_strip -Wl,-dead_strip_dylibs -Wl,-S)
