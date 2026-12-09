"""P1 단위시험: 가짜 MIDAS 서버로 통신 계층을 확인한다 (실제 MIDAS 불필요).

실행: python -m unittest discover -s tests/unit -v
"""
from __future__ import annotations

import json
import os
import socket
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from lcs import cli
from lcs.core.runlog import RunLog
from lcs.midas.client import MidasClient
from lcs.midas.errors import (EndpointBlocked, MidasApiError, MidasAuthError,
                              MidasNotConnected, MidasTimeout, MidasUnreachable)
from lcs.midas.registry import Endpoint, Registry
from lcs.midas.services import connection

KEY = "test-key-123"

RESPONSES = {
    "/db/UNIT": {"UNIT": {"1": {"FORCE": "KN", "DIST": "MM", "HEAT": "KCAL", "TEMPER": "C"}}},
    "/db/STOR": {"STOR": {"1": {"STORY_NAME": "1F", "STORY_LEVEL": 0}, "2": {"STORY_NAME": "2F", "STORY_LEVEL": 3300}}},
    "/db/STLD": {"STLD": {"1": {"NAME": "DL"}, "2": {"NAME": "LL"}}},
    "/db/EIGV": {"error": {"message": "model not opened"}},
    "/db/NORES": {"error": {"message": "[T] Cannot generate table data as there is no analysis result."}},
}


class FakeMidas(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _reply(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass  # 클라이언트가 시간 초과로 먼저 끊은 경우

    def do_GET(self):
        if self.headers.get("MAPI-Key") == "disconnected":
            # GEN NX 실측 응답 (2026-12-02)
            return self._reply(404, {"error": {"message": "client does not exist"}})
        if self.headers.get("MAPI-Key") != KEY:
            return self._reply(401, {"message": "Unauthorized"})
        if self.path == "/db/SLOW":
            time.sleep(1.5)
            return self._reply(200, {})
        if self.path == "/db/TEXT":
            body = b"<html>not json</html>"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path in RESPONSES:
            return self._reply(200, RESPONSES[self.path])
        return self._reply(404, {"message": "not found"})

    do_PUT = do_GET


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _registry():
    eps = [Endpoint("GET", p, "read", "candidate", probe=True) for p in
           ["/db/UNIT", "/db/STOR", "/db/STLD", "/db/EIGV", "/db/SLOW", "/db/TEXT"]]
    eps.append(Endpoint("GET", "/db/NORES", "read", "candidate"))
    eps.append(Endpoint("PUT", "/db/EIGV", "write", "candidate"))
    eps.append(Endpoint("PUT", "/db/STLD", "write", "verified"))
    return Registry(eps)


class P1Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.port = _free_port()
        cls.server = ThreadingHTTPServer(("127.0.0.1", cls.port), FakeMidas)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = RunLog(Path(self.tmp.name), "test")

    def tearDown(self):
        self.tmp.cleanup()

    def client(self, key=KEY, base=None, timeout=5.0, retries=0):
        return MidasClient(base or self.base, key, _registry(), self.log, timeout, retries)

    # --- 정상 -----------------------------------------------------------
    def test_get_ok_and_logged(self):
        data = self.client().get("/db/UNIT")
        self.assertEqual(data["UNIT"]["1"]["DIST"], "MM")
        lines = (self.log.dir / "api_log.jsonl").read_text(encoding="utf-8").splitlines()
        rec = json.loads(lines[0])
        self.assertTrue(rec["ok"])
        self.assertEqual(rec["http_status"], 200)
        self.assertTrue((self.log.dir / rec["response_file"]).exists())

    def test_key_never_logged(self):
        self.client().get("/db/UNIT")
        try:
            self.client(key="wrong").get("/db/UNIT")
        except MidasAuthError:
            pass
        for f in self.log.dir.rglob("*"):
            if f.is_file():
                self.assertNotIn(KEY, f.read_text(encoding="utf-8"))

    def test_status_service(self):
        res = connection.status(self.client())
        self.assertTrue(res["connected"])
        self.assertEqual(res["story_count"], 2)
        self.assertEqual(len(res["fingerprint"]), 16)
        self.assertEqual(res["unit"]["FORCE"], "KN")

    def test_probe_continues_after_failure(self):
        res = connection.probe(self.client(timeout=0.5))
        by_path = {r["path"]: r for r in res["endpoints"]}
        self.assertTrue(by_path["/db/STLD"]["ok"])
        self.assertFalse(by_path["/db/EIGV"]["ok"])
        self.assertEqual(by_path["/db/EIGV"]["error"]["code"], "MIDAS_API_ERROR")
        self.assertEqual(by_path["/db/SLOW"]["error"]["code"], "MIDAS_TIMEOUT")
        self.assertEqual(res["ok_count"] + res["fail_count"], 6)  # 사전 UNIT 확인 호출은 집계에서 제외

    # --- 오류 구분 (L0 목표: 서로 다른 코드) -----------------------------
    def test_wrong_key(self):
        with self.assertRaises(MidasAuthError):
            self.client(key="wrong").get("/db/UNIT")

    def test_not_connected_real_response(self):
        with self.assertRaises(MidasNotConnected) as cm:
            self.client(key="disconnected").get("/db/UNIT")
        self.assertEqual(cm.exception.code, "MIDAS_NOT_CONNECTED")

    def test_probe_stops_when_not_connected(self):
        with self.assertRaises(MidasNotConnected):
            connection.probe(self.client(key="disconnected"))
        lines = (self.log.dir / "api_log.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)

    def test_unreachable(self):
        with self.assertRaises(MidasUnreachable):
            self.client(base=f"http://127.0.0.1:{_free_port()}").get("/db/UNIT")

    def test_api_error_in_body(self):
        with self.assertRaises(MidasApiError) as cm:
            self.client().get("/db/EIGV")
        self.assertIn("model not opened", json.dumps(cm.exception.detail))

    def test_no_analysis_result(self):
        from lcs.midas.errors import MidasNoAnalysisResult
        with self.assertRaises(MidasNoAnalysisResult) as cm:
            self.client().get("/db/NORES")
        self.assertEqual(cm.exception.code, "MIDAS_NO_ANALYSIS_RESULT")

    def test_timeout(self):
        with self.assertRaises(MidasTimeout):
            self.client(timeout=0.5).get("/db/SLOW")

    def test_non_json(self):
        with self.assertRaises(MidasApiError):
            self.client().get("/db/TEXT")

    def test_get_retry_count(self):
        c = self.client(base=f"http://127.0.0.1:{_free_port()}", retries=1)
        with self.assertRaises(MidasUnreachable):
            c.get("/db/UNIT")
        lines = (self.log.dir / "api_log.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual([json.loads(l)["attempt"] for l in lines], [1, 2])

    # --- registry 보호 ---------------------------------------------------
    def test_unverified_write_blocked_before_sending(self):
        with self.assertRaises(EndpointBlocked):
            self.client().request("PUT", "/db/EIGV", {"Assign": {}})
        self.assertFalse((self.log.dir / "api_log.jsonl").exists())

    def test_unregistered_blocked(self):
        with self.assertRaises(EndpointBlocked):
            self.client().get("/db/NOPE")

    def test_verified_write_allowed(self):
        data = self.client().request("PUT", "/db/STLD", {"Assign": {}}, approved=True)
        self.assertIn("STLD", data)
        rec = json.loads((self.log.dir / "api_log.jsonl").read_text(encoding="utf-8").splitlines()[0])
        self.assertEqual((rec["method"], rec["request_body"]), ("PUT", {"Assign": {}}))

    # --- CLI 전체 흐름 ----------------------------------------------------
    def test_cli_status_end_to_end(self):
        root = Path(self.tmp.name)
        settings = root / "settings.json"
        settings.write_text(json.dumps({
            "midas": {"base_url": self.base, "timeout_sec": 5, "retries": 0},
            "paths": {"runs_dir": str(root / "runs"),
                      "endpoints_file": str(Path(__file__).resolve().parents[2] / "config" / "endpoints.json")},
        }), encoding="utf-8")
        os.environ["LCS_SETTINGS"] = str(settings)
        os.environ["MIDAS_MAPI_KEY"] = KEY
        try:
            code = cli.main(["midas", "status"])
            self.assertEqual(code, 0)
            runs = list((root / "runs").iterdir())
            result = json.loads((runs[0] / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(result["status"], "ok")
            self.assertEqual(result["data"]["story_count"], 2)

            os.environ["MIDAS_MAPI_KEY"] = "wrong"
            self.assertEqual(cli.main(["midas", "status"]), 1)
        finally:
            os.environ.pop("LCS_SETTINGS", None)
            os.environ.pop("MIDAS_MAPI_KEY", None)

    def test_cli_missing_key(self):
        root = Path(self.tmp.name)
        settings = root / "settings.json"
        settings.write_text(json.dumps({"midas": {"base_url": self.base}}), encoding="utf-8")
        os.environ["LCS_SETTINGS"] = str(settings)
        os.environ.pop("MIDAS_MAPI_KEY", None)
        try:
            self.assertEqual(cli.main(["midas", "status"]), 1)
        finally:
            os.environ.pop("LCS_SETTINGS", None)


if __name__ == "__main__":
    unittest.main()


class RealFixtureTests(unittest.TestCase):
    """GEN NX 실측 응답(2026-12-02)으로 응답 해석이 맞는지 확인."""
    FIX = Path(__file__).resolve().parents[1] / "fixtures" / "genx_20261202"

    def load(self, name):
        return json.loads((self.FIX / name).read_text(encoding="utf-8"))

    def test_story_records(self):
        recs = connection._records(self.load("GET_db_STOR.json"), "STOR")
        names = [r["STORY_NAME"] for r in recs.values()]
        self.assertEqual(names, ["B1", "1F", "2F", "3F", "RF", "PHRF"])

    def test_unit_record(self):
        self.assertEqual(connection._first_record(self.load("GET_db_UNIT.json"), "UNIT")["DIST"], "MM")

    def test_spfc_points(self):
        f = connection._first_record(self.load("GET_db_SPFC.json"), "SPFC")
        self.assertEqual(len(f["aFUNC"]), 159)
        self.assertAlmostEqual(f["aFUNC"][0]["VALUE"], 0.181632)

    def test_splc_modes(self):
        recs = connection._records(self.load("GET_db_SPLC.json"), "SPLC")
        used = {r["NAME"]: [i + 1 for i, u in enumerate(r["aUSEMODE"]) if u["bUSE"]] for r in recs.values()}
        self.assertEqual(used, {"Rx": [1, 2, 3, 4, 5, 6, 7], "Ry": [1, 2, 3, 4, 5], "Rx_PO": [2], "Ry_PO": [1]})

    def test_real_responses_not_flagged_as_error(self):
        from lcs.midas.client import _find_error
        for f in self.FIX.glob("*.json"):
            self.assertIsNone(_find_error(json.loads(f.read_text(encoding="utf-8"))), f.name)


class TableProbeTests(unittest.TestCase):
    def test_summarize_nested_tables(self):
        from lcs.midas.services.results import summarize_table_response
        data = {"EigenC": {"EIGENVALUE ANALYSIS": {"FORCE": "KN", "DIST": "MM", "HEAD": ["Index", "Mode"],
                                                   "DATA": [["1", "1"], ["2", "2"]]},
                           "MODAL PARTICIPATION MASSES": {"HEAD": ["Index"], "DATA": []}}}
        s = summarize_table_response(data)
        names = [t["name"] for t in s["tables"]]
        self.assertEqual(names, ["EigenC/EIGENVALUE ANALYSIS", "EigenC/MODAL PARTICIPATION MASSES"])
        self.assertEqual(s["tables"][0]["rows"], 2)
        self.assertEqual(s["tables"][0]["units"], {"FORCE": "KN", "DIST": "MM"})

    def test_post_table_is_allowed_read(self):
        reg = Registry.load(Path(__file__).resolve().parents[2] / "config" / "endpoints.json")
        self.assertEqual(reg.check("POST", "/post/TABLE").kind, "read")


class EarlyFailureTests(unittest.TestCase):
    def test_config_error_leaves_run_folder(self):
        from lcs.core import config as cfg
        tmp = tempfile.TemporaryDirectory()
        old_root = cfg.PROJECT_ROOT
        try:
            cfg.PROJECT_ROOT = Path(tmp.name)
            os.environ["LCS_SETTINGS"] = str(Path(tmp.name) / "none.json")
            self.assertEqual(cli.main(["midas", "table-probe"]), 1)
            dirs = list((Path(tmp.name) / "runs").iterdir())
            self.assertTrue(dirs[0].name.endswith("midas_table_probe_failed"))
            res = json.loads((dirs[0] / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["error"]["code"], "CONFIG_INVALID")
        finally:
            cfg.PROJECT_ROOT = old_root
            os.environ.pop("LCS_SETTINGS", None)
            tmp.cleanup()


class AnalysisFlowTests(unittest.TestCase):
    """계획 → 승인 → 해석 → 완료 확인 흐름 (가짜 MIDAS)."""

    @classmethod
    def setUpClass(cls):
        state = cls.state = {"analyzed": False, "stories": 2}

        class H(FakeMidas):
            def do_GET(self):
                if self.path == "/db/STOR":
                    recs = {str(i + 1): {"STORY_NAME": f"{i+1}F", "STORY_LEVEL": i * 3000}
                            for i in range(state["stories"])}
                    return self._reply(200, {"STOR": recs})
                return FakeMidas.do_GET(self)

            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(n) or b"{}")
                if self.path == "/doc/ANAL":
                    state["analyzed"] = True
                    return self._reply(200, {"message": "MIDAS GEN NX command complete"})
                if self.path == "/post/TABLE":
                    name = body["Argument"].get("TABLE_NAME", "T")
                    if not state["analyzed"]:
                        return self._reply(200, {"error": {"message": f"[{name}] Cannot generate table data as there is no analysis result."}})
                    return self._reply(200, {name: {"HEAD": ["Index"], "DATA": [["1"]]}})
                return self._reply(404, {})

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        self.state.update(analyzed=False, stories=2)
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        st = root / "settings.json"
        st.write_text(json.dumps({"midas": {"base_url": self.base, "timeout_sec": 5, "retries": 0,
                                            "analysis_timeout_sec": 10},
                                  "paths": {"runs_dir": str(root / "runs"),
                                            "endpoints_file": str(Path(__file__).resolve().parents[2] / "config" / "endpoints.json")}}),
                      encoding="utf-8")
        os.environ["LCS_SETTINGS"] = str(st)
        os.environ["MIDAS_MAPI_KEY"] = KEY

    def tearDown(self):
        os.environ.pop("LCS_SETTINGS", None)
        os.environ.pop("MIDAS_MAPI_KEY", None)
        self.tmp.cleanup()

    def _run(self, argv):
        import contextlib, io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = cli.main(argv)
        return code, json.loads(buf.getvalue())

    def test_interactive_uses_confirm_hook(self):
        """--interactive 승인은 cli.CONFIRM 을 거친다 (GUI 가 대화상자로 바꿔 끼움). 취소하면 실행 안 됨."""
        asked = []
        old = cli.CONFIRM
        try:
            cli.CONFIRM = lambda q, env: asked.append((q, env["data"]["plan"]["plan_id"])) or False
            env, code = cli.run(["midas", "analyze", "--interactive"])
            self.assertEqual((code, env["status"]), (1, "cancelled"))
            self.assertFalse(self.state["analyzed"])
            cli.CONFIRM = lambda q, env: True
            env, code = cli.run(["midas", "analyze", "--interactive"])
            self.assertEqual((code, env["status"]), (0, "ok"))
            self.assertTrue(self.state["analyzed"])
        finally:
            cli.CONFIRM = old
        self.assertEqual(len(asked), 1)
        self.assertIn("해석", asked[0][0])

    def test_plan_then_approve(self):
        code, env = self._run(["midas", "analyze"])
        self.assertEqual((code, env["status"]), (2, "needs_approval"))
        self.assertFalse(self.state["analyzed"])  # 계획만으로는 실행되지 않음
        plan_id = env["data"]["plan"]["plan_id"]
        code, env = self._run(["midas", "analyze", "--approve", plan_id])
        self.assertEqual((code, env["status"]), (0, "ok"))
        self.assertTrue(self.state["analyzed"])
        self.assertTrue(env["data"]["result_available"])

    def test_plan_warns_missing_analysis_inputs(self):
        code, env = self._run(["midas", "analyze"])
        codes = [w["code"] for w in env["data"]["plan"]["warnings"]]
        self.assertIn("NO_EIGEN_CONTROL", codes)
        self.assertIn("NO_SPECTRUM_LOAD_CASE", codes)

    def test_model_changed_after_plan(self):
        code, env = self._run(["midas", "analyze"])
        self.state["stories"] = 3
        code, env = self._run(["midas", "analyze", "--approve", env["data"]["plan"]["plan_id"]])
        self.assertEqual(env["error"]["code"], "PLAN_INVALID")
        self.assertFalse(self.state["analyzed"])

    def test_unknown_plan(self):
        code, env = self._run(["midas", "analyze", "--approve", "nope"])
        self.assertEqual((code, env["error"]["code"]), (1, "PLAN_INVALID"))

    def test_client_blocks_analysis_without_approval(self):
        reg = Registry.load(Path(__file__).resolve().parents[2] / "config" / "endpoints.json")
        c = MidasClient(self.base, KEY, reg, None, 5, 0)
        with self.assertRaises(EndpointBlocked):
            c.request("POST", "/doc/ANAL", {"Argument": {}})
        self.assertFalse(self.state["analyzed"])


class Round2Tests(unittest.TestCase):
    def test_round2_variants_change_one_thing(self):
        from lcs.midas.services.results import _variants_round2
        v = dict(_variants_round2(Path("C:/x")))
        self.assertNotIn("UNIT", v["shear_minimal"])
        self.assertEqual(v["shear_unit_kN"]["UNIT"]["FORCE"], "kN")
        self.assertIn("EXPORT_PATH", v["weight_minimal_export"])


class P2ResultTests(unittest.TestCase):
    """GEN NX 실측 결과 표 → 기존 엑셀 결과와 값 비교 (2026-12-02)."""
    F = Path(__file__).resolve().parents[1] / "fixtures"

    def load(self, p):
        return json.loads((self.F / p).read_text(encoding="utf-8"))

    def setUp(self):
        from lcs.midas.services.results import parse_modal, parse_story_shear
        self.base = self.load("baseline_20261202_excel.json")
        self.modal = parse_modal(self.load("genx_20261202_results/POST_TABLE_EIGENVALUEMODE.json"))
        self.shear = parse_story_shear(self.load("genx_20261202_results/POST_TABLE_STORY_SHEAR_FOR_RS.json"))
        stor = self.load("genx_20261202/GET_db_STOR.json")["STOR"]
        self.stories = sorted(({"name": v["STORY_NAME"], "level": v["STORY_LEVEL"]} for v in stor.values()),
                              key=lambda s: -s["level"])

    def test_modal_summary_equals_excel(self):
        self.assertEqual(self.modal["summary"], self.base["mode_shape_summary"])

    def test_periods_and_mass_equal_excel(self):
        for a, b in zip(self.modal["modes"], self.base["mass_participation_pct"]):
            for k in ("tx", "tx_sum", "ty", "ty_sum", "rz", "rz_sum"):
                self.assertAlmostEqual(a[k], b[k], places=6)
        for a, b in zip(self.modal["modes"], self.base["eigen"]):
            self.assertAlmostEqual(a["period"], b["period"], places=6)

    def test_story_shear_equals_excel_input_sheet(self):
        self.assertEqual(len(self.shear["rows"]), 24)
        for a, b in zip(self.shear["rows"], self.base["story_shear_rs"]):
            self.assertEqual((a["story"], a["case"]), (b["Story"], b["Spectrum"]))
            self.assertAlmostEqual(a["x_s"], b["X(s)"], places=6)
            self.assertAlmostEqual(a["y_s"], b["Y(s)"], places=6)
            self.assertAlmostEqual(a["x_if"], b["X(if)"], places=6)

    def test_higher_mode_equals_vba(self):
        from lcs.workflows.seismic_loads.judge import judge_higher_mode
        got = judge_higher_mode(self.shear, self.stories)
        self.assertEqual([g["story"] for g in got], [b["story"] for b in self.base["higher_mode"]])
        for g, b in zip(got, self.base["higher_mode"]):
            self.assertAlmostEqual(g["x_ratio"], b["x_ratio"], places=9)
            self.assertAlmostEqual(g["y_ratio"], b["y_ratio"], places=9)
            self.assertEqual((g["x_judge"], g["y_judge"]), (b["x_judge"], b["y_judge"]))

    def test_mass_judge_retry_rule(self):
        from lcs.workflows.seismic_loads.judge import judge_mass_participation
        self.assertTrue(judge_mass_participation(self.modal, 12)["ok"])
        short = {"summary": {"X": {"total_sum": 95}, "Y": {"total_sum": 92}, "RZ": {"total_sum": 85}}, "min_total_sum": 85}
        r = judge_mass_participation(short, 12)
        self.assertEqual((r["ok"], r["next_eigen_modes"], r["stop"]), (False, 50, False))
        self.assertEqual(judge_mass_participation(short, 150)["next_eigen_modes"], 200)
        self.assertTrue(judge_mass_participation(short, 500)["stop"])


class ModelWriteTests(unittest.TestCase):
    """P3: MGT → 계획 → 승인 → 백업·적용·재확인 → 복원 (상태를 가진 가짜 MIDAS)."""
    FX = Path(__file__).resolve().parents[1] / "fixtures"

    @classmethod
    def setUpClass(cls):
        st = cls.store = {}

        class H(FakeMidas):
            def _body(self):
                n = int(self.headers.get("Content-Length", 0))
                return json.loads(self.rfile.read(n) or b"{}")

            def do_GET(self):
                key = self.path.rsplit("/", 1)[-1]
                if key in st:
                    return self._reply(200, {{"SRDF": "SRDFRC"}.get(key, key): st[key]} if st[key] else {})
                return FakeMidas.do_GET(self)

            def do_PUT(self):
                key = self.path.rsplit("/", 1)[-1]
                for i, rec in self._body()["Assign"].items():
                    if i not in st[key]:
                        return self._reply(200, {"error": {"message": "id not found"}})
                    st[key][i] = rec
                return self._reply(200, {key: self._body_cache if False else {}})

            def do_POST(self):
                key = self.path.rsplit("/", 1)[-1]
                if key in ("EXPORTMXT", "IMPORTMXT"):  # 블록 dict 로 흉내: 내보내기 = 파일 쓰기, 가져오기 = 블록 병합
                    from lcs.midas import mgt as _mgt
                    path = Path(self._body()["Argument"])
                    if key == "EXPORTMXT":
                        txt = "".join(f"*{k}\n" + "".join(l + "\n" for l in v) for k, v in st["_MGT"].items())
                        path.write_bytes(txt.encode("cp949"))
                    else:
                        st["_MGT"].update(_mgt.split_blocks(path.read_bytes().decode("cp949")))
                    return self._reply(200, {"message": "MIDAS GEN NX command complete"})
                if key in ("SAVE", "SAVEAS"):  # 모델 파일 쓰기 흉내: SAVEAS 는 열린 파일을 새 경로로 바꿈
                    if key == "SAVEAS":
                        st["_FILE"] = self._body()["Argument"]
                    if st.get("_FILE"):
                        time.sleep(0.05)
                        Path(st["_FILE"]).write_bytes(b"MGB" + str(time.time()).encode())
                    return self._reply(200, {"message": "MIDAS GEN NX command complete"})
                for i, rec in self._body()["Assign"].items():
                    st[key][i] = rec
                return self._reply(200, {key: {}})

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        load = lambda n: json.loads((self.FX / "genx_20261202" / n).read_text(encoding="utf-8"))
        self.store.clear()
        self.store.update(EIGV=load("GET_db_EIGV.json")["EIGV"], SPFC=load("GET_db_SPFC.json")["SPFC"],
                          SPLC=load("GET_db_SPLC.json")["SPLC"])
        g3 = lambda n: json.loads((self.FX / "genx_20261203_g3" / n).read_text(encoding="utf-8"))
        self.store.update(LTOM=g3("007_GET_db_LTOM.json")["LTOM"], PZEF=g3("008_GET_db_PZEF.json")["PZEF"],
                          DCON=g3("005_GET_db_DCON.json")["DCON"],
                          SRDF=g3("004_GET_DESIGN_RC_KDS_41_20_2022_SRDF.json")["SRDFRC"],
                          STLD=g3("011_GET_db_STLD.json")["STLD"],
                          _MGT={"UNIT": ["KN, MM, KJ, C"], "LOADTOMASS": ["XY, YES, YES, YES, YES, 9806", "DL, 1"],
                                "SET-LOAD-CASE-FOR-CHECK-EFFECTIVE-STIFFNESS": ["DL, 1", "LL, 0.25"],
                                "ENDDATA": []})
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        (root / "settings.json").write_text(json.dumps({
            "midas": {"base_url": self.base, "timeout_sec": 5, "retries": 0},
            "paths": {"runs_dir": str(root / "runs"),
                      "endpoints_file": str(Path(__file__).resolve().parents[2] / "config" / "endpoints.json")}}),
            encoding="utf-8")
        os.environ["LCS_SETTINGS"] = str(root / "settings.json")
        os.environ["MIDAS_MAPI_KEY"] = KEY
        self.stage2 = str(self.FX / "mgt" / "Spectrum_stage2_real_20261202.txt")
        self.stage1 = str(self.FX / "mgt" / "Spectrum_stage1_synth_from_vba.txt")

    def tearDown(self):
        os.environ.pop("LCS_SETTINGS", None)
        os.environ.pop("MIDAS_MAPI_KEY", None)
        self.tmp.cleanup()

    def _run(self, argv):
        import contextlib, io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = cli.main(argv)
        return code, json.loads(buf.getvalue())

    def test_same_model_no_change(self):
        for txt in (self.stage1, self.stage2):
            code, env = self._run(["midas", "apply-mgt", "--txt", txt])
            self.assertEqual(code, 0, env)
            self.assertTrue(env["data"]["plan"]["no_change"])

    def test_deleted_cases_recreated_and_verified(self):
        original = json.loads(json.dumps(self.store["SPLC"]))
        self.store["SPLC"] = {}
        code, env = self._run(["midas", "apply-mgt", "--txt", self.stage2, "--verify-endpoints"])
        self.assertEqual((code, env["status"]), (2, "needs_approval"))
        self.assertEqual([c["action"] for c in env["data"]["plan"]["changes"]], ["생성"] * 4)
        self.assertEqual(self.store["SPLC"], {})  # 계획만으로는 바뀌지 않음
        code, env = self._run(["midas", "apply-mgt", "--approve", env["run_id"], "--verify-endpoints"])
        self.assertEqual(code, 0, env)
        self.assertTrue(env["data"]["all_verified"])
        self.assertEqual(self.store["SPLC"], original)

    def test_apply_g3_end_to_end_and_restore(self):
        original = json.loads(json.dumps(self.store["LTOM"]))
        code, env = self._run(["midas", "apply-g3", "--verify-endpoints"])
        self.assertEqual((code, env["status"]), (2, "needs_approval"), env)
        self.assertEqual([c["target"] for c in env["data"]["plan"]["changes"]], ["LTOM"])
        self.assertEqual(env["data"]["plan"]["not_applied"][0]["입력할 값"],
                         ["DL × 1.0", "LL × 0.25", "LL2 × 0.25", "LL3 × 0.25"])
        code, env = self._run(["midas", "apply-g3", "--approve", env["run_id"], "--verify-endpoints"])
        self.assertEqual(code, 0, env)
        self.assertTrue(env["data"]["all_verified"])
        self.assertEqual(env["data"]["side_effects"], [])
        self.assertEqual([x["LCNAME"] for x in self.store["LTOM"]["1"]["vLC"]], ["DL", "LL2", "LL3"])
        apply_run = env["run_id"]
        code, env = self._run(["midas", "restore", "--from", apply_run, "--verify-endpoints"])
        self.assertEqual([c["target"] for c in env["data"]["plan"]["changes"]], ["LTOM"])
        code, env = self._run(["midas", "restore", "--approve", env["run_id"], "--verify-endpoints"])
        self.assertEqual(code, 0, env)
        self.assertEqual(self.store["LTOM"], original)

    def test_importmxt_rejected_and_check_effstiff(self):
        """/doc/IMPORTMXT 는 실측에서 MIDAS 세션을 끊어 rejected. 확인(check-effstiff)만 사용."""
        blk = "SET-LOAD-CASE-FOR-CHECK-EFFECTIVE-STIFFNESS"
        code, env = self._run(["midas", "apply-effstiff", "--via", "import", "--verify-endpoints"])
        code, env = self._run(["midas", "apply-effstiff", "--approve", env["run_id"], "--verify-endpoints"])
        self.assertFalse(env["data"]["all_verified"])
        self.assertEqual(env["data"]["failed"]["code"], "ENDPOINT_BLOCKED")
        self.assertEqual(self.store["_MGT"][blk], ["DL, 1", "LL, 0.25"])      # 모델 그대로
        code, env = self._run(["midas", "check-effstiff"])
        self.assertEqual(code, 0, env)
        self.assertFalse(env["data"]["ok"])
        self.assertEqual(env["data"]["missing"], ["LL2, 0.25", "LL3, 0.25"])
        self.assertEqual([w["code"] for w in env["warnings"]], ["EFFSTIFF_MISMATCH"])
        self.store["_MGT"][blk] = ["DL, 1", "LL, 0.25", "LL2, 0.25", "LL3, 0.25"]  # 사용자가 직접 입력
        code, env = self._run(["midas", "check-effstiff"])
        self.assertTrue(env["data"]["ok"])
        self.assertEqual(env["warnings"], [])

    def _fake_shell(self, calls, mutate=None):
        """화면 자동조작 대신: 붙여넣은 MGT 텍스트를 가짜 모델 블록에 병합 (Command Shell = 현재 모델 병합)."""
        from lcs.midas import mgt as _mgt

        def run(text, shot_dir, timeout=20.0):
            calls.append(text)
            self.store["_MGT"].update(_mgt.split_blocks(text))
            if mutate:
                mutate()
            return {"steps": ["fake"], "chars": len(text)}
        return run

    def test_effstiff_via_command_shell(self):
        """유효강성 하중케이스: 계획 → (검증 실행) 승인 → Command Shell → 내보내기로 재확인 → 복원 계획."""
        from unittest import mock
        from lcs.midas import gui_shell
        blk = "SET-LOAD-CASE-FOR-CHECK-EFFECTIVE-STIFFNESS"
        want = ["DL, 1", "LL, 0.25", "LL2, 0.25", "LL3, 0.25"]
        calls = []
        code, env = self._run(["midas", "apply-effstiff"])
        self.assertEqual(code, 2, env)
        plan = env["data"]["plan"]
        self.assertEqual(plan["method"], "shell")
        self.assertEqual(plan["desired_lines"], want)
        self.assertIn("GUI_AUTOMATION", [w["code"] for w in plan["warnings"]])
        with mock.patch.object(gui_shell, "run_command_shell", self._fake_shell(calls)):
            # GUI MGT_COMMAND_SHELL 은 verified (run 20261203-160016) → --verify-endpoints 없이 적용
            code, env = self._run(["midas", "apply-effstiff", "--approve", plan["plan_id"]])
        self.assertEqual(code, 0, env)
        self.assertTrue(env["data"]["all_verified"], env)
        self.assertEqual(env["data"]["verified_endpoints"], ["GUI MGT_COMMAND_SHELL"])
        self.assertEqual(self.store["_MGT"][blk], want)
        # 붙여넣은 텍스트: 현재 *UNIT + 대상 블록, CRLF (Spectrum.txt 형식)
        self.assertEqual(calls[0], "*UNIT\r\nKN, MM, KJ, C\r\n\r\n*" + blk + "\r\n" + "\r\n".join(want) + "\r\n")
        self.assertEqual(self.store["_MGT"]["UNIT"], ["KN, MM, KJ, C"])
        apply_run = env["run_id"]
        # 이미 규칙대로면 바꿀 것 없음
        code, env = self._run(["midas", "apply-effstiff"])
        self.assertEqual(code, 0, env)
        self.assertTrue(env["data"]["plan"]["no_change"])
        self.assertIn("이미 입력되어 있습니다", env["data"]["message"])
        self.assertNotIn("GUI_AUTOMATION", [w["code"] for w in env["data"]["plan"]["warnings"]])  # 입력 안 하므로 안내 없음
        # 복원 계획: 백업 값으로
        code, env = self._run(["midas", "apply-effstiff", "--restore-from", apply_run])
        self.assertEqual(env["data"]["plan"]["desired_lines"], ["DL, 1", "LL, 0.25"])

    def test_effstiff_shell_side_effect_reported(self):
        """Command Shell 후 다른 블록이 바뀌면 all_verified=false + UNPLANNED_CHANGES."""
        from unittest import mock
        from lcs.midas import gui_shell

        def touch():
            self.store["_MGT"]["LOADTOMASS"] = ["XY, YES, YES, YES, YES, 9806", "DL, 2"]
        code, env = self._run(["midas", "apply-effstiff"])
        with mock.patch.object(gui_shell, "run_command_shell", self._fake_shell([], touch)):
            code, env = self._run(["midas", "apply-effstiff", "--approve", env["run_id"], "--verify-endpoints"])
        self.assertFalse(env["data"]["all_verified"])
        self.assertEqual(env["data"]["side_effects"], [{"block": "LOADTOMASS", "change": "바뀜"}])
        self.assertIn("UNPLANNED_CHANGES", [w["code"] for w in env["warnings"]])

    def test_effstiff_shell_gui_failure(self):
        """화면 조작 실패(버튼 못 찾음) → failed 에 GUI_AUTOMATION_FAILED, 모델 그대로, all_verified=false."""
        from unittest import mock
        from lcs.midas import gui_shell

        def boom(text, shot_dir, timeout=20.0):
            raise gui_shell.GuiAutomationError("Run 버튼을 찾지 못했습니다.", {"steps": ["MIDAS 창 활성화"]})
        code, env = self._run(["midas", "apply-effstiff"])
        with mock.patch.object(gui_shell, "run_command_shell", boom):
            code, env = self._run(["midas", "apply-effstiff", "--approve", env["run_id"], "--verify-endpoints"])
        self.assertFalse(env["data"]["all_verified"])
        self.assertEqual(env["data"]["failed"]["code"], "GUI_AUTOMATION_FAILED")
        self.assertEqual(self.store["_MGT"]["SET-LOAD-CASE-FOR-CHECK-EFFECTIVE-STIFFNESS"], ["DL, 1", "LL, 0.25"])

    def test_save_as_then_save(self):
        """SAVEAS 로 시험용 복사본을 만들고, SAVE 는 그 파일의 수정 시각으로 확인. 검증 전에는 막힘, 기존 파일은 덮어쓰지 않음."""
        copy = Path(self.tmp.name) / "api_test.mgb"
        code, env = self._run(["midas", "save", "--as", str(copy)])
        self.assertEqual(code, 2, env)
        pid = env["data"]["plan"]["plan_id"]
        self.assertEqual(env["data"]["plan"]["endpoint"], "/doc/SAVEAS")
        code, env = self._run(["midas", "save", "--approve", pid])
        self.assertEqual(env["error"]["code"], "ENDPOINT_BLOCKED")
        self.assertFalse(copy.exists())
        code, env = self._run(["midas", "save", "--approve", pid, "--verify-endpoints"])
        self.assertEqual(code, 0, env)
        self.assertTrue(env["data"]["all_verified"], env)
        self.assertEqual(env["data"]["verified_endpoints"], ["POST /doc/SAVEAS"])
        # 같은 경로로 다시 SAVEAS → 덮어쓰기 거부
        code, env = self._run(["midas", "save", "--as", str(copy)])
        self.assertEqual(code, 1, env)
        # SAVE: 열린 파일(복사본) 수정 시각 변경 확인
        code, env = self._run(["midas", "save", "--expect-file", str(copy), "--verify-endpoints"])
        self.assertEqual(code, 2, env)
        code, env = self._run(["midas", "save", "--approve", env["data"]["plan"]["plan_id"], "--verify-endpoints"])
        self.assertEqual(code, 0, env)
        self.assertTrue(env["data"]["all_verified"], env)
        self.assertEqual(env["data"]["reason"], "파일 수정 시각 변경 확인")

    def test_gui_shell_build_text(self):
        from lcs.midas import gui_shell
        self.assertEqual(gui_shell.build_text([("A", ["1", "2"]), ("B", [])]), "*A\r\n1\r\n2\r\n\r\n*B\r\n")
        self.assertTrue((gui_shell.IMAGE_DIR / "run.png").exists())
        for img in gui_shell.CLOSE_IMAGES:
            self.assertTrue((gui_shell.IMAGE_DIR / img).exists(), img)

    def test_candidate_write_blocked_without_verify_flag(self):
        # 후보(candidate) 쓰기 엔드포인트는 --verify-endpoints 없이는 막혀야 함.
        # PUT /db/SPFC 는 2026-12-09 verified → 시험용 사본 목록에서 candidate 로 되돌려 확인
        root = Path(self.tmp.name)
        reg = json.loads((Path(__file__).resolve().parents[2] / "config" / "endpoints.json").read_text(encoding="utf-8"))
        for e in (reg if isinstance(reg, list) else reg["endpoints"]):
            if e.get("method") == "PUT" and e.get("path") == "/db/SPFC":
                e["status"] = "candidate"
        (root / "endpoints.json").write_text(json.dumps(reg, ensure_ascii=False), encoding="utf-8")
        st = json.loads((root / "settings.json").read_text(encoding="utf-8"))
        st["paths"]["endpoints_file"] = str(root / "endpoints.json")
        (root / "settings.json").write_text(json.dumps(st), encoding="utf-8")
        rid = next(iter(self.store["SPFC"]))
        self.store["SPFC"][rid]["SCALE"] = 2.5
        tampered = json.loads(json.dumps(self.store["SPFC"]))
        code, env = self._run(["midas", "apply-mgt", "--txt", self.stage1])
        self.assertIn("SPFC", [c["target"] for c in env["data"]["plan"]["changes"]])
        code, env = self._run(["midas", "apply-mgt", "--approve", env["run_id"]])
        self.assertFalse(env["data"]["all_verified"])
        self.assertEqual(env["data"]["failed"]["code"], "ENDPOINT_BLOCKED")
        self.assertEqual(self.store["SPFC"], tampered)

    def test_eigen_change_then_restore(self):
        txt = Path(self.tmp.name) / "eig50.txt"
        txt.write_text(Path(self.stage1).read_text(encoding="utf-8").replace("LANCZOS , 12,", "LANCZOS , 50,"),
                       encoding="utf-8")
        code, env = self._run(["midas", "apply-mgt", "--txt", str(txt), "--verify-endpoints"])
        ch = env["data"]["plan"]["changes"]
        self.assertEqual(len(ch), 1)
        self.assertEqual(ch[0]["diffs"]["iFREQ"], {"현재": 12, "변경": 50})
        code, env = self._run(["midas", "apply-mgt", "--approve", env["run_id"], "--verify-endpoints"])
        self.assertEqual(self.store["EIGV"]["1"]["iFREQ"], 50)
        apply_run = env["run_id"]
        code, env = self._run(["midas", "restore", "--from", apply_run, "--verify-endpoints"])
        self.assertEqual(env["data"]["plan"]["changes"][0]["diffs"]["iFREQ"], {"현재": 50, "변경": 12})
        code, env = self._run(["midas", "restore", "--approve", env["run_id"], "--verify-endpoints"])
        self.assertTrue(env["data"]["all_verified"])
        self.assertEqual(self.store["EIGV"]["1"]["iFREQ"], 12)

    def test_plan_rejected_if_model_changed(self):
        self.store["SPLC"] = {}
        code, env = self._run(["midas", "apply-mgt", "--txt", self.stage2, "--verify-endpoints"])
        self.store["EIGV"]["1"]["iFREQ"] = 30
        code, env = self._run(["midas", "apply-mgt", "--approve", env["run_id"], "--verify-endpoints"])
        self.assertEqual(env["error"]["code"], "PLAN_INVALID")
        self.assertEqual(self.store["SPLC"], {})

    def test_backup_written_before_apply(self):
        self.store["SPLC"] = {}
        code, env = self._run(["midas", "apply-mgt", "--txt", self.stage2, "--verify-endpoints"])
        code, env = self._run(["midas", "apply-mgt", "--approve", env["run_id"], "--verify-endpoints"])
        b = json.loads(Path(env["data"]["backup_file"]).read_text(encoding="utf-8"))
        self.assertEqual(len(b["created_by_apply"]), 4)
        self.assertIn("EIGV", b["raw"])

    def test_client_blocks_write_without_approval(self):
        reg = Registry.load(Path(__file__).resolve().parents[2] / "config" / "endpoints.json")
        c = MidasClient(self.base, KEY, reg, None, 5, 0)
        with self.assertRaises(EndpointBlocked):
            c.request("PUT", "/db/EIGV", {"Assign": {"1": {}}}, verifying=True)

    def test_mgt_converter_matches_live_model(self):
        from lcs.midas import mgt
        c2 = mgt.convert(Path(self.stage2).read_text(encoding="utf-8"))
        self.assertEqual(c2["SPLC"], list(self.store["SPLC"].values()))
        c1 = mgt.convert(Path(self.stage1).read_text(encoding="utf-8"))
        from lcs.midas.services.model_write import same
        self.assertTrue(same(c1["SPFC"][0], self.store["SPFC"]["1"]))
        self.assertEqual(c1["EIGV"], self.store["EIGV"]["1"])


class BoundaryTests(unittest.TestCase):
    def test_exactly_130_is_low_mode(self):
        from lcs.workflows.seismic_loads.judge import judge_higher_mode
        stories = [{"name": "2F", "level": 3000}, {"name": "1F", "level": 0}]
        rows = [{"case": c, "story": "1F", "x_s": xs, "y_s": ys} for c, xs, ys in
                (("Rx(RS)", 130.0, 1.0), ("Rx_PO(RS)", 100.0, 1.0), ("Ry(RS)", 1.0, 130.0001), ("Ry_PO(RS)", 1.0, 100.0))]
        h = judge_higher_mode({"rows": rows}, stories)[0]
        self.assertEqual((h["x_judge"], h["y_judge"]), ("저차모드", "고차모드"))


class RealStage1Tests(unittest.TestCase):
    def test_real_stage1_equals_synth_and_live(self):
        F = Path(__file__).resolve().parents[1] / "fixtures"
        real = (F / "mgt" / "Spectrum_stage1_real_20261203.txt").read_text(encoding="utf-8")
        synth = (F / "mgt" / "Spectrum_stage1_synth_from_vba.txt").read_text(encoding="utf-8")
        self.assertEqual(real.replace("\r", ""), synth.replace("\r", ""))
        from lcs.midas import mgt
        from lcs.midas.services.model_write import same
        c = mgt.convert(real)
        live = json.loads((F / "genx_20261202" / "GET_db_SPFC.json").read_text(encoding="utf-8"))["SPFC"]["1"]
        self.assertTrue(same(c["SPFC"][0], live))


def test_side_effect_eigv_put_adds_modes_to_splc_real_20261203():
    """실측: EIGV 12→15 PUT 후 MIDAS 가 SPLC 4개의 aUSEMODE 에 13~15 모드를 자동 추가."""
    import json as _json
    from pathlib import Path as _P
    from lcs.midas.services import model_write as mw
    d = _P(__file__).resolve().parents[1] / "fixtures" / "genx_20261203_put_eigv"
    before = _json.loads((d / "backup.json").read_text(encoding="utf-8"))["raw"]
    after = _json.loads((d / "after.json").read_text(encoding="utf-8"))
    ops = [{"key": "EIGV", "id": "1"}]
    se = mw.find_side_effects(before, after, ops)
    assert [(x["target"], x["id"], x["changed_fields"]) for x in se] == [
        ("SPLC", str(i), ["aUSEMODE"]) for i in range(1, 5)]
    # 계획에 SPLC 도 포함됐다면 부작용이 아님
    assert mw.find_side_effects(before, after, ops + [{"key": "SPLC", "id": str(i)} for i in range(1, 5)]) == []


def test_mass_source_storage_and_permanent_equipment():
    """협의 #20: 창고 활하중 25%, 영구설비 100%, 고정하중 100%, 일반 활하중 제외 (사용자 화면 2026-12-03)."""
    from lcs.workflows.seismic_loads import mass_source as ms
    stld = {"1": {"NAME": "DL", "TYPE": "D", "DESC": ""}, "2": {"NAME": "LL", "TYPE": "L", "DESC": ""},
            "3": {"NAME": "Ex_PO", "TYPE": "USER", "DESC": ""}, "4": {"NAME": "Ey_PO", "TYPE": "USER", "DESC": ""},
            "5": {"NAME": "LL2", "TYPE": "L", "DESC": "창고"}, "6": {"NAME": "LL3", "TYPE": "L", "DESC": "영구 설비"}}
    r = ms.select(stld, "MM")
    assert r["vLC"] == [{"LCNAME": "DL", "FACTOR": 1.0}, {"LCNAME": "LL2", "FACTOR": 0.25},
                        {"LCNAME": "LL3", "FACTOR": 1.0}]
    assert r["ltom"]["GRAV"] == 9806.0 and r["ltom"]["DIR"] == "XY"
    assert r["warnings"] == []


def test_mass_source_legacy_model_equals_vba():
    """기존 모델(DL·LL·PO)에서는 기존 VBA 와 같은 'DL × 1' 만 나와야 한다."""
    import json as _json
    from pathlib import Path as _P
    from lcs.workflows.seismic_loads import mass_source as ms
    d = _P(__file__).resolve().parents[1] / "fixtures" / "genx_20261202" / "GET_db_STLD.json"
    r = ms.select(_json.loads(d.read_text(encoding="utf-8"))["STLD"], "MM")
    assert r["vLC"] == [{"LCNAME": "DL", "FACTOR": 1.0}] and r["warnings"] == []


def test_mass_source_unlabeled_extra_live_load_warns():
    from lcs.workflows.seismic_loads import mass_source as ms
    r = ms.select({"1": {"NAME": "DL", "TYPE": "D", "DESC": ""}, "2": {"NAME": "LL2", "TYPE": "L", "DESC": ""}}, "MM")
    assert [w["code"] for w in r["warnings"]] == ["MASS_LL_NO_DESC"]


def test_g3_plan_against_real_model_20261203():
    """실측 모델(LL2 창고, LL3 영구설비, φ=1): 내진기준이면 LTOM 만 바뀌고 나머지는 그대로."""
    import json as _json
    from pathlib import Path as _P
    from lcs.midas.services import model_write as mw
    from lcs.workflows.seismic_loads import g3
    d = _P(__file__).resolve().parents[1] / "fixtures" / "genx_20261203_g3"
    ld = lambda n: _json.loads((d / n).read_text(encoding="utf-8"))
    current = {"LTOM": ld("007_GET_db_LTOM.json"), "PZEF": ld("008_GET_db_PZEF.json"),
               "DCON": ld("005_GET_db_DCON.json"), "SRDF": ld("004_GET_DESIGN_RC_KDS_41_20_2022_SRDF.json")}
    stld = ld("011_GET_db_STLD.json")["STLD"]
    want, not_applied, warns, info = g3.desired(stld, "MM", "내진기준")
    ops = mw.build_ops(current, want)
    assert [(o["key"], o["method"], o["changed_fields"]) for o in ops] == [("LTOM", "PUT", ["vLC"])]
    assert ops[0]["after"]["vLC"] == [{"LCNAME": "DL", "FACTOR": 1.0}, {"LCNAME": "LL2", "FACTOR": 0.25},
                                      {"LCNAME": "LL3", "FACTOR": 1.0}]
    assert not_applied[0]["입력할 값"] == ["DL × 1.0", "LL × 0.25", "LL2 × 0.25", "LL3 × 0.25"]
    # 설계기준이면 φ 도 바뀜
    ops2 = mw.build_ops(current, g3.desired(stld, "MM", "설계기준")[0])
    assert [o["key"] for o in ops2] == ["LTOM", "SRDF"]
    assert mw._op_summary(ops[0])["diffs"]["질량 반영 하중"] == {"현재": ["DL×1"], "변경": ["DL×1.0", "LL2×0.25", "LL3×1.0"]}


def test_effective_stiffness_multiple_dead_live():
    """협의 #21: DL1·DL2 … 모두 1.0, LL 계열 모두 0.25."""
    from lcs.workflows.seismic_loads import mass_source as ms
    stld = {"1": {"NAME": "DL1", "TYPE": "D"}, "2": {"NAME": "DL2", "TYPE": "D"}, "3": {"NAME": "LL1", "TYPE": "L"},
            "4": {"NAME": "LL2", "TYPE": "L", "DESC": "창고"}, "5": {"NAME": "Ex_PO", "TYPE": "USER"}}
    assert ms.effective_stiffness_cases(stld) == [
        {"LCNAME": "DL1", "FACTOR": 1.0}, {"LCNAME": "DL2", "FACTOR": 1.0},
        {"LCNAME": "LL1", "FACTOR": 0.25}, {"LCNAME": "LL2", "FACTOR": 0.25}]


def test_mgt_io_decode_and_watch_blocks():
    from lcs.midas.services import mgt_io
    from lcs.midas import mgt
    txt = "*UNIT\nKN, MM\n*SET-LOAD-CASE-FOR-CHECK-EFFECTIVE-STIFFNESS\nDL, 1\nLL, 0.25\n"
    for raw in (txt.encode("cp949"), txt.encode("utf-16"), txt.encode("utf-8-sig")):
        b = mgt.split_blocks(mgt_io.decode(raw))
        assert b["SET-LOAD-CASE-FOR-CHECK-EFFECTIVE-STIFFNESS"] == ["DL, 1", "LL, 0.25"]


def test_snow_mass_and_gravity_rules():
    """협의 #22: 적설 — 유효강성(중력) 20% 항상, 질량은 Pf > 1.5 kN/m² 일 때만 20%."""
    from lcs.workflows.seismic_loads import mass_source as ms
    stld = {"1": {"NAME": "DL", "TYPE": "D", "DESC": ""}, "2": {"NAME": "LL", "TYPE": "L", "DESC": ""},
            "3": {"NAME": "SL", "TYPE": "S", "DESC": ""}}
    assert ms.effective_stiffness_lines(stld) == ["DL, 1", "LL, 0.25", "SL, 0.2"]
    r = ms.select(stld, "MM")                       # Pf 모름 → 제외 + 경고
    assert r["vLC"] == [{"LCNAME": "DL", "FACTOR": 1.0}]
    assert [w["code"] for w in r["warnings"]] == ["MASS_SNOW_PF_REQUIRED"]
    assert ms.select(stld, "MM", 1.5)["vLC"] == [{"LCNAME": "DL", "FACTOR": 1.0}]      # 경계 1.5 는 제외
    assert ms.select(stld, "MM", 1.8)["vLC"] == [{"LCNAME": "DL", "FACTOR": 1.0}, {"LCNAME": "SL", "FACTOR": 0.2}]
    # 설명에 '적설' 로 표시한 경우도 적설로 인식
    stld2 = {"1": {"NAME": "DL", "TYPE": "D"}, "2": {"NAME": "SNOW", "TYPE": "USER", "DESC": "적설 하중"}}
    assert ms.effective_stiffness_lines(stld2) == ["DL, 1", "SNOW, 0.2"]


def test_excel_layouts_equal_legacy_paste_20261202():
    """API 데이터로 만든 Mode_Shape·Story·Input 배치가 기존 프로그램 붙여넣기 결과와 셀 단위로 같다."""
    import json as _json
    from pathlib import Path as _P
    from lcs.excel import layouts as L
    fx = _P(__file__).resolve().parents[1] / "fixtures"
    ld = lambda p: _json.loads((fx / p).read_text(encoding="utf-8"))
    base = ld("excel_paste_20261202.json")

    def same(a, b):
        assert len(a) == len(b)
        for ra, rb in zip(a, b):
            for x, y in zip(ra, rb):
                if isinstance(x, (int, float)) and isinstance(y, (int, float)):
                    assert abs(x - y) <= 1e-9 * max(1, abs(y)), (ra, rb)
                else:
                    assert x == y, (ra, rb)
    same(L.mode_shape_rows(ld("genx_20261202_results/POST_TABLE_EIGENVALUEMODE.json")), base["Mode_Shape_A6"])
    same(L.story_rows(ld("genx_20261202/GET_db_STOR.json")["STOR"]), base["Story_A1"])
    same(L.input_rows(ld("genx_20261202_results/POST_TABLE_STORY_SHEAR_FOR_RS.json")), base["Input_A1"])


def test_excel_input_rows_reorders_blocks():
    """표 순서가 바뀌어 와도 Input 시트는 Rx, Rx_PO, Ry, Ry_PO 순서 (매크로가 블록 위치로 읽음)."""
    import json as _json
    from pathlib import Path as _P
    from lcs.excel import layouts as L
    p = _P(__file__).resolve().parents[1] / "fixtures" / "genx_20261202_results" / "POST_TABLE_STORY_SHEAR_FOR_RS.json"
    resp = _json.loads(p.read_text(encoding="utf-8"))
    body = next(iter(resp.values()))
    body["DATA"] = list(reversed(body["DATA"]))
    rows = L.input_rows(resp)
    assert [r[2] for r in rows[1::6]] == ["Rx(RS)", "Rx_PO(RS)", "Ry(RS)", "Ry_PO(RS)"]
    assert [r[0] for r in rows[1:7]] == ["PHRF", "RF", "3F", "2F", "1F", "B1"]


def test_excel_write_rows_uses_explicit_range():
    """Resize 를 쓰지 않고 Cells 로 범위를 만들어 전체 블록을 쓴다 (pywin32 Resize 함정, 2026-12-03)."""
    from lcs.excel import workbook as W

    class Cell:
        def __init__(self, r, c): self.Row, self.Column = r, c

    class Rng:
        def __init__(self, sheet, r1, c1, r2, c2): self.s, self.b = sheet, (r1, c1, r2, c2)
        def ClearContents(self): pass
        @property
        def Row(self): return self.b[0]
        @property
        def Column(self): return self.b[1]
        @property
        def Value(self):
            r1, c1, r2, c2 = self.b
            return tuple(tuple(self.s.cells.get((r, c), None) for c in range(c1, c2 + 1)) for r in range(r1, r2 + 1))
        @Value.setter
        def Value(self, data):
            r1, c1, _, _ = self.b
            for i, row in enumerate(data):
                for j, v in enumerate(row):
                    self.s.cells[(r1 + i, c1 + j)] = v
        def Resize(self, *a): raise AssertionError("Resize 사용 금지")

    class Sheet:
        def __init__(self): self.cells = {}
        def Cells(self, r, c): return Cell(r, c)
        def Range(self, a, b=None):
            if b is not None:
                return Rng(self, a.Row, a.Column, b.Row, b.Column)
            col = ord(a[0]) - 64
            return Rng(self, int(a[1:]), col, int(a[1:]), col)

    sh = Sheet()
    wb = W.SeismicWorkbook.__new__(W.SeismicWorkbook)
    wb.ws = lambda name=None: sh
    wb.write_rows("Mode_Shape", "A6", [[None, "Node", 1], ["x", None, 2.5]])
    assert sh.cells[(6, 2)] == "Node" and sh.cells[(7, 1)] == "x" and sh.cells[(7, 3)] == 2.5


def _fake_run_env(monkeypatch_targets, totals_by_eigen):
    """seismic run 흐름 시험용 가짜 MIDAS·엑셀. totals_by_eigen: {eigen: 누적질량%}"""
    import types
    from lcs.workflows.seismic_loads import run as R
    state = {"eigen": 12, "applied": [], "asked": []}

    class WB:
        def __init__(self, path): self.path = path
        def read_inputs(self): return {"eigen": state["eigen"], "phi_criteria": "내진기준", "fv80": False, "site": "S3"}
        def run_spectrum(self, stage):
            if stage == 1:
                return f"*EIGEN-CTRL\nLANCZOS, {state['xl_eigen']}, 0, NO\n"
            return "*SPLDCASE\n"
        def write_inputs(self, v): state["xl_eigen"] = v["eigen"]
        def save(self): pass

    def convert(txt):
        if "EIGEN-CTRL" in txt:
            n = int(txt.split("LANCZOS, ")[1].split(",")[0])
            return {"EIGV": {"TYPE": "LANCZOS", "iFREQ": n}, "SPFC": [], "SPLC": [], "warnings": [], "unsupported": []}
        return {"EIGV": None, "SPFC": [], "SPLC": [{"NAME": "Rx"}], "warnings": [], "unsupported": []}

    def mw_make_plan(c, sl, desired, src, u, w):
        return {"no_change": False, "changes": [{"d": desired}], "ops": [{"key": k} for k in desired if desired[k]]}

    def mw_execute(c, sl, p):
        for o in p["ops"]:
            state["applied"].append(o["key"])
        eig = "EIGV" in [o["key"] for o in p["ops"]]   # 실측: 고유치 개수 변경 → SPLC aUSEMODE 자동 변경
        return {"all_verified": True, "side_effects": [{"target": "SPLC", "changed_fields": ["aUSEMODE"]}] if eig else []}

    def write_modal(wb, raw):
        t = totals_by_eigen[state["eigen"]]
        s = {d: {"total_sum": t, "first_mode": 1, "mode_90": 5 if t >= 90 else None} for d in ("X", "Y", "RZ")}
        return {"rows": 1, "diffs": [], "modal": {"summary": s, "mode_count": state["eigen"], "min_total_sum": t},
                "excel_modes": {"mode_rx": 5}}

    patches = {
        (R, "SeismicWorkbook"): WB,
        (R.mgt, "convert"): convert,
        (R.connection, "status"): lambda c: {"fingerprint": "F", "stories": []},
        (R.connection, "_first_record"): lambda d, k: {"iFREQ": state["eigen"]},
        (R.connection, "_records"): lambda d, k: {},
        (R.model_write, "make_plan"): mw_make_plan,
        (R.model_write, "execute"): mw_execute,
        (R.model_write, "_read_current"): lambda c: {},
        (R.model_write, "_fp"): lambda raw: "T",
        (R.analysis, "make_plan"): lambda c, sl: {},
        (R.analysis, "execute"): lambda c, p, t, check_table=None: {"total_sec": 1},
        (R.results, "get_modal_raw"): lambda c: {},
        (R.results, "get_story_shear_raw"): lambda c: {},
        (R.excel_sync, "write_modal"): write_modal,
        (R.excel_sync, "write_shear"): lambda wb, stor, raw: {"diffs": [], "higher_mode": [
            {"story": "RF", "x_ratio": 1.1, "x_judge": "저차모드", "y_ratio": 1.0, "y_judge": "저차모드"}]},
    }
    # 적용 시 EIGV 가 바뀌면 모델 eigen 도 바뀐 것으로
    orig_exec = patches[(R.model_write, "execute")]

    def exec_and_set(c, sl, p):
        r = orig_exec(c, sl, p)
        if "EIGV" in [o["key"] for o in p["ops"]]:
            state["eigen"] = state["xl_eigen"]
        return r
    patches[(R.model_write, "execute")] = exec_and_set
    import lcs.workflows.seismic_loads.check as CK
    patches[(CK, "run_check")] = lambda c, log: {"results_file": "results.json"}
    for (mod, name), val in patches.items():
        monkeypatch_targets.append((mod, name, getattr(mod, name)))
        setattr(mod, name, val)
    return R, state


def test_seismic_run_eigen_retry_then_stage2(tmp_path=None):
    import tempfile
    from pathlib import Path as _P
    from lcs.core.runlog import RunLog
    saved = []
    try:
        R, state = _fake_run_env(saved, {12: 85.0, 50: 95.0})
        state["xl_eigen"] = 12
        d = _P(tempfile.mkdtemp())
        plan_log = RunLog(d, "seismic_run_plan")
        (plan_log.dir / "Spectrum_stage1.txt").write_text("*EIGEN-CTRL\nLANCZOS, 12, 0, NO\n", encoding="utf-8")
        plan = {"plan_id": plan_log.run_id, "workbook": "wb.xlsm", "model": {"fingerprint": "F", "targets_fingerprint": "T"}}
        asked = []

        class C:
            runlog = None
            def get(self, p): return {}
        out = R.execute(C(), RunLog(d, "seismic_run"), plan, lambda q, det: asked.append(det) or True)
        assert [a.get("next_eigen") for a in asked] == [50]
        assert state["applied"] == ["EIGV", "EIGV", "SPLC"]
        assert out["eigen_modes"] == 50 and out["procedure"] == "비선형정적절차"
        assert any(s["step"] == "2차 해석" for s in out["steps"])

        # N 을 고르면 멈춘다 (모델은 1차까지만)
        state.update(eigen=12, xl_eigen=12, applied=[])
        try:
            R.execute(C(), RunLog(d, "seismic_run"), plan, lambda q, det: False)
            assert False, "멈춰야 함"
        except R.RunStopped as e:
            assert "Eigen 50" in e.message
        assert state["applied"] == ["EIGV"]
    finally:
        for mod, name, val in reversed(saved):
            setattr(mod, name, val)


class P6Tests(unittest.TestCase):
    def test_normalize_inputs(self):
        from lcs.excel.workbook import ExcelError, normalize_inputs
        got = normalize_inputs({"r": "3", "zone": "2", "site": "s4", "fv80": "on", "eigen": "12.0",
                                "phi_criteria": "diagnosis", "ie": None, "s": ""})
        self.assertEqual(got, {"r": 3.0, "zone": 2, "site": "S4", "fv80": True, "eigen": 12, "phi_criteria": "진단기준"})
        for bad in ({"r": "0"}, {"zone": "3"}, {"site": "S6"}, {"eigen": "0"}, {"phi_criteria": "x"}, {"r": "abc"}, {"foo": 1}):
            with self.assertRaises(ExcelError):
                normalize_inputs(bad)

    def test_set_input_without_values_fails(self):
        env, code = cli.run(["excel", "set-input"])
        self.assertEqual(code, 1)
        self.assertEqual(env["error"]["code"], "EXCEL_ERROR")

    def test_gui_summary_and_args(self):
        from lcs import gui
        env = {"status": "needs_approval", "step": "midas apply-g3 plan", "run_id": "x", "warnings": [],
               "data": {"plan": {"plan_id": "p1", "changes": [{"path": "/db/LTOM", "from": 1, "to": 2}],
                                 "ops": ["큰 내용"], "warnings": [{"code": "W1", "message": "경고문"}]}}}
        s = gui.summarize(env)
        self.assertIn("p1", s)
        self.assertIn("경고 W1: 경고문", s)
        self.assertNotIn("큰 내용", s)
        self.assertEqual(gui._fmt_num(12.0), "12")
        nc = {"status": "ok", "step": "midas apply-effstiff",
              "data": {"plan": {"no_change": True, "current_lines": ["DL, 1", "LL, 0.25"]}}}
        self.assertIn("유효강성 하중케이스가 이미 입력되어 있습니다", gui.result_message(nc))
        self.assertIn("LL, 0.25", gui.result_message(nc))
        self.assertIn("취소", gui.result_message({"status": "cancelled", "step": "midas apply-g3", "data": {}}))
        self.assertIn("비선형정적절차", gui.result_message({"status": "ok", "step": "seismic run",
                                                         "data": {"procedure": "비선형정적절차", "excel_equals_python": True}}))
        self.assertIsNone(gui.result_message({"status": "ok", "step": "excel check", "data": {}}))
        try:
            import tkinter as tk
            root = tk.Tk()
        except Exception as e:  # 화면이 없는 환경
            self.skipTest(f"tkinter 화면 없음: {e}")
        try:
            root.withdraw()
            app = gui.App(root)
            app.vars["r"].set("3")
            app.vars["site"].set("S4")
            app.vars["fv80"].set(True)
            args = app.input_args()
            self.assertIn("--r", args)
            self.assertEqual(args[args.index("--r") + 1], "3")
            self.assertEqual(args[args.index("--fv80") + 1], "on")
            self.assertNotIn("--ie", args)  # 빈 칸은 바꾸지 않음
        finally:
            root.destroy()


def test_seismic_run_asks_when_existing_splc_differs():
    """협의 #26: 실행 전 모델에 같은 이름 하중케이스가 있고 값이 다르면 2차 입력 전에 묻는다. 멈춤이면 SPLC 는 안 씀."""
    import tempfile
    from pathlib import Path as _P
    from lcs.core.runlog import RunLog
    saved = []
    try:
        R, state = _fake_run_env(saved, {12: 95.0})
        state["xl_eigen"] = 12
        pre = {"1": {"NAME": "Rx", "OLD_FIELD": 1}}
        orig = R.connection._records
        saved.append((R.connection, "_records", orig))
        R.connection._records = lambda d, k: pre if k == "SPLC" else {}
        d = _P(tempfile.mkdtemp())
        plan_log = RunLog(d, "seismic_run_plan")
        (plan_log.dir / "Spectrum_stage1.txt").write_text("*EIGEN-CTRL\nLANCZOS, 12, 0, NO\n", encoding="utf-8")
        plan = {"plan_id": plan_log.run_id, "workbook": "wb.xlsm", "model": {"fingerprint": "F", "targets_fingerprint": "T"}}

        class C:
            runlog = None
            def get(self, p): return {}
        asked = []
        try:
            R.execute(C(), RunLog(d, "seismic_run"), plan, lambda q, det: asked.append((q, det)) or False)
            assert False, "멈춰야 함"
        except R.RunStopped as e:
            assert "이미 입력된 값과 다릅니다" in e.message
        assert asked and asked[-1][1]["existing_differs"][0]["name"] == "Rx"
        assert "SPLC" not in state["applied"]
        # 바꾸기를 고르면 입력
        state.update(eigen=12, xl_eigen=12, applied=[])
        out = R.execute(C(), RunLog(d, "seismic_run"), plan, lambda q, det: True)
        assert "SPLC" in state["applied"] and out["procedure"] == "비선형정적절차"
    finally:
        for mod, name, val in reversed(saved):
            setattr(mod, name, val)


class SeismicRunFlowTests(unittest.TestCase):
    def test_existing_differs_helpers(self):
        from lcs.midas.services import model_write
        from lcs import gui
        ch = [{"target": "SPFC", "action": "수정", "name": "KDS", "diffs": {"SCALE": {"현재": 1.5, "변경": 1}}},
              {"target": "SPLC", "action": "생성", "name": "Rx_PO"}]
        ex = model_write.existing_differs(ch)
        self.assertEqual([c["target"] for c in ex], ["SPFC"])
        txt = gui.format_differs(ex)
        self.assertIn("SPFC KDS", txt)
        self.assertIn("현재: 1.5", txt)
        self.assertIn("변경: 1", txt)


class ModuleFunctionTests(unittest.TestCase):
    """이 파일의 함수형 시험(pytest 형식, 모듈 수준 test_*)을 unittest 에서도 돌린다 (pytest 가 없는 PC 용)."""


def _wrap(fn):
    return lambda self: fn()


for _name, _fn in list(globals().items()):
    if _name.startswith("test_") and callable(_fn) and not isinstance(_fn, type):
        setattr(ModuleFunctionTests, _name, _wrap(_fn))


class FuncSummaryTests(unittest.TestCase):
    def test_func_summary_shows_values_not_only_count(self):
        from lcs.midas.services.model_write import _func_summary
        a = [{"PERIOD": 0, "VALUE": 0.16}, {"PERIOD": 0.1, "VALUE": 0.41}, {"PERIOD": 0.4, "VALUE": 0.41},
             {"PERIOD": 1.0, "VALUE": 0.17}]
        b = [dict(p, VALUE=p["VALUE"] * 1.1) for p in a]
        sa, sb = _func_summary(a), _func_summary(b)
        self.assertNotEqual(sa, sb)          # 점 개수가 같아도 차이가 보여야 함
        self.assertIn("4점, 최대 0.4100", sa)
        self.assertIn("T≈1초 0.1700", sa)
        self.assertEqual(_func_summary([]), "없음")


class GuiAutoContinueTests(unittest.TestCase):
    def test_auto_continue_rules(self):
        from lcs import gui
        self.assertTrue(gui.auto_continue({"current_eigen": 12, "next_eigen": 50}))
        self.assertTrue(gui.auto_continue({"existing_differs": [{"target": "SPLC"}]}))
        self.assertFalse(gui.auto_continue({"diffs": [1]}))           # 엑셀≠Python 판정
        self.assertFalse(gui.auto_continue({"side_effects": [1]}))    # 계획 밖 변경


class EigenNotAskedTests(unittest.TestCase):
    def test_eigen_change_not_asked(self):
        from lcs.workflows.seismic_loads import run as R
        st = [{"target": "EIGV", "action": "수정", "name": "LANCZOS 50개"},
              {"target": "SPFC", "action": "수정", "name": "KDS"}]
        self.assertEqual([d["target"] for d in R.stage1_ask_differs(st)], ["SPFC"])
        self.assertEqual(R.stage1_ask_differs(st[:1]), [])


class SnowLoadTests(unittest.TestCase):
    """KDS 41 12 00 4장 손계산 대조."""
    def calc(self, **kw):
        from lcs.workflows.snow_load.calc import calculate
        return calculate(kw)

    def test_flat_minimum_and_rain(self):
        r = self.calc(sg=0.5, exposure="C", heated=True, importance="2", roof="flat")
        self.assertAlmostEqual(r["sf"], 0.35)              # 0.7·1.0·1.0·1.0·0.5
        self.assertEqual(r["rain"], 0.25)                   # 4.7.1 Sg ≤ 1.0, 평지붕
        self.assertEqual(r["min"], 1.0)                     # Is·Sg 0.5 < 지붕 활하중 1.0 → 1.0
        self.assertEqual(r["balanced"], 1.0)
        r = self.calc(sg=2.0, importance="1", roof="flat")
        self.assertAlmostEqual(r["min"], 1.1)               # Sg > 1.0 → 1.0·Is
        self.assertEqual(r["rain"], 0.0)

    def test_gable_unbalanced_and_slope_factor(self):
        r = self.calc(sg=2.0, exposure="B", heated=False, importance="1", roof="gable", slope=20)
        self.assertAlmostEqual(r["sf"], 0.7 * 0.9 * 1.2 * 1.1 * 2.0, places=4)
        self.assertEqual(r["cs"], 1.0)
        self.assertIsNone(r["min"])                         # 15° 초과: 완경사 최소설하중 없음
        self.assertAlmostEqual(r["unbalanced"]["leeward"], round(1.5 * r["ss"] / 0.9, 4), places=3)
        r = self.calc(sg=2.0, heated=False, roof="gable", slope=50, slippery=True)
        self.assertAlmostEqual(r["cs"], round(20 / 55, 4))  # 비난방·미끄러움: 15°~70° 직선
        r = self.calc(sg=2.0, roof="gable", slope=12)
        self.assertIsNone(r["unbalanced"])                  # 15° 이하: 불균형 없음
        from lcs.workflows.snow_load.calc import slope_factor
        self.assertEqual(slope_factor(30, True, False), 1.0)
        self.assertAlmostEqual(slope_factor(50, True, False), 0.5)
        self.assertAlmostEqual(slope_factor(35, True, True), 0.5)

    def test_drift_and_adjacent(self):
        r = self.calc(sg=1.0, roof="flat", drift={"upper_length": 30, "height_diff": 3})
        d = r["drift"]
        hd = 0.42 * 30 ** (1 / 3) * 1.48 ** 0.25 - 0.46
        self.assertAlmostEqual(r["gamma"], 2.63)
        self.assertAlmostEqual(d["hd"], round(hd, 4))
        self.assertAlmostEqual(d["w"], round(4 * hd, 4))
        self.assertAlmostEqual(d["pd"], round(hd * 2.63, 4))
        r2 = self.calc(sg=1.0, roof="flat", drift={"upper_length": 30, "height_diff": 3, "separation": 3})
        self.assertAlmostEqual(r2["drift"]["pd"], round(hd * 2.63 * 0.5, 4))
        r3 = self.calc(sg=1.0, roof="flat", drift={"upper_length": 30, "height_diff": 3, "separation": 6})
        self.assertFalse(r3["drift"]["applied"])
        r4 = self.calc(sg=1.0, roof="flat", drift={"upper_length": 30, "height_diff": 0.4})
        self.assertFalse(r4["drift"]["applied"])            # hc/hb < 0.2
        p = self.calc(sg=1.0, roof="flat", parapet={"height": 1.5, "lu": 40})["parapet"]
        self.assertAlmostEqual(p["hd"], round(0.5 * (0.42 * 15 ** (1 / 3) * 1.48 ** 0.25 - 0.46), 4))

    def test_mountain_and_errors(self):
        from lcs.workflows.snow_load.calc import calculate, SnowInputError
        self.assertEqual(self.calc(sg=2.0, mountain=True)["sg"], 3.0)
        self.assertEqual(self.calc(sg=0.3)["sg"], 0.5)
        with self.assertRaises(SnowInputError):
            calculate({"sg": 1.0, "exposure": "F"})

    def test_cli_and_gui_args(self):
        import contextlib, io, tempfile
        from lcs import gui
        argv = gui.snow_args({"sg": "1.2", "roof": "경사", "slope": "25", "heated": "비난방", "importance": "1",
                              "exposure": "B", "drift_lu": "", "mountain": False})
        self.assertEqual(argv[:4], ["snow", "calc", "--sg", "1.2"])
        self.assertIn("--unheated", argv)
        self.assertIn("gable", argv)
        with self.assertRaises(ValueError):
            gui.snow_args({"sg": "abc"})
        env, code = cli.run(argv)
        self.assertEqual(code, 0, env)
        self.assertIn("평지붕설하중 Sf", env["data"]["report"])
        self.assertIn("설하중", gui.summarize(env))


class SnowLoadDecisionTests(unittest.TestCase):
    """협의 #29: 지붕 활하중 비교(4.1(1)), 곡면 처마 인접(4.5.2(3))."""
    def test_roof_live_comparison(self):
        from lcs.workflows.snow_load.calc import calculate
        r = calculate({"sg": 2.0, "roof": "gable", "slope": 20, "importance": "1"})   # Sf 1.54 > 1.0
        self.assertTrue(r["snow_governs"])
        r = calculate({"sg": 1.0, "roof": "gable", "slope": 20})                       # 0.7 ≤ 1.0
        self.assertFalse(r["snow_governs"])
        self.assertTrue(any(s["clause"] == "4.1(1)" for s in r["steps"]))

    def test_curved_eave_adjacent(self):
        from lcs.workflows.snow_load.calc import calculate
        base = {"sg": 1.0, "roof": "curved", "slope": 30, "eave_slope": 50}
        pts = calculate(base)["unbalanced"]["leeward_points"]
        self.assertLess(pts[-1]["value"], pts[1]["value"])          # 처마로 갈수록 감소
        pts = calculate(dict(base, eave_adjacent=True))["unbalanced"]["leeward_points"]
        self.assertEqual(pts[-1]["value"], pts[1]["value"])         # 30°~처마 2·Ss/Ce 일정


class SnowGuiArgsTests(unittest.TestCase):
    def test_all_gui_fields_parse_in_cli(self):
        """설하중 탭의 모든 칸·체크박스를 채운 인자가 CLI 에서 받아들여져야 한다 (--eave_adjacent 버그)."""
        from lcs import gui
        v = {}
        for key, _, kind, default in gui.SNOW_FIELDS:
            v[key] = True if kind == "check" else (kind[-1] if isinstance(kind, list) else "1")
        v.update(sg="1.5", roof="곡면", slope="30", eave_slope="50")
        argv = gui.snow_args(v)
        self.assertIn("--eave-adjacent", argv)
        self.assertFalse(any("_" in a for a in argv if a.startswith("--")))
        env, code = cli.run(argv)
        self.assertEqual(code, 0, env)
