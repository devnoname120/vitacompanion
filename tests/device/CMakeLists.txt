# Modules that crash the console on purpose, for the test plan of
# docs/auto-power-on.md. Nothing else builds or installs them.
#   cmake -S tests/device -B build/device && cmake --build build/device
cmake_minimum_required(VERSION 3.10)

if(NOT DEFINED CMAKE_TOOLCHAIN_FILE)
  if(DEFINED ENV{VITASDK})
    set(CMAKE_TOOLCHAIN_FILE "$ENV{VITASDK}/share/vita.toolchain.cmake" CACHE PATH "toolchain file")
  else()
    message(FATAL_ERROR "Please define VITASDK to point to your SDK path!")
  endif()
endif()

project(vitacompanion_device_tests C)
include("${VITASDK}/share/vita.cmake" REQUIRED)

set(CMAKE_C_FLAGS "${CMAKE_C_FLAGS} -Wl,-q -Wall -Wextra -O2 -fno-pic -fno-PIC -std=gnu99")

# One module per test, so that the name of the file says what it does.
foreach(test fault freeze stuck alarm block latency)
  string(TOUPPER "${test}" TEST_NAME)
  if(test MATCHES "^(block|latency)$")
    add_executable(vctest_${test} storage.c)
  else()
    add_executable(vctest_${test} kernel.c)
  endif()
  target_compile_definitions(vctest_${test} PRIVATE
    __VITA_KERNEL__ TEST_${TEST_NAME})
  target_compile_options(vctest_${test} PRIVATE -mgeneral-regs-only)
  target_link_libraries(vctest_${test}
    SceCpuForDriver_stub
    SceIofilemgrForDriver_stub
    SceKernelSuspendForDriver_stub
    SceSysclibForDriver_stub
    SceSysconForDriver_stub
    SceThreadmgrForDriver_stub
    taihenForKernel_stub
    gcc)
  set_target_properties(vctest_${test} PROPERTIES LINK_FLAGS "-nostdlib")
  file(WRITE "${CMAKE_CURRENT_BINARY_DIR}/vctest_${test}.yml"
"vctest_${test}:
  attributes: 0
  version:
    major: 1
    minor: 0
  main:
    start: module_start
    stop: module_stop
")
  vita_create_self(vctest_${test}.skprx vctest_${test}
    CONFIG ${CMAKE_CURRENT_BINARY_DIR}/vctest_${test}.yml)
endforeach()

# Loaded into SceShell: one crashes it, the other disturbs the Wi-Fi.
foreach(test shell wifi)
  add_executable(vctest_${test} ${test}.c)
  target_link_libraries(vctest_${test}
    taihen_stub SceLibKernel_stub SceKernelThreadMgr_stub SceIofilemgr_stub
    SceNet_stub gcc)
  set_target_properties(vctest_${test} PROPERTIES LINK_FLAGS "-nostdlib")
  file(WRITE "${CMAKE_CURRENT_BINARY_DIR}/vctest_${test}.yml"
"vctest_${test}:
  attributes: 0
  version:
    major: 1
    minor: 0
  main:
    start: module_start
    stop: module_stop
")
  vita_create_self(vctest_${test}.suprx vctest_${test}
    CONFIG ${CMAKE_CURRENT_BINARY_DIR}/vctest_${test}.yml)
endforeach()
