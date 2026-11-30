"""PlatformIO post-build step: one firmware file per board that flashes at address 0
(bootloader + partition table + app), used by the app's "Set up an ESP32" and CI.

Output: .pio/build/<env>/pypixel-board-<env>.bin
"""
Import("env")  # noqa: F821 – provided by PlatformIO


def merge(source, target, env):
    build = env.subst("$BUILD_DIR")
    name = env.subst("$PIOENV")
    out = f"{build}/pypixel-board-{name}.bin"
    images = []
    for offset, image in env.get("FLASH_EXTRA_IMAGES", []):
        images += [env.subst(offset), env.subst(image)]
    images += [env.subst("$ESP32_APP_OFFSET"), env.subst("$BUILD_DIR/${PROGNAME}.bin")]
    chip = env.BoardConfig().get("build.mcu", "esp32")
    cmd = ["$PYTHONEXE", "-m", "esptool", "--chip", chip, "merge_bin", "-o", out,
           "--flash_mode", "dio", "--flash_size", "4MB"] + images  # huge_app fits 4 MB
    env.Execute(" ".join(f'"{c}"' if " " in c else c for c in cmd))
    print(f"Firmware for the app: {out}")


env.AddPostAction("$BUILD_DIR/${PROGNAME}.bin", merge)  # noqa: F821
