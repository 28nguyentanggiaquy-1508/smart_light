import os
import secrets
from contextlib import asynccontextmanager
from typing import Literal

from pydantic import BaseModel, ConfigDict

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from mqtt_service import GatewayError, MqttService


def required_env(name):
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f'Missing environment variable: {name}')
    return value


@asynccontextmanager
async def lifespan(app):
    token = required_env('GATEWAY_TOKEN')
    if len(token) < 32:
        raise RuntimeError('GATEWAY_TOKEN must be at least 32 characters')
    app.state.token = token.encode('utf-8')
    service = MqttService(
        os.environ.get('MQTT_HOST', '127.0.0.1'),
        int(os.environ.get('MQTT_PORT', '1884')),
        required_env('MQTT_USERNAME'),
        required_env('MQTT_PASSWORD'),
    )
    app.state.mqtt = service
    service.start()
    try:
        yield
    finally:
        service.stop()


app = FastAPI(title='Exercise202 MQTT Gateway', version='0.2.0', lifespan=lifespan)
bearer = HTTPBearer(auto_error=False)


def authorize(request: Request, credentials: HTTPAuthorizationCredentials = Depends(bearer)):
    if (credentials is None or not secrets.compare_digest(
            credentials.credentials.encode('utf-8'), request.app.state.token)):
        raise HTTPException(401, 'Invalid or missing token', headers={'WWW-Authenticate': 'Bearer'})


@app.get('/api/health')
def health():
    return {'status': 'ok', 'phase': '4B', 'control_enabled': True}


@app.get('/api/mqtt/status', dependencies=[Depends(authorize)])
def mqtt_status(request: Request):
    data = request.app.state.mqtt.snapshot()
    return {k: data[k] for k in ('broker_connected', 'subscriptions_ready')}


@app.get('/api/device/state', dependencies=[Depends(authorize)])
def device_state(request: Request):
    return request.app.state.mqtt.snapshot()


@app.post('/api/device/sync', dependencies=[Depends(authorize)])
def device_sync(request: Request):
    try:
        return request.app.state.mqtt.sync()
    except GatewayError as exc:
        reason = str(exc)
        status = 504 if reason == 'sync_timeout' else 409 if reason == 'sync_busy' else 503
        raise HTTPException(status_code=status, detail=reason) from exc


class ControlRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    state: Literal['ON', 'OFF']


@app.post('/api/device/control', dependencies=[Depends(authorize)])
def device_control(body: ControlRequest, request: Request):
    try:
        return request.app.state.mqtt.control(body.state)
    except GatewayError as exc:
        reason = str(exc)
        if reason == 'control_busy':
            status = 409
        elif reason in ('sync_timeout', 'control_unconfirmed', 'control_publish_unconfirmed'):
            status = 504
        else:
            status = 503
        raise HTTPException(status_code=status, detail=reason) from exc
