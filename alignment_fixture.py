import argparse
import json
from http.client import RemoteDisconnected
from pathlib import Path
from tempfile import TemporaryDirectory

from app.runtime.clock import FixtureClock
from app.runtime.fixtures import HttpClient, require_equal
from app.runtime.server import build_application, running_server

SAMPLE = Path(__file__).resolve().parent / "samples" / "alignment-revision.json"
READINGS = (("A", "B", 0, 2), ("B", "C", 0, 3), ("A", "C", 0, 5),
            ("A", "C", 0, 6), ("D", "E", 3, -1))


def call(client, method, path, status, payload=None, *, form=False):
    response = client.request(method, path, payload, form=form)
    require_equal(response.status, status, f"{method} {path}: {response.text}")
    return response.text if form else response.json()


def publish_catalog(client):
    sample = json.loads(SAMPLE.read_text(encoding="utf-8"))
    draft = call(client, "POST", "/api/revisions/drafts", 201, sample)
    revision_id = draft["revision_id"]
    call(client, "POST", f"/api/revisions/{revision_id}/publish", 200, {})
    return revision_id


def record_readings(client, delivery, revision_id, alignment):
    readings = []
    for index, (left, right, left_grid, right_grid) in enumerate(READINGS, start=1):
        create = {"revision_id": revision_id}
        if alignment:
            create["mode"] = "alignment"
        comparison = call(client, "POST", "/api/comparisons", 201, create)
        number = comparison["comparison_id"]
        api = f"/api/comparisons/{number}"
        public = f"/api/results/{number}"
        screen_path = f"/workbench/{number}/screens/right"
        identities = {}
        commands = {}
        for screen, specimen, grid in (("left", left, left_grid), ("right", right, right_grid)):
            identity = dict(comparison_id=number, revision_id=revision_id, screen_id=screen,
                            specimen_id=specimen, request_id=f"align-{number}-{screen}")
            call(client, "POST", api + "/requests", 200, identity)
            identities[screen] = identity
            commands[screen] = dict(identity, result="completed")
            if alignment:
                commands[screen]["reading"] = grid

        call(client, "GET", screen_path, 200, form=True)
        if index == 1:
            delivery.plan(identities["right"]["request_id"], drop_response=True)
            try:
                client.request("POST", screen_path + "/finish", commands["right"], form=True)
            except RemoteDisconnected:
                pass
            else:
                raise AssertionError("首场右屏应在已提交后失答")
        else:
            call(client, "POST", screen_path + "/finish", 200, commands["right"], form=True)
        call(client, "GET", public, 202)
        recovered = call(client, "POST", api + "/reopen", 202, identities["right"])["outcome"]
        final = call(client, "POST", api + "/completions", 200, commands["left"])
        require_equal(final["completion_sequence"], 2, "左屏完成序")
        replay = call(client, "POST", api + "/completions", 200, commands["right"])
        require_equal(replay, recovered, "同参续领首次结局")
        require_equal(replay["completion_sequence"], 1, "右屏完成序")
        if alignment:
            call(client, "POST", api + "/completions", 409, dict(commands["right"], reading=right_grid + 1))
        result = call(client, "GET", public, 200)
        facts = [(s["screen_id"], s["specimen_id"], s["completion_sequence"]) for s in result["screens"]]
        require_equal(facts, [("right", right, 1), ("left", left, 2)], "实办顺序")
        if alignment:
            require_equal(result["measurement"]["delta"], right_grid - left_grid, "有向格差")
            require_equal([s["reading"] for s in result["screens"]], [right_grid, left_grid], "两屏读数")
        require_equal(call(client, "POST", api + "/reopen", 200, identities["right"])["result"], result,
                      "按原号领取实办结果")
        readings.append((number, result))
    return readings


def check_sheets(client, revision_id, ids):
    ab, bc, ac5, ac6, de = ids
    base = f"/api/alignment/revisions/{revision_id}"

    def adjust(status=200, **payload):
        return call(client, "POST", base + "/evidence", status, payload)

    def preview(start, end):
        query = f"from_specimen_id={start}&to_specimen_id={end}"
        return call(client, "GET", base + "/preview?" + query, 200)

    def issue(seen, status):
        keys = ("from_specimen_id", "to_specimen_id", "basis_token")
        return call(client, "POST", base + "/sheets", status, {key: seen[key] for key in keys})

    adjust(activate=ab)
    adjust(activate=bc)
    adjust(409, activate=ac6)
    reverse = preview("C", "A")
    require_equal((reverse["delta"], reverse["basis"]), (-5, [bc, ab]), "反向预览")
    old = preview("A", "C")
    adjust(activate=ac5)
    adjust(disable=bc)
    stale = issue(old, 409)
    require_equal(stale["current"]["basis"], [ac5], "旧页回显当前依据")
    adjust(disable=ac5, activate=bc)

    sheet = issue(preview("A", "C"), 201)
    require_equal((sheet["delta"], sheet["original_basis"]), (5, [ab, bc]), "发单时的依据")
    adjust(409, disable=bc)
    adjust(activate=de)
    adjust(disable=de)
    if sheet["policy"] == "fixed":
        adjust(409, disable=bc, activate=ac5)
        current_basis = [ab, bc]
    else:
        require_equal(sheet["policy"], "equivalent", "公开采用的规则")
        adjust(disable=bc, activate=ac5)
        current_basis = [ac5]

    sheet_id = sheet["sheet_id"]
    path = f"/api/alignment/sheets/{sheet_id}"
    current = call(client, "GET", path, 200)
    require_equal(current["original_basis"], [ab, bc], "原据")
    require_equal(current["current_basis"], current_basis, "可用依据")
    require_equal(current["delta"], 5, "纸单格差")
    return path, current


def main():
    parser = argparse.ArgumentParser(description="发布定位格样例或核对办理流程")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--base-url", help="在正在运行的展台发布目录")
    mode.add_argument("--check-alignment", action="store_true", help="实现对齐功能后核对领单和换据")
    args = parser.parse_args()
    if args.base_url:
        print(json.dumps({"revision_id": publish_catalog(HttpClient(args.base_url))}))
        return
    with TemporaryDirectory(prefix="exhibit-alignment-") as directory:
        database = Path(directory) / "exhibit.sqlite3"
        app = build_application(database, clock=FixtureClock())
        sheet = None
        with running_server(app) as url:
            client = HttpClient(url)
            revision = publish_catalog(client)
            results = record_readings(client, app.delivery, revision, args.check_alignment)
            if args.check_alignment:
                sheet = check_sheets(client, revision, [number for number, _ in results])
        with running_server(build_application(database, clock=FixtureClock())) as url:
            client = HttpClient(url)
            for number, result in results:
                require_equal(call(client, "GET", f"/api/results/{number}", 200), result, "重开后核回原件")
            if sheet:
                require_equal(call(client, "GET", sheet[0], 200), sheet[1], "重开后按原单核回")
    print(json.dumps({"revision_id": revision, "comparisons": [number for number, _ in results],
                      "sheet": sheet[1] if sheet else None}, ensure_ascii=False))


if __name__ == "__main__":
    main()
