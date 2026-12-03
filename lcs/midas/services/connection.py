"""연결 및 모델 상태 확인, 조회 전용 탐색(probe).

모델을 바꾸는 호출은 하지 않는다.
"""
from __future__ import annotations

import hashlib
import json

from lcs.midas.client import MidasClient
from lcs.midas.errors import LcsError, MidasNotConnected


def status(client: MidasClient) -> dict:
    """연결 여부, 단위, 층 정보, 모델 지문을 돌려준다.

    모델 지문(fingerprint)은 UNIT + STOR 응답의 해시다. 같은 모델인지, 계획 작성 후
    모델이 바뀌었는지 판단하는 데 쓴다 (파일 경로 조회 API 가 확인되면 경로를 추가한다).
    """
    unit = client.get("/db/UNIT")
    result = {"connected": True, "unit": _first_record(unit, "UNIT"), "warnings": []}

    stor = None
    try:
        stor = client.get("/db/STOR")
        stories = _records(stor, "STOR")
        result["story_count"] = len(stories)
        result["stories"] = [_story_summary(k, v) for k, v in stories.items()]
    except LcsError as e:
        result["warnings"].append({"step": "GET /db/STOR", **e.to_dict()})

    h = hashlib.sha256(json.dumps([unit, stor], sort_keys=True, ensure_ascii=False).encode("utf-8"))
    result["fingerprint"] = h.hexdigest()[:16]
    return result


def probe(client: MidasClient, include_large: bool = False) -> dict:
    """registry 의 조회 엔드포인트(probe=true)를 하나씩 호출해 응답 구조를 기록한다.

    L0/L1 검증 근거를 모으는 용도. 실패해도 다음 엔드포인트로 계속 진행한다.
    """
    # 먼저 연결 확인: MIDAS 미연결이면 나머지를 호출해도 같은 오류뿐이므로 바로 중단한다.
    client.get("/db/UNIT")

    rows = []
    for ep in sorted(client.registry.probe_targets(include_large), key=lambda e: e.path):
        row = {"method": ep.method, "path": ep.path, "purpose": ep.purpose}
        try:
            data = client.get(ep.path)
            row["ok"] = True
            row["top_keys"] = list(data.keys())[:10] if isinstance(data, dict) else type(data).__name__
            inner = _records(data, ep.path.rsplit("/", 1)[-1])
            row["record_count"] = len(inner) if isinstance(inner, dict) else None
            row["sample_fields"] = _sample_fields(inner)
        except LcsError as e:
            row["ok"] = False
            row["error"] = e.to_dict()
        rows.append(row)
    return {"endpoints": rows,
            "ok_count": sum(1 for r in rows if r.get("ok")),
            "fail_count": sum(1 for r in rows if not r.get("ok"))}


# ----------------------------------------------------------------------
def _records(data, key: str) -> dict:
    """{"STOR": {"1": {...}, "2": {...}}} 형태에서 안쪽 dict 를 꺼낸다."""
    if isinstance(data, dict):
        for k, v in data.items():
            if k.upper() == key.upper() and isinstance(v, dict):
                return v
    return {}


def _first_record(data, key: str):
    recs = _records(data, key)
    if recs:
        return next(iter(recs.values()))
    return data


def _story_summary(sid, rec) -> dict:
    if not isinstance(rec, dict):
        return {"id": sid}
    out = {"id": sid}
    for k in ("STORY_NAME", "NAME", "STORY_LEVEL", "LEVEL", "HEIGHT"):
        if k in rec:
            out[k.lower()] = rec[k]
    return out


def _sample_fields(inner: dict):
    if isinstance(inner, dict) and inner:
        first = next(iter(inner.values()))
        if isinstance(first, dict):
            return sorted(first.keys())[:30]
    return None
