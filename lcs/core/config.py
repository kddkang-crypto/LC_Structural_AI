"""설정 읽기.

- 설정 파일: <프로젝트>/config/settings.json (없으면 settings.example.json 참고해 만든다)
- MAPI-Key: 파일에 쓰지 않고 환경변수로만 받는다 (기본 이름 MIDAS_MAPI_KEY)
- LCS_SETTINGS 환경변수로 다른 설정 파일을 지정할 수 있다
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from lcs.midas.errors import ConfigError

PROJECT_ROOT = Path(__file__).resolve().parents[2]


@dataclass
class MidasSettings:
    base_url: str
    mapi_key: str
    timeout_sec: float = 30.0
    retries: int = 1
    analysis_timeout_sec: float = 1800.0


@dataclass
class Settings:
    midas: MidasSettings
    runs_dir: Path
    endpoints_file: Path


def _read_user_env(name: str) -> str:
    """현재 프로세스 환경변수에 없으면 Windows 사용자 환경변수(레지스트리 HKCU\\Environment)에서 읽는다.

    setx 로 등록한 값은 탐색기를 다시 시작하기 전까지 새로 실행한 bat 에 전달되지 않을 수 있다.
    """
    val = os.environ.get(name, "").strip()
    if val or os.name != "nt":
        return val
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            v, _ = winreg.QueryValueEx(k, name)
            return str(v).strip()
    except OSError:
        return ""


def _settings_path() -> Path:
    env = os.environ.get("LCS_SETTINGS")
    return Path(env) if env else PROJECT_ROOT / "config" / "settings.json"


def load_settings(require_key: bool = True) -> Settings:
    path = _settings_path()
    if not path.exists():
        raise ConfigError(
            f"설정 파일이 없습니다: {path}. config/settings.example.json 을 복사해 settings.json 을 만드세요.",
            {"path": str(path)},
        )
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ConfigError(f"설정 파일 JSON 형식 오류: {e}", {"path": str(path)}) from e

    m = raw.get("midas", {})
    base_url = (m.get("base_url") or "").strip()
    if not base_url or "여기에" in base_url:
        raise ConfigError(
            "midas.base_url 이 비어 있습니다. MIDAS GEN NX > API Settings 의 Base URL 을 복사해 넣으세요.",
            {"path": str(path)},
        )

    key_env = m.get("mapi_key_env", "MIDAS_MAPI_KEY")
    key = _read_user_env(key_env)
    if require_key and not key:
        raise ConfigError(
            f"환경변수 {key_env} 에 MAPI-Key 가 없습니다. API Settings 의 MAPI-Key 를 환경변수로 등록하세요.",
            {"env": key_env},
        )

    paths = raw.get("paths", {})
    runs_dir = Path(paths.get("runs_dir") or PROJECT_ROOT / "runs")
    if not runs_dir.is_absolute():
        runs_dir = PROJECT_ROOT / runs_dir

    endpoints = Path(paths.get("endpoints_file") or PROJECT_ROOT / "config" / "endpoints.json")
    if not endpoints.is_absolute():
        endpoints = PROJECT_ROOT / endpoints

    return Settings(
        midas=MidasSettings(
            base_url=base_url.rstrip("/"),
            mapi_key=key,
            timeout_sec=float(m.get("timeout_sec", 30)),
            retries=int(m.get("retries", 1)),
            analysis_timeout_sec=float(m.get("analysis_timeout_sec", 1800)),
        ),
        runs_dir=runs_dir,
        endpoints_file=endpoints,
    )
