#!/usr/bin/env python3
"""
PS5 Controller Server — Linux Edition
Recibe inputs del teléfono Android por WebSocket y los traduce
a un gamepad virtual usando uinput del kernel de Linux.

El kernel crea un dispositivo /dev/input/eventX que cualquier juego
(SDK, RetroArch, Dolphin, PCSX2, Steam, etc.) detecta como gamepad.

Uso:
    pip install -r requirements.txt
    sudo python3 ps5_server.py

    O sin sudo (si tienes acceso a /dev/uinput):
    python3 ps5_server.py

Requisitos Linux:
    - Módulo uinput cargado: modprobe uinput
    - Acceso a /dev/uinput (grupo input o root)
"""

import asyncio
import json
import logging
import signal
import sys
import time

import uinput
import websockets

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler()],
)
log = logging.getLogger("ps5-server")

# ─── Config ────────────────────────────────────────────────────────────────
WS_HOST = "0.0.0.0"
WS_PORT = 9000
HEARTBEAT_INTERVAL = 5  # segundos

# ─── Estado global ─────────────────────────────────────────────────────────
device = None
client_connected = False
last_heartbeat = 0.0

# ─── Definición del gamepad virtual ───────────────────────────────────────
# Mapeo completo estilo PlayStation DualShock 4 / Xbox 360
GAMEPAD_DEVICES = (
    # Botones de cara
    uinput.BTN_SOUTH,      # Cross / A
    uinput.BTN_EAST,       # Circle / B
    uinput.BTN_NORTH,      # Square / X
    uinput.BTN_WEST,       # Triangle / Y

    # Hombros
    uinput.BTN_TL,         # L1 / LB
    uinput.BTN_TR,         # R1 / RB

    # D-pad
    uinput.BTN_DPAD_UP,
    uinput.BTN_DPAD_DOWN,
    uinput.BTN_DPAD_LEFT,
    uinput.BTN_DPAD_RIGHT,

    # Sticks (click)
    uinput.BTN_THUMBL,     # L3
    uinput.BTN_THUMBR,     # R3

    # Sistema
    uinput.BTN_SELECT,     # Share / Back
    uinput.BTN_START,      # Options / Start
    uinput.BTN_MODE,       # PS Guide / Xbox

    # Ejes analógicos
    uinput.ABS_X,          # Left stick X
    uinput.ABS_Y,          # Left stick Y
    uinput.ABS_RX,         # Right stick X
    uinput.ABS_RY,         # Right stick Y
    uinput.ABS_Z,          # Left trigger (L2)
    uinput.ABS_RZ,         # Right trigger (R2)
    uinput.ABS_HAT0X,      # D-pad X (algunos juegos lo usan)
    uinput.ABS_HAT0Y,      # D-pad Y
)

# Rango de ejes
ABS_MIN = -32768
ABS_MAX = 32767
TRIGGER_MIN = 0
TRIGGER_MAX = 255

# ─── Mapeo de nombres lógicos → eventos uinput ────────────────────────────
BUTTON_MAP = {
    # Cara frontal
    "cross":      {"event": uinput.BTN_SOUTH,   "type": "button"},
    "circle":     {"event": uinput.BTN_EAST,    "type": "button"},
    "square":     {"event": uinput.BTN_NORTH,   "type": "button"},
    "triangle":   {"event": uinput.BTN_WEST,    "type": "button"},
    # Hombros
    "l1":         {"event": uinput.BTN_TL,      "type": "button"},
    "r1":         {"event": uinput.BTN_TR,      "type": "button"},
    # Gatillos (ejes analógicos)
    "l2":         {"axis": uinput.ABS_Z,        "type": "axis", "min": TRIGGER_MIN, "max": TRIGGER_MAX},
    "r2":         {"axis": uinput.ABS_RZ,       "type": "axis", "min": TRIGGER_MIN, "max": TRIGGER_MAX},
    # D-pad
    "dpad_up":    {"event": uinput.BTN_DPAD_UP,    "type": "button"},
    "dpad_down":  {"event": uinput.BTN_DPAD_DOWN,  "type": "button"},
    "dpad_left":  {"event": uinput.BTN_DPAD_LEFT,  "type": "button"},
    "dpad_right": {"event": uinput.BTN_DPAD_RIGHT, "type": "button"},
    # Sticks click
    "l3":         {"event": uinput.BTN_THUMBL,  "type": "button"},
    "r3":         {"event": uinput.BTN_THUMBR,  "type": "button"},
    # Sistema
    "ps":         {"event": uinput.BTN_MODE,    "type": "button"},
    "share":      {"event": uinput.BTN_SELECT,  "type": "button"},
    "options":    {"event": uinput.BTN_START,   "type": "button"},
    "touchpad":   {"type": "ignore"},
}


# ─── Inicializar gamepad virtual ───────────────────────────────────────────
def init_gamepad():
    global device
    try:
        device = uinput.Device(
            GAMEPAD_DEVICES,
            name="PS5 Controller (Android)",
            vendor=0x1235,
            product=0xABCD,
        )
        log.info("Gamepad virtual creado ✔ — visible en /dev/input/")
        log.info("Verifica con: jstest-gtk o evtest")
        return True
    except PermissionError:
        log.error("Permiso denegado en /dev/uinput")
        log.error("Ejecuta con: sudo python3 ps5_server.py")
        log.error("O añade tu usuario al grupo input:")
        log.error("  sudo usermod -aG input $USER")
        log.error("  sudo chmod 666 /dev/uinput  (temporal)")
        return False
    except Exception as e:
        log.error(f"Error creando gamepad: {e}")
        log.error("¿El módulo uinput está cargado? (modprobe uinput)")
        return False


# ─── Procesar inputs ───────────────────────────────────────────────────────
def process_message(data: dict):
    """Procesa un mensaje JSON del teléfono y emite eventos uinput."""
    global device
    if device is None:
        return

    msg_type = data.get("type")

    if msg_type == "button":
        btn_name = data.get("button")
        pressed = data.get("pressed", False)
        mapping = BUTTON_MAP.get(btn_name)

        if not mapping:
            log.warning(f"Botón desconocido: {btn_name}")
            return

        if mapping["type"] == "button":
            # SYN_REPORT para que el kernel agrupe los eventos
            if pressed:
                device.emit(mapping["event"], 1, syn=False)
            else:
                device.emit(mapping["event"], 0, syn=False)
            device.emit_synreport()

        elif mapping["type"] == "axis":
            # Gatillos: 0 = soltado, 255 = presionado a fondo
            value = data.get("value", TRIGGER_MAX if pressed else TRIGGER_MIN)
            value = max(mapping["min"], min(mapping["max"], value))
            device.emit(mapping["axis"], value, syn=False)
            device.emit_synreport()

    elif msg_type == "stick":
        stick = data.get("stick")  # "left" o "right"
        x = data.get("x", 0)       # -32768 a 32767
        y = data.get("y", 0)

        # Clamp al rango válido
        x = max(ABS_MIN, min(ABS_MAX, x))
        y = max(ABS_MIN, min(ABS_MAX, y))

        if stick == "left":
            device.emit(uinput.ABS_X, x, syn=False)
            device.emit(uinput.ABS_Y, y, syn=False)
        elif stick == "right":
            device.emit(uinput.ABS_RX, x, syn=False)
            device.emit(uinput.ABS_RY, y, syn=False)

        device.emit_synreport()

    elif msg_type == "trigger":
        # Gatillos por separado (para presión progresiva)
        trigger = data.get("trigger")  # "l2" o "r2"
        value = data.get("value", 0)
        if trigger == "l2":
            device.emit(uinput.ABS_Z, max(0, min(255, value)), syn=False)
        elif trigger == "r2":
            device.emit(uinput.ABS_RZ, max(0, min(255, value)), syn=False)
        device.emit_synreport()

    elif msg_type == "touchpad":
        # Touchpad: se puede mapear a mouse o ignorar
        pass

    elif msg_type == "heartbeat":
        log.debug("Heartbeat recibido del teléfono")

    elif msg_type == "reset":
        # Reset: soltar todo
        for name, mapping in BUTTON_MAP.items():
            if mapping["type"] == "button":
                device.emit(mapping["event"], 0, syn=False)
        device.emit(uinput.ABS_X, 0, syn=False)
        device.emit(uinput.ABS_Y, 0, syn=False)
        device.emit(uinput.ABS_RX, 0, syn=False)
        device.emit(uinput.ABS_RY, 0, syn=False)
        device.emit(uinput.ABS_Z, 0, syn=False)
        device.emit(uinput.ABS_RZ, 0, syn=False)
        device.emit_synreport()
        log.info("Gamepad reseteado (todo soltado)")

    elif msg_type == "quit":
        log.info("Cliente pidió cerrar el servidor")
        # Señal para cerrar
        import os
        os.kill(os.getpid(), signal.SIGTERM)


# ─── Handler WebSocket ─────────────────────────────────────────────────────
async def handler(websocket):
    global client_connected, last_heartbeat
    client_connected = True
    peer = websocket.remote_address
    log.info(f"📱 Teléfono conectado desde {peer}")

    try:
        async for raw in websocket:
            try:
                data = json.loads(raw)
                process_message(data)
                last_heartbeat = time.time()
            except json.JSONDecodeError:
                log.warning(f"JSON inválido: {raw[:100]}")
            except Exception as e:
                log.error(f"Error procesando mensaje: {e}", exc_info=True)
    except websockets.exceptions.ConnectionClosed:
        log.info(f"📱 Teléfono desconectado: {peer}")
    finally:
        client_connected = False
        if device:
            # Reset: soltar todo para que no quede ningún botón "pegado"
            process_message({"type": "reset"})


# ─── Heartbeat monitor ────────────────────────────────────────────────────
async def heartbeat_monitor():
    global last_heartbeat
    while True:
        await asyncio.sleep(HEARTBEAT_INTERVAL)
        if client_connected and last_heartbeat > 0:
            age = time.time() - last_heartbeat
            if age > HEARTBEAT_INTERVAL * 4:
                log.warning(f"Teléfono sin respuesta hace {age:.0f}s — posible desconexión")


# ─── Limpieza al salir ─────────────────────────────────────────────────────
def cleanup():
    global device
    if device:
        try:
            process_message({"type": "reset"})
            device.destroy()
            log.info("Gamepad virtual destruido")
        except Exception:
            pass


# ─── Main ──────────────────────────────────────────────────────────────────
async def main():
    if not init_gamepad():
        sys.exit(1)

    async with websockets.serve(
        handler,
        WS_HOST,
        WS_PORT,
        ping_interval=20,
        ping_timeout=10,
    ):
        log.info(f"🎮 Servidor escuchando en ws://{WS_HOST}:{WS_PORT}")
        log.info(f"Esperando conexión del teléfono Android...")
        log.info(f"")
        log.info(f"Para probar el gamepad virtual:")
        log.info(f"  1. Abre otra terminal")
        log.info(f"  2. Ejecuta: evtest  (selecciona 'PS5 Controller')")
        log.info(f"  3. O usa: jstest-gtk / jstest /dev/input/eventX")
        log.info(f"")

        asyncio.create_task(heartbeat_monitor())

        # Manejar Ctrl+C
        stop = asyncio.Event()

        def signal_handler():
            stop.set()

        loop = asyncio.get_event_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, signal_handler)

        await stop.wait()
        log.info("Cerrando servidor...")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        log.info("Servidor detenido.")
    finally:
        cleanup()