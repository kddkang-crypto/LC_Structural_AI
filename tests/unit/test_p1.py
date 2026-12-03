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
                if key in ("EIGV", "SPFC", "SPLC"):
                    return self._reply(200, {key: st[key]} if st[key] else {})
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

    def test_candidate_write_blocked_without_verify_flag(self):
        self.store["SPLC"] = {}
        code, env = self._run(["midas", "apply-mgt", "--txt", self.stage2])
        code, env = self._run(["midas", "apply-mgt", "--approve", env["run_id"]])
        self.assertFalse(env["data"]["all_verified"])
        self.assertEqual(env["data"]["failed"]["code"], "ENDPOINT_BLOCKED")
        self.assertEqual(self.store["SPLC"], {})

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
