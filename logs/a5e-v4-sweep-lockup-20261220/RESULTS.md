# A5E hard lockup during the v4 sweep, 2026-12-20

Image of 2026-12-20 07:45, kernel 7.1.0 (`435c5deac538`, PREEMPT_RT), small heat sink and fan, 44-46 C one minute after the sweep started.

- Profile 1 (DRAM): all tests passed. KUnit at boot 35/35 and 22/22.
- On the reboot into profile 2 the console stops at `Restoring all CPUs online:` (`S20power-opt stop`, which writes 1
  to `cpu4..cpu7/online`). The E906 was already stopped. 5 CPUs were online (cpu4 had come up), CPU 3 never responds
  again: `Watchdog detected hard LOCKUP on cpu 3`, RCU stall, `cpus_read_lock()` waiters blocked behind the hotplug.
- SysRq over a serial break had no effect. A power cycle is needed. Profiles 2 and 3 did not run.

No cause proven. Related: 2026-11-11 (`logs/a5e-test-20261111/RESULTS.md`), two abrupt resets under load at 792 MHz and none in
3 runs capped at 408 MHz, both at a fixed 0.90 V; suspected there: supply or voltage/timing margin. The CPU clock and OPP
patches (`3cf827cf6a17`..`7fe4eb19f9f0`) were added after the last full sweep (2026-11-08).
Next: loop cpu4-7 offline/online at 408 and at 792 MHz, then without cpufreq.
