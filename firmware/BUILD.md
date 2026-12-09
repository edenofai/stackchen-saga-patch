# StackChan Firmware

Edit Saga firmware in `firmware/`. Before committing firmware changes, run `python3 tools/generate_saga_patch.py` from the repository root and commit the generated patch with the source.

Before writing a Saga image to a robot, run `python tools/verify_saga_image.py <image.bin>` with ESP-IDF’s Python. Flash the file that passed and verify the write against that same file. The stock version number alone cannot identify the voice fixes.

ESP-IDF 6.1 only builds `stack-chan.bin`; esptool does everything on the robot. `uv run tools/robot_ota.py flash <image.bin> --label <name>` verifies the image, backs up the running OTA slot to `.device-backups/`, writes the image there, reads it back, resets into the app and waits for `Activation done`. `status` shows which slot boots and what each holds, `inspect` decodes saved dumps, and `log` reads the serial log without resetting the robot.

Never leave the robot in download mode. esptool's `--after hard-reset` over USB can leave the ESP32-S3 in its ROM loader: the serial log stays silent and `esptool --before no-reset read-mac` still connects.

A flash session is done only when the serial log shows `Activation done` from the new app. If it does not boot, reset the flash chip and then reset the robot with the watchdog.
