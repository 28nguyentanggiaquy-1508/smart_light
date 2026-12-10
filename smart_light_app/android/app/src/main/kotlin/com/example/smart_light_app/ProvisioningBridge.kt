
package com.example.smart_light_app

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.bluetooth.BluetoothManager
import android.content.pm.PackageManager
import android.os.Build
import android.os.Handler
import android.os.Looper

import com.espressif.provisioning.ESPConstants
import com.espressif.provisioning.ESPDevice
import com.espressif.provisioning.ESPProvisionManager
import com.espressif.provisioning.DeviceConnectionEvent
import com.espressif.provisioning.listeners.ResponseListener
import com.espressif.provisioning.listeners.ProvisionListener

import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel

import org.greenrobot.eventbus.EventBus
import org.greenrobot.eventbus.Subscribe
import org.greenrobot.eventbus.ThreadMode
import org.json.JSONObject

import java.util.UUID

class ProvisioningBridge(
    private val activity: Activity
) {

    private val manager =
        ESPProvisionManager.getInstance(
            activity.applicationContext
        )

    private val handler =
        Handler(Looper.getMainLooper())

    private var device: ESPDevice? = null
    private var result: MethodChannel.Result? = null

    private var stage = "IDLE"

    private data class SetupRequest(
        val address: String,
        val serviceUuid: String,
        val pop: String,
        val ssid: String,
        val wifiPassword: String,
        val brokerHost: String,
        val brokerPort: Int
    )

    private var request: SetupRequest? = null

    val busy: Boolean
        get() = result != null

    private val timeout = Runnable {
        finish(
            "TIMEOUT",
            "Provisioning timed out at $stage"
        )
    }

    @SuppressLint("MissingPermission")
    fun start(
        call: MethodCall,
        callback: MethodChannel.Result
    ) {

        if (busy) {
            callback.error(
                "BUSY",
                "Provisioning already running",
                null
            )
            return
        }

        val config = SetupRequest(
            address = call.argument<String>("address") ?: "",
            serviceUuid = call.argument<String>("serviceUuid") ?: "",
            pop = call.argument<String>("pop") ?: "",
            ssid = call.argument<String>("ssid") ?: "",
            wifiPassword =
                call.argument<String>("wifiPassword") ?: "",
            brokerHost =
                call.argument<String>("brokerHost") ?: "",
            brokerPort =
                call.argument<Int>("brokerPort") ?: 0
        )

        if (
            config.address.isBlank() ||
            config.serviceUuid.isBlank() ||
            config.pop.isBlank() ||
            config.ssid.isBlank() ||
            !config.brokerHost.matches(
                Regex("[A-Za-z0-9.-]{1,128}")
            ) ||
            config.brokerPort !in 1..65535
        ) {
            callback.error(
                "INVALID_CONFIG",
                "Invalid network configuration",
                null
            )
            return
        }

        if (
            Build.VERSION.SDK_INT >= Build.VERSION_CODES.S &&
            activity.checkSelfPermission(
                Manifest.permission.BLUETOOTH_CONNECT
            ) != PackageManager.PERMISSION_GRANTED
        ) {
            callback.error(
                "PERMISSION_DENIED",
                "Bluetooth permission required",
                null
            )
            return
        }

        val adapter = activity
            .getSystemService(BluetoothManager::class.java)
            ?.adapter

        if (adapter == null || !adapter.isEnabled) {
            callback.error(
                "BLUETOOTH_DISABLED",
                "Please enable Bluetooth",
                null
            )
            return
        }

        result = callback
        request = config
        stage = "BLE_CONNECT"

        try {
            UUID.fromString(config.serviceUuid)

            if (!EventBus.getDefault().isRegistered(this)) {
                EventBus.getDefault().register(this)
            }

            handler.postDelayed(timeout, 120_000)

            val esp = manager.createESPDevice(
                ESPConstants.TransportType.TRANSPORT_BLE,
                ESPConstants.SecurityType.SECURITY_1
            )

            device = esp

            esp.setProofOfPossession(config.pop)

            esp.connectBLEDevice(
                adapter.getRemoteDevice(config.address),
                config.serviceUuid
            )

        } catch (e: Exception) {
            finish(
                "CONNECT_FAILED",
                "Unable to connect BLE device"
            )
        }
    }

    @Subscribe(threadMode = ThreadMode.MAIN)
    fun onDeviceConnection(event: DeviceConnectionEvent) {

        if (!busy) return

        when (event.eventType) {

            ESPConstants.EVENT_DEVICE_CONNECTED -> {
                if (stage == "BLE_CONNECT") {
                    sendMqttConfiguration()
                }
            }

            ESPConstants.EVENT_DEVICE_CONNECTION_FAILED -> {
                finish(
                    "BLE_FAILED",
                    "BLE connection failed"
                )
            }

            ESPConstants.EVENT_DEVICE_DISCONNECTED -> {
                finish(
                    "BLE_DISCONNECTED",
                    "Device disconnected at $stage"
                )
            }
        }
    }

    private fun sendMqttConfiguration() {

        val esp = device ?: return
        val config = request ?: return

        try {
            val info = JSONObject(esp.getVersionInfo())
                .getJSONObject("prov")

            if (
                info.optInt("sec_ver", 1) != 1 ||
                esp.getDeviceCapabilities()
                    .contains("no_pop")
            ) {
                finish(
                    "SECURITY_MISMATCH",
                    "Device must support Security 1 with PoP"
                )
                return
            }

            stage = "MQTT_CONFIG"

            val payload =
                "${config.brokerHost}:${config.brokerPort}"
                    .toByteArray(Charsets.UTF_8)

            esp.sendDataToCustomEndPoint(
                "mqtt-config",
                payload,

                object : ResponseListener {

                    override fun onSuccess(
                        returnData: ByteArray?
                    ) {
                        handler.post {
                            if (
                                !busy ||
                                device !== esp ||
                                stage != "MQTT_CONFIG"
                            ) return@post

                            val response =
                                returnData
                                    ?.toString(Charsets.UTF_8)
                                    ?.trim()
                                    ?: ""

                            if (response == "OK") {
                                provisionWifi()
                            } else {
                                finish(
                                    "MQTT_CONFIG_FAILED",
                                    "ESP32 rejected MQTT configuration"
                                )
                            }
                        }
                    }

                    override fun onFailure(e: Exception) {
                        handler.post {
                            if (device === esp && busy) {
                                finish(
                                    "SESSION_FAILED",
                                    "Check PoP or BLE session"
                                )
                            }
                        }
                    }
                }
            )

        } catch (e: Exception) {
            finish(
                "MQTT_CONFIG_FAILED",
                "Unable to configure MQTT endpoint"
            )
        }
    }

    private fun provisionWifi() {

        val esp = device ?: return
        val config = request ?: return

        stage = "WIFI_PROVISION"

        fun fail(code: String, message: String) {
            handler.post {
                if (device === esp && busy) {
                    finish(code, message)
                }
            }
        }

        try {
            esp.provision(
                config.ssid,
                config.wifiPassword,

                object : ProvisionListener {

                    override fun createSessionFailed(
                        e: Exception
                    ) {
                        fail(
                            "SESSION_FAILED",
                            "Unable to authenticate device"
                        )
                    }

                    override fun wifiConfigSent() {
                        // Wi-Fi credentials delivered.
                    }

                    override fun wifiConfigFailed(
                        e: Exception
                    ) {
                        fail(
                            "WIFI_SEND_FAILED",
                            "Unable to send Wi-Fi credentials"
                        )
                    }

                    override fun wifiConfigApplied() {
                        // ESP32 is applying configuration.
                    }

                    override fun wifiConfigApplyFailed(
                        e: Exception
                    ) {
                        fail(
                            "WIFI_APPLY_FAILED",
                            "Unable to apply Wi-Fi configuration"
                        )
                    }

                    override fun provisioningFailedFromDevice(
                        reason: ESPConstants.ProvisionFailureReason
                    ) {
                        fail(
                            "WIFI_FAILED",
                            reason.name
                        )
                    }

                    override fun deviceProvisioningSuccess() {
                        handler.post {
                            if (device === esp && busy) {
                                finish()
                            }
                        }
                    }

                    override fun onProvisioningFailed(
                        e: Exception
                    ) {
                        fail(
                            "PROVISIONING_FAILED",
                            "Wi-Fi provisioning failed"
                        )
                    }
                }
            )

        } catch (e: Exception) {
            finish(
                "WIFI_ERROR",
                "Unable to start Wi-Fi provisioning"
            )
        }
    }

    private fun finish(
        errorCode: String? = null,
        message: String? = null
    ) {

        val callback = result ?: return

        val oldDevice = device

        result = null
        request = null
        device = null
        stage = "IDLE"

        handler.removeCallbacks(timeout)

        if (EventBus.getDefault().isRegistered(this)) {
            EventBus.getDefault().unregister(this)
        }

        runCatching {
            oldDevice?.disconnectDevice()
        }

        if (errorCode == null) {
            callback.success(
                mapOf(
                    "mqttConfigSaved" to true,
                    "wifiProvisioned" to true
                )
            )
        } else {
            callback.error(
                errorCode,
                message,
                null
            )
        }
    }

    fun close() {
        if (busy) {
            finish(
                "CANCELLED",
                "Provisioning cancelled"
            )
        }
    }
}
