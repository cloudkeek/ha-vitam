"""PoC: talk to a board over BLE using the micro:bit Bluetooth profile.

Useful to check a new board or a new proxy without Home Assistant.

Two transport modes, same test sequence:
  local  - this machine's own Bluetooth adapter (BlueZ)            -> local check
  proxy  - an ESPHome Bluetooth proxy (Echo Show with TECHO5)      -> proxy check

Test sequence:
  1. scan and pick the board (by name, or --address)
  2. connect, measure connect time, dump all services/characteristics
  3. read temperature
  4. subscribe to buttons A/B and temperature notifications
  5. write a text to the LED matrix
  6. stay connected for --duration seconds and log everything

Secrets (proxy API key) only via environment variables, never in this file:
  BOARD_PROXY_HOST  IP of the proxy, e.g. 192.0.2.10
  BOARD_PROXY_KEY   ESPHome API encryption key (base64)

Examples:
  uv run python poc/ble_poc.py local --scan-only
  uv run python poc/ble_poc.py local
  uv run --env-file .env python poc/ble_poc.py proxy --duration 120
"""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import sys
import time
from typing import Any

from bleak import BleakClient, BleakScanner
from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData


def _mb(short: int) -> str:
    """Expand a 16-bit micro:bit profile id to the full 128-bit UUID."""
    return f"e95d{short:04x}-251d-470a-a062-fa1922dfa9a8"


TEMPERATURE = _mb(0x9250)  # int8, degC, read/notify
TEMPERATURE_PERIOD = _mb(0x1B25)  # uint16, ms, read/write
BUTTON_A = _mb(0xDA90)  # uint8: 0 released, 1 pressed, 2 long press
BUTTON_B = _mb(0xDA91)
LED_TEXT = _mb(0x93EE)  # utf-8, max 20 bytes, write
ACCEL_DATA = _mb(0xCA4B)  # 3x int16 LE, milli-g, read/notify

# Boards with this profile advertise "<board name> [abcde]".
NAME_PATTERN = re.compile(r".+ \[[a-z]{5}\]$")
PROXY_START_TIMEOUT = 20.0
T0 = time.monotonic()


def log(msg: str) -> None:
    print(f"[{time.monotonic() - T0:7.2f}s] {msg}", flush=True)


def looks_like_board(device: BLEDevice, adv: AdvertisementData) -> bool:
    return bool(NAME_PATTERN.match(adv.local_name or device.name or ""))


def describe_source(device: BLEDevice) -> str:
    """habluetooth puts the scanner source into details; plain BlueZ has a dbus path."""
    details: Any = device.details
    if isinstance(details, dict):
        for key in ("source", "path"):
            if key in details:
                return f"{key}={details[key]}"
    return f"details={str(details)[:80]}"


# --------------------------------------------------------------------------- proxy


async def start_proxy(host: str, key: str | None) -> tuple[Any, Any]:
    """Register an ESPHome proxy with a standalone habluetooth manager."""
    from bleak_esphome import APIConnectionManager, ESPHomeDeviceConfig
    from habluetooth import BluetoothManager

    manager = BluetoothManager()
    await manager.async_setup()
    # the habluetooth client wrapper looks the manager up globally (as in HA)
    import habluetooth

    set_manager = getattr(habluetooth, "set_manager", None)
    if set_manager is not None:
        set_manager(manager)

    conn = APIConnectionManager(ESPHomeDeviceConfig(address=host, noise_psk=key))
    start_task = asyncio.create_task(conn.start())
    done, _ = await asyncio.wait({start_task}, timeout=PROXY_START_TIMEOUT)
    if not done:
        raise SystemExit(
            f"Proxy {host}:6053 not reachable within {PROXY_START_TIMEOUT:.0f}s "
            "(firewall rule? wrong IP? show still connected to another HA?)"
        )
    start_task.result()  # re-raise auth/connection errors
    log(f"Proxy {host} connected")
    return manager, conn


async def stop_proxy(conn: Any) -> None:
    result = conn.stop()
    if asyncio.iscoroutine(result):
        await result


# --------------------------------------------------------------------------- test


async def scan_local(args: argparse.Namespace) -> list[tuple[BLEDevice, Any, str]]:
    """Scan with this machine's adapter via plain bleak."""
    found = await BleakScanner.discover(timeout=args.scan_time, return_adv=True)
    return [(dev, adv, describe_source(dev)) for dev, adv in found.values()]


async def scan_proxy(
    args: argparse.Namespace, manager: Any
) -> list[tuple[BLEDevice, Any, str]]:
    """Let the proxy collect advertisements, then ask the habluetooth manager.

    This is the same path the HA integration will use later
    (bluetooth.async_discovered_service_info / async_ble_device_from_address).
    """
    await asyncio.sleep(args.scan_time)
    result: list[tuple[BLEDevice, Any, str]] = []
    for info in manager.async_discovered_service_info(False):
        source = f"source={info.source} connectable={info.connectable}"
        result.append((info.device, info.advertisement, source))
    return result


async def find_board(args: argparse.Namespace, manager: Any | None) -> BLEDevice | None:
    log(f"Scanning {args.scan_time:.0f}s ...")
    if manager is None:
        found = await scan_local(args)
    else:
        found = await scan_proxy(args, manager)

    candidates: list[tuple[BLEDevice, AdvertisementData]] = []
    for device, adv, source in found:
        match = looks_like_board(device, adv)
        if args.address:
            match = device.address.upper() == args.address.upper()
        if match:
            candidates.append((device, adv))
        if match or args.show_all:
            log(
                f"  {'*' if match else ' '} {device.address}  "
                f"rssi={adv.rssi:4d}  name={adv.local_name or device.name!r}  "
                f"{source}"
            )

    log(f"{len(found)} devices seen, {len(candidates)} candidate(s)")
    if not candidates:
        return None
    # strongest signal wins if several boards are around
    candidates.sort(key=lambda c: c[1].rssi, reverse=True)
    return candidates[0][0]


def dump_services(client: BleakClient) -> None:
    log("GATT services:")
    for service in client.services:
        print(f"    service {service.uuid}  ({service.description})")
        for char in service.characteristics:
            props = ",".join(char.properties)
            print(f"        char {char.uuid}  [{props}]  ({char.description})")


def button_handler(label: str):
    states = {0: "released", 1: "pressed", 2: "long press"}

    def handler(_char: BleakGATTCharacteristic, data: bytearray) -> None:
        log(f"Button {label}: {states.get(data[0], data[0])}")

    return handler


def temperature_handler(_char: BleakGATTCharacteristic, data: bytearray) -> None:
    log(f"Temperature notify: {int.from_bytes(data[:1], 'little', signed=True)} degC")


async def run_test(
    device: BLEDevice, args: argparse.Namespace, via_proxy: bool
) -> None:
    disconnected = asyncio.Event()
    client_cls: Any = BleakClient
    if via_proxy:
        # routes the GATT connection through the best connectable scanner (proxy)
        from habluetooth import HaBleakClientWrapper

        client_cls = HaBleakClientWrapper

    def on_disconnect(_client: BleakClient) -> None:
        log("!! disconnected")
        disconnected.set()

    log(f"Connecting to {device.address} via {describe_source(device)} ...")
    t_start = time.monotonic()
    async with client_cls(
        device, disconnected_callback=on_disconnect, timeout=args.connect_timeout
    ) as client:
        log(f"Connected in {time.monotonic() - t_start:.2f}s")
        dump_services(client)

        available = {c.uuid for s in client.services for c in s.characteristics}

        def has(uuid: str, what: str) -> bool:
            if uuid in available:
                return True
            log(f"-- {what} not found (service not started in MakeCode?)")
            return False

        if has(TEMPERATURE, "temperature"):
            raw = await client.read_gatt_char(TEMPERATURE)
            temp = int.from_bytes(raw[:1], "little", signed=True)
            log(f"Temperature read: {temp} degC")
            if TEMPERATURE_PERIOD in available:
                await client.write_gatt_char(
                    TEMPERATURE_PERIOD, (5000).to_bytes(2, "little"), response=True
                )
                log("Temperature period set to 5 s")
            await client.start_notify(TEMPERATURE, temperature_handler)

        if has(BUTTON_A, "button A"):
            await client.start_notify(BUTTON_A, button_handler("A"))
        if has(BUTTON_B, "button B"):
            await client.start_notify(BUTTON_B, button_handler("B"))

        if has(LED_TEXT, "LED text"):
            payload = args.text.encode()[:20]
            t_write = time.monotonic()
            await client.write_gatt_char(LED_TEXT, payload, response=True)
            log(f"LED text {args.text!r} written in {time.monotonic() - t_write:.2f}s")

        log(f"Listening {args.duration:.0f}s - press A/B on the board (Ctrl+C ends)")
        try:
            await asyncio.wait_for(disconnected.wait(), timeout=args.duration)
        except TimeoutError:
            log("Duration reached, disconnecting")


async def main(args: argparse.Namespace) -> int:
    conn = None
    manager = None
    if args.mode == "proxy":
        host = os.environ.get("BOARD_PROXY_HOST")
        key = os.environ.get("BOARD_PROXY_KEY") or None
        if not host:
            print("BOARD_PROXY_HOST is not set (see .env.example)", file=sys.stderr)
            return 2
        manager, conn = await start_proxy(host, key)
        # give the proxy a moment to deliver its first advertisements
        await asyncio.sleep(2)

    try:
        device = await find_board(args, manager)
        if device is None:
            log("No board found. Powered, not connected elsewhere? Try --show-all.")
            return 1
        if args.scan_only:
            return 0
        await run_test(device, args, via_proxy=manager is not None)
        return 0
    finally:
        if conn is not None:
            await stop_proxy(conn)


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="BLE PoC for boards with the micro:bit profile"
    )
    p.add_argument("mode", choices=("local", "proxy"))
    p.add_argument("--address", help="BLE address instead of name match")
    p.add_argument("--scan-only", action="store_true")
    p.add_argument("--show-all", action="store_true", help="list every device seen")
    p.add_argument("--scan-time", type=float, default=10.0)
    p.add_argument("--connect-timeout", type=float, default=30.0)
    p.add_argument("--duration", type=float, default=60.0)
    p.add_argument("--text", default="HI")
    return p.parse_args()


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(main(parse_args())))
    except KeyboardInterrupt:
        log("Aborted")
