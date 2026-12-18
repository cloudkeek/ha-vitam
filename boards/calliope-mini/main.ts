/**
 * vitam-basis – Calliope mini 3 program for the Home Assistant integration
 * "vitam".
 *
 * Starts the standard Bluetooth services that the integration uses:
 *   temperature, accelerometer (orientation), buttons, LED display.
 *
 * Display while running:
 *   - heart (1 s)     program started
 *   - sad face        not connected to Home Assistant (stays until connected)
 *   - check (0.5 s)   connected; afterwards the display is free for Home Assistant
 *
 * Requirements (see README.md):
 *   - Bluetooth extension added, Radio extension removed
 *   - pxt.json contains the "open" Bluetooth config (no pairing needed)
 */

bluetooth.startTemperatureService()
bluetooth.startAccelerometerService()
bluetooth.startButtonService()
bluetooth.startLEDService()

bluetooth.onBluetoothConnected(function () {
    basic.showIcon(IconNames.Yes)
    basic.pause(500)
    basic.clearScreen()
})

bluetooth.onBluetoothDisconnected(function () {
    basic.showIcon(IconNames.Sad)
})

basic.showIcon(IconNames.Heart)
basic.pause(1000)
basic.showIcon(IconNames.Sad)
