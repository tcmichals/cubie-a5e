/*
 * main.cpp - XuanTie E906 RISC-V Example Application
 *
 * Demonstrates:
 * 1. C++ HAL integration (hal::Timer)
 * 2. RemoteProc Resource Table initialization
 * 3. 1-second periodic trace heartbeat updating /sys/kernel/debug/remoteproc0/trace0
 */

#include <stdint.h>
#include <stdbool.h>
#include "hal/timer.hpp"

extern "C" {
    void trace_init(void);
    void trace_puts(const char *s);
}

static void put_uint(uint32_t val) {
    char buf[12];
    int idx = 0;
    if (val == 0) {
        trace_puts("0");
        return;
    }
    while (val > 0) {
        buf[idx++] = '0' + (val % 10);
        val /= 10;
    }
    for (int i = idx - 1; i >= 0; i--) {
        char c[2] = {buf[i], '\0'};
        trace_puts(c);
    }
}

int main(void) {
#ifdef CORE_E902
    volatile uint32_t *sram_counter = (volatile uint32_t *)0x40010004; /* host 0x00050004 */
#else
    volatile uint32_t *sram_counter = (volatile uint32_t *)0x00050004;
#endif
    volatile uint32_t *dram_counter = (volatile uint32_t *)0x4E010004;

    // 1. Initialize remoteproc trace buffer
    trace_init();
    trace_puts("================================================================\n");
#ifdef CORE_E902
    trace_puts("  Radxa Cubie A7A - XuanTie E902 RISC-V Co-Processor Ready!     \n");
#else
    trace_puts("  Radxa Cubie A5E - XuanTie E906 RISC-V Co-Processor Ready!     \n");
#endif
    trace_puts("  Firmware: exampleRiscv (C++ HAL Engine)                       \n");
    trace_puts("  Trace Buffer: /sys/kernel/debug/remoteproc/remoteproc0/trace0 \n");
    trace_puts("================================================================\n");

    // 2. Initialize hardware timer
    hal::Timer::init();

    uint32_t uptime_sec = 0;

    // 3. Periodic 1-second heartbeat loop
    while (1) {
        *sram_counter = ++uptime_sec;
        *dram_counter = uptime_sec;

        hal::Timer::delay_ms(1000);

#ifdef CORE_E902
        trace_puts("[E902 HAL] Heartbeat #");
        put_uint(uptime_sec);
        trace_puts(" (uptime: ");
        put_uint(uptime_sec);
        trace_puts("s) | Core: E902 @ 200MHz | Status: OK\n");
#else
        trace_puts("[E906 HAL] Heartbeat #");
        put_uint(uptime_sec);
        trace_puts(" (uptime: ");
        put_uint(uptime_sec);
        trace_puts("s) | Core: E906 @ 200MHz | Status: OK\n");
#endif
    }

    return 0;
}
