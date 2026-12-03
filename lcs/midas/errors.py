"""MIDAS API 호출에서 발생하는 오류 분류.

오류 코드는 CLI 출력(JSON)의 error.code 로 그대로 나간다.
AI 에이전트와 사람이 같은 코드로 원인을 구분할 수 있게 한다.
"""
from __future__ import annotations


class LcsError(Exception):
    code = "LCS_ERROR"

    def __init__(self, message: str, detail: dict | None = None):
        super().__init__(message)
        self.message = message
        self.detail = detail or {}

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "detail": self.detail}


class ConfigError(LcsError):
    """설정 파일이나 MAPI-Key 환경변수가 없거나 잘못됨."""
    code = "CONFIG_INVALID"


class MidasUnreachable(LcsError):
    """API 서버에 접속 자체가 안 됨 (네트워크, Base URL 오류)."""
    code = "MIDAS_UNREACHABLE"


class MidasTimeout(LcsError):
    """요청 시간 초과."""
    code = "MIDAS_TIMEOUT"


class MidasAuthError(LcsError):
    """MAPI-Key 불일치 또는 만료 (HTTP 401/403)."""
    code = "MAPI_KEY_INVALID"


class MidasApiError(LcsError):
    """서버는 응답했지만 오류를 돌려줌 (MIDAS 미연결, 모델 미개방, 잘못된 요청 등).

    MIDAS가 돌려준 원문은 detail["response"] 에 그대로 담는다.
    원문 형식은 L0 검증에서 확인한 뒤 세분화한다.
    """
    code = "MIDAS_API_ERROR"


class MidasNotConnected(MidasApiError):
    """API 서버는 응답했지만 MIDAS 프로그램이 서버에 연결되어 있지 않음.

    L0 실측(2026-12-02, GEN NX): HTTP 404 + {"error":{"message":"client does not exist"}}
    원인: MIDAS 미실행, API Settings 의 Status 가 Disconnected, 또는 MAPI-Key 를 Refresh 해서 키가 바뀜.
    MIDAS 미실행과 Disconnected 는 서버 응답이 완전히 같아 구분할 수 없다 (2026-12-02 실측).
    """
    code = "MIDAS_NOT_CONNECTED"


class MidasNoAnalysisResult(MidasApiError):
    """모델에 해석 결과가 없어 결과 표를 만들 수 없음.

    실측(2026-12-02, POST /post/TABLE STORY_SHEAR_FOR_RS): HTTP 200 +
    {"error":{"message":"[<TABLE_NAME>] Cannot generate table data as there is no analysis result."}}
    """
    code = "MIDAS_NO_ANALYSIS_RESULT"


class EndpointBlocked(LcsError):
    """검증되지 않은 쓰기 엔드포인트, 또는 registry에 없는 엔드포인트 호출."""
    code = "ENDPOINT_BLOCKED"
