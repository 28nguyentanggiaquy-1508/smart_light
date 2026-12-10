package com.example.smart_light_app

import android.Manifest
import android.annotation.SuppressLint
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothManager
import android.bluetooth.le.ScanResult
import android.content.pm.PackageManager
import android.os.Build
import com.espressif.provisioning.ESPProvisionManager
import com.espressif.provisioning.listeners.BleScanListener
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {

    private val brokerDiscoveryBridge by lazy {
        BrokerDiscoveryBridge(this)
    }

    private val provisioningBridge by lazy {
        ProvisioningBridge(this)
    }

    companion object {
        private const val CHANNEL = "exercise202/provisioning"
        private const val REQUEST_BLE_PERMISSIONS = 202
    }

    private val provisionManager by lazy {
        ESPProvisionManager.getInstance(applicationContext)
    }

    private var permissionResult: MethodChannel.Result? = null
    private var activeScan: MethodChannel.Result? = null

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)

        MethodChannel(
            flutterEngine.dartExecutor.binaryMessenger,
            CHANNEL
        ).setMethodCallHandler { call, result ->
            when (call.method) {
                "ping" -> {
                    result.success("Native bridge ready")
                }

                "scanDevices" -> {
                    if (provisioningBridge.busy) {
                        result.error(
                            "BUSY",
                            "Provisioning already running",
                            null
                        )
                    } else {
                        requestPermissionsAndScan(result)
                    }
                }

                "provisionDevice" -> {
                    if (activeScan != null || permissionResult != null) {
                        result.error(
                            "BUSY",
                            "BLE scan still running",
                            null
                        )
                    } else {
                        provisioningBridge.start(call, result)
                    }
                }

                else -> {
                    result.notImplemented()
                }
            }
        }

        MethodChannel(
            flutterEngine.dartExecutor.binaryMessenger,
            "exercise202/broker_discovery"
        ).setMethodCallHandler { call, result ->
            when (call.method) {
                "discoverBrokers" -> {
                    brokerDiscoveryBridge.discover(result)
                }
                "getWifiSnapshot" -> {
                    brokerDiscoveryBridge.getWifiSnapshot(result)
                }
                else -> {
                    result.notImplemented()
                }
            }
        }
    }

    private fun requiredPermissions(): Array<String> {
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            arrayOf(
                Manifest.permission.BLUETOOTH_SCAN,
                Manifest.permission.BLUETOOTH_CONNECT
            )
        } else {
            arrayOf(
                Manifest.permission.ACCESS_FINE_LOCATION
            )
        }
    }

    private fun requestPermissionsAndScan(result: MethodChannel.Result) {
        if (permissionResult != null || activeScan != null) {
            result.error(
                "BUSY",
                "BLE operation already running",
                null
            )
            return
        }

        val missingPermissions = requiredPermissions().filter {
            checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED
        }

        if (missingPermissions.isNotEmpty()) {
            permissionResult = result
            requestPermissions(
                missingPermissions.toTypedArray(),
                REQUEST_BLE_PERMISSIONS
            )
        } else {
            scanDevices(result)
        }
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)

        if (requestCode != REQUEST_BLE_PERMISSIONS) {
            return
        }

        val result = permissionResult ?: return
        permissionResult = null

        val granted = requiredPermissions().all {
            checkSelfPermission(it) == PackageManager.PERMISSION_GRANTED
        }

        if (granted) {
            scanDevices(result)
        } else {
            result.error(
                "PERMISSION_DENIED",
                "Bluetooth permission denied",
                null
            )
        }
    }

    @SuppressLint("MissingPermission")
    private fun scanDevices(result: MethodChannel.Result) {
        if (requiredPermissions().any {
                checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED
            }
        ) {
            result.error(
                "PERMISSION_DENIED",
                "Missing BLE permissions",
                null
            )
            return
        }

        val bluetoothManager = getSystemService(BluetoothManager::class.java)
        val adapter = bluetoothManager?.adapter

        if (adapter == null || !adapter.isEnabled) {
            result.error(
                "BLUETOOTH_DISABLED",
                "Please enable Bluetooth",
                null
            )
            return
        }

        val devices = linkedMapOf<String, Map<String, Any>>()
        activeScan = result

        fun complete(
            errorCode: String? = null,
            message: String? = null
        ) {
            runOnUiThread {
                if (activeScan !== result) {
                    return@runOnUiThread
                }

                activeScan = null

                if (errorCode == null) {
                    result.success(devices.values.toList())
                } else {
                    result.error(errorCode, message, null)
                }
            }
        }

        try {
            provisionManager.searchBleEspDevices(
                "PROV_",
                object : BleScanListener {
                    override fun scanStartFailed() {
                        complete(
                            "SCAN_START_FAILED",
                            "Unable to start BLE scan"
                        )
                    }

                    override fun onPeripheralFound(
                        device: BluetoothDevice,
                        scanResult: ScanResult
                    ) {
                        runOnUiThread {
                            if (activeScan !== result) {
                                return@runOnUiThread
                            }

                            val name = scanResult.scanRecord?.deviceName
                                ?: device.name
                                ?: "Unknown"

                            val address = device.address

                            val serviceUuid = scanResult.scanRecord
                                ?.serviceUuids
                                ?.firstOrNull()
                                ?.uuid
                                ?.toString()
                                ?: ""

                            devices[address] = mapOf(
                                "name" to name,
                                "address" to address,
                                "rssi" to scanResult.rssi,
                                "serviceUuid" to serviceUuid
                            )
                        }
                    }

                    override fun scanCompleted() {
                        complete()
                    }

                    override fun onFailure(e: Exception?) {
                        complete(
                            "SCAN_FAILED",
                            e?.message ?: "BLE scan failed"
                        )
                    }
                }
            )
        } catch (e: Exception) {
            complete(
                "SCAN_EXCEPTION",
                e.message ?: "Unexpected error during BLE scan"
            )
        }
    }
}
