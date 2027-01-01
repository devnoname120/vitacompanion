cmake_minimum_required(VERSION 3.10)

if(NOT DEFINED CMAKE_TOOLCHAIN_FILE)
  if(DEFINED ENV{VITASDK})
    set(CMAKE_TOOLCHAIN_FILE "$ENV{VITASDK}/share/vita.toolchain.cmake" CACHE PATH "toolchain file")
  else()
    message(FATAL_ERROR "Please define VITASDK to point to your SDK path!")
  endif()
endif()


project(vitacompanion)
enable_language(ASM)
include("${VITASDK}/share/vita.cmake" REQUIRED)

set(VITACOMPANION_FTP_PORT 1337 CACHE STRING "FTP control port")
set(VITACOMPANION_CMD_PORT 1338 CACHE STRING "Command server port")
set(VITACOMPANION_MODULE_NAME "vitacompanion" CACHE STRING "Vita module name")
option(VITACOMPANION_ENABLE_LOGGING
  "Compile VitaCompanion and FTP logging support" OFF)

if(VITACOMPANION_ENABLE_LOGGING)
  set(VITACOMPANION_LOGGING_VALUE 1)
else()
  set(VITACOMPANION_LOGGING_VALUE 0)
endif()

if(NOT VITACOMPANION_FTP_PORT MATCHES "^[0-9]+$" OR
   VITACOMPANION_FTP_PORT LESS 1 OR VITACOMPANION_FTP_PORT GREATER 65535)
  message(FATAL_ERROR "VITACOMPANION_FTP_PORT must be between 1 and 65535")
endif()
if(NOT VITACOMPANION_CMD_PORT MATCHES "^[0-9]+$" OR
   VITACOMPANION_CMD_PORT LESS 1 OR VITACOMPANION_CMD_PORT GREATER 65535)
  message(FATAL_ERROR "VITACOMPANION_CMD_PORT must be between 1 and 65535")
endif()
if(NOT VITACOMPANION_MODULE_NAME MATCHES "^[A-Za-z0-9_]+$")
  message(FATAL_ERROR "VITACOMPANION_MODULE_NAME must contain only letters, digits, and underscores")
endif()

set(CMAKE_C_FLAGS "${CMAKE_C_FLAGS} -Wl,-q -Wall -O3 -fno-pic -fno-PIC -std=gnu99")
set(CMAKE_CXX_FLAGS "${CMAKE_CXX_FLAGS} -std=c++11 -fno-rtti -fno-exceptions")

include_directories(
  ${CMAKE_SOURCE_DIR}/include
  ${CMAKE_SOURCE_DIR}/vendor/libftpvita
)

link_directories(
  ${CMAKE_CURRENT_BINARY_DIR}
)

add_library(ftpvita STATIC
        vendor/libftpvita/ftpvita.c
        vendor/libftpvita/ftpvita.h
        vendor/libftpvita/ftpvita_io.c
        vendor/libftpvita/ftpvita_io.h
        vendor/libftpvita/ftpvita_path.c
        vendor/libftpvita/ftpvita_path.h
        vendor/libftpvita/ftpvita_protocol.c
        vendor/libftpvita/ftpvita_protocol.h
        vendor/libftpvita/transfer_pool.c
        vendor/libftpvita/transfer_pool.h
        vendor/libftpvita/unicode_upper_table.h)

add_executable(vitacompanion_kernel
        kernel/main.c
        kernel/input_wake.h
        kernel/module.c
        kernel/module.h
        kernel/button.c
        kernel/button.h
        kernel/panel.c
        kernel/panel.h
        kernel/reboot.c
        kernel/reboot.h
        kernel/recording.c
        kernel/recording.h
        kernel/recover.c
        kernel/recover.h
        kernel/syscon.c
        kernel/syscon.h
        kernel/threadmgr_event_flag_list.S
        kernel/ctrl_active_process.S
        kernel/touch_patch.c
        kernel/usb.c
        kernel/usb.h)

target_compile_definitions(vitacompanion_kernel PRIVATE
  __VITA_KERNEL__
  VITACOMPANION_USER_MODULE="${VITACOMPANION_MODULE_NAME}"
)

# The kernel must not touch the floating point registers of the caller.
target_compile_options(vitacompanion_kernel PRIVATE
  $<$<COMPILE_LANGUAGE:C>:-mgeneral-regs-only>
)

target_link_libraries(vitacompanion_kernel
  taihenForKernel_stub
  taihenModuleUtils_stub
  SceCtrlForDriver_stub
  SceKernelSuspendForDriver_stub
  SceSysmemForDriver_stub
  SceModulemgrForDriver_stub
  SceSysconForDriver_stub
  SceThreadmgrForDriver_stub
  SceRtcForDriver_stub
  ScePowerForDriver_stub
  SceDebugForDriver_stub
  SceDipswForDriver_stub
  SceIofilemgrForDriver_stub
  SceCpuForDriver_stub
  SceSysclibForDriver_stub
  SceUdcdForDriver_stub
  gcc
)

set_target_properties(vitacompanion_kernel
  PROPERTIES LINK_FLAGS "-nostdlib"
)

vita_create_self(vitacompanion_kernel.skprx vitacompanion_kernel
  CONFIG ${CMAKE_SOURCE_DIR}/kernel/vitacompanion_kernel.yml
)
vita_create_stubs(vitacompanion_kernel_stubs vitacompanion_kernel
  ${CMAKE_SOURCE_DIR}/kernel/vitacompanion_kernel.yml KERNEL
)

add_executable(vitacompanion
        src/main.c
        src/main.h
        src/heap.c
        src/heap.h
        src/log.c
        src/log.h
        src/cmd.c
        src/cmd.h
        src/cmd_dispatch.c
        src/config.c
        src/config.h
        src/net.c
        src/net.h
        src/nosleep.c
        src/nosleep.h
        src/parser.c
        src/parser.h
        src/plugin.c
        src/promote.c
        src/promote.h
        src/promote_head_template.c
        src/promote_head_template.h
        src/reboot.c
        src/reboot.h
        src/record.c
        src/record.h
        src/record_format.c
        src/recover.c
        src/recover.h
        src/command_limits.h
        src/screenshot.c
        src/screenshot.h
        src/screenshot_resolve.c
        src/screenshot_resolve.h
        src/settings.c
        src/settings.h
        src/syscon.c
        src/sha1.c
        src/sha1.h
        src/input.c
        src/input.h
        src/input_parse.c
        src/usb.c
        src/usb.h
        src/version.c
        src/wifi.c
        src/wifi.h
        src/version.h
        src/cmd_definitions.c
        src/cmd_definitions.h)

target_compile_definitions(ftpvita PRIVATE
  FTP_PORT=${VITACOMPANION_FTP_PORT}
  FTPVITA_ENABLE_LOGGING=${VITACOMPANION_LOGGING_VALUE}
)
target_compile_definitions(vitacompanion PRIVATE
  CMD_PORT=${VITACOMPANION_CMD_PORT}
  ENABLE_LOGGING=${VITACOMPANION_LOGGING_VALUE}
)

add_dependencies(vitacompanion vitacompanion_kernel_stubs)

target_link_libraries(vitacompanion
  taihen_stub
  ftpvita
  k
  gcc
  SceLibKernel_stub_weak
  SceSysmem_stub
  SceNet_stub_weak
  SceNetCtl_stub_weak
  SceSysmodule_stub
  SceKernelThreadMgr_stub_weak
  SceIofilemgr_stub_weak
  SceRtc_stub_weak
  SceAppMgr_stub
  SceKernelModulemgr_stub
  SceProcessmgr_stub_weak
  ScePower_stub
  ${CMAKE_CURRENT_BINARY_DIR}/libvitacompanion_kernel_stub.a
)

# vita-elf-create needs about 2 KiB of room between the code and the data.
set_target_properties(vitacompanion
  PROPERTIES LINK_FLAGS "-nostdlib -Wl,--defsym=__sce_headroom=0x1000"
)

file(READ "${CMAKE_SOURCE_DIR}/vitacompanion.yml" VITACOMPANION_EXPORTS)
string(REGEX REPLACE "^vitacompanion:"
  "${VITACOMPANION_MODULE_NAME}:"
  VITACOMPANION_EXPORTS "${VITACOMPANION_EXPORTS}")
set(VITACOMPANION_EXPORTS_FILE
  "${CMAKE_CURRENT_BINARY_DIR}/${VITACOMPANION_MODULE_NAME}.yml")
file(WRITE "${VITACOMPANION_EXPORTS_FILE}" "${VITACOMPANION_EXPORTS}")

vita_create_self(${VITACOMPANION_MODULE_NAME}.suprx vitacompanion
  UNSAFE
  CONFIG ${VITACOMPANION_EXPORTS_FILE}
)

# The page in the Settings app. Optional, and only loaded there.
add_executable(vitacompanion_settings settings/main.c)
target_compile_options(vitacompanion_settings PRIVATE -Os -Wextra)
add_dependencies(vitacompanion_settings vitacompanion_kernel_stubs)
target_link_libraries(vitacompanion_settings
  taihen_stub
  SceLibKernel_stub
  SceSysmem_stub
  ${CMAKE_CURRENT_BINARY_DIR}/libvitacompanion_kernel_stub.a
  gcc
)
set_target_properties(vitacompanion_settings PROPERTIES LINK_FLAGS "-nostdlib")
vita_create_self(vitacompanion_settings.suprx vitacompanion_settings
  UNSAFE
  CONFIG ${CMAKE_SOURCE_DIR}/settings/vitacompanion_settings.yml
)
