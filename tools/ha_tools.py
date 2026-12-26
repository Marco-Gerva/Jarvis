# tools/ha_tools.py - Tool completi per Home Assistant
import requests
import base64
from typing import Dict, Any, List, Optional
from config import get_settings
from tools.registry import tool


class HAClient:
    def __init__(self):
        self.settings = get_settings()
        self.base_url = self.settings.ha_url.rstrip('/')
        self.token = self.settings.ha_token
        self.headers = {'Authorization': f'Bearer {self.token}', 'Content-Type': 'application/json'}
        self.timeout = 10

    def _request(self, method, endpoint, **kwargs):
        url = f'{self.base_url}{endpoint}'
        r = requests.request(method, url, headers=self.headers, timeout=self.timeout, **kwargs)
        if r.ok: return r.json() if r.content else {'success': True}
        return {'error': f'HTTP {r.status_code}: {r.text}'}

    def get_states(self): return self._request('GET', '/api/states')
    def get_state(self, entity_id): return self._request('GET', f'/api/states/{entity_id}')
    def call_service(self, domain, service, entity_id=None, **data):
        d = {'entity_id': entity_id} if entity_id else {}
        d.update(data)
        return self._request('POST', f'/api/services/{domain}/{service}', json=d)
    def turn_on(self, entity_id, **kw): return self.call_service(entity_id.split('.')[0], 'turn_on', entity_id, **kw)
    def turn_off(self, entity_id, **kw): return self.call_service(entity_id.split('.')[0], 'turn_off', entity_id, **kw)
    def toggle(self, entity_id, **kw): return self.call_service(entity_id.split('.')[0], 'toggle', entity_id, **kw)
    def set_light(self, entity_id, brightness=None, color_temp=None, rgb_color=None, kelvin=None, **kw):
        d = {}
        if brightness is not None: d['brightness_pct'] = brightness
        if color_temp is not None: d['color_temp_kelvin'] = color_temp
        if rgb_color is not None: d['rgb_color'] = rgb_color
        if kelvin is not None: d['kelvin'] = kelvin
        return self.call_service('light', 'turn_on', entity_id, **d)
    def set_climate(self, entity_id, temperature=None, hvac_mode=None, fan_mode=None, **kw):
        d = {}
        if temperature is not None: d['temperature'] = temperature
        if hvac_mode is not None: d['hvac_mode'] = hvac_mode
        if fan_mode is not None: d['fan_mode'] = fan_mode
        return self.call_service('climate', 'set_temperature', entity_id, **d)
    def set_cover(self, entity_id, position=None, tilt=None):
        d = {}
        if position is not None: d['position'] = position
        if tilt is not None: d['tilt_position'] = tilt
        return self.call_service('cover', 'set_cover_position', entity_id, **d)
    def camera_snapshot(self, entity_id):
        url = f'{self.base_url}/api/camera_proxy/{entity_id}'
        r = requests.get(url, headers={'Authorization': f'Bearer {self.token}'}, timeout=self.timeout)
        if r.ok: return {'image_base64': base64.b64encode(r.content).decode(), 'content_type': r.headers.get('Content-Type', 'image/jpeg'), 'size_bytes': len(r.content)}
        return {'error': f'HTTP {r.status_code}'}
    def camera_stream_urls(self, entity_id):
        base = self.base_url
        return {'mjpeg_url': f'{base}/api/camera_proxy_stream/{entity_id}', 'hls_url': f'{base}/api/camera_proxy/{entity_id}.m3u8'}
    def trigger_automation(self, entity_id): return self.call_service('automation', 'trigger', entity_id)
    def run_script(self, entity_id): return self.call_service('script', 'turn_on', entity_id)
    def activate_scene(self, entity_id): return self.call_service('scene', 'turn_on', entity_id)
    def get_config(self): return self._request('GET', '/api/config')
    def get_entities_by_domain(self, domain):
        return [s for s in self.get_states() if s.get('entity_id', '').startswith(f'{domain}.')]

_ha_client = None
def get_ha_client():
    global _ha_client
    if _ha_client is None: _ha_client = HAClient()
    return _ha_client

@tool(name='ha_get_state', description='Get state of a Home Assistant entity', parameters={'type': 'object', 'properties': {'entity_id': {'type': 'string', 'description': 'Entity ID (es. light.living_room)'}}, 'required': ['entity_id']})
def ha_get_state(entity_id): return get_ha_client().get_state(entity_id)

@tool(name='ha_get_states', description='Get all entity states, optionally filtered by domain', parameters={'type': 'object', 'properties': {'domain': {'type': 'string', 'description': 'Filter by domain (light, switch, sensor, climate, etc.)'}}, 'required': []})
def ha_get_states(domain=None):
    c = get_ha_client()
    if domain: entities = c.get_entities_by_domain(domain); return {'entities': entities, 'count': len(entities), 'domain': domain}
    states = c.get_states(); return {'entities': states, 'count': len(states)}

@tool(name='ha_call_service', description='Call a Home Assistant service', parameters={'type': 'object', 'properties': {'domain': {'type': 'string', 'description': 'Domain (light, climate, switch, cover, media_player, etc.)'}, 'service': {'type': 'string', 'description': 'Service (turn_on, turn_off, toggle, set_temperature, etc.)'}, 'entity_id': {'type': 'string', 'description': 'Entity ID'}, 'service_data': {'type': 'object', 'description': 'Additional data (brightness, temperature, position, etc.)', 'default': {}}}, 'required': ['domain', 'service', 'entity_id']})
def ha_call_service(domain, service, entity_id, service_data=None): return get_ha_client().call_service(domain, service, entity_id, **(service_data or {}))

@tool(name='ha_control_light', description='Control a light (on/off/brightness/color)', parameters={'type': 'object', 'properties': {'entity_id': {'type': 'string', 'description': 'Light entity ID'}, 'action': {'type': 'string', 'enum': ['on', 'off', 'toggle'], 'description': 'Action'}, 'brightness': {'type': 'integer', 'description': 'Brightness 0-100%', 'minimum': 0, 'maximum': 100}, 'color_temp': {'type': 'integer', 'description': 'Color temperature in Kelvin (2000-6500)'}, 'rgb_color': {'type': 'array', 'items': {'type': 'integer'}, 'description': 'RGB color [r,g,b]'}}, 'required': ['entity_id', 'action']})
def ha_control_light(entity_id, action, brightness=None, color_temp=None, rgb_color=None):
    c = get_ha_client()
    if action == 'on': return c.set_light(entity_id, brightness=brightness, color_temp=color_temp, rgb_color=rgb_color)
    elif action == 'off': return c.turn_off(entity_id)
    elif action == 'toggle': return c.toggle(entity_id)
    return {'error': 'Invalid action'}

@tool(name='ha_control_climate', description='Control climate/hvac (temperature, mode, fan)', parameters={'type': 'object', 'properties': {'entity_id': {'type': 'string', 'description': 'Climate entity ID'}, 'temperature': {'type': 'number', 'description': 'Target temperature'}, 'hvac_mode': {'type': 'string', 'enum': ['heat', 'cool', 'auto', 'off', 'fan_only', 'dry']}, 'fan_mode': {'type': 'string', 'description': 'Fan mode (auto, low, medium, high)'}}, 'required': ['entity_id']})
def ha_control_climate(entity_id, temperature=None, hvac_mode=None, fan_mode=None): return get_ha_client().set_climate(entity_id, temperature=temperature, hvac_mode=hvac_mode, fan_mode=fan_mode)

@tool(name='ha_control_cover', description='Control cover/blinds (open/close/position/tilt)', parameters={'type': 'object', 'properties': {'entity_id': {'type': 'string', 'description': 'Cover entity ID'}, 'action': {'type': 'string', 'enum': ['open', 'close', 'stop', 'set_position'], 'description': 'Action'}, 'position': {'type': 'integer', 'description': 'Position 0-100%', 'minimum': 0, 'maximum': 100}, 'tilt': {'type': 'integer', 'description': 'Tilt position 0-100%', 'minimum': 0, 'maximum': 100}}, 'required': ['entity_id', 'action']})
def ha_control_cover(entity_id, action, position=None, tilt=None):
    c = get_ha_client()
    if action == 'open': return c.call_service('cover', 'open_cover', entity_id)
    elif action == 'close': return c.call_service('cover', 'close_cover', entity_id)
    elif action == 'stop': return c.call_service('cover', 'stop_cover', entity_id)
    elif action == 'set_position': return c.set_cover(entity_id, position=position, tilt=tilt)
    return {'error': 'Invalid action'}

@tool(name='ha_camera_snapshot', description='Get snapshot from Home Assistant camera', parameters={'type': 'object', 'properties': {'entity_id': {'type': 'string', 'description': 'Camera entity ID (es. camera.ingresso)'}}, 'required': ['entity_id']})
def ha_camera_snapshot(entity_id): return get_ha_client().camera_snapshot(entity_id)

@tool(name='ha_camera_stream_url', description='Get MJPEG/HLS stream URLs for Home Assistant camera', parameters={'type': 'object', 'properties': {'entity_id': {'type': 'string', 'description': 'Camera entity ID'}}, 'required': ['entity_id']})
def ha_camera_stream_url(entity_id): return get_ha_client().camera_stream_urls(entity_id)

@tool(name='ha_trigger_automation', description='Trigger a Home Assistant automation', parameters={'type': 'object', 'properties': {'entity_id': {'type': 'string', 'description': 'Automation entity ID'}}, 'required': ['entity_id']})
def ha_trigger_automation(entity_id): return get_ha_client().trigger_automation(entity_id)

@tool(name='ha_run_script', description='Run a Home Assistant script', parameters={'type': 'object', 'properties': {'entity_id': {'type': 'string', 'description': 'Script entity ID'}}, 'required': ['entity_id']})
def ha_run_script(entity_id): return get_ha_client().run_script(entity_id)

@tool(name='ha_activate_scene', description='Activate a Home Assistant scene', parameters={'type': 'object', 'properties': {'entity_id': {'type': 'string', 'description': 'Scene entity ID'}}, 'required': ['entity_id']})
def ha_activate_scene(entity_id): return get_ha_client().activate_scene(entity_id)

@tool(name='ha_notify', description='Send notification via Home Assistant (to phone, TV, speaker, etc.)', parameters={'type': 'object', 'properties': {'message': {'type': 'string', 'description': 'Message text'}, 'title': {'type': 'string', 'description': 'Notification title', 'default': 'JARVIS'}, 'target': {'type': 'string', 'description': 'Target notify service (es. mobile_app_iphone, notify.tv_soggiorno)'}}, 'required': ['message']})
def ha_notify(message, title='JARVIS', target=None):
    c = get_ha_client()
    if target: return c.call_service('notify', 'send_message', target, message=message, title=title)
    return c._request('POST', '/api/services/notify/notify', json={'message': message, 'title': title})

def register_ha_tools(): pass