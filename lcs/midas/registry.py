"""엔드포인트 목록(config/endpoints.json)과 검증 상태 관리.

규칙
- registry 에 없는 엔드포인트는 호출하지 않는다.
- kind = "read"  : 검증 상태와 관계없이 호출 가능 (검증 자체를 위해 필요)
- kind = "write" : status = "verified" 일 때만 호출 가능. 단, 사용자가 승인한 "검증 실행"(verifying=True)에서는
                    candidate 도 허용한다. 재확인이 통과하면 그 결과를 근거로 verified 로 바꾼다.
- kind = "analysis": 해석 실행. 모델 입력은 바꾸지 않지만 해석 결과를 새로 만든다.
                    사용자 승인(approved=True)이 있을 때만 호출 가능 (검증 전 candidate 도 승인 시 허용)
status 값: candidate(매뉴얼 기준 후보) / verified(실제 GEN NX에서 확인) / rejected(동작 안 함)
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from lcs.midas.errors import ConfigError, EndpointBlocked


@dataclass
class Endpoint:
    method: str
    path: str
    kind: str
    status: str
    purpose: str = ""
    probe: bool = False
    large: bool = False
    verified_version: str = ""
    verified_date: str = ""
    note: str = ""


class Registry:
    def __init__(self, endpoints: list[Endpoint]):
        self._items = {(e.method.upper(), e.path.upper()): e for e in endpoints}

    @classmethod
    def load(cls, path: Path) -> "Registry":
        if not Path(path).exists():
            raise ConfigError(f"엔드포인트 목록이 없습니다: {path}", {"path": str(path)})
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        items = []
        for d in raw.get("endpoints", []):
            items.append(Endpoint(**{k: v for k, v in d.items() if k in Endpoint.__dataclass_fields__}))
        return cls(items)

    def get(self, method: str, path: str) -> Endpoint | None:
        return self._items.get((method.upper(), path.upper()))

    def check(self, method: str, path: str, approved: bool = False, verifying: bool = False) -> Endpoint:
        ep = self.get(method, path)
        if ep is None:
            raise EndpointBlocked(
                f"registry 에 없는 엔드포인트입니다: {method} {path}",
                {"method": method, "path": path},
            )
        if ep.status == "rejected":
            raise EndpointBlocked(f"동작하지 않는 것으로 확인된 엔드포인트입니다: {method} {path}",
                                  {"method": method, "path": path, "note": ep.note})
        if ep.kind == "analysis" and not approved:
            raise EndpointBlocked(
                f"해석 실행은 사용자 승인이 필요합니다: {method} {path}",
                {"method": method, "path": path})
        if ep.kind == "write" and not approved:
            raise EndpointBlocked(f"모델 쓰기는 사용자 승인이 필요합니다: {method} {path}",
                                  {"method": method, "path": path})
        if ep.kind == "write" and ep.status != "verified" and not verifying:
            raise EndpointBlocked(
                f"검증되지 않은 쓰기 엔드포인트는 호출할 수 없습니다: {method} {path} (status={ep.status})",
                {"method": method, "path": path, "status": ep.status},
            )
        return ep

    def probe_targets(self, include_large: bool = False) -> list[Endpoint]:
        return [e for e in self._items.values()
                if e.probe and e.kind == "read" and e.method.upper() == "GET"
                and (include_large or not e.large)]

    def all(self) -> list[Endpoint]:
        return list(self._items.values())
