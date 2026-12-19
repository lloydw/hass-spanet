""" SpaNet API

Based on https://github.com/BlaT2512/spanet-api/issues/4
"""
import asyncio
import aiohttp
import logging
import json
import jwt
import time

logger = logging.getLogger(__name__)

BASE_URL = "https://app.spanet.net.au/api"

class SpaNetException(Exception):
    """Base SpaNet Exception"""


class SpaNetAuthFailed(SpaNetException):
    """SpaNet authentication failed"""


class SpaNetPoolUnknown(SpaNetException):
    """SpaPool not found"""


class SpaNetApiError(SpaNetException):
    """SpaNet api error"""
    def __init__(self, response, body):
        self.response = response
        super().__init__(f"API Error {response.status}: {body}")

# Statuses that mean SpaNET rejected the credentials or token. Anything
# else (202 "busy", 408, 429, 5xx...) is a temporary cloud problem.
AUTH_REJECTED_STATUSES = frozenset({400, 401, 403})


def is_auth_rejection(exc: SpaNetApiError) -> bool:
    return getattr(exc.response, "status", None) in AUTH_REJECTED_STATUSES


class SpaNetResponseError(SpaNetException):
    """SpaNet response error"""
    def __init__(self, response, message):
        self.response = response
        super().__init__(message)


class SpaPool:
    def __init__(self, config, client):
        self.config = config
        self.client = client
        self.pumps = {}

    @property
    def id(self):
        return self.config["id"]

    @property
    def name(self):
        return self.config["name"]

    async def get_dashboard(self):
        return await self.client.get("/Dashboard/" + self.id)

    async def get_information(self):
        return await self.client.get("/Information/" + self.id)

    async def get_pumps(self):
        return await self.client.get("/PumpsAndBlower/Get/" + self.id)

    async def set_pump(self, pump_id: str, state: str, pump_variable_speed: int = 0):
        """Submit a documented-by-APK mode, without guessing unknown IDs.

        Android SpaNET SmartLink 2.0.12 calls the same SetPump endpoint.
        The pump button path sends pumpVariableSpeed=5 for two-speed modes.
        The existing on/off switch behaviour retains speed=0, including on two-speed pumps.
        """
        mode_ids = {"on": 1, "off": 2, "auto": 3, "low": 5, "high": 6}
        if state not in mode_ids:
            raise ValueError(f"Unsupported SpaNET pump state: {state!r}")
        if type(pump_variable_speed) is not int or pump_variable_speed < 0:
            raise ValueError("Invalid SpaNET pumpVariableSpeed")
        return await self.client.put(
            "/PumpsAndBlower/SetPump/" + pump_id,
            {
                "deviceId": self.id,
                "modeId": mode_ids[state],
                "pumpVariableSpeed": pump_variable_speed,
            },
        )

    async def set_blower(self, blower_id: str, mode_id: int, speed: int = 0):
        # SpaNet blower modeId: 1 = off, 2 = variable (speed 1-5), 3 = ramp.
        return await self.client.put(f"/PumpsAndBlower/SetBlower/" + blower_id, {
            "deviceId": self.id,
            "modeId": mode_id,
            "speed": speed
        })

    async def set_temperature(self, temp: int):
        return await self.client.put("/Dashboard/" + self.config["id"], {"temperature": temp})

    async def set_sanitise(self, on: bool):
        # Start (True) or cancel (False) the one-touch sanitise / clean cycle.
        return await self.client.put("/Settings/SanitiseStatus/" + self.id, {"on": on})

    async def get_operation_mode(self):
        return await self.client.get("/Settings/OperationMode/" + self.id)

    async def set_operation_mode(self, mode: int):
        return await self.client.put("/Settings/OperationMode/" + self.id, { "mode": mode })

    async def get_power_save(self):
        return await self.client.get("/Settings/PowerSave/" + self.id)

    async def set_power_save(self, mode: int):
        return await self.client.put("/Settings/PowerSave/" + self.id, { "mode": mode })

    async def get_sleep_timers(self):
        return await self.client.get("/SleepTimers/" + self.id)

    async def set_sleep_timer(self, timer_id: int, enabled: bool):
        return await self.client.put("/SleepTimers/" + str(timer_id), { "deviceId": self.id, "isEnabled": enabled == 1, "daysHex": "7F" if enabled else "80" })

    async def set_heat_pump(self, mode: int):
        return await self.client.put("/Settings/SetHeatPumpMode/" + self.id, { "mode": mode + 1 })

    async def set_element_boost(self, on: int):
        return await self.client.put("/Settings/SetElementBoost/" + self.id, { "svElementBoost": on == 1 })

    async def get_filtration(self):
        return await self.client.get("/Settings/Filtration/" + self.id)

    async def set_filtration(self, field: str, value: int):
        # field is "totalRuntime" (hours) or "inBetweenCycles" (hours between cycles)
        return await self.client.put("/Settings/Filtration/" + self.id, { field: value })

    async def get_settings_details(self):
        return await self.client.get("/Settings/GetSettingsDetails?deviceId=" + self.id)

    async def set_timeout(self, minutes: int):
        return await self.client.put("/Settings/Timeout/" + self.id, { "timeout": minutes })

    async def set_lock(self, lock_mode: int):
        return await self.client.put("/Settings/Lock/" + self.id, { "lockMode": lock_mode })

    async def set_sanitise_time(self, time_str: str):
        return await self.client.put("/Settings/Sanitise/" + self.id, { "time": time_str })

    async def get_light_details(self):
        return await self.client.get("/Lights/GetLightDetails/" + self.id)

    async def set_light_status(self, light_id: int, on: int):
        return await self.client.put("/Lights/SetLightStatus/" + str(light_id), { "deviceId": self.id, "on": on == 1 })

    async def set_light_brightness(self, light_id: int, brightness: int):
        return await self.client.put("/Lights/SetLightBrightness/" + str(light_id), { "deviceId": self.id, "brightness": brightness })

    async def set_light_colour(self, light_id: int, colour: str):
        return await self.client.put("/Lights/SetLightColour/" + str(light_id), { "deviceId": self.id, "colour": colour })

    async def set_light_mode(self, light_id: int, mode: str):
        return await self.client.put("/Lights/SetLightMode/" + str(light_id), { "deviceId": self.id, "mode": mode })

    async def set_light_speed(self, light_id: int, speed: int):
        return await self.client.put("/Lights/SetLightSpeed/" + str(light_id), { "deviceId": self.id, "speed": speed })


class SpaNet:
    def __init__(self, aio_session):
        self.session = aio_session
        self.spa_configs = {}
        self.spa_sockets = {}
        self.session_info = None
        self.client = None
        self.auth_token = {}

    async def authenticate(self, email, password, device_id):
        client = HttpClient(self.session)

        async def login():
            return await self._login(client, email, password, device_id)

        login_data = await login()
        # Keep a way to sign in again: SpaNET refresh tokens eventually stop
        # working, and without this the integration stays broken until reload.
        self.token_source = TokenSource(client, login_data, device_id, relogin=login)
        self.client = HttpClient(self.session, self.token_source)
        device_data = await self.client.get("/Devices")

        spa_configs = []
        for config in device_data["devices"]:
            spa_configs.append(
                {
                    "id": str(config["id"]),
                    "name": config["name"],
                    "macAddress": config["macAddress"],
                }
            )
        self.spa_configs = spa_configs

    @staticmethod
    async def _login(client, email, password, device_id):
        login_params = {
            "email": email,
            "password": password,
            "userDeviceId": device_id,
            "language": "en_AU"
        }
        try:
            login_data = await client.post("/Login/Authenticate", login_params)
            if not isinstance(login_data, dict) or "access_token" not in login_data:
                raise SpaNetAuthFailed()
        except SpaNetApiError as exc:
            # A 202 "busy", rate limit or server outage is a temporary cloud
            # failure, not proof that the user's credentials are incorrect.
            if not is_auth_rejection(exc):
                raise
            raise SpaNetAuthFailed(exc) from exc
        except (aiohttp.ClientError, TimeoutError):
            # Network trouble says nothing about the credentials.
            raise
        except SpaNetAuthFailed:
            raise
        except Exception as exc:
            raise SpaNetAuthFailed(exc) from exc
        return login_data

    def get_available_spas(self):
        """Get a list of spas"""
        return self.spa_configs

    async def get_spa(self, spa_id):
        """Get the named spa"""

        spa_config = next(
            (spa for spa in self.spa_configs if str(spa["id"]) == spa_id),
            None,
        )
        if not spa_config:
            raise SpaNetPoolUnknown()

        return SpaPool(spa_config, self.client)

class HttpClient:
    def __init__(self, session, token_source=None):
        self.session = session
        self.token_source = token_source

    async def post(self, path, payload):
        return await self._request("post", path, payload)

    async def put(self, path, payload):
        return await self._request("put", path, payload)

    async def get(self, path):
        return await self._request("get", path, None, requires_json=True)

    async def _request(self, method, path, payload, requires_json=False):
        kwargs = {} if payload is None else {"data": json.dumps(payload)}
        send = getattr(self.session, method)
        headers = await self.build_headers()
        response = await send(BASE_URL + path, headers=headers, **kwargs)
        if response.status == 401 and self.token_source is not None:
            # The token was revoked before its expiry time: get a new one
            # (refresh, or sign in again) and retry once.
            response.release()
            self.token_source.invalidate(headers.get("Authorization", "").removeprefix("Bearer "))
            response = await send(BASE_URL + path, headers=await self.build_headers(), **kwargs)
            if response.status == 401:
                response.release()
                raise SpaNetAuthFailed(f"SpaNET rejected the access token for {path}")
        return await self.check_response(response, requires_json)

    async def build_headers(self):
        headers = {
            "User-Agent": "SpaNET/5 CFNetwork/1498.700.2 Darwin/23.6.0",
            "Content-Type": "application/json",
        }
        if self.token_source != None:
            headers["Authorization"] = "Bearer " + (await self.token_source.token())
        return headers

    async def check_response(self, response, requires_json=False):
        if response.status > 299:
            await self.raise_api_error(response)

        is_json = response.headers.get("Content-Type", "").startswith("application/json")

        if not is_json and requires_json:
            await self.raise_api_error(response)

        if is_json:
            data = await response.json()
            if not isinstance(data, dict) and not isinstance(data, list):
                raise SpaNetResponseError(response, f"Request to {response.url} received unexpected {type(data).__name__} response: {data}")
            return data

        return await response.text()

    async def raise_api_error(self, response):
        body = await response.text()
        raise SpaNetApiError(response, body)

class TokenSource:
    # Refresh this many seconds before the access token expires, so a request
    # never goes out with a token that lapses in flight.
    REFRESH_MARGIN = 60

    def __init__(self, client, token, device_id, relogin=None):
        self.token_data = {"device_id": device_id}
        self.client = client
        self._relogin = relogin
        self._refresh_lock = asyncio.Lock()
        self.update(token)

    def update(self, token):
        decoded = jwt.decode(token["access_token"], options={"verify_signature": False}, algorithms=["HS256"])
        self.token_data.update(token)
        self.token_data["expires_at"] = decoded["exp"]

    def invalidate(self, rejected_token: str) -> None:
        """Force a refresh on the next request (the server rejected the token).

        Only if the rejected token is still the current one: when several
        requests fail together, the first refresh must not be thrown away.
        """
        if self.token_data.get("access_token") == rejected_token:
            self.token_data["expires_at"] = 0

    def _is_fresh(self) -> bool:
        return self.token_data["expires_at"] > int(time.time()) + self.REFRESH_MARGIN

    async def token(self):
        if self._is_fresh():
            return self.token_data["access_token"]

        # Background writes and the poller can ask for a token at the same
        # time; only one of them should spend the refresh token.
        async with self._refresh_lock:
            if self._is_fresh():
                return self.token_data["access_token"]

            try:
                response = await self._refresh()
            except SpaNetAuthFailed:
                if self._relogin is None:
                    raise
                logger.info("SpaNET refresh token rejected; signing in again")
                response = await self._relogin()

            self.update(response)
            logger.debug("SpaNET access token refreshed")
            return self.token_data["access_token"]

    async def _refresh(self):
        try:
            response = await self.client.post("/OAuth/Token", {
                "refreshToken": self.token_data["refresh_token"],
                "userDeviceId": self.token_data["device_id"]
            })
        except SpaNetApiError as exc:
            if not is_auth_rejection(exc):
                raise
            raise SpaNetAuthFailed(exc) from exc
        if not isinstance(response, dict) or "access_token" not in response:
            raise SpaNetAuthFailed("Token refresh returned no access token")
        return response