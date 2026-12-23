"""Smart Light MQTT bridge (phase 4B)."""
import threading
import time
import uuid

import paho.mqtt.client as mqtt

CONTROL_TOPIC = 'exercise202/relay/control'
DEVICE_TOPIC = 'exercise202/device/status'
STATE_TOPIC = 'exercise202/relay/status'
SYNC_REQUEST = 'exercise202/device/sync/request'
SYNC_RESPONSE = 'exercise202/device/sync/response'
FRESH_SECONDS = 12.0


class GatewayError(Exception):
    pass


class MqttService:
    def __init__(self, host, port, username, password):
        self.host, self.port = host, port
        self.cv = threading.Condition()
        self.sync_lock = threading.Lock()
        self.connected = False
        self.ready = False
        self.generation = 0
        self.subscription_mid = None
        self.presence = None
        self.state = None
        self.state_time = None
        self.source = None
        self.pending = None
        self.reply = None
        self.client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id='webgw-' + uuid.uuid4().hex[:12],
            protocol=mqtt.MQTTv311,
            clean_session=True,
        )
        self.client.username_pw_set(username, password)
        self.client.reconnect_delay_set(min_delay=1, max_delay=15)
        self.client.on_connect = self.on_connect
        self.client.on_disconnect = self.on_disconnect
        self.client.on_subscribe = self.on_subscribe
        self.client.on_message = self.on_message

    def start(self):
        self.client.connect_async(self.host, self.port, keepalive=30)
        self.client.loop_start()

    def stop(self):
        self.client.disconnect()
        self.client.loop_stop()

    def reset_state(self):
        self.state = self.state_time = self.source = None
        self.presence = None
        self.pending = self.reply = None
        self.generation += 1

    def on_connect(self, client, userdata, flags, reason_code, properties):
        with self.cv:
            self.reset_state()
            self.connected = not reason_code.is_failure
            self.ready = False
            self.subscription_mid = None
            if self.connected:
                result, mid = client.subscribe([
                    (DEVICE_TOPIC, 1), (STATE_TOPIC, 0), (SYNC_RESPONSE, 0)
                ])
                if result == mqtt.MQTT_ERR_SUCCESS:
                    self.subscription_mid = mid
            self.cv.notify_all()

    def on_disconnect(self, client, userdata, disconnect_flags, reason_code, properties):
        with self.cv:
            self.connected = self.ready = False
            self.subscription_mid = None
            self.reset_state()
            self.cv.notify_all()

    def on_subscribe(self, client, userdata, mid, reason_code_list, properties):
        with self.cv:
            if self.connected and mid == self.subscription_mid:
                self.ready = (len(reason_code_list) == 3 and
                              all(not code.is_failure for code in reason_code_list))
            self.cv.notify_all()

    def record_state(self, state, source):
        self.state = state
        self.state_time = time.monotonic()
        self.source = source

    def on_message(self, client, userdata, msg):
        # All accepted application payloads are small ASCII strings.
        if len(msg.payload) > 64:
            return
        try:
            payload = msg.payload.decode('ascii')
        except UnicodeDecodeError:
            return
        with self.cv:
            if not self.connected:
                return
            if msg.topic == DEVICE_TOPIC and payload in ('ONLINE', 'OFFLINE'):
                self.presence = payload
                if payload == 'OFFLINE':
                    self.generation += 1
                    self.state = self.state_time = self.source = None
                    self.reply = None
                    self.pending = None
            elif msg.topic == STATE_TOPIC and not msg.retain and payload in ('ON', 'OFF'):
                self.record_state(payload, 'live_publish')
            elif msg.topic == SYNC_RESPONSE and not msg.retain and self.pending:
                request_id, sep, state = payload.partition('|')
                if sep and request_id == self.pending and state in ('ON', 'OFF'):
                    self.reply = state
                    self.record_state(state, 'sync_response')
            self.cv.notify_all()

    def snapshot(self):
        with self.cv:
            age = None if self.state_time is None else time.monotonic() - self.state_time
            fresh = self.ready and age is not None and age <= FRESH_SECONDS
            return {
                'broker_connected': self.connected,
                'subscriptions_ready': self.ready,
                'device_presence_hint': self.presence,
                'device_online': bool(fresh),
                'state': self.state if fresh else None,
                'state_source': self.source if fresh else None,
                'state_age_seconds': round(age, 2) if fresh else None,
            }

    def _check_generation(self, generation):
        if not self.ready or self.generation != generation:
            raise GatewayError('connection_or_device_changed')

    def _sync_locked(self, timeout, generation):
        # Caller owns sync_lock; callbacks only use cv.
        request_id = uuid.uuid4().hex
        with self.cv:
            self._check_generation(generation)
            self.pending, self.reply = request_id, None
        try:
            info = self.client.publish(SYNC_REQUEST, request_id, qos=0, retain=False)
            if info.rc != mqtt.MQTT_ERR_SUCCESS:
                raise GatewayError('sync_publish_failed')
            deadline = time.monotonic() + timeout
            with self.cv:
                while True:
                    self._check_generation(generation)
                    if self.pending != request_id:
                        raise GatewayError('connection_or_device_changed')
                    if self.reply is not None:
                        return {'request_id': request_id, 'state': self.reply,
                                'device_online': True, 'state_source': 'sync_response'}
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise GatewayError('sync_timeout')
                    self.cv.wait(remaining)
        finally:
            with self.cv:
                if self.pending == request_id:
                    self.pending = self.reply = None

    def sync(self, timeout=5.0):
        if not self.sync_lock.acquire(blocking=False):
            raise GatewayError('sync_busy')
        try:
            with self.cv:
                if not self.ready:
                    raise GatewayError('broker_not_ready')
                generation = self.generation
            return self._sync_locked(timeout, generation)
        finally:
            self.sync_lock.release()

    def control(self, target, timeout=5.0):
        if target not in ('ON', 'OFF'):
            raise ValueError('Invalid target')
        if not self.sync_lock.acquire(blocking=False):
            raise GatewayError('control_busy')
        try:
            with self.cv:
                if not self.ready:
                    raise GatewayError('broker_not_ready')
                generation = self.generation
            # Prove device is responsive before sending a command.
            before = self._sync_locked(timeout, generation)
            if before['state'] == target:
                return dict(before, requested_state=target,
                            result='already_in_state', command_sent=False)
            with self.cv:
                self._check_generation(generation)
            # Explicit ON/OFF, never retained; no QoS 1 reconnect replay.
            # QoS 0 deliberately favors no retransmission over delivery guarantee.
            info = self.client.publish(CONTROL_TOPIC, target, qos=0, retain=False)
            if info.rc != mqtt.MQTT_ERR_SUCCESS:
                raise GatewayError('control_publish_unconfirmed')
            # Only retry readback, never retry an actuation automatically.
            deadline = time.monotonic() + timeout
            try:
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise GatewayError('control_unconfirmed')
                    after = self._sync_locked(remaining, generation)
                    if after['state'] == target:
                        return dict(after, requested_state=target,
                                    result='state_confirmed', command_sent=True)
                    # No busy loop if a device responds instantly with old state.
                    time.sleep(min(0.25, max(0.0, deadline - time.monotonic())))
            except GatewayError as exc:
                raise GatewayError('control_unconfirmed') from exc
        finally:
            self.sync_lock.release()
