"""
네이버 웍스 Bot API 클라이언트
───────────────────────────────────────
JWT 인증 방식으로 네이버 웍스 API와 통신합니다.
"""

import os
import time
import json
import jwt
import httpx
from typing import Optional, Dict, Any
from pathlib import Path
from urllib.parse import quote, urljoin
from dotenv import load_dotenv

# .env 파일 로드
load_dotenv()


class NaverWorksClient:
    """네이버 웍스 Bot API 클라이언트"""
    
    # API 엔드포인트
    AUTH_URL = "https://auth.worksmobile.com/oauth2/v2.0/token"
    API_BASE = "https://www.worksapis.com/v1.0"
    
    def __init__(self, bot_id: Optional[str] = None, bot_secret: Optional[str] = None):
        # 환경 변수에서 설정 로드. 인증 앱(client/service account)은 모든 봇이 공유하고
        # bot_id·bot_secret만 봇마다 다르다.
        self.domain_id = os.getenv("NAVER_WORKS_DOMAIN_ID")
        self.bot_id = bot_id or os.getenv("NAVER_WORKS_BOT_ID")
        self.bot_secret = bot_secret or os.getenv("NAVER_WORKS_BOT_SECRET")
        self.client_id = os.getenv("NAVER_WORKS_CLIENT_ID")
        self.client_secret = os.getenv("NAVER_WORKS_CLIENT_SECRET")
        self.service_account = os.getenv("NAVER_WORKS_SERVICE_ACCOUNT")
        
        # Private Key 로드 (환경변수 우선, 없으면 파일에서)
        self.private_key = self._load_private_key()
        
        # 액세스 토큰 캐시
        self._access_token: Optional[str] = None
        self._token_expires_at: float = 0
    
    def _load_private_key(self) -> str:
        """Private Key 로드 (환경변수 우선, 파일 fallback)"""
        # 1. 환경변수에서 직접 읽기 (Railway/Vercel 배포용)
        private_key_env = os.getenv("NAVER_WORKS_PRIVATE_KEY")
        if private_key_env:
            # 다양한 형식의 줄바꿈 처리
            key = private_key_env
            
            # 이스케이프된 줄바꿈 처리 (\n 문자열 -> 실제 줄바꿈)
            key = key.replace("\\n", "\n")
            
            # \\n이 아닌 리터럴 \n 처리 (일부 환경에서)
            if "\\n" in key:
                key = key.replace("\\n", "\n")
            
            # 앞뒤 공백 제거
            key = key.strip()
            
            # 헤더/푸터 확인 및 수정
            if not key.startswith("-----BEGIN"):
                key = "-----BEGIN PRIVATE KEY-----\n" + key
            if not key.endswith("-----"):
                key = key + "\n-----END PRIVATE KEY-----"
            
            # 줄바꿈이 없는 경우 64자마다 줄바꿈 추가
            lines = key.split("\n")
            if len(lines) <= 3:  # 헤더, 내용, 푸터만 있는 경우
                # 헤더와 푸터 분리
                header = "-----BEGIN PRIVATE KEY-----"
                footer = "-----END PRIVATE KEY-----"
                content = key.replace(header, "").replace(footer, "").replace("\n", "").strip()
                
                # 64자마다 줄바꿈
                formatted_content = "\n".join([content[i:i+64] for i in range(0, len(content), 64)])
                key = f"{header}\n{formatted_content}\n{footer}"
            
            print(f"[NaverWorks] Private key loaded from env, length: {len(key)}")
            return key
        
        # 2. 파일에서 읽기 (로컬 개발용)
        private_key_path = os.getenv("NAVER_WORKS_PRIVATE_KEY_PATH", "private_key.key")
        
        # 절대 경로가 아니면 프로젝트 루트에서 찾기
        if not os.path.isabs(private_key_path):
            # 프로젝트 루트 경로 계산
            current_dir = Path(__file__).parent.parent.parent.parent
            private_key_path = current_dir / private_key_path
        
        try:
            with open(private_key_path, 'r') as f:
                key = f.read()
                print(f"[NaverWorks] Private key loaded from file, length: {len(key)}")
                return key
        except FileNotFoundError:
            print(f"Warning: Private key not found. Set NAVER_WORKS_PRIVATE_KEY env var or provide file at {private_key_path}")
            return ""
    
    def _generate_jwt(self) -> str:
        """JWT 토큰 생성"""
        current_time = int(time.time())
        
        payload = {
            "iss": self.client_id,
            "sub": self.service_account,
            "iat": current_time,
            "exp": current_time + 3600,  # 1시간 유효
        }
        
        return jwt.encode(payload, self.private_key, algorithm="RS256")
    
    async def _get_access_token(self) -> str:
        """액세스 토큰 발급 (캐시 사용)"""
        current_time = time.time()
        
        # 토큰이 유효하면 캐시된 토큰 반환
        if self._access_token and current_time < self._token_expires_at - 60:
            return self._access_token
        
        # 새 토큰 발급
        jwt_token = self._generate_jwt()
        
        data = {
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
            "assertion": jwt_token,
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "scope": "bot bot.message bot.read user.read",
        }
        
        async with httpx.AsyncClient() as client:
            response = await client.post(
                self.AUTH_URL,
                data=data,
                headers={"Content-Type": "application/x-www-form-urlencoded"}
            )
            
            if response.status_code != 200:
                raise Exception(f"Token request failed: {response.text}")
            
            result = response.json()
            self._access_token = result["access_token"]
            # 토큰 만료 시간 설정 (기본 24시간)
            expires_in = result.get("expires_in", 86400)
            # 문자열로 올 수 있으므로 int 변환
            if isinstance(expires_in, str):
                expires_in = int(expires_in)
            self._token_expires_at = current_time + expires_in
            
            return self._access_token
    
    async def send_message(
        self,
        channel_id: str,
        content: Dict[str, Any],
        channel_type: str = "group"
    ) -> Dict[str, Any]:
        """
        봇 메시지 전송
        
        Args:
            channel_id: 채널 ID (채팅방 ID)
            content: 메시지 내용
            channel_type: "user" (1:1) 또는 "group" (그룹)
        """
        token = await self._get_access_token()
        
        # 채널 타입에 따른 엔드포인트
        if channel_type == "user":
            url = f"{self.API_BASE}/bots/{self.bot_id}/users/{channel_id}/messages"
        else:
            url = f"{self.API_BASE}/bots/{self.bot_id}/channels/{channel_id}/messages"
        
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }
        
        async with httpx.AsyncClient() as client:
            response = await client.post(url, json=content, headers=headers)
            
            if response.status_code not in [200, 201]:
                print(f"Send message failed: {response.status_code} - {response.text}")
                return {"error": response.text}
            
            return response.json() if response.text else {"success": True}
    
    async def _download_authorized(self, url: str, label: str = "File") -> bytes:
        """네이버웍스 파일 다운로드. 302 Location은 자동 따라가지 않고 Bearer를 다시 붙여 요청한다."""
        token = await self._get_access_token()
        headers = {"Authorization": f"Bearer {token}"}
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=False) as client:
            response = await client.get(url, headers=headers)
            if response.status_code in (301, 302, 303, 307, 308):
                location = response.headers.get("location") or response.headers.get("Location")
                if not location:
                    raise Exception(f"{label} download failed: {response.status_code} (no Location)")
                if location.startswith("/"):
                    location = urljoin(str(response.url), location)
                response = await client.get(location, headers=headers)
            if response.status_code != 200:
                raise Exception(f"{label} download failed: {response.status_code}")
            return response.content

    async def download_url(self, url: str) -> bytes:
        return await self._download_authorized(url, "File")

    async def download_attachment(self, file_id: str) -> bytes:
        encoded = quote(str(file_id or "").strip(), safe="")
        url = f"{self.API_BASE}/bots/{self.bot_id}/attachments/{encoded}"
        return await self._download_authorized(url, "Attachment")

    async def send_text_message(
        self,
        channel_id: str,
        text: str,
        channel_type: str = "group"
    ) -> Dict[str, Any]:
        """
        텍스트 메시지 전송
        
        Args:
            channel_id: 채널 ID
            text: 메시지 텍스트
            channel_type: "user" 또는 "group"
        """
        content = {
            "content": {
                "type": "text",
                "text": text
            }
        }
        return await self.send_message(channel_id, content, channel_type)
    
    async def send_confirm_message(
        self,
        channel_id: str,
        text: str,
        confirm_data: Dict[str, Any],
        channel_type: str = "group"
    ) -> Dict[str, Any]:
        """
        확인 버튼이 있는 메시지 전송 (버튼 템플릿)
        
        Args:
            channel_id: 채널 ID
            text: 메시지 텍스트
            confirm_data: 확인 시 전송할 데이터
            channel_type: "user" 또는 "group"
        """
        content = {
            "content": {
                "type": "button_template",
                "contentText": text,
                "actions": [
                    {
                        "type": "message",
                        "label": "확인",
                        "postback": json.dumps({"action": "confirm", "data": confirm_data})
                    },
                    {
                        "type": "message",
                        "label": "취소",
                        "postback": json.dumps({"action": "cancel"})
                    }
                ]
            }
        }
        return await self.send_message(channel_id, content, channel_type)
    
    async def get_user_info(self, user_id: str) -> Dict[str, Any]:
        """
        사용자 정보 조회
        
        Args:
            user_id: 네이버 웍스 사용자 ID
        
        Returns:
            사용자 정보 (이름 등)
        """
        token = await self._get_access_token()
        
        url = f"{self.API_BASE}/users/{user_id}"
        
        headers = {
            "Authorization": f"Bearer {token}",
        }
        
        async with httpx.AsyncClient() as client:
            response = await client.get(url, headers=headers)
            
            if response.status_code == 200:
                return response.json()
            else:
                print(f"Get user info failed: {response.status_code} - {response.text}")
                return {}
    
    async def get_user_name(self, user_id: str) -> str:
        """
        사용자 이름만 조회
        
        Args:
            user_id: 네이버 웍스 사용자 ID
        
        Returns:
            사용자 이름 (실패시 빈 문자열)
        """
        try:
            user_info = await self.get_user_info(user_id)
            # 한국어 이름 우선, 없으면 영어 이름
            user_name = user_info.get("userName", {})
            name = user_name.get("lastName", "") + user_name.get("firstName", "")
            if not name:
                name = user_name.get("phoneticLastName", "") + user_name.get("phoneticFirstName", "")
            return name
        except Exception as e:
            print(f"Error getting user name: {e}")
            return ""
    
    def verify_signature(self, body: bytes, signature: str) -> bool:
        """
        Webhook 요청의 서명 검증
        
        Args:
            body: 요청 본문 (bytes)
            signature: X-WORKS-Signature 헤더 값
        """
        import hmac
        import hashlib
        import base64

        if not self.bot_secret or not signature:
            return False
        
        expected = base64.b64encode(
            hmac.new(
                self.bot_secret.encode('utf-8'),
                body,
                hashlib.sha256
            ).digest()
        ).decode('utf-8')
        
        return hmac.compare_digest(expected, signature)


# 싱글톤 인스턴스
_client: Optional[NaverWorksClient] = None


def get_naver_works_client() -> NaverWorksClient:
    """네이버 웍스 클라이언트 싱글톤 반환"""
    global _client
    if _client is None:
        _client = NaverWorksClient()
    return _client


# ─────────────────────────────────────
# 배송봇 (국내출고·회수·해외배송)
# ─────────────────────────────────────
# 작업일지봇과 같은 웹훅 주소를 쓰고 X-WORKS-BotId 헤더로 구분한다.
# Bot ID는 비밀이 아니므로 기본값을 두고, 환경변수로 바꿀 수 있다.
SHIPPING_BOT_ID_ENV = "NAVER_WORKS_SHIPPING_BOT_ID"
SHIPPING_BOT_SECRET_ENV = "NAVER_WORKS_SHIPPING_BOT_SECRET"
DEFAULT_SHIPPING_BOT_ID = "13877267"

_shipping_client: Optional[NaverWorksClient] = None


def shipping_bot_id() -> str:
    return (os.getenv(SHIPPING_BOT_ID_ENV) or DEFAULT_SHIPPING_BOT_ID).strip()


def is_shipping_bot_id(bot_id: Optional[str]) -> bool:
    """웹훅 헤더의 Bot ID가 배송봇인지. 비어 있으면 기존 작업일지봇으로 본다."""
    value = str(bot_id or "").strip()
    return bool(value) and value == shipping_bot_id()


def get_shipping_works_client() -> NaverWorksClient:
    """배송봇 클라이언트 싱글톤. 작업일지봇 클라이언트와 토큰·Bot ID가 분리된다."""
    global _shipping_client
    if _shipping_client is None:
        _shipping_client = NaverWorksClient(
            bot_id=shipping_bot_id(),
            bot_secret=(os.getenv(SHIPPING_BOT_SECRET_ENV) or "").strip() or None,
        )
        # 배송봇 Secret이 없으면 작업일지봇 Secret을 서명 검증에 쓰지 않는다.
        if not (os.getenv(SHIPPING_BOT_SECRET_ENV) or "").strip():
            _shipping_client.bot_secret = None
    return _shipping_client
