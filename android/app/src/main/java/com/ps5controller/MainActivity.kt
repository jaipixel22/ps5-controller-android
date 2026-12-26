package com.ps5controller

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.util.Log
import android.widget.Button
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import com.ps5controller.hid.BtHidManager
import com.ps5controller.input.ControllerView

/**
 * Activity principal.
 * 
 * Flujo:
 *   1. Usuario abre la app
 *   2. Se inicializa el dispositivo HID virtual (requiere root)
 *   3. El teléfono se anuncia como "PS5 Controller (Android)" por Bluetooth
 *   4. La laptop lo detecta y empareja (sin instalar nada)
 *   5. El usuario toca el control táctil → inputs van directo al stack HID
 */
class MainActivity : AppCompatActivity() {

    companion object {
        private const val TAG = "MainActivity"
        private const val BT_ENABLE_REQUEST = 1001
        private const val BT_PAIR_REQUEST = 1002
    }

    private lateinit var txtStatus: TextView
    private lateinit var btnPair: Button
    private lateinit var controllerView: ControllerView
    private lateinit var hidManager: BtHidManager

    private var bluetoothAdapter: BluetoothAdapter? = null
    private var isHidReady = false

    private val mainHandler = Handler(Looper.getMainLooper())

    // Receiver para eventos de Bluetooth
    private val btReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context?, intent: Intent?) {
            when (intent?.action) {
                BluetoothDevice.ACTION_BOND_STATE_CHANGED -> {
                    val device: BluetoothDevice? = intent.getParcelableExtra(BluetoothDevice.EXTRA_DEVICE)
                    val bondState = intent.getIntExtra(BluetoothDevice.EXTRA_BOND_STATE, BluetoothDevice.BOND_NONE)
                    when (bondState) {
                        BluetoothDevice.BOND_BONDED -> {
                            mainHandler.post {
                                setStatus("Emparejado ✔ ${device?.address}", "#00FF88")
                                Toast.makeText(this@MainActivity, "Dispositivo emparejado", Toast.LENGTH_SHORT).show()
                            }
                        }
                        BluetoothDevice.BOND_BONDING -> {
                            mainHandler.post {
                                setStatus("Emparejando...", "#FFAA00")
                            }
                        }
                    }
                }
            }
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        txtStatus = findViewById(R.id.txtStatus)
        btnPair = findViewById(R.id.btnPair)
        controllerView = findViewById(R.id.controllerView)

        bluetoothAdapter = BluetoothAdapter.getDefaultAdapter()

        // Inicializar HID manager
        hidManager = BtHidManager(this)
        controllerView.hidManager = hidManager

        // Botón emparejar
        btnPair.setOnClickListener {
            startPairing()
        }

        // Verificar root e inicializar HID
        checkRootAndInit()

        // Registrar receiver de Bluetooth
        val filter = IntentFilter(BluetoothDevice.ACTION_BOND_STATE_CHANGED)
        registerReceiver(btReceiver, filter)
    }

    override fun onDestroy() {
        super.onDestroy()
        unregisterReceiver(btReceiver)
        hidManager.destroy()
    }

    // ─── Root + HID init ───────────────────────────────────────
    private fun checkRootAndInit() {
        // Verificar root primero
        if (!checkRoot()) {
            setStatus("Root requerido ❌", "#FF4444")
            Toast.makeText(
                this,
                "Esta app requiere root para crear el dispositivo HID virtual.\n" +
                "Sin root, necesitas usar el modo servidor WebSocket (ver README).",
                Toast.LENGTH_LONG
            ).show()
            btnPair.isEnabled = false
            return
        }

        // Inicializar dispositivo HID
        setStatus("Inicializando HID...", "#FFAA00")

        Thread {
            val success = hidManager.init()
            mainHandler.post {
                if (success) {
                    isHidReady = true
                    setStatus("HID activo ✔", "#00FF88")
                    Toast.makeText(this, "Dispositivo HID creado. Empareja con tu laptop.", Toast.LENGTH_LONG).show()

                    // Habilitar Bluetooth si está apagado
                    if (bluetoothAdapter?.isEnabled == false) {
                        val enableBtIntent = Intent(BluetoothAdapter.ACTION_REQUEST_ENABLE)
                        startActivityForResult(enableBtIntent, BT_ENABLE_REQUEST)
                    }
                } else {
                    setStatus("Error HID ❌", "#FF4444")
                    Toast.makeText(this, "Error creando dispositivo HID. ¿Root funciona?", Toast.LENGTH_LONG).show()
                    btnPair.isEnabled = false
                }
            }
        }.start()
    }

    private fun checkRoot(): Boolean {
        return try {
            val process = Runtime.getRuntime().exec(arrayOf("su", "-c", "id"))
            val exitCode = process.waitFor()
            exitCode == 0
        } catch (e: Exception) {
            false
        }
    }

    // ─── Emparejamiento Bluetooth ──────────────────────────────
    @SuppressLint("MissingPermission")
    private fun startPairing() {
        if (bluetoothAdapter == null) {
            Toast.makeText(this, "Bluetooth no disponible", Toast.LENGTH_SHORT).show()
            return
        }

        if (!bluetoothAdapter!!.isEnabled) {
            val enableBtIntent = Intent(BluetoothAdapter.ACTION_REQUEST_ENABLE)
            startActivityForResult(enableBtIntent, BT_ENABLE_REQUEST)
            return
        }

        // Mostrar dispositivos disponibles para emparejar
        val pairedDevices = bluetoothAdapter?.bondedDevices
        val availableDevices = bluetoothAdapter?.backendDevices

        val deviceList = mutableListOf<BluetoothDevice>()
        pairedDevices?.let { deviceList.addAll(it) }
        availableDevices?.let { deviceList.addAll(it) }

        if (deviceList.isEmpty()) {
            Toast.makeText(this, "No se encontraron dispositivos. Activa el Bluetooth en tu laptop.", Toast.LENGTH_LONG).show()
            return
        }

        // Por simplicidad, intentamos discovering
        setStatus("Buscando dispositivos...", "#FFAA00")
        bluetoothAdapter?.startDiscovery()

        // After discovery, show paired devices for user to confirm
        mainHandler.postDelayed({
            bluetoothAdapter?.cancelDiscovery()
            showPairingDialog(deviceList)
        }, 5000)
    }

    private fun showPairingDialog(devices: List<BluetoothDevice>) {
        val names = devices.map { "${it.name ?: "Desconocido"} (${it.address})" }.toTypedArray()

        androidx.appcompat.app.AlertDialog.Builder(this)
            .setTitle("Selecciona tu laptop")
            .setItems(names) { _, which ->
                val device = devices[which]
                pairDevice(device)
            }
            .setNegativeButton("Cancelar", null)
            .show()
    }

    @SuppressLint("MissingPermission")
    private fun pairDevice(device: BluetoothDevice) {
        setStatus("Emparejando con ${device.name}...", "#FFAA00")

        try {
            // Intentar emparejamiento
            val method = device.javaClass.getMethod("createBond")
            method.invoke(device)

            Toast.makeText(this, "Solicitud de emparejamiento enviada. Acepta en tu laptop.", Toast.LENGTH_LONG).show()
        } catch (e: Exception) {
            setStatus("Error emparejando: ${e.message}", "#FF4444")
            Log.e(TAG, "Error emparejando", e)
        }
    }

    // ─── UI ────────────────────────────────────────────────────
    private fun setStatus(text: String, color: String) {
        mainHandler.post {
            txtStatus.text = text
            txtStatus.setTextColor(android.graphics.Color.parseColor(color))
        }
    }

    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == BT_ENABLE_REQUEST) {
            if (resultCode == Activity.RESULT_OK) {
                setStatus("Bluetooth activado", "#00FF88")
            } else {
                setStatus("Bluetooth requerido", "#FF4444")
            }
        }
    }
}