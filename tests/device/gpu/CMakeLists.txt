# An app that crashes the GPU, for the test plan of docs/auto-power-on.md. It
# needs a vitaGL built with `make DEPTH_STENCIL_HACK=1 NO_SPLASHSCREEN=1`:
#   cmake -S tests/device/gpu -B build/gpu -DVITAGL_DIR=<its source folder>
cmake_minimum_required(VERSION 3.10)

if(NOT DEFINED CMAKE_TOOLCHAIN_FILE)
  if(DEFINED ENV{VITASDK})
    set(CMAKE_TOOLCHAIN_FILE "$ENV{VITASDK}/share/vita.toolchain.cmake" CACHE PATH "toolchain file")
  else()
    message(FATAL_ERROR "Please define VITASDK to point to your SDK path!")
  endif()
endif()

project(vctest_gpu C CXX)
include("${VITASDK}/share/vita.cmake" REQUIRED)

set(VITAGL_DIR "" CACHE PATH "vitaGL, built with DEPTH_STENCIL_HACK=1")
if(NOT EXISTS "${VITAGL_DIR}/libvitaGL.a")
  message(FATAL_ERROR "VITAGL_DIR must have a libvitaGL.a built with DEPTH_STENCIL_HACK=1")
endif()

set(VITA_APP_NAME "GPU crash test")
set(VITA_TITLEID "VCTG00001")
set(VITA_VERSION "01.00")

add_executable(vctest_gpu main.c)
target_include_directories(vctest_gpu PRIVATE "${VITAGL_DIR}/source")
target_compile_options(vctest_gpu PRIVATE -Wall -Wextra -O2)
target_link_libraries(vctest_gpu
  "${VITAGL_DIR}/libvitaGL.a" vitashark SceShaccCgExt SceShaccCg_stub mathneon
  taihen_stub stdc++ m
  SceAppMgr_stub SceAppUtil_stub SceCommonDialog_stub SceCtrl_stub
  SceDisplay_stub SceGxm_stub SceKernelDmacMgr_stub SceSysmodule_stub
  SceTouch_stub)
vita_create_self(eboot.bin vctest_gpu UNSAFE)
vita_create_vpk(vctest_gpu.vpk ${VITA_TITLEID} eboot.bin
  VERSION ${VITA_VERSION} NAME ${VITA_APP_NAME})
