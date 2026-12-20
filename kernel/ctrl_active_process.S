.arch armv7a

/* Native SceCtrl active-input PID query, verified in the firmware exports.
 * Not declared/named by the public SDK. int function(SceUID *pid). */
.section .vitalink.fstubs.SceCtrlForDriver,"ax",%progbits
    .align 4
    .global vitacompanion_ctrl_get_active_process
    .type vitacompanion_ctrl_get_active_process, %function
vitacompanion_ctrl_get_active_process:
    .word 0x00010000
    .word 0x7823A5D1
    .word 0xDA07E970
    .align 4
