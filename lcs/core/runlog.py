"""실행 기록(run 폴더).

명령 1회 = 폴더 1개: runs/<YYYYMMDD-HHMMSS>_<이름>/
  api_log.jsonl      모든 API 요청/응답 요약 (한 줄에 한 건)
  responses/         응답 원문 JSON (검증 근거, tests/fixtures 로 옮겨 쓸 수 있음)
  result.json        명령의 최종 출력 (stdout 출력과 동일)
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime
from pathlib import Path

LOG_PREVIEW_CHARS = 2000


class RunLog:
    def __init__(self, runs_dir: Path, name: str):
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        base = Path(runs_dir) / f"{stamp}_{name}"
        path, n = base, 1
        while path.exists():
            n += 1
            path = base.with_name(f"{base.name}_{n}")
        path.mkdir(parents=True)
        self.dir = path
        self.run_id = path.name
        self._seq = 0

    def log_api(self, record: dict, response_body) -> None:
        """API 호출 1건 기록. 응답 원문은 responses/ 에 따로 저장한다."""
        self._seq += 1
        safe_path = re.sub(r"[^A-Za-z0-9]+", "_", record.get("path", "")).strip("_")
        fname = f"{self._seq:03d}_{record.get('method', '')}_{safe_path}.json"
        if response_body is not None:
            resp_dir = self.dir / "responses"
            resp_dir.mkdir(exist_ok=True)
            text = response_body if isinstance(response_body, str) else json.dumps(
                response_body, ensure_ascii=False, indent=2)
            (resp_dir / fname).write_text(text, encoding="utf-8")
            record["response_file"] = f"responses/{fname}"
            record["response_preview"] = text[:LOG_PREVIEW_CHARS]
        record["seq"] = self._seq
        record.setdefault("ts", time.strftime("%Y-%m-%dT%H:%M:%S"))
        with open(self.dir / "api_log.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    def write_json(self, filename: str, data) -> Path:
        p = self.dir / filename
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return p


class StepLog(RunLog):
    """한 명령 안의 단계별 기록: runs/<run>/<NN>_<단계>/ (API 기록·응답·계획·백업을 단계마다 따로 둔다)."""

    def __init__(self, parent: RunLog, seq: int, name: str):
        self.dir = parent.dir / f"{seq:02d}_{name}"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.run_id = f"{parent.run_id}/{self.dir.name}"
        self._seq = 0
