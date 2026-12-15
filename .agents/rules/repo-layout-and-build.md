---
trigger: always_on
description: "Repo layout, Buildroot external tree conventions, build commands, DT overlay approach and patch rules."
---
# Repo Layout and Build

Linux mainline development for the Radxa Cubie A5E (Allwinner T527/A527) and the Cubie A7A/A7Z
(Allwinner A733): drivers, Buildroot images, and the firmware and tests that exercise them.

## Workspace (`~/projects/cubie/`)

```
cubie-a5e/                 this repo (main)
  project-cubie-a5e/       BR2_EXTERNAL tree: configs/, board/radxa/{cubie_a5e,cubie_a7a,cubie_a7z}/,
                           package/, dts-overlay/, scripts/  <- edit Buildroot things here
  docs/  TODO.md  upstream-remoteproc/  testing/  tools/  firmware/  hardware/  logs/
buildroot/                 upstream Buildroot: never edit
bld.a5e/  bld.a7a/         Buildroot output: never edit; build only with `make -C bld.a5e ...`
linux-cubie/               kernel development tree (A7A branch a7a_remoteproc_camera_usb)
linux-v4-71/               A5E kernel (cubie-linux-7.1, the v4 series); bld.a5e uses it via LINUX_OVERRIDE_SRCDIR
mesa-npu/                  Mesa 26.1.7 + NPU tree (github.com/tcmichals/mesa-cubie, branch cubie-npu-26.1); both boards use it via MESA3D_OVERRIDE_SRCDIR
downloads/                 models, archives (keep downloads in the workspace, not /tmp)
```

## Build

```sh
cd ~/projects/cubie
make -C bld.a5e                    # full A5E image   (./run_builds.sh builds both boards)
make -C bld.a7a                    # full A7A/A7Z image (one image for all A733 boards)
make -C bld.a5e mesa3d-dirclean mesa3d   # rebuild one package only
make -C bld.a5e cubie_a5e_defconfig      # reload a changed defconfig (check `diff` of .config first)
```
A new board image is never flashed without the checks in the board-boot memory/TODO notes:
kernel version matches `/lib/modules`, a backup Image is kept.

## Buildroot external tree conventions

- Every custom package has `package/<name>/Config.in` and `package/<name>/<name>.mk`, and is
  enabled in the board defconfig.
- Package patches live in `board/radxa/<board>/patches/packages/<pkg>/` and are applied only
  when the defconfig sets `BR2_GLOBAL_PATCH_DIR` to that directory.
- A defconfig change that removes or renames a package selection is documented in the matching guide.
- `package/timvx-delegate` is the old vendor NPU path (deprecated); the NPU stack is etnaviv + Mesa
  Teflon (`docs/common/NPU_ACCELERATION_GUIDE.md`, the one NPU guide).

## Device tree overlays

U-Boot applies overlays with `fdt apply` (no kernel configfs overlays, no `CONFIG_OF_OVERLAY`).
Base DTB from the kernel tree; overlays in `project-cubie-a5e/dts-overlay/` are built to `.dtbo`.
When adding an overlay, update `genimage.cfg`, `boot.cmd`, the defconfig and
`docs/buildroot/DeviceTreeHowTo.md` together. Keep `boot.cmd` and `u-boot-fragment.config` in step.

## Kernel patches

- Never use a Buildroot output tree as the patch source of truth.
- Do not hand-edit unified-diff payloads: generate them with `git diff` / `git format-patch`
  (or `tools/refresh_remoteproc_patch.py`).
- After changing a kernel patch: `make -C bld.<board> linux-dirclean linux`, then check
  `.applied_patches_list`, the generated source/DTB and `git diff --check`.
