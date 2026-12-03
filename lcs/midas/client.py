"""MIDAS NX API 통신 계층.

- 표준 라이브러리(urllib)만 사용한다. 추가 설치가 필요 없다.
- 모든 호출은 registry 검사를 거친다.
- 모든 호출은 RunLog 에 기록된다 (MAPI-Key 는 기록하지 않는다).
- GET 요청만 접속 실패/시간 초과 때 재시도한다. 쓰기 요청은 재시도하지 않는다
  (요청이 이미 적용됐을 수 있으므로).
"""
from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.request

from lcs.core.runlog import RunLog
from lcs.midas.errors import (MidasApiError, MidasAuthError, MidasNoAnalysisResult,
                              MidasNotConnected, MidasTimeout, MidasUnreachable)

NOT_CONNECTED_MSG = ("MIDAS 가 API 서버에 연결되어 있지 않습니다. (1) MIDAS GEN NX 가 실행 중인지, "
                     "(2) API Settings 의 Status 가 Connected 인지, (3) 환경변수 MIDAS_MAPI_KEY 가 "
                     "현재 MAPI-Key 와 같은지 확인하세요. 서버 응답만으로는 이 셋을 구분할 수 없습니다.")
from lcs.midas.registry import Registry


class MidasClient:
    def __init__(self, base_url: str, mapi_key: str, registry: Registry,
                 runlog: RunLog | None = None, timeout_sec: float = 30.0, retries: int = 1):
        self.base_url = base_url.rstrip("/")
        self._key = mapi_key
        self.registry = registry
        self.runlog = runlog
        self.timeout_sec = timeout_sec
        self.retries = max(0, retries)

    # ------------------------------------------------------------------
    def get(self, path: str, timeout: float | None = None):
        return self.request("GET", path, None, timeout)

    def request(self, method: str, path: str, body: dict | None = None, timeout: float | None = None,
                approved: bool = False, verifying: bool = False):
        method = method.upper()
        if not path.startswith("/"):
            path = "/" + path
        self.registry.check(method, path, approved=approved, verifying=verifying)

        attempts = 1 + (self.retries if method == "GET" else 0)
        last_err = None
        for attempt in range(1, attempts + 1):
            try:
                return self._send(method, path, body, timeout or self.timeout_sec, attempt)
            except (MidasUnreachable, MidasTimeout) as e:
                last_err = e
                if attempt < attempts:
                    time.sleep(1.0)
        raise last_err

    # ------------------------------------------------------------------
    def _send(self, method, path, body, timeout, attempt):
        url = self.base_url + path
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Content-Type": "application/json",
            "MAPI-Key": self._key,
        })
        record = {"method": method, "path": path, "url": url, "attempt": attempt,
                  "request_body": body}
        t0 = time.perf_counter()
        status, text, err = None, None, None
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = resp.status
                text = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            status = e.code
            try:
                text = e.read().decode("utf-8", errors="replace")
            except Exception:
                text = ""
            if "client does not exist" in (text or "").lower():
                err = MidasNotConnected(NOT_CONNECTED_MSG, {"http_status": status, "response": text[:2000]})
            elif status in (401, 403):
                err = MidasAuthError(f"MAPI-Key 인증 실패 (HTTP {status}). API Settings 의 키와 환경변수 값을 확인하세요.",
                                     {"http_status": status, "response": text[:2000]})
            else:
                err = MidasApiError(f"MIDAS API 오류 응답 (HTTP {status})",
                                    {"http_status": status, "response": text[:2000]})
        except urllib.error.URLError as e:
            if isinstance(e.reason, (socket.timeout, TimeoutError)):
                err = MidasTimeout(f"응답 시간 초과 ({timeout}초): {method} {path}", {"timeout_sec": timeout})
            else:
                err = MidasUnreachable(f"API 서버에 접속할 수 없습니다: {e.reason}", {"url": url})
        except (socket.timeout, TimeoutError):
            err = MidasTimeout(f"응답 시간 초과 ({timeout}초): {method} {path}", {"timeout_sec": timeout})
        except OSError as e:
            err = MidasUnreachable(f"API 서버에 접속할 수 없습니다: {e}", {"url": url})

        record["elapsed_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        record["http_status"] = status

        parsed = None
        if err is None:
            try:
                parsed = json.loads(text) if text else None
            except json.JSONDecodeError:
                err = MidasApiError("응답이 JSON 형식이 아닙니다.", {"http_status": status, "response": (text or "")[:2000]})
            else:
                api_err = _find_error(parsed)
                if api_err is not None and "no analysis result" in json.dumps(api_err).lower():
                    err = MidasNoAnalysisResult(
                        "모델에 해석 결과가 없습니다. MIDAS 에서 해석(F5)을 실행하거나 결과가 있는 모델을 여세요.",
                        {"http_status": status, "response": api_err})
                elif api_err is not None:
                    err = MidasApiError("MIDAS 가 오류를 돌려줬습니다.", {"http_status": status, "response": api_err})

        record["ok"] = err is None
        if err is not None:
            record["error"] = err.to_dict()
        if self.runlog is not None:
            self.runlog.log_api(record, parsed if parsed is not None else text)

        if err is not None:
            raise err
        return parsed


def _find_error(parsed):
    """응답 JSON 최상위에 오류 표시가 있으면 돌려준다.

    MIDAS 오류 응답의 정확한 형식은 L0 검증에서 확인한다. 지금은 최상위 "error"/"message"
    키 중 오류로 보이는 것만 잡는다. 정상 응답(예: {"UNIT": {...}})은 그대로 통과한다.
    """
    if isinstance(parsed, dict):
        if "error" in parsed:
            return parsed
        if set(parsed.keys()) <= {"message", "status", "code"} and parsed:
            msg = str(parsed.get("message", "")).lower()
            if any(w in msg for w in ("error", "fail", "not", "invalid")):
                return parsed
    return None
