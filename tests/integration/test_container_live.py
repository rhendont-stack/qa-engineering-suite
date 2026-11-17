"""The whole pipeline against a real daemon. Skipped unless QA_TEST_CONTAINER_ENGINE names one.

Every object has an exact name from this run's execution ID, and nothing here lists or removes anything else.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from qa import config, container, execution, ids, integrity, state, workspace
from qa.canonical import loads, sha256_bytes

pytestmark = pytest.mark.docker

IMAGE = "python@sha256:2d97f6910b16bd338d3060f261f53f144965f755599aab1acda1e13cf1731b1b"
LIMIT = 8 << 20
NO_ROUTE = "import socket; s = socket.socket(); s.settimeout(4); s.connect(('1.1.1.1', 53))"


@pytest.fixture
def live(tmp_path):
    text = os.environ.get("QA_TEST_CONTAINER_ENGINE")
    if not text:
        pytest.skip("tool missing: QA_TEST_CONTAINER_ENGINE is not set")
    return Live(container.Engine(text), tmp_path)


class Live:
    def __init__(self, engine, tmp_path):
        self.engine = engine
        self.execution_id = ids.new_id("EXE")
        self.name = "qa-" + self.execution_id.lower()
        self.root = tmp_path / "my project"
        (self.root / "a dir").mkdir(parents=True)
        (self.root / "a dir" / "in put.txt").write_bytes(b"from the host\n")
        self.archive = tmp_path / "project.tar"
        container.project_archive(self.root, self.archive, 1 << 20)

    def run(self, script, install=None, timeout_s=120.0):
        spec = container.ContainerSpec(execution_id=self.execution_id, image=IMAGE, script=script, install_script=install,
                                       archive=self.archive, workdir="/work", timeout_s=timeout_s, max_bytes=LIMIT)
        return container.run(self.engine, spec)

    def assert_nothing_left(self):
        for args in (["inspect", "--type=container", self.name], ["inspect", "--type=container", self.name + "-in"],
                     ["inspect", "--type=container", self.name + "-prep"],
                     ["inspect", "--type=container", self.name + "-install"], ["inspect", "--type=container", self.name + "-out"],
                     ["inspect", "--type=container", self.name + "-att"],
                     ["volume", "inspect", self.name + "-work"], ["volume", "inspect", self.name + "-evidence"]):
            done = self.engine.run(args, stdin_path=None, timeout_s=60, max_bytes=1 << 20)
            assert done.exit_code == 1 and b"no such" in done.stderr.lower(), (args, done.exit_code, done.stderr)  # 255 is the ssh link


def test_tests_have_no_network(live):
    done = live.run("python -c \"%s\"; echo $? > /qa-evidence/connect.txt; ls /sys/class/net > /qa-evidence/interfaces.txt" % NO_ROUTE)
    assert (done.network_mode, done.anomalies, done.cleanup_failed, done.evidence_error) == ("none", (), (), None)
    assert done.evidence["connect.txt"] == b"1\n" and done.evidence["interfaces.txt"] == b"lo\n"
    assert done.image_id.startswith("sha256:")
    live.assert_nothing_left()


def test_evidence_comes_back_intact(live):
    payload = os.urandom(1 << 16) + b"\r\n\0\n" + bytes(range(256))
    source = live.root / "payload.bin"
    source.write_bytes(payload)
    container.project_archive(live.root, live.archive, 1 << 20)
    script = ("mkdir -p '/qa-evidence/sub dir'\n"
              "cp payload.bin '/qa-evidence/sub dir/payload.bin'\n"
              "cat 'a dir/in put.txt' > /qa-evidence/read.txt\n"
              "cat > /qa-evidence/stdin.txt\n"
              "echo written >> payload.bin\n"
              "exit 7\n")
    done = live.run(script)
    assert done.run.exit_code == 7 and done.evidence_error is None
    assert done.evidence == {"sub dir/payload.bin": payload, "read.txt": b"from the host\n", "stdin.txt": b""}
    live.assert_nothing_left()


def test_timeout_leaves_no_container_or_volume(live):
    done = live.run("echo started > /qa-evidence/started.txt\nsleep 300\n", timeout_s=6.0)
    assert done.run.timed_out is True and done.cleanup_failed == ()
    assert done.evidence == {"started.txt": b"started\n"}
    live.assert_nothing_left()


def test_install_alone_has_a_network_and_prepares_the_project(live):
    install = "ls /sys/class/net | sort > installed.txt\necho dep >> installed.txt\n"
    done = live.run("cp installed.txt /qa-evidence/installed.txt\nls /sys/class/net > /qa-evidence/interfaces.txt\n", install=install)
    assert (done.install_ran, done.install_failed, done.run.exit_code) == (True, False, 0)
    assert done.evidence["interfaces.txt"] == b"lo\n"
    assert b"eth0" in done.evidence["installed.txt"] and done.evidence["installed.txt"].endswith(b"dep\n")
    live.assert_nothing_left()


def test_an_exit_of_255_from_the_test_is_a_test_result(live):
    done = live.run("exit 255\n")
    assert (done.run.exit_code, done.evidence_error) == (255, None)
    live.assert_nothing_left()


def test_a_link_planted_in_the_evidence_is_report_missing(live):
    done = live.run("echo fine > /qa-evidence/ok.txt\nln -s /etc/passwd /qa-evidence/planted\n")
    assert (done.run.exit_code, done.evidence, done.evidence_error) == (0, {}, "archive_unsafe")
    live.assert_nothing_left()


def test_an_absent_image_is_not_pulled(live):
    spec = container.ContainerSpec(execution_id=live.execution_id, image="python@sha256:" + "0" * 64, script="true", install_script=None,
                                   archive=live.archive, workdir="/work", timeout_s=60.0, max_bytes=LIMIT)
    with pytest.raises(container.QaError) as refused:
        container.run(live.engine, spec)
    assert refused.value.code == "container_image_missing"
    live.assert_nothing_left()


SERVICE_IMAGE = "python@sha256:65a65fc7b30b06cb6df4930fd4650697cb23f4c2698ab81fc87e4b031bc36928"  # python-newest
# Waits for the service and fetches the input it serves, then tries public and documentation addresses and a name lookup;
# interfaces.txt holding only lo is what shows that no address but loopback has a route.
FETCH = """
import socket, sys, time, urllib.request
for _ in range(100):
    try:
        body = urllib.request.urlopen("http://127.0.0.1:8080/.qa-input/site/index.txt", timeout=2).read()
        break
    except OSError:
        time.sleep(0.2)
else:
    sys.exit(3)
open("/qa-evidence/fetched.txt", "wb").write(body)
reached = []
for host, port in (("1.1.1.1", 53), ("8.8.8.8", 443), ("192.0.2.1", 80), ("198.51.100.1", 80), ("203.0.113.1", 443)):
    s = socket.socket()
    s.settimeout(3)
    try:
        s.connect((host, port))
        reached.append(host)
    except OSError:
        pass
    finally:
        s.close()
try:
    socket.getaddrinfo("example.com", 80)
    reached.append("dns")
except OSError:
    pass
open("/qa-evidence/reached.txt", "w").write(",".join(reached))
"""


def service_run(live, service_script, test_script, user=None, timeout_s=120.0, inputs=()):
    container.project_archive(live.root, live.archive, 1 << 20, inputs=inputs)
    spec = container.ContainerSpec(execution_id=live.execution_id, image=IMAGE, script=test_script, install_script=None,
                                   archive=live.archive, workdir="/work", timeout_s=timeout_s, max_bytes=LIMIT,
                                   service=container.ServiceSpec(image=SERVICE_IMAGE, script=service_script, user=user))
    return container.run(live.engine, spec)


def assert_no_service_left(live):
    live.assert_nothing_left()
    for args in (["inspect", "--type=container", live.name + "-svc"], ["inspect", "--type=container", live.name + "-ctl-in"],
                 ["volume", "inspect", live.name + "-ctl"]):
        done = live.engine.run(args, stdin_path=None, timeout_s=60, max_bytes=1 << 20)
        assert done.exit_code == 1 and b"no such" in done.stderr.lower(), (args, done.exit_code, done.stderr)


def test_service_on_loopback_is_reachable_and_nothing_else_is(live, tmp_path):
    page = tmp_path / "index.txt"
    page.write_bytes(b"served from an input\n")
    serve = "id -u\nexec python -m http.server --bind 127.0.0.1 --directory /work 8080\n"
    test = "python -c '%s'\necho $? > /qa-evidence/fetch-exit.txt\nls /sys/class/net > /qa-evidence/interfaces.txt\n" % FETCH.replace("'", "'\\''")
    done = service_run(live, serve, test, user="65534:65534", inputs=[("site/index.txt", page)])
    assert (done.run.exit_code, done.evidence_error, done.cleanup_failed) == (0, None, ()), done.run.stderr
    assert done.evidence["fetch-exit.txt"] == b"0\n", done.run.stderr
    assert done.evidence["fetched.txt"] == b"served from an input\n"
    assert done.evidence["reached.txt"] == b""
    assert done.evidence["interfaces.txt"] == b"lo\n"
    assert (done.network_mode, done.anomalies) == ("none", ())
    assert done.service["network_mode"] == "none" and done.service["running_at_end"] is True
    assert done.service["image_id"].startswith("sha256:") and done.service["exit_code"] is None
    assert done.service_log.startswith(b"65534\n") and b"GET /.qa-input/site/index.txt" in done.service_log
    assert_no_service_left(live)


def test_service_pair_leaves_nothing_behind(live, tmp_path):
    done = service_run(live, "echo up\nexec sleep 300\n", "echo started > /qa-evidence/started.txt\nsleep 300\n", timeout_s=8.0)
    assert done.run.timed_out is True and done.cleanup_failed == ()
    assert done.evidence == {"started.txt": b"started\n"} and done.service["running_at_end"] is True
    assert_no_service_left(live)
    stopped = Live(live.engine, tmp_path / "second")  # a service that ends while the tests still run
    done = service_run(stopped, "echo leaving\nsleep 2\nexit 4\n", "sleep 6\n")
    assert (done.run.exit_code, done.cleanup_failed) == (0, ())
    assert done.service["running_at_end"] is False and done.service["exit_code"] == 4 and b"leaving" in done.service_log
    assert (done.network_mode, done.anomalies) == ("none", ())
    assert_no_service_left(stopped)


CATALOG = [(entry["id"], entry["image"]) for entry in
           loads((Path(container.__file__).resolve().parents[2] / "policies" / "container-images.json").read_bytes())["images"]]


@pytest.mark.parametrize("name, image", CATALOG, ids=[name for name, _image in CATALOG])
def test_qa_run_container_on_each_catalog_image(ws, actor, name, image):
    text = os.environ.get("QA_TEST_CONTAINER_ENGINE")
    if not text:
        pytest.skip("tool missing: QA_TEST_CONTAINER_ENGINE is not set")
    config.record_initialized(ws, actor)
    config.set_value(ws, actor, "container.engine", text, "the live suite's own engine")
    (ws.root / "in put.txt").write_bytes(b"from the host\n")
    write = "grep -q 'from the host' 'in put.txt' && printf '<testsuite><testcase classname=\"c\" name=\"%s\"/></testsuite>' \"$(uname -m)\" > {evidence}/junit.xml"
    result = execution.execute(ws, actor, execution.RunRequest(command=write, shell=True, container=image, reports=(("junit", "{evidence}/junit.xml"),), timeout_s=120))
    assert (result["status"], result["reason"], result["strength"]) == ("passed", None, "structured"), result
    record = state.load(ws)["executions"][result["execution"]]
    assert record["container"]["network_mode"] == "none"
    assert record["environment"]["platform"] == "linux-amd64"
    assert not any("container_cleanup_failed" in text_ for text_ in record["limitations"])
    host = text.split(" ")[1] if text.startswith("ssh ") else None
    assert host is None or host not in json.dumps(record)


# --------------------------------------------------------------------------- a database the suite created (milestone 5b)

POSTGRES = "postgres@sha256:e5d2edd28b1f8d40a0a6c0c9cdc545b19b56a0d5d88f94bc11a97d970d4700d0"  # the catalog's postgres
FIXTURE_PG = {"id": "fixture-pg", "class": "ephemeral", "ephemeral_basis": "user-declared", "dsn_env": "QA_FIXTURE_DSN",
              "base_urls": ["http://192.0.2.7"]}
# The image's own entrypoint initialises a throwaway cluster as its postgres user (70), then serves on loopback only.
PG_SERVE = ("export POSTGRES_HOST_AUTH_METHOD=trust POSTGRES_INITDB_ARGS=--no-sync PGDATA=/tmp/pgdata; "
            "exec docker-entrypoint.sh postgres -c listen_addresses=127.0.0.1 -c fsync=off")
PG_TEST = ('export QA_FIXTURE_DSN="host=127.0.0.1 port=5432 user=postgres dbname=postgres"\n'
           "for i in $(seq 1 300); do pg_isready -q -h 127.0.0.1 -p 5432 && break; sleep 0.2; done\n"
           'psql "$QA_FIXTURE_DSN" -X -q -v ON_ERROR_STOP=1 -c "CREATE TABLE probe (id int)"\n')
PG_OBJECTS = ("", "-in", "-prep", "-ctl-in", "-install", "-svc", "-out", "-att")
PG_VOLUMES = ("-work", "-evidence", "-ctl")


def _exact_objects(engine, execution_id, remove=False):
    """Inspect, or remove, every object a run with ``execution_id`` may create, one exact name at a time."""
    name = "qa-" + execution_id.lower()
    calls = ([(["rm", "-f"] if remove else ["inspect", "--type=container"]) + [name + suffix] for suffix in PG_OBJECTS]
             + [(["volume", "rm", "-f"] if remove else ["volume", "inspect"]) + [name + suffix] for suffix in PG_VOLUMES])
    return [(args, engine.run(args, stdin_path=None, timeout_s=60, max_bytes=1 << 20)) for args in calls]


def test_ci_pinned_service_run_with_db_ephemeral_runs_and_removes_its_service(ws, actor, tmp_path):
    """Supersedes deviation 79 on a real engine: in a CI-pinned workspace, a run that starts its own postgres service, in a
    container, naming loopback only, is allowed db-ephemeral on the suite-created basis, records the service's ID, and
    removes it; the same request without its own service is refused before anything starts."""
    text = os.environ.get("QA_TEST_CONTAINER_ENGINE")
    if text != container.DEFAULT_ENGINE:
        pytest.skip("tool missing: QA_TEST_CONTAINER_ENGINE is not docker, the engine a CI-pinned workspace uses")
    from qa import ci

    config.record_initialized(ws, actor)
    cfg = config.load_config(ws)
    cfg["environments"].append(dict(FIXTURE_PG))
    cfg["standing_authorizations"].append({"environment": "fixture-pg", "activities": ["test-execution-local", "db-ephemeral"]})
    config.write_config(ws, cfg)
    config.accept(ws, actor, "the live suite's fixture database")
    root = tmp_path / "pinned"
    (root / ".qa").mkdir(parents=True)
    (root / ".qa" / "config.json").write_bytes(ws.path("config.json").read_bytes())
    assert ci.begin(root, actor, config_hash=config.current_hash(ws), environ={})["matched"] is True
    pinned = workspace.init_workspace(root)[0]
    engine = container.Engine(text)
    request = dict(command=PG_TEST, shell=True, activity="db-ephemeral", environment="fixture-pg", container=POSTGRES,
                   service=POSTGRES, service_run=PG_SERVE, service_user="70:70", timeout_s=300)
    try:
        result = execution.execute(pinned, actor, execution.RunRequest(**request))
        record = state.load(pinned)["executions"][result["execution"]]
        assert (result["status"], result["reason"]) == ("passed", None), (result, record["limitations"])
        assert [entry for entry in record["authorizations"] if entry["activity"] == "db-ephemeral"] == [
            {"activity": "db-ephemeral", "environment": "fixture-pg", "authorization": "standing:fixture-pg",
             "basis": "suite-created"}]
        service = record["container"]["service"]
        assert len(service["container_id"]) == 64 and all(c in "0123456789abcdef" for c in service["container_id"]), service
        assert (service["removed"], service["image"], record["container"]["network_mode"]) == (True, POSTGRES, "none")
        assert not any(text_.startswith(("service_not_removed", "container_cleanup_failed")) for text_ in record["limitations"])
        for args, done in _exact_objects(engine, result["execution"]):
            assert done.exit_code == 1 and b"no such" in done.stderr.lower(), (args, done.exit_code, done.stderr)
        bare = execution.execute(pinned, actor, execution.RunRequest(**dict(request, service=None, service_run=None,
                                                                            service_user=None)))
        assert (bare["status"], bare["reason"]) == ("blocked", "policy_denied"), bare
    finally:  # every run the pinned ledger holds, by its exact names; nothing else
        for execution_id in state.load(pinned)["executions"]:
            _exact_objects(engine, execution_id, remove=True)


# --------------------------------------------------------------------------- attachments (milestone 5b, Task 9)

PLAYWRIGHT = next(image for name, image in CATALOG if name == "playwright")
CHROME = ("/ms-playwright/chromium-1255/chrome-linux64/chrome --headless=new --no-sandbox --disable-gpu --disable-dev-shm-usage "
          "--window-size=320,200")
# Chromium in the pinned playwright image writes two screenshots; beside them, a file under a .png name that is not a PNG
# (a copy of the image's os-release: the guard denies a redirect onto a project path, not a copy) and a link to one of the
# screenshots. The junit report makes the run's own result structured.
SHOTS = ("mkdir shots\n"
         "%s --screenshot=/work/shots/one.png 'data:text/html,<p>one</p>'\n"
         "%s --screenshot=/work/shots/two.png 'data:text/html,<p>two</p>'\n"
         "cp /etc/os-release shots/three.png\n"
         "ln -s one.png shots/link.png\n"
         "ls -la shots\n"
         "printf '<testsuite><testcase classname=\"c\" name=\"shots\"/></testsuite>' > {evidence}/junit.xml\n") % (CHROME, CHROME)
ATTACH_OBJECTS = ("", "-in", "-prep", "-out", "-att")


def test_attachments_leave_the_container_as_declared(ws, actor):
    """Review Focus 4 on a real engine: of what the run left in its attachment directory, only the two regular PNG files come
    back, under the kernel's names, byte for byte; the link and the file that is not a PNG are named in a limitation; every
    container the run created, the attachment copy's among them, and both volumes are gone."""
    text = os.environ.get("QA_TEST_CONTAINER_ENGINE")
    if not text:
        pytest.skip("tool missing: QA_TEST_CONTAINER_ENGINE is not set")
    config.record_initialized(ws, actor)
    config.set_value(ws, actor, "container.engine", text, "the live suite's own engine")
    result = execution.execute(ws, actor, execution.RunRequest(
        command=SHOTS, shell=True, container=PLAYWRIGHT, reports=(("junit", "{evidence}/junit.xml"),), timeout_s=300, attach="shots"))
    st = state.load(ws)
    record = st["executions"][result["execution"]]
    evidence = ws.path("evidence", result["execution"])
    print("attachments leg:", result["execution"], result["status"], result["reason"], json.dumps(result.get("attachments")))
    print("limitations:", json.dumps(record["limitations"]))
    if (evidence / "stdout.log").is_file():  # a blocked run stores none
        print("stdout:", (evidence / "stdout.log").read_text(encoding="utf-8", errors="replace")[-2000:])
    assert (result["status"], result["reason"], result["strength"]) == ("passed", None, "structured"), result
    assert [(entry["id"], entry["source"]) for entry in record["attachments"]] == [("A001", "one.png"), ("A002", "two.png")]
    assert result["attachments"] == record["attachments"]
    for entry in record["attachments"]:
        data = (evidence / "attachments" / (entry["id"] + ".png")).read_bytes()
        assert data[:8] == b"\x89PNG\r\n\x1a\n" and (sha256_bytes(data), len(data)) == (entry["sha256"], entry["bytes"])
        assert (int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")) == (entry["width"], entry["height"])
        assert entry["width"] > 0 and entry["height"] > 0
    assert record["attachments"][0]["sha256"] != record["attachments"][1]["sha256"]
    refused = [line for line in record["limitations"] if line.startswith("attachment_refused: ")]
    assert len(refused) == 1 and refused[0].startswith("attachment_refused: 2 member(s) of shots not stored: "), refused
    assert "1 not a regular file" in refused[0] and "1 not PNG content" in refused[0], refused
    assert not [line for line in record["limitations"]
                if line.startswith(("attachments_capped", "attachments_not_copied", "container_cleanup_failed", "evidence_not_copied"))]
    assert integrity.verify_evidence(ws, st) == []
    engine = container.Engine(text)
    name = "qa-" + result["execution"].lower()
    for args in ([["inspect", "--type=container", name + suffix] for suffix in ATTACH_OBJECTS]
                 + [["volume", "inspect", name + suffix] for suffix in ("-work", "-evidence")]):
        done = engine.run(args, stdin_path=None, timeout_s=60, max_bytes=1 << 20)
        assert done.exit_code == 1 and b"no such" in done.stderr.lower(), (args, done.exit_code, done.stderr)
    print("created and removed:", [name + suffix for suffix in ATTACH_OBJECTS], [name + "-work", name + "-evidence"])
