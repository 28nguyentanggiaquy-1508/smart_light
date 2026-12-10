package com.example.smart_light_app

import android.content.Context
import android.net.ConnectivityManager
import android.net.LinkAddress
import android.net.Network
import android.net.NetworkCapabilities
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.net.wifi.WifiManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.util.Log

import io.flutter.plugin.common.MethodChannel

import java.net.Inet4Address

@Suppress("DEPRECATION")
class BrokerDiscoveryBridge(context: Context) {
    companion object {
        private const val TAG = "BROKER_DISCOVERY"

        private const val SERVICE_TYPE = "_mqtt._tcp."
        private const val SERVICE_NAME = "Exercise202"

        private const val TIMEOUT_MS = 12000L
    }

    private val appContext = context.applicationContext

    private val handler = Handler(Looper.getMainLooper())

    private val nsdManager =
        appContext.getSystemService(Context.NSD_SERVICE) as NsdManager

    private val connectivityManager =
        appContext.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager

    private val wifiManager =
        appContext.getSystemService(Context.WIFI_SERVICE) as WifiManager

    private var activeScan: Scan? = null

    // ==========================================
    // Find active Wi-Fi network
    // ==========================================
    private fun findWifiNetwork(): Network? {
        return connectivityManager.allNetworks
            .firstOrNull { network ->
                connectivityManager
                    .getNetworkCapabilities(network)
                    ?.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) == true
            }
    }

    // ==========================================
    // Get local IPv4 addresses
    // ==========================================
    private fun ipv4Addresses(network: Network): List<LinkAddress> {
        return connectivityManager
            .getLinkProperties(network)
            ?.linkAddresses
            ?.filter { it.address is Inet4Address }
            ?: emptyList()
    }

    // ==========================================
    // Validate IPv4 subnet
    // ==========================================
    private fun isSameSubnet(remote: Inet4Address, local: LinkAddress): Boolean {
        val a = remote.address
        val b = local.address.address

        if (local.prefixLength !in 1..32) {
            return false
        }

        if (a.size != 4 || b.size != 4) {
            return false
        }

        if (
            remote.isAnyLocalAddress ||
            remote.isLoopbackAddress ||
            remote.isLinkLocalAddress ||
            remote.isMulticastAddress ||
            remote == local.address
        ) {
            return false
        }

        var bits = local.prefixLength

        for (i in 0 until 4) {
            val count = minOf(bits, 8)

            if (count == 0) {
                break
            }

            val mask = (0xff shl (8 - count)) and 0xff

            if (
                ((a[i].toInt() and 0xff) and mask) !=
                ((b[i].toInt() and 0xff) and mask)
            ) {
                return false
            }

            bits -= count
        }

        return true
    }

    // ==========================================
    // Start broker discovery
    // ==========================================
    fun discover(result: MethodChannel.Result) {
        if (activeScan != null) {
            result.error("BUSY", "Broker discovery already running", null)

            return
        }

        try {
            Log.i(TAG, "Starting MQTT broker discovery")

            val network = findWifiNetwork()

            if (
                network == null ||
                ipv4Addresses(network).isEmpty()
            ) {
                Log.w(TAG, "Wi-Fi network unavailable")

                result.error("WIFI_UNAVAILABLE", "Connect to a Wi-Fi network first", null)

                return
            }

            ipv4Addresses(network).forEach {
                Log.i(TAG, "Local address: " + "${it.address.hostAddress}/" + "${it.prefixLength}")
            }

            val scan = Scan(result, network)

            activeScan = scan

            scan.start()
        } catch (e: Exception) {
            Log.e(TAG, "Unable to start discovery", e)

            if (activeScan != null) {
                activeScan?.finish(
                    errorCode = "NSD_ERROR",
                    message = "${e.javaClass.simpleName}: " +
                        "${e.message}"
                )
            } else {
                result.error("NSD_ERROR", "Unable to access Wi-Fi network: " + "${e.message}", null)
            }
        }
    }

    // ==========================================
    // NSD Discovery Session
    // ==========================================
    private inner class Scan(
        private val result: MethodChannel.Result,
        private val network: Network
    ) : NsdManager.DiscoveryListener {
        private var resolving = false

        private var discoveryRequested = false

        private var multicastLock: WifiManager.MulticastLock? = null

        // ======================================
        // Independent ResolveListener
        // ======================================
        //
        // Important:
        // Do not reuse DiscoveryListener as
        // ResolveListener.
        //
        // Android NSD requires separate
        // listener instances.
        // ======================================
        private val resolveListener =
            object : NsdManager.ResolveListener {
                override fun onServiceResolved(serviceInfo: NsdServiceInfo) {
                    this@Scan.handleServiceResolved(serviceInfo)
                }

                override fun onResolveFailed(serviceInfo: NsdServiceInfo, errorCode: Int) {
                    this@Scan.handleResolveFailed(serviceInfo, errorCode)
                }
            }

        // ======================================
        // Discovery timeout
        // ======================================
        private val timeout = Runnable {
            Log.w(TAG, "Broker discovery timeout")

            finish()
        }

        private fun isActive(): Boolean {
            return activeScan === this
        }

        // ======================================
        // Start NSD
        // ======================================
        fun start() {
            Log.i(TAG, "Acquiring multicast lock")

            multicastLock =
                wifiManager.createMulticastLock("exercise202-mdns").apply {
                    setReferenceCounted(false)

                    acquire()
                }

            handler.postDelayed(timeout, TIMEOUT_MS)

            Log.i(TAG, "Searching for $SERVICE_TYPE")

            nsdManager.discoverServices(SERVICE_TYPE, NsdManager.PROTOCOL_DNS_SD, this)

            discoveryRequested = true
        }

        // ======================================
        // Discovery started
        // ======================================
        override fun onDiscoveryStarted(serviceType: String) {
            Log.i(TAG, "Discovery started: $serviceType")
        }

        // ======================================
        // Service found
        // ======================================
        override fun onServiceFound(serviceInfo: NsdServiceInfo) {
            handler.post {
                if (!isActive() || resolving) {
                    return@post
                }

                Log.i(TAG, "Service found: " + serviceInfo.serviceName)

                Log.i(TAG, "Service type: " + serviceInfo.serviceType)

                if (
                    !serviceInfo.serviceName.equals(
                        SERVICE_NAME,
                        ignoreCase = true
                    )
                ) {
                    Log.i(TAG, "Ignoring unrelated service")

                    return@post
                }

                resolving = true

                try {
                    Log.i(TAG, "Resolving service: " + serviceInfo.serviceName)

                    // IMPORTANT:
                    // Use independent resolveListener,
                    // not "this".

                    nsdManager.resolveService(serviceInfo, resolveListener)
                } catch (e: Exception) {
                    resolving = false

                    Log.e(TAG, "Unable to resolve broker", e)

                    finish(
                        errorCode = "RESOLVE_ERROR",
                        message = "Resolve error: " +
                            "${e.javaClass.simpleName}: " +
                            "${e.message}"
                    )
                }
            }
        }

        // ======================================
        // Handle resolved service
        // ======================================
        private fun handleServiceResolved(serviceInfo: NsdServiceInfo) {
            handler.post {
                if (!isActive()) {
                    return@post
                }

                resolving = false

                Log.i(TAG, "Service resolved successfully")

                Log.i(TAG, "Service name: " + serviceInfo.serviceName)

                Log.i(TAG, "Service port: " + serviceInfo.port)

                // ==================================
                // Read TXT records
                // ==================================
                val txt =
                    serviceInfo.attributes.mapValues {
                        it.value?.toString(Charsets.UTF_8) ?: ""
                    }

                Log.i(TAG, "TXT records: $txt")

                // ==================================
                // Validate Exercise202 service
                // ==================================
                val matches =
                    serviceInfo.serviceName.equals(
                        SERVICE_NAME,
                        ignoreCase = true
                    ) &&
                    txt["project"] == "exercise202" &&
                    txt["broker_id"] == "exercise202-main" &&
                    txt["protocol"] == "mqtt" &&
                    txt["auth"] == "required"

                if (
                    !matches ||
                    serviceInfo.port !in 1..65535
                ) {
                    Log.w(TAG, "Service validation failed")

                    finish()

                    return@post
                }

                Log.i(TAG, "TXT record validation passed")

                // ==================================
                // Verify current network
                // ==================================
                val currentLocalAddresses = ipv4Addresses(network)

                if (currentLocalAddresses.isEmpty()) {
                    Log.w(TAG, "Wi-Fi network changed")

                    finish(errorCode = "NETWORK_CHANGED", message = "Wi-Fi network changed")

                    return@post
                }

                // ==================================
                // Get broker IP addresses
                // ==================================
                val hostAddresses =
                    if (Build.VERSION.SDK_INT >= 34) {
                        serviceInfo.hostAddresses
                    } else {
                        listOfNotNull(serviceInfo.host)
                    }

                hostAddresses.forEach {
                    Log.i(TAG, "Resolved address: " + it.hostAddress)
                }

                // ==================================
                // Filter and deduplicate IPv4
                // ==================================
                val candidates = hostAddresses
                    .filterIsInstance<Inet4Address>()
                    .filter { remote ->
                        val valid =
                            currentLocalAddresses.any {
                                isSameSubnet(remote, it)
                            }

                        if (!valid) {
                            Log.w(
                                TAG,
                                "Ignoring address " +
                                "outside subnet: " +
                                remote.hostAddress
                            )
                        }

                        valid
                    }
                    .mapNotNull { it.hostAddress }
                    .distinct()
                    .take(8)
                    .map { host ->
                        Log.i(TAG, "Broker candidate: " + "mqtt://$host:" + serviceInfo.port)

                        mapOf(
                            "name" to SERVICE_NAME,
                            "host" to host,
                            "port" to serviceInfo.port,
                            "brokerId" to "exercise202-main"
                        )
                    }

                Log.i(TAG, "Valid candidates: " + candidates.size)

                finish(candidates = candidates)
            }
        }

        // ======================================
        // Handle resolve failure
        // ======================================
        private fun handleResolveFailed(serviceInfo: NsdServiceInfo, errorCode: Int) {
            handler.post {
                if (!isActive()) {
                    return@post
                }

                resolving = false

                Log.e(
                    TAG,
                    "Resolve failed: " +
                    "${serviceInfo.serviceName}, " +
                    "errorCode=$errorCode"
                )

                finish(errorCode = "RESOLVE_FAILED", message = "NSD resolve error: $errorCode")
            }
        }

        // ======================================
        // Service lost
        // ======================================
        override fun onServiceLost(serviceInfo: NsdServiceInfo) {
            handler.post {
                Log.i(TAG, "Service lost: " + serviceInfo.serviceName)

                if (
                    isActive() &&
                    resolving &&
                    serviceInfo.serviceName.equals(SERVICE_NAME, ignoreCase = true)
                ) {
                    finish(errorCode = "SERVICE_LOST", message = "Broker became unavailable")
                }
            }
        }

        // ======================================
        // Discovery stopped
        // ======================================
        override fun onDiscoveryStopped(serviceType: String) {
            Log.i(TAG, "Discovery stopped: $serviceType")
        }

        // ======================================
        // Start discovery failure
        // ======================================
        override fun onStartDiscoveryFailed(serviceType: String, errorCode: Int) {
            handler.post {
                if (!isActive()) {
                    return@post
                }

                discoveryRequested = false

                Log.e(TAG, "Start discovery failed: $errorCode")

                finish(errorCode = "DISCOVERY_FAILED", message = "NSD error: $errorCode")
            }
        }

        // ======================================
        // Stop discovery failure
        // ======================================
        override fun onStopDiscoveryFailed(serviceType: String, errorCode: Int) {
            handler.post {
                Log.w(TAG, "Stop discovery failed: $errorCode")

                if (isActive()) {
                    discoveryRequested = false

                    finish(errorCode = "STOP_FAILED", message = "NSD error: $errorCode")
                }
            }
        }

        // ======================================
        // Finish discovery and release resources
        // ======================================
        fun finish(
            candidates: List<Map<String, Any>> = emptyList(),
            errorCode: String? = null,
            message: String? = null
        ) {
            if (!isActive()) {
                return
            }

            activeScan = null

            handler.removeCallbacks(timeout)

            // ==================================
            // Stop service discovery
            // ==================================
            if (discoveryRequested) {
                runCatching {
                    nsdManager.stopServiceDiscovery(this)
                }.onFailure {
                    Log.w(TAG, "Stop discovery warning", it)
                }
            }

            discoveryRequested = false

            // ==================================
            // Stop service resolution
            // ==================================
            if (
                resolving &&
                Build.VERSION.SDK_INT >= 34
            ) {
                runCatching {
                    // IMPORTANT:
                    // Use resolveListener here.

                    nsdManager.stopServiceResolution(resolveListener)
                }.onFailure {
                    Log.w(TAG, "Stop resolution warning", it)
                }
            }

            resolving = false

            // ==================================
            // Release multicast lock
            // ==================================
            runCatching {
                multicastLock?.let {
                    if (it.isHeld) {
                        it.release()

                        Log.i(TAG, "Multicast lock released")
                    }
                }
            }.onFailure {
                Log.w(TAG, "Multicast lock release warning", it)
            }

            multicastLock = null

            // ==================================
            // Return result to Flutter
            // ==================================
            if (errorCode == null) {
                Log.i(TAG, "Discovery completed. " + "Candidates: ${candidates.size}")

                result.success(candidates)
            } else {
                Log.e(TAG, "Discovery failed: " + "$errorCode - $message")

                result.error(errorCode, message, null)
            }
        }
    }

    // ==========================================
    // Cancel discovery
    // ==========================================
    fun getWifiSnapshot(result: MethodChannel.Result) {
        try {
            val networks = connectivityManager.allNetworks.filter { network ->
                val capabilities = connectivityManager.getNetworkCapabilities(network)

                capabilities?.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) == true
            }

            val candidates = networks.mapNotNull { network ->
                val addresses =
                    ipv4Addresses(network)
                        .filter {
                            !it.address.isAnyLocalAddress &&
                            !it.address.isLinkLocalAddress &&
                            !it.address.isLoopbackAddress
                        }
                        .map {
                            "${it.address.hostAddress}/${it.prefixLength}"
                        }
                        .distinct()
                        .sorted()

                if (addresses.isEmpty()) {
                    null
                } else {
                    mapOf("networkId" to network.networkHandle.toString(), "addresses" to addresses)
                }
            }

            // Do not guess which Wi-Fi network to use
            // if multiple candidates are available.
            if (candidates.size != 1) {
                result.success(null)

                return
            }

            result.success(candidates.first())
        } catch (e: Exception) {
            Log.e("NETWORK_MONITOR", "Unable to read Wi-Fi snapshot", e)

            result.error("NETWORK_STATE_ERROR", "Unable to read Wi-Fi network state", null)
        }
    }

    fun close() {
        Log.i(TAG, "Closing BrokerDiscoveryBridge")

        activeScan?.finish(errorCode = "CANCELLED", message = "Broker discovery cancelled")
    }
}
