package com.ps5controller.hid

import android.content.Context
import android.util.Log
import android.os.Build

/**
 * Gestor del dispositivo Bluetooth HID virtual.
 * 
 * Requiere root. Crea un dispositivo /dev/uhid que la laptop
 * detecta como un gamepad Bluetooth sin instalar nada.
 * 
 * Flujo:
 *   1. init() — crea el dispositivo uHID
 *   2. El teléfono pide emparejarse con la laptop (Bluetooth classic)
 *   3. La laptop lo ve como "PS5 Controller (Android)"
 *   4. setButton(), setHat(), setLeftStick() envían reportes HID
 */
class BtHidManager(private val context: Context) {

    companion object {
        private const val TAG = "BtHidManager"

        // Índices de botones (bitfield de 16 bits)
        const val BTN_SOUTH = 0     // Cross / A
        const val BTN_EAST = 1      // Circle / B
        const val BTN_NORTH = 2     // Square / X
        const val BTN_WEST = 3      // Triangle / Y
        const val BTN_TOP = 4       // L1 / LB
        const val BTN_BOTTOM = 5    // R1 / RB
        const val BTN_SELECT = 6    // Share
        const val BTN_START = 7     // Options
        const val BTN_MODE = 8      // PS Guide
        const val BTN_THUMBL = 9    // L3
        const val BTN_THUMBR = 10   // R3

        // Hat switch (D-pad)
        const val HAT_CENTERED = 0x08
        const val HAT_UP = 0x00
        const val HAT_DOWN = 0x04
        const val HAT_LEFT = 0x06
        const val HAT_RIGHT = 0x02
        const val HAT_UP_LEFT = 0x07
        const val HAT_UP_RIGHT = 0x01
        const val HAT_DOWN_LEFT = 0x05
        const val HAT_DOWN_RIGHT = 0x03

        // Mapeo de nombres lógicos → índice de botón
        val BUTTON_MAP = mapOf(
            "cross" to BTN_SOUTH,
            "circle" to BTN_EAST,
            "square" to BTN_NORTH,
            "triangle" to BTN_WEST,
            "l1" to BTN_TOP,
            "r1" to BTN_BOTTOM,
            "l2" to BTN_TOP,      // Simplificado: L2 como botón
            "r2" to BTN_BOTTOM,   // Simplificado: R2 como botón
            "dpad_up" to -1,      // Usa hat switch
            "dpad_down" to -1,
            "dpad_left" to -1,
            "dpad_right" to -1,
            "l3" to BTN_THUMBL,
            "r3" to BTN_THUMBR,
            "ps" to BTN_MODE,
            "share" to BTN_SELECT,
            "options" to BTN_START,
        )

        // Mapeo de dirección del D-pad → valor hat
        val HAT_MAP = mapOf(
            "dpad_up" to HAT_UP,
            "dpad_down" to HAT_DOWN,
            "dpad_left" to HAT_LEFT,
            "dpad_right" to HAT_RIGHT,
        )
    }

    private var initialized = false

    // Cargar librería nativa
    init {
        try {
            System.loadLibrary("bthid")
            Log.i(TAG, "Librería nativa bthid cargada")
        } catch (e: UnsatisfiedLinkError) {
            Log.e(TAG, "No se pudo cargar librería nativa: ${e.message}")
            Log.e(TAG, "¿Compilaste el código C con CMake/NDK?")
        }
    }

    // ─── Funciones nativas (JNI) ───────────────────────────────
    external fun nativeInit(): Int
    external fun nativeDestroy()
    external fun nativeSetButton(buttonIndex: Int, pressed: Boolean)
    external fun nativeSetHat(direction: Int)
    external fun nativeSetLeftStick(x: Float, y: Float)
    external fun nativeSetRightStick(x: Float, y: Float)
    external fun nativeReset()

    // ─── API pública ───────────────────────────────────────────

    /**
     * Inicializa el dispositivo HID virtual.
     * Requiere root. Llama a esto antes de enviar cualquier input.
     */
    fun init(): Boolean {
        if (!hasRoot()) {
            Log.e(TAG, "Root no disponible. Esta app requiere root.")
            return false
        }

        val result = nativeInit()
        initialized = (result == 0)

        if (initialized) {
            Log.i(TAG, "Dispositivo HID inicializado ✔")
            Log.i(TAG, "La laptop debería ver 'PS5 Controller (Android)' en Bluetooth")
        } else {
            Log.e(TAG, "Error inicializando dispositivo HID")
        }

        return initialized
    }

    /**
     * Destruye el dispositivo HID y libera recursos.
     */
    fun destroy() {
        if (initialized) {
            nativeDestroy()
            initialized = false
            Log.i(TAG, "Dispositivo HID destruido")
        }
    }

    /**
     * Presiona o suelta un botón por nombre lógico.
     * @param name Ej: "cross", "circle", "l1", "dpad_up", etc.
     * @param pressed true = presionado, false = soltado
     */
    fun setButton(name: String, pressed: Boolean) {
        if (!initialized) return

        // D-pad usa hat switch
        HAT_MAP[name]?.let { hatValue ->
            nativeSetHat(if (pressed) hatValue else HAT_CENTERED)
            return
        }

        // Botones normales
        BUTTON_MAP[name]?.let { btnIndex ->
            if (btnIndex >= 0) {
                nativeSetButton(btnIndex, pressed)
            }
        }
    }

    /**
     * Mueve el stick izquierdo.
     * @param x Eje X: -1.0 (izq) a 1.0 (der)
     * @param y Eje Y: -1.0 (abajo) a 1.0 (arriba)
     */
    fun setLeftStick(x: Float, y: Float) {
        if (!initialized) return
        nativeSetLeftStick(x.coerceIn(-1f, 1f), y.coerceIn(-1f, 1f))
    }

    /**
     * Mueve el stick derecho.
     * @param x Eje X: -1.0 (izq) a 1.0 (der)
     * @param y Eje Y: -1.0 (abajo) a 1.0 (arriba)
     */
    fun setRightStick(x: Float, y: Float) {
        if (!initialized) return
        nativeSetRightStick(x.coerceIn(-1f, 1f), y.coerceIn(-1f, 1f))
    }

    /**
     * Resetea todos los inputs (suelta todo).
     */
    fun reset() {
        if (!initialized) return
        nativeReset()
    }

    /**
     * Verifica si el dispositivo está initialized.
     */
    fun isReady(): Boolean = initialized

    // ─── Helpers ───────────────────────────────────────────────

    /**
     * Verifica si el dispositivo tiene root.
     * Intenta ejecutar un comando simple como root.
     */
    private fun hasRoot(): Boolean {
        return try {
            val process = Runtime.getRuntime().exec(arrayOf("su", "-c", "id"))
            process.waitFor()
            process.exitValue() == 0
        } catch (e: Exception) {
            false
        }
    }

    /**
     * Obtiene la dirección MAC Bluetooth del dispositivo.
     * (Para emparejamiento manual si es necesario)
     */
    fun getBluetoothMac(): String {
        return try {
            val process = Runtime.getRuntime().exec(arrayOf("su", "-c", "cat /sys/class/bluetooth/*/address 2>/dev/null || echo 'unknown'"))
            process.inputStream.bufferedReader().readText().trim()
        } catch (e: Exception) {
            "unknown"
        }
    }
}