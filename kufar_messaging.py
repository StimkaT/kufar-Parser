import asyncio
import json
import logging
import uuid
from pathlib import Path
from urllib.parse import urlencode

import httpx
import websockets
from config import Settings

logger = logging.getLogger(__name__)

class KufarMessaging:
    auth_url = "https://cre-auth.kufar.by/v3/auth/signin"
    conversations_url = "https://api.kufar.by/messaging-api/v1/conversations"
    test_conversations = {"1101097247": "b173ed95-8d58-4a37-8dd5-e95e62140192"}

    def __init__(self, settings: Settings):
        self.settings = settings

    def _device_id(self) -> str:
        path = Path("data/kufar_device_id")
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            return path.read_text(encoding="utf-8").strip()
        device_id = uuid.uuid4().hex
        path.write_text(device_id, encoding="utf-8")
        return device_id

    async def send(self, ad_id: str, text: str) -> dict:
        if not self.settings.kufar_email or not self.settings.kufar_password:
            raise ValueError("Заполните KUFAR_EMAIL и KUFAR_PASSWORD в .env")
        async with httpx.AsyncClient(timeout=25, proxy=self.settings.proxy_url or None, headers={
            "User-Agent": "Mozilla/5.0",
            "Origin": "https://www.kufar.by",
            "Referer": "https://www.kufar.by/",
            "Content-Type": "application/json",
        }) as client:
            device_id = self._device_id()
            auth = await client.post(
                self.auth_url,
                params={"token_type": "user"},
                headers={"X-Device-Id": device_id, "X-App-Name": "Web Kufar"},
                json={
                    "login": self.settings.kufar_email,
                    "password": self.settings.kufar_password,
                    "recaptcha_platform": "web",
                    "recaptcha_secret_version": "v1",
                    "recaptcha_user_response": "",
                },
            )
            if auth.is_error:
                try:
                    details = auth.json()
                except ValueError:
                    details = auth.text[:500]
                raise RuntimeError(f"Kufar отклонил вход ({auth.status_code}): {details}")
            token = auth.json().get("jwt")
            if not token:
                raise RuntimeError("Kufar не вернул JWT. Возможно, требуется CAPTCHA или подтверждение входа.")
            conversation_id = self._conversations().get(ad_id) or self.test_conversations.get(ad_id)
            first_error = None
            try:
                result = await self._send_rest(client, token, ad_id, text)
                if result.get("conversation_id"):
                    self._remember_conversation(ad_id, result["conversation_id"])
                logger.info("Kufar message sent via REST for ad %s", ad_id)
                return result
            except Exception as error:
                first_error = error
                logger.warning("First Kufar REST send failed for ad %s: %s", ad_id, error)

            if conversation_id:
                try:
                    await self._send_ws(token, device_id, conversation_id, text)
                    self._remember_conversation(ad_id, conversation_id)
                    logger.info("Kufar message sent via WebSocket for ad %s", ad_id)
                    return {"conversation_id": conversation_id, "transport": "websocket", "sent": True}
                except Exception as error:
                    logger.warning("Kufar WebSocket send failed for ad %s: %s", ad_id, error)
            else:
                logger.warning("Kufar WebSocket send skipped for ad %s: no known conversation ID", ad_id)

            try:
                result = await self._send_rest(client, token, ad_id, text)
                if result.get("conversation_id"):
                    self._remember_conversation(ad_id, result["conversation_id"])
                logger.info("Kufar message sent via REST fallback for ad %s", ad_id)
                return result
            except Exception as error:
                logger.error("All Kufar send methods failed for ad %s; first REST error: %s; final REST error: %s", ad_id, first_error, error)
                raise RuntimeError(f"Не удалось отправить сообщение. REST: {first_error}; WebSocket: попытка не удалась или пропущена; повтор REST: {error}") from error

    async def _send_rest(self, client: httpx.AsyncClient, token: str, ad_id: str, text: str) -> dict:
        response = await client.post(
            self.conversations_url,
            headers={"Authorization": f"Bearer {token}", "X-App-Name": "Web Kufar"},
            json={"ad_id": int(ad_id), "message": {"text": text, "type": "text"}},
        )
        if response.is_error:
            try:
                details = response.json()
            except ValueError:
                details = response.text[:500]
            raise RuntimeError(f"Kufar REST {response.status_code}: {details}")
        result = response.json()
        result["sent"] = True
        result["transport"] = "rest"
        return result

    def _conversations(self) -> dict[str, str]:
        path = Path("data/kufar_conversations.json")
        if not path.exists():
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _remember_conversation(self, ad_id: str, conversation_id: str) -> None:
        path = Path("data/kufar_conversations.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        conversations = self._conversations()
        conversations[ad_id] = conversation_id
        path.write_text(json.dumps(conversations, ensure_ascii=False, indent=2), encoding="utf-8")

    async def _send_ws(self, token: str, device_id: str, conversation_id: str, text: str) -> None:
        url = "wss://messaging-ws.kufar.by/v1/ws/?" + urlencode({
            "token": token,
            "X-Device-ID": device_id,
            "X-App-Name": "Web Kufar",
        })
        request_id = str(uuid.uuid4())
        async with websockets.connect(url, origin="https://www.kufar.by", user_agent_header="Mozilla/5.0", open_timeout=15, close_timeout=5) as socket:
            await socket.send(json.dumps({
                "payload": {
                    "conversation_id": conversation_id,
                    "client_message_id": str(uuid.uuid4()),
                    "text": text,
                    "type": "text",
                },
                "req_type": "send_message",
                "request_id": request_id,
            }))
            deadline = asyncio.get_running_loop().time() + 12
            while asyncio.get_running_loop().time() < deadline:
                try:
                    frame = json.loads(await asyncio.wait_for(socket.recv(), timeout=3))
                except asyncio.TimeoutError:
                    continue
                if frame.get("request_id") != request_id:
                    continue
                if frame.get("status") == "success":
                    return
                if frame.get("status") not in (None, "ack"):
                    raise RuntimeError(f"Kufar WebSocket отклонил сообщение: {frame}")
            raise RuntimeError("Kufar WebSocket не подтвердил отправку сообщения вовремя")
