cmake_minimum_required(VERSION 3.16)

# ESP32-S3 with MPU6050 on SDA GPIO5 / SCL GPIO6.
set(IDF_TARGET "esp32s3")
set(EXTRA_COMPONENT_DIRS "${CMAKE_CURRENT_LIST_DIR}/src")
set(COMPONENTS src)
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
project(motioncue)
