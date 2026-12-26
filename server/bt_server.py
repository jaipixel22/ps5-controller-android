#!/usr/bin/env python3
"""
Bluetooth RFCOMM Server — Linux Edition (Fallback)
Escucha en canal RFCOMM y traduce inputs a gamepad virtual uinput.

Uso:
    python3 bt_server.py

Requisitos:
    - Adaptador Bluetooth con BlueZ instalado
    - Módulo uinput cargado
    - python-uinput y pybluez (o rfcomm bindings)

Nota: En Linux, RFCOMM usa sockets AF_BLUETOOTH nativos.
"""

import asyncio
import json
import logging
import socket
import sys

try:
    import uinput
except ImportError:
    print("Instala python-uinput: pip install python-uinput")
    sys.exit(1)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("bt-server")

# ─── Config ────────────────────────────────────────────────────────────────
RFCOMM_CHANNEL = 1  # Canal RFCOMM (1-30)

# ─── Gamepad virtual ──────────────────────────────────────────────────────
GAMEPAD_DEVICES = (
    uinput.BTN_SOUTH, uinput.BTN_EAST, uinput.BTN_NORTH, uinput.BTN_WEST,
    uinput.BTN_TL, uinput.BTN_TR,
    uinput.BTN_DPAD_UP, uinput.BTN_DPAD_DOWN, uinput.BTN_DPAD_LEFT, uinput.BTN_DPAD_RIGHT,
    uinput.BTN_THUMBL, uinput.BTN_THUMBR,
    uinput.BTN_SELECT, uinput.BTN_START, uinput.BTN_MODE,
    uinput.ABS_X, uinput.ABS_Y, uinput.ABS_RX, uinput.ABS_RY,
    uinput.ABS_Z, uinput.ABS_RZ,
)

BUTTON_MAP = {
    "cross":      {"event": uinput.BTN_SOUTH,   "type": "button"},
    "circle":     {"event": uinput.BTN_EAST,    "type": "button"},
    "square":     {"event": uinput.BTN_NORTH,   "type": "button"},
    "triangle":   {"event": uinput.BTN_WEST,    "type": "button"},
    "l1":         {"event": uinput.BTN_TL,      "type": "button"},
    "r1":         {"event": uinput.BTN_TR,      "type": "button"},
    "l2":         {"axis": uinput.ABS_Z,        "type": "axis"},
    "r2":         {"axis": uinput.ABS_RZ,       "type": "axis"},
    "dpad_up":    {"event": uinput.BTN_DPAD_UP,    "type": "button"},
    "dpad_down":  {"event": uinput.BTN_DPAD_DOWN,  "type": "button"},
    "dpad_left":  {"event": uinput.BTN_DPAD_LEFT,  "type": "button"},
    "dpad_right": {"event": uinput.BTN_DPAD_RIGHT, "type": "button"},
    "l3":         {"event": uinput.BTN_THUMBL,  "type": "button"},
    "r3":         {"event": uinput.BTN_THUMBR,  "type": "button"},
    "ps":         {"event": uinput.BTN_MODE,    "type": "button"},
    "share":      {"event": uinput.BTN_SELECT,  "type": "button"},
    "options":    {"event": uinput.BTN_START,   "type": "button"},
}

device = None


def init_gamepad():
    global device
    try:
        device = uinput.Device(GAMEPAD_DEVICES, name="PS5 Controller BT")
        log.info("Gamepad virtual creado ✔")
        return True
    except Exception as e:
        log.error(f"Error: {e}")
        return False


def process_message(data: dict):
    global device
    if device is None:
        return

    msg_type = data.get("type")

    if msg_type == "button":
        btn = BUTTON_MAP.get(data.get("button"))
        if not btn:
            return
        pressed = data.get("pressed", False)
        if btn["type"] == "button":
            device.emit(btn["event"], 1 if pressed else 0, syn=False)
            device.emit_synreport()
        elif btn["type"] == "axis":
            val = 255 if pressed else 0
            device.emit(btn["axis"], val, syn=False)
            device.emit_synreport()

    elif msg_type == "stick":
        stick = data.get("stick")
        x = max(-32768, min(32767, data.get("x", 0)))
        y = max(-32768, min(32767, data.get("y", 0)))
        if stick == "left":
            device.emit(uinput.ABS_X, x, syn=False)
            device.emit(uinput.ABS_Y, y, syn=False)
        else:
            device.emit(uinput.ABS_RX, x, syn=False)
            device.emit(uinput.ABS_RY, y, syn=False)
        device.emit_synreport()

    elif msg_type == "reset":
        for name, mapping in BUTTON_MAP.items():
            if mapping["type"] == "button":
                device.emit(mapping["event"], 0, syn=False)
        for ax in (uinput.ABS_X, uinput.ABS_Y, uinput.ABS_RX, uinput.ABS_RY, uinput.ABS_Z, uinput.ABS_RZ):
            device.emit(ax, 0, syn=False)
        device.emit_synreport()

    elif msg_type == "heartbeat":
        log.debug("Heartbeat")


async def handle_client(conn, addr):
    """Procesa datos de un cliente RFCOMM conectado."""
    global device
    log.info(f"📱 Cliente Bluetooth conectado: {addr}")
    buffer = b""

    try:
        loop = asyncio.get_event_loop()
        while True:
            data = await loop.run_in_executor(None, lambda: conn.recv(4096))
            if not data:
                break
            buffer += data
            while b"\n" in buffer:
                line, buffer = buffer.split(b"\n", 1)
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line.decode("utf-8"))
                    process_message(msg)
                except json.JSONDecodeError:
                    log.warning(f"JSON inválido: {line[:80]}")
    except Exception as e:
        log.error(f"Error con cliente: {e}")
    finally:
        log.info(f"📱 Cliente desconectado: {addr}")
        conn.close()
        process_message({"type": "reset"})


async def start_server():
    if not init_gamepad():
        sys.exit(1)

    # Crear socket RFCOMM (Linux nativo)
    try:
        srv = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
    except (AttributeError, OSError) as e:
        log.error(f"Bluetooth no disponible: {e}")
        log.error("Asegúrate de tener BlueZ instalado:")
        log.error("  sudo apt install bluez")
        log.error("Alternativa: usa el servidor WebSocket (ps5_server.py)")
        sys.exit(1)

    srv.bind(("localhost", RFCOMM_CHANNEL))
    srv.listen(1)
    log.info(f"🔵 Servidor Bluetooth RFCOMM escuchando en canal {RFCOMM_CHANNEL}")
    log.info("Esperando conexión del teléfono...")

    while True:
        client, addr = srv.accept()
        log.info(f"Conexión entrante desde {addr}")
        asyncio.create_task(handle_client(client, addr))


if __name__ == "__main__":
    try:
        asyncio.run(start_server())
    except KeyboardInterrupt:
        log.info("Servidor Bluetooth detenido.")
    finally:
        if device:
            try:
                device.destroy()
            except Exception:
                pass