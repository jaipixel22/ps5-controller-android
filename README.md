# 🎮 PS5 Controller — Bluetooth HID (Root)

Convierte tu teléfono Android (con root) en un control de PS5 real. La laptop lo detecta por Bluetooth **sin instalar nada**.

## ¿Cómo funciona?

```
📱 Teléfono Android (root)
   │
   │  1. Crea dispositivo /dev/uhid (HID virtual)
   │  2. Se anuncia como "PS5 Controller (Android)"
   │  3. La laptop lo detecta en Bluetooth
   │
   ▼
🐧 Laptop Linux
   │
   │  Bluetooth stack lo ve como gamepad
   │  No necesita drivers ni servidores
   │
   ▼
🎮 Cualquier juego lo usa
   (Steam, RetroArch, PCSX2, etc.)
```

**Ventaja principal:** Cero instalación en la laptop. Solo emparejar y jugar.

## ⚠️ Requisitos

### Teléfono
- **Root** (Magisk, LineageOS root, etc.)
- Android 8.0+ (API 26+)
- Bluetooth activado
- Módulo `uhid` disponible (casi todos los kernels lo tienen)

### Laptop
- Linux con Bluetooth (BlueZ)
- **Nada más** — no instalas servidores ni dependencias

## Instalación

### 1. Compilar la app

```bash
cd android

# Asegúrate de tener Android Studio con NDK instalado
# O desde línea de comandos:

# Sincronizar Gradle
./gradlew --refresh-dependencies

# Compilar APK debug
./gradlew assembleDebug

# El APK estará en: app/build/outputs/apk/debug/app-debug.apk
```

### 2. Instalar en el teléfono

```bash
# Con el teléfono conectado por USB (depuración activada)
adb install app/build/outputs/apk/debug/app-debug.apk

# O copia el APK al teléfono e instálalo manualmente
```

### 3. Verificar módulo uhid

```bash
# En el teléfono (con root):
su
ls /dev/uhid

# Si no existe, cargar módulo:
modprobe uhid

# Hacerlo permanente (según tu ROM):
# Magisk: crea /data/adb/modules/uhid/module.prop
# o añade a /etc/modules-load.d/
```

### 4. Usar la app

1. Abre **PS5 Controller (HID)**
2. Espera a que diga "HID activo ✔" (verifica root)
3. Activa Bluetooth en tu laptop
4. Pulsa **Emparejar** en la app
5. Selecciona tu laptop de la lista
6. Acepta el emparejamiento en ambos dispositivos
7. ¡Juega!

## Verificar que funciona

### En la laptop:

```bash
# Ver dispositivos Bluetooth conectados
bluetoothctl devices

# Ver gamepads detectados
cat /proc/bus/input/devices | grep -A5 "PS5"

# O usar jstest (install: sudo apt install jstest)
jstest /dev/input/eventX

# O evtest
sudo evtest
# Selecciona "PS5 Controller (Android)"
```

### En Steam:
1. Steam → Configuración → Controladores
2. Activar "Steam Input para mandos genéricos"
3. El gamepad debería aparecer automáticamente

## Estructura del proyecto

```
android/
├── build.gradle.kts
├── settings.gradle.kts
├── gradle/wrapper/
│   └── gradle-wrapper.properties
└── app/
    ├── build.gradle.kts          ← Con soporte NDK/CMake
    └── src/main/
        ├── AndroidManifest.xml
        ├── jni/
        │   ├── CMakeLists.txt    ← Compila bt_hid.c
        │   └── bt_hid.c          ← Código nativo (uHID)
        ├── res/
        │   ├── layout/activity_main.xml
        │   ├── values/
        │   │   ├── strings.xml
        │   │   └── themes.xml
        │   └── drawable/
        └── java/com/ps5controller/
            ├── MainActivity.kt           ← UI + emparejamiento
            ├── hid/
            │   └── BtHidManager.kt       ← JNI wrapper
            └── input/
                └── ControllerView.kt     ← Control táctil
```

## Protocolo HID

El dispositivo envía reportes de 8 bytes:

| Byte | Campo | Rango |
|------|-------|-------|
| 0 | Report ID | 0x01 |
| 1-2 | Botones (bitfield) | 0x0000 - 0xFFFF |
| 3 | Hat switch (D-pad) | 0x00-0x07, 0x08=centro |
| 4 | Stick izq X | 0-255 (128=centro) |
| 5 | Stick izq Y | 0-255 (128=centro) |
| 6 | Stick der X | 0-255 (128=centro) |
| 7 | Stick der Y | 0-255 (128=centro) |

## Mapeo de botones

| PS5 (teléfono) | HID Button | Steam |
|----------------|-----------|-------|
| ✕ (Cross) | BTN_SOUTH (0) | A |
| ○ (Circle) | BTN_EAST (1) | B |
| □ (Square) | BTN_NORTH (2) | X |
| △ (Triangle) | BTN_WEST (3) | Y |
| L1 / R1 | BTN_TOP (4) / BTN_BOTTOM (5) | LB / RB |
| L2 / R2 | BTN_TOP (4) / BTN_BOTTOM (5) | LT / RT |
| D-pad | Hat switch | D-pad |
| L3 / R3 | BTN_THUMBL (9) / BTN_THUMBR (10) | Thumb click |
| Create | BTN_SELECT (6) | Back |
| Options | BTN_START (7) | Start |
| PS Guide | BTN_MODE (8) | Guide |

## Troubleshooting

### "Root requerido ❌"
- Verifica que tu teléfono tenga root: `su` en terminal
- Prueba con una app de root checker
- Si no tienes root, usa el modo servidor WebSocket (ver README anterior)

### "/dev/uhid no existe"
```bash
su
modprobe uhid
# Si persiste, tu kernel no soporta uHID
# Alternativa: usa modo WebSocket
```

### "No se detecta en la laptop"
```bash
# En la laptop:
sudo systemctl restart bluetooth
bluetoothctl
> power on
> scan on
> pair <MAC del teléfono>
```

### "El juego no lo detecta"
```bash
# Verificar que el dispositivo existe:
cat /proc/bus/input/devices

# Si no aparece, reinicia el stack Bluetooth:
sudo systemctl restart bluetooth

# O reconecta el dispositivo:
# Apaga y enciende Bluetooth en el teléfono
```

### Latencia alta
- Bluetooth tiene ~10-20ms de latencia (aceptable para la mayoría de juegos)
- Asegúrate de estar cerca del router/dispositivo
- Cierra otras apps que usen Bluetooth

## Limitaciones

- **Requiere root** — sin root no funciona
- **Un solo dispositivo** — solo puedes emparejar con una laptop a la vez
- **Sin vibración** — el feedback háptico del teléfono no está implementado aún
- **L2/R2 como botones** — no son analógicos (se pueden mejorar con más ejes HID)

## Futuras mejoras

- [ ] Vibración/retroalimentación háptica
- [ ] L2/R2 analógicos (más ejes en el descriptor HID)
- [ ] Giroscopio para puntería
- [ ] Macros y perfiles por juego
- [ ] Soporte para múltiples laptops
- [ ] Detección automática de dispositivos cercanos