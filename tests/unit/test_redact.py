from __future__ import annotations

import json
import os
import random
import re
import subprocess
import sys
from pathlib import Path

import pytest

from helpers import finishes
from qa import QaError, execution, ingest, redact, state, workspace

GH = "gh" + "p_" + "a1B2c3D4e5" * 3 + "f6G7h8"   # 36 chars after the prefix, built at runtime


@pytest.fixture
def redactor():
    return redact.Redactor(b"k" * 32, redact.load_patterns(), {})


def test_github_token_redacted(redactor):
    out, n = redactor.text(f"token {GH} end")
    assert GH not in out and n == 1 and re.search(r"\[REDACTED:github_token:[0-9a-f]{8}\]", out)


def test_marker_is_keyed_and_deterministic():
    assert redact.marker("k", "s", b"1" * 32) == redact.marker("k", "s", b"1" * 32)
    assert redact.marker("k", "s", b"1" * 32) != redact.marker("k", "s", b"2" * 32)


def test_has_marker_finds_what_the_redactor_wrote(redactor):
    out, n = redactor.text(f"--label={GH}")
    assert n == 1 and redact.has_marker(out) and redact.has_marker(redact.marker("env_value", "s", b"1" * 32))
    assert redact.has_marker("a/%s/b" % redact.marker("private_term", "s", b"1" * 32))
    for text in ("", "plain", "[REDACTED]", "[REDACTED:github_token:0123abc]", "[REDACTED:Github:0123abcd]"):
        assert not redact.has_marker(text), text


def test_env_value_redacted_by_name(ws):
    val = "s3cr3t" + "-value-x"   # entropy above the threshold, so built at runtime
    r = redact.load_redactor(ws, {"MY_API_TOKEN": val, "HOME": "/Users/x"})
    out, n = r.text(f"using {val} at /Users/x")
    assert val not in out and "/Users/x" in out and n == 1 and "[REDACTED:env_value:" in out


def test_short_env_value_kept(ws):
    out, n = redact.load_redactor(ws, {"A_TOKEN": "abc"}).text("abc")
    assert out == "abc" and n == 0


def test_password_assignment_always(redactor):
    assert "hunter22" not in redactor.text("password=hunter22")[0]


def test_secret_assignment_needs_entropy(redactor):
    hi = "Zx81" + "kQ02pLm7"   # entropy above the threshold, so built at runtime
    assert redactor.text("api_key=aaaaaaaaaa")[0] == "api_key=aaaaaaaaaa"
    assert hi not in redactor.text("api_key=" + hi)[0]


def test_shannon_entropy():
    assert redact.shannon_entropy("aaaa") == 0.0 and redact.shannon_entropy("abcd") == 2.0


def test_url_credentials(redactor):
    out, _ = redactor.text("postgres://app:" + "pa55" + "word@db.local/x")
    assert "pa55word" not in out and "db.local/x" in out


def test_bytes_non_utf8_preserved(redactor):
    out, n = redactor.bytes_(b"\xff\xfe ok " + GH.encode() + b" \x80")
    assert out.startswith(b"\xff\xfe ok ") and out.endswith(b" \x80") and GH.encode() not in out and n == 1


def test_obj_redacts_values_not_keys(redactor):
    out, n = redactor.obj({"password": ["x", GH], GH: 1})
    assert GH not in out["password"][1] and GH in out and n == 1


def test_extra_env_names(ws):
    cfg = json.loads(ws.path("config.json").read_text()); cfg["redaction"]["extra_env_names"] = ["DB_URL"]
    ws.path("config.json").write_bytes(workspace.config_bytes(cfg))
    val = "mysql-conn" + "-string-1"   # entropy above the threshold, so built at runtime
    r = redact.load_redactor(ws, {"DB_URL": val})
    assert val not in r.text("x " + val)[0]


# --- additions -------------------------------------------------------------------------

B36 = "aB3dE5gH7jK9mN1pQ3rS5tU7vW9xY1zA3bC5"   # 36 alphanumerics
B20 = "Qw3Er5Ty7Ui9Op1As3Df5"

# kind -> (text containing one secret, the secret), every value built at runtime
KIND_CASES = {
    "private_key": ("-----BEGIN RSA PRIVATE" + " KEY-----\nMIIEow" + "IBAAKCAQEA\n-----END RSA PRIVATE" + " KEY-----",
                    "MIIEow" + "IBAAKCAQEA"),
    "github_token": ("x " + "github" + "_pat_" + B20 + "Zz9 y", "github" + "_pat_" + B20 + "Zz9"),
    "gitlab_token": ("gl" + "pat-" + B20, "gl" + "pat-" + B20),
    "aws_access_key": ("id " + "AK" + "IA" + "Q3W5E7R9T1Y3U5I7", "AK" + "IA" + "Q3W5E7R9T1Y3U5I7"),
    "slack_token": ("xo" + "xb-" + "1234567890-" + "abcDEF123456", "xo" + "xb-" + "1234567890-" + "abcDEF123456"),
    "stripe_key": ("sk" + "_live_" + B20, "sk" + "_live_" + B20),
    "google_api_key": ("AI" + "za" + B36[:35], "AI" + "za" + B36[:35]),
    "npm_token": ("np" + "m_" + B36, "np" + "m_" + B36),
    "jwt": ("ey" + "JhbGciOiJIUzI1NiJ9." + "ey" + "JzdWIiOiIxMjM0NTY3ODkwIn0." + "sig-Abc_123",
            "ey" + "JhbGciOiJIUzI1NiJ9." + "ey" + "JzdWIiOiIxMjM0NTY3ODkwIn0." + "sig-Abc_123"),
    "anthropic_key": ("sk" + "-ant-" + B20 + "-Zz", "sk" + "-ant-" + B20 + "-Zz"),
    "openai_key": ("sk" + "-proj-" + B20, "sk" + "-proj-" + B20),
    "url_credentials": ("https://bob:" + "p4ss" + "w0rd@host/x", "p4ss" + "w0rd"),
    "password_assignment": ('"db_pass' + 'word": "hunt' + 'er22"', "hunt" + "er22"),
    "secret_assignment": ("X-Api-Key: " + "Zx81" + "kQ02pLm7", "Zx81" + "kQ02pLm7"),
}


def test_every_kind_in_policy_has_a_case():
    assert [p.kind for p in redact.load_patterns()] == list(KIND_CASES)


@pytest.mark.parametrize("kind", list(KIND_CASES))
def test_each_kind_is_redacted(redactor, kind):
    text, secret = KIND_CASES[kind]
    out, n = redactor.text(text)
    assert secret not in out and n == 1 and "[REDACTED:%s:" % kind in out


def test_anthropic_key_is_not_labelled_openai(redactor):
    out, n = redactor.text(KIND_CASES["anthropic_key"][0])
    assert n == 1 and "openai_key" not in out


def test_existing_marker_is_left_alone(redactor):
    text = "see [REDACTED:github_token:0123abcd] and [REDACTED:env_value:89abcdef]"
    assert redactor.text(text) == (text, 0)


def test_marker_inserted_by_a_pattern_is_not_rescanned(redactor):
    out, n = redactor.text(GH)
    assert n == 1 and re.fullmatch(r"\[REDACTED:github_token:[0-9a-f]{8}\]", out)


def test_assignment_keeps_key_and_quotes(redactor):
    out, n = redactor.text('{"password": "hunter22", "ok": 1}')
    assert n == 1 and out.startswith('{"password": "[REDACTED:password_assignment:') and out.endswith('", "ok": 1}')


def test_env_name_is_case_insensitive_and_longest_value_first(ws):
    short, long_ = "abcdefgh", "abcdefgh-ijkl"
    r = redact.load_redactor(ws, {"my_api_token": short, "DB_PASSWORD": long_})
    out, n = r.text(long_ + " " + short)
    assert short not in out and long_ not in out and n == 2


def test_environ_none_uses_process_environment(ws, monkeypatch):
    val = "proc" + "-env-value"
    monkeypatch.setenv("QA_TEST_SECRET", val)
    assert val not in redact.load_redactor(ws).text("a " + val)[0]


@pytest.mark.parametrize("content", [b"short", b"k" * 33, None])
def test_bad_redaction_key_fails(ws, content):
    if content is None:
        ws.path("redaction.key").unlink()
    else:
        ws.path("redaction.key").write_bytes(content)
    with pytest.raises(QaError) as ei:
        redact.load_redactor(ws, {})
    assert ei.value.code == "redaction_key_invalid"


def test_malformed_config_fails_closed(ws):
    ws.path("config.json").write_bytes(b'{"redaction": {"extra_env_names": "DB_URL"}}')
    with pytest.raises(QaError) as ei:
        redact.load_redactor(ws, {})
    assert ei.value.code == "schema_invalid"
    ws.path("config.json").write_bytes(b"{not json")
    with pytest.raises(QaError) as ei:
        redact.load_redactor(ws, {})
    assert ei.value.code == "invalid_json"


def test_load_patterns_is_cached_and_ordered():
    assert redact.load_patterns() is redact.load_patterns()
    assert redact.load_patterns()[0].kind == "private_key"


@pytest.mark.parametrize("bad", ["(", "(a)"])
def test_invalid_policy_regex_or_group(monkeypatch, tmp_path, bad):
    policies = tmp_path / "policies"
    policies.mkdir()
    group = 2 if bad == "(a)" else 0
    doc = {"patterns": [{"kind": "x", "regex": bad, "group": group, "min_len": 0, "min_entropy": None}]}
    (policies / "redaction.json").write_text(json.dumps(doc))
    real = redact.resource_dir
    monkeypatch.setattr(redact, "resource_dir", lambda kind: policies if kind == "policies" else real(kind))
    monkeypatch.setattr(redact, "_PATTERNS", None)
    with pytest.raises(QaError) as ei:
        redact.load_patterns()
    assert ei.value.code == "redaction_policy_invalid"


PEM_HEAD = "-----BEGIN RSA PRIVATE" + " KEY-----"


def test_truncated_private_key_stops_at_the_pem_body(redactor):
    body = "MIIEow" + "IBAAKCAQEAx9" + "Zk3Lm" * 8
    text = "start\n" + PEM_HEAD + "\nProc-Type: 4,ENCRYPTED\n\n" + body + "\n" + body[:20] + "\n2026-11-07 INFO next step ok\n"
    out, n = redactor.text(text)
    assert n == 1 and body not in out and body[:20] not in out and "Proc-Type" not in out
    assert out.startswith("start\n[REDACTED:private_key:") and out.endswith("\n2026-11-07 INFO next step ok\n")


def test_header_mentioned_in_a_sentence_keeps_following_lines(redactor):
    text = 'expected "' + PEM_HEAD + '" here\nsecond line of the log\nthird line\n'
    out, _ = redactor.text(text)
    assert out.endswith('" here\nsecond line of the log\nthird line\n')


@pytest.mark.parametrize("keyword", ["password", "token"])
def test_assignment_patterns_are_linear_on_long_keyword_runs(redactor, keyword):
    import time

    run = keyword * (200_000 // len(keyword))
    start = time.process_time()
    out, _ = redactor.text(run + "=" + "Zx81" + "kQ02pLm7 and " + keyword + "=" + "Qw3Er5Ty")
    assert time.process_time() - start < 2.0
    assert "Qw3Er5Ty" not in out


@pytest.mark.parametrize("text", [
    "a" * 200_000,
    "http://" + "a" * 200_000,
    "-----BEGIN PRIVATE" + " KEY-----\n" + " " * 200_000 + "x",
    "-----BEGIN PRIVATE" + " KEY-----\n" * 5000,
], ids=["long_run", "long_scheme_host", "blank_pem_line", "many_headers"])
def test_other_patterns_are_linear(redactor, text):
    import time

    start = time.process_time()
    redactor.text(text)
    assert time.process_time() - start < 2.0


def test_a_symlinked_key_is_refused(ws):  # I9
    key = ws.path("redaction.key")
    copy = ws.path("redaction.copy")
    copy.write_bytes(key.read_bytes())
    key.unlink()
    key.symlink_to(copy)
    with pytest.raises(QaError) as e:
        redact.load_redactor(ws)
    assert e.value.code == "redaction_key_invalid"


def test_a_fifo_at_the_key_is_refused_without_hanging(ws):  # I9: the review's probe blocked qa run
    key = ws.path("redaction.key")
    key.unlink()
    os.mkfifo(str(key))
    with pytest.raises(QaError) as e:
        finishes(lambda: redact.load_redactor(ws))
    assert e.value.code == "redaction_key_invalid"


def test_a_key_over_the_read_cap_is_refused(ws):  # I9: a regular file, never a device
    ws.path("redaction.key").write_bytes(b"k" * 100000)
    with pytest.raises(QaError) as e:
        redact.load_redactor(ws)
    assert e.value.code == "redaction_key_invalid"


# --------------------------------------------------------------------------- final review: I11, I12, M4

@pytest.mark.parametrize("word", ["inconclu", "test-execution", "structured", "suspected"])
def test_a_value_inside_a_vocabulary_word_is_not_a_secret_to_mask(word):  # I11
    assert redact._env_values({"MY_SECRET": word}, []) == {}


def test_a_value_merely_containing_a_vocabulary_word_stays_a_secret():  # I11
    assert redact._env_values({"MY_SECRET": "inconclusive-but-long-x9"}, []) == {"MY_SECRET": "inconclusive-but-long-x9"}


def test_a_secret_like_a_vocabulary_word_cannot_break_a_closed_field(trusted, actor, py, monkeypatch):  # I11
    monkeypatch.setenv("MY_SECRET", "test-execution")
    r = execution.execute(trusted, actor, execution.RunRequest(command=py.argv("pass")))
    assert r["status"] in ("passed", "not_run", "inconclusive") and r["execution"] in state.load(trusted)["executions"]


CLOSING = "<failure>secret_token=abcd1234EFGH5678</failure>"


def test_an_assignment_stops_at_a_closing_tag(ws):  # I12
    out, count = redact.load_redactor(ws, environ={}).text(CLOSING)
    assert count == 1 and out.endswith("</failure>") and "abcd1234EFGH5678" not in out


def test_a_closing_tag_survives_for_a_password_too(ws):  # I12
    out, count = redact.load_redactor(ws, environ={}).text("<m>password=hunter2222</m>")
    assert count == 1 and out.endswith("</m>") and "hunter2222" not in out


def test_a_slash_inside_a_value_is_still_part_of_it(ws):  # I12: only "</" ends it
    out, _ = redact.load_redactor(ws, environ={}).text("password=abc/def<ghi")
    without_markers = re.sub(r"\[REDACTED:[^\]]*\]", "", out)  # a marker's random hex hash can itself spell "def"
    assert "abc/def<ghi" not in out and "def" not in without_markers


@pytest.mark.parametrize("before,after", [
    ('\\"', '\\"'), ("\\'", "\\'"), ("&quot;", "&quot;"), ("&apos;", "&apos;"), ("&#34;", "&#34;"), ("&#39;", "&#39;"),
], ids=["json_double", "json_single", "xml_quot", "xml_apos", "xml_34", "xml_39"])
@pytest.mark.parametrize("name", ["password", "api_key"])
def test_an_escaped_quote_does_not_hide_the_value(ws, name, before, after):  # M4
    secret = "Hunter2Gg7Zq"
    for text in ("%s=%s%s%s" % (name, before, secret, after), "%s%s%s:%s%s%s" % (before, name, before, before, secret, after)):
        out, count = redact.load_redactor(ws, environ={}).text(text)
        assert count == 1 and secret not in out and out.endswith(after), text


def test_a_plain_quoted_value_is_masked_as_before(ws):  # M4
    out, _ = redact.load_redactor(ws, environ={}).text('password="two words here"')
    assert "two words" not in out and out.endswith('"')


# --------------------------------------------------------------------------- K3: a JSON report is redacted value by value

SECRET = "Zq8LmW4pR9" + "xTv"   # built at runtime
CUTS = [   # strings whose serialised form the byte-level pass cuts through, so its output no longer parses
    'token = os.environ["API_TOKEN_VALUE"]', 'password: abcd\\"efgh', 'token=abc123XYZ987\\\\"q', 'my_token: "%s\\"' % SECRET,
]


def _byte_secrets(redactor, data):
    return [secret for _kind, secret in redactor._scan(data.decode("utf-8"))[2]]


def test_a_document_with_nothing_to_redact_is_kept_byte_for_byte(redactor):
    data = b'{"b": [1, 2.5, true, null],   "a": "plain text"}\n'
    assert redactor.json_document(data) == (data, 0)


@pytest.mark.parametrize("data", [b"<testsuite/>", b'{"a": 1', b'{"a": 1, "a": 2}', b"\xff", b'{"a": NaN}'])
def test_what_is_not_one_json_document_is_left_to_the_byte_level_pass(redactor, data):
    assert redactor.json_document(data) is None


@pytest.mark.parametrize("value", CUTS)
def test_a_secret_shaped_assignment_in_a_string_is_redacted_and_the_document_still_parses(redactor, value):
    data = json.dumps({"files": {"src/a.py": {"mutants": [{"id": "1", "replacement": value}]}}}).encode("utf-8")
    cut, _ = redactor.bytes_(data)
    with pytest.raises(ValueError):
        json.loads(cut)   # the case K3 fixes
    stored, count = redactor.json_document(data)
    doc = json.loads(stored)
    assert count >= 1 and "[REDACTED:" in doc["files"]["src/a.py"]["mutants"][0]["replacement"]
    for secret in _byte_secrets(redactor, data):   # nothing the byte-level pass holds back reaches the stored copy
        assert secret.rstrip("\\") not in json.dumps(doc, ensure_ascii=False)


def test_the_value_of_a_secret_named_key_is_redacted_as_the_byte_level_pass_does(redactor):
    data = json.dumps({"password": "hunter22", "api_key": "x" + SECRET, "token_count": 12345678}).encode("utf-8")
    stored, count = redactor.json_document(data)
    doc = json.loads(stored)
    assert count == 3 and "hunter22" not in stored.decode() and SECRET not in stored.decode() and "12345678" not in stored.decode()
    assert doc["password"].startswith("[REDACTED:password_assignment:") and doc["token_count"].startswith("[REDACTED:secret_assignment:")


def test_a_secret_in_a_key_is_redacted_too(redactor):
    data = json.dumps({"src/%s/a.js" % ("AKIA" + "ABCDEFGHIJKLMNOP"): {"mutants": []}}).encode("utf-8")
    stored, count = redactor.json_document(data)
    assert count == 1 and b"AKIA" not in stored and list(json.loads(stored))[0].startswith("src/[REDACTED:aws_access_key:")


def test_a_private_key_in_a_string_is_redacted_whole(redactor):
    pem = "-----BEGIN RSA PRIVATE KEY-----\nMIIEbody" + "Q" * 20 + "\n-----END RSA PRIVATE KEY-----"
    stored, count = redactor.json_document(json.dumps({"snippet": {"text": pem}}).encode("utf-8"))
    assert count == 1 and "MIIEbody" not in stored.decode() and json.loads(stored)["snippet"]["text"].startswith("[REDACTED:private_key:")


def test_an_environment_value_is_redacted_from_keys_and_strings():
    value = "env-only-" + "v4lue-42"
    redactor = redact.Redactor(b"k" * 32, redact.load_patterns(), {"QA_X_TOKEN": value})
    stored, count = redactor.json_document(json.dumps({value: ["a %s b" % value]}).encode("utf-8"))
    assert count == 2 and value not in stored.decode() and json.loads(stored)


def _deepest_parsable():
    """The deepest nesting, past the recursion limit, that ``json.loads`` still accepts; ``None`` when it accepts none."""
    best = None
    for depth in range(sys.getrecursionlimit() // 2, sys.getrecursionlimit() * 4, 50):
        data = ("[" * depth + '"x"' + "]" * depth).encode("utf-8")
        try:
            json.loads(data)
        except RecursionError:
            break
        best = data
    return best


def test_a_document_nested_past_the_recursion_limit_is_left_to_the_byte_level_pass(redactor):
    data = _deepest_parsable()
    if data is None or data.count(b"[") < sys.getrecursionlimit() - 300:
        pytest.skip("this interpreter's JSON parser rejects a document nested near the recursion limit")
    assert redactor.json_document(data) is None   # no RecursionError escapes


def test_a_recursion_error_while_walking_the_document_gives_none(redactor, monkeypatch):
    def boom(*_args, **_kwargs):
        raise RecursionError("too deep")
    monkeypatch.setattr(redact.Redactor, "_tree", boom)
    assert redactor.json_document(json.dumps({"password": "hunter22"}).encode("utf-8")) is None


def test_a_deeply_nested_text_holding_a_secret_is_still_redacted_as_bytes(redactor):
    data = b"[" * 2000 + b'"password: hunter2xx"' + b"]" * 2000
    out, n = redactor.bytes_(data)
    assert n >= 1 and b"hunter2xx" not in out


def test_a_form_of_only_punctuation_does_not_touch_the_spaces_of_the_report(redactor):
    assert redact._forms(" ") == [] and redact._forms("}, {") == [] and redact._forms(", ") == []
    data = json.dumps({"by_file": {"src/a b.py": {"Killed": 1}}, "text": "see a b"}).encode("utf-8")
    # a byte-level match made only of structural characters and a space
    found = [("secret_assignment", "}, {")]
    assert redact._literal_forms(found) == []
    stored, count = redactor.json_document(data)
    assert (stored, count) == (data, 0)


def test_a_secret_is_still_redacted_beside_a_name_with_spaces(redactor):
    data = json.dumps({"src/a b.py": {"replacement": "token = os.environ[\"API_TOKEN_VALUE\"]"}, "note": "a b"}).encode("utf-8")
    stored, count = redactor.json_document(data)
    doc = json.loads(stored)
    assert count >= 1 and "src/a b.py" in doc and doc["note"] == "a b" and "[REDACTED:" in doc["src/a b.py"]["replacement"]


# --------------------------------------------------------------------------- milestone 6b (Task 8)

@pytest.mark.parametrize("codec, head", [("utf-16-le", b"\xff\xfe"), ("utf-16-be", b"\xfe\xff"), ("utf-16-le", b""),
                                         ("utf-16-be", b""), ("utf-32-le", b"\xff\xfe\x00\x00"), ("utf-32-be", b"")])
def test_redaction_masks_secrets_in_stored_text_of_other_encodings(redactor, codec, head):
    """FND-051: stored report and stream text in an ASCII-incompatible encoding the parsers accept (the UTF-16 and UTF-32
    family, with or without a byte-order mark) is redacted in that encoding and keeps it."""
    text = '<?xml version="1.0"?><testsuite><testcase name="t"><system-out>token %s</system-out></testcase></testsuite>' % GH
    data = head + text.encode(codec)
    out, n = redactor.bytes_(data)
    assert n == 1 and GH.encode(codec) not in out and out.startswith(head)
    shown = out[len(head):].decode(codec)
    assert GH not in shown and re.search(r"\[REDACTED:github_token:[0-9a-f]{8}\]", shown) and shown.startswith("<?xml")
    assert redactor.bytes_(data + b"\x00")[1] == 1  # a stray last byte, as a cut leaves, does not stop it
    plain = ("plain " + GH).encode("utf-8")
    assert redactor.bytes_(plain)[1] == 1 and redactor.bytes_(b"\xff\xfe" + b"x" * 64) == (b"\xff\xfe" + b"x" * 64, 0)


# --------------------------------------------------------------------------- milestone 6b (Task 8, fix round 1)

WIDE = ("utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be")


@pytest.mark.parametrize("codec", WIDE)
def test_a_wide_opening_does_not_unmask_later_single_byte_text(ws, codec):
    """Fix round 1, I3. Rule: detecting a wide encoding never loses the masking the UTF-8 path gives (redact.py,
    ``Redactor.bytes_``). Input class: stored text whose opening is wide-encoded and whose later text is single-byte,
    holding one of the run's environment secrets; the stored bytes hold that secret in no encoding."""
    secret = "s3cret-value-for-the-run-0123456789"
    redactor = redact.load_redactor(ws, {"SERVICE_API_TOKEN": secret})
    data = "<?xml version='1.0'?><log>".encode(codec) + ("\nlater line token=%s end\n" % secret).encode("ascii")
    out, n = redactor.bytes_(data)
    assert n >= 1
    for form in ("utf-8",) + WIDE:
        assert secret.encode(form) not in out, form
    assert out.startswith("<?xml version='1.0'?><log>".encode(codec))     # the wide opening is kept as it was


# --------------------------------------------------------------------------- milestone 6b (Task 13): a report's own counts

CORPUS = Path(__file__).resolve().parents[1] / "corpus"
COUNT = 48213   # what the reports below count; it is in no other field unless a case puts it there


def k6_document(count=COUNT, **over):
    """A k6 summary whose run passed ``count`` checks; ``over`` adds or replaces top-level fields."""
    check = {"name": "status is 200", "passes": count, "fails": 0}
    return dict({"metrics": {"checks": {"type": "rate", "values": {"rate": 1, "passes": count, "fails": 0}},
                             "http_reqs": {"type": "counter", "values": {"count": count, "rate": 30.5}}},
                 "root_group": {"checks": [check], "groups": [{"groups": [], "checks": [check]}]}}, **over)


def ctrf_document(count=COUNT, **over):
    return {"results": dict({"summary": {"tests": count, "passed": count, "failed": 0}, "tests": []}, **over)}


def stored(redactor, fmt, doc, **layout):
    return execution.redacted_report(redactor, fmt, json.dumps(doc, **layout).encode("utf-8"))


@pytest.mark.parametrize("separators", [None, (",", ":")], ids=["spaced", "compact"])
@pytest.mark.parametrize("kind", list(KIND_CASES))
@pytest.mark.parametrize("fmt, build", [("k6", k6_document), ("ctrf", ctrf_document)], ids=["k6", "ctrf"])
def test_every_kind_is_still_redacted_beside_a_kept_count(redactor, fmt, build, kind, separators):
    """Both ways: the count is kept, and every secret the corpus of kinds holds is masked as it is in a report without one."""
    text, secret = KIND_CASES[kind]
    places = {"setup_data": {"note": text, "list": [text], text: 1}}
    data, count = stored(redactor, fmt, build(**places), separators=separators)
    without, fewer = stored(redactor, fmt, build(count=5, **places), separators=separators)
    assert count == fewer and count >= 3 and secret not in data.decode("utf-8") and json.dumps(secret)[1:-1] not in data.decode("utf-8")
    assert json.loads(data, parse_int=lambda digits: 5 if int(digits) == COUNT else int(digits)) == json.loads(without)


ELSEWHERE = {   # a value the rule masks today that only resembles a count: another place, another type, another name
    "a_secret_key_beside_the_count": ({"setup_data": {"password": 739145}}, "739145"),
    "the_same_name_in_user_data": ({"setup_data": {"passes": 739145}}, "739145"),
    "the_same_name_in_the_options": ({"options": {"passed": 739145, "passes": 739145}}, "739145"),
    "a_value_equal_to_the_count": ({"setup_data": {"password": COUNT}}, str(COUNT)),
    "a_text_equal_to_the_count": ({"setup_data": {"password": str(COUNT)}}, str(COUNT)),
    "a_text_in_a_check": ({"root_group": {"checks": [{"name": "n", "passes": "739145"}], "groups": []}}, "739145"),
    "a_text_in_a_rate": ({"metrics": {"checks": {"type": "rate", "values": {"passes": "739145"}}}}, "739145"),
    "a_text_in_a_summary": ({"summary": {"passed": "739145"}}, "739145"),
    "a_list_in_a_summary": ({"summary": {"passed": [739145]}}, "739145"),
    "another_type_of_metric": ({"metrics": {"m": {"type": "trend", "values": {"passes": 739145}}}}, "739145"),
    "a_longer_name": ({"metrics": {"m": {"type": "rate", "values": {"passes_pin": 739145}}}}, "739145"),
}


@pytest.mark.parametrize("separators", [None, (",", ":")], ids=["spaced", "compact"])
@pytest.mark.parametrize("fmt, build", [("k6", k6_document), ("ctrf", ctrf_document)], ids=["k6", "ctrf"])
@pytest.mark.parametrize("case", list(ELSEWHERE))
def test_a_value_that_only_resembles_a_count_is_still_redacted(redactor, fmt, build, case, separators):
    over, secret = ELSEWHERE[case]
    data, count = stored(redactor, fmt, build(**over), separators=separators)
    assert count >= 1 and secret not in data.decode("utf-8")


@pytest.mark.parametrize("fmt, build", [("k6", k6_document), ("ctrf", ctrf_document)], ids=["k6", "ctrf"])
def test_an_environment_value_equal_to_a_count_is_still_redacted(fmt, build):
    """The run's own secret wins over the count: a report whose count is that value is masked as before."""
    secret = "7391" + "4582"
    redactor = redact.Redactor(b"k" * 32, redact.load_patterns(), {"QA_X_TOKEN": secret})
    data, count = stored(redactor, fmt, build(count=int(secret)))
    assert count >= 1 and secret not in data.decode("utf-8")


@pytest.mark.parametrize("separators", [None, (",", ":")], ids=["spaced", "compact"])
@pytest.mark.parametrize("fmt, build", [("k6", k6_document), ("ctrf", ctrf_document)], ids=["k6", "ctrf"])
@pytest.mark.parametrize("value, kept", [(0, True), (COUNT, True), (10 ** 15 - 1, True), (10 ** 15, False), (10 ** 29, False), (-COUNT, False)],
                         ids=["zero", "count", "15_digits", "16_digits", "30_digits", "negative"])
def test_only_a_number_that_can_be_a_count_is_kept(redactor, fmt, build, value, kept, separators):
    """R54: a count is not negative and has at most 15 digits, as ``ingest.count`` reads one. Any other integer at the same
    place is stored as the shared rule alone stores it."""
    data = json.dumps(build(count=value), separators=separators).encode("utf-8")
    ruled = redactor.json_document(data)
    out = execution.redacted_report(redactor, fmt, data)
    assert out == ((data, 0) if kept else ruled)
    assert kept or (ruled[1] >= 1 and str(value) not in out[0].decode("utf-8"))


REFUSED = {   # a document that holds a count where the format writes one, and that the format's reader refuses
    "ctrf_without_tests": ("ctrf", {"results": {"summary": {"tests": COUNT, "passed": COUNT}}}),
    "ctrf_with_a_test_that_is_no_object": ("ctrf", ctrf_document(tests=["one"])),
    "k6_without_metrics": ("k6", {"root_group": k6_document()["root_group"]}),
    "k6_with_a_metric_of_no_known_type": ("k6", k6_document(metrics=dict(k6_document()["metrics"], other={"type": "x", "values": {}}))),
    "k6_with_an_unreadable_threshold": ("k6", k6_document(metrics={"checks": {
        "type": "rate", "values": {"passes": COUNT}, "thresholds": {"rate>0.9": {"ok": "yes"}}}})),
}


@pytest.mark.parametrize("separators", [None, (",", ":")], ids=["spaced", "compact"])
@pytest.mark.parametrize("case", list(REFUSED))
def test_a_document_its_reader_refuses_keeps_no_count(redactor, case, separators):
    """R54: such a file is no report of that format, so nothing in it is that format's count, and its stored copy is the shared
    rule's."""
    fmt, doc = REFUSED[case]
    data = json.dumps(doc, separators=separators).encode("utf-8")
    with pytest.raises(ingest.ReportInvalid):
        ingest.parse_bytes(fmt, data)
    out, count = execution.redacted_report(redactor, fmt, data)
    assert (out, count) == redactor.json_document(data) and count >= 1 and str(COUNT) not in out.decode("utf-8")


def test_a_count_is_kept_beside_a_number_that_is_none(redactor):
    doc = k6_document(metrics={"checks": {"type": "rate", "values": {"passes": 10 ** 15, "fails": 0}}})
    out, count = stored(redactor, "k6", doc)
    read = json.loads(out)
    assert count == 1 and read["root_group"] == doc["root_group"] and str(10 ** 15) not in out.decode("utf-8")


_PEAK = """
import json, resource, sys, tracemalloc
if sys.platform != "darwin":  # macOS refuses an address-space limit below what the process has mapped; the peak below still judges
    resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))
sys.path.insert(0, sys.argv[1])
from qa import execution, redact
text = {"plain": "x" * 2, "quotes": '"' * 2, "backslashes": chr(92) * 2, "lines": "x" + chr(10)}[sys.argv[2]] * (1 << 19)
doc = {"results": {"tests": [{"name": "n", "status": "passed", "message": text}], "summary": {"tests": 48213, "passed": 48213}}}
data = json.dumps(doc).encode("utf-8")
redactor = redact.Redactor(b"k" * 32, redact.load_patterns(), {})
del doc, text
tracemalloc.start()
kept = execution.redacted_report(redactor, "ctrf", data) == (data, 0)
print(json.dumps([kept, len(data), tracemalloc.get_traced_memory()[1]]))
"""


@pytest.mark.parametrize("text", ["plain", "quotes", "backslashes", "lines"])
def test_a_long_string_beside_a_count_costs_memory_in_proportion(text):
    """Input class: a report with a count and one long string, plain or made of escapes. What the project writes there must not
    decide how much memory the kernel takes. In a process of its own, with a memory limit except on macOS; the string has 1 MiB characters."""
    done = subprocess.run([sys.executable, "-I", "-c", _PEAK, str(Path(redact.__file__).resolve().parents[1]), text],
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-600:]
    kept, size, peak = json.loads(done.stdout)
    assert kept and peak < 24 * size, (size, peak)


def test_a_count_is_kept_only_in_the_format_that_defines_it(redactor):
    """Another format's report, and text that is not one JSON document, are redacted by the shared rule as before."""
    for fmt in sorted(ingest.FORMAT_KINDS):
        assert (stored(redactor, fmt, k6_document())[1] == 0) is (fmt == "k6"), fmt
        assert (stored(redactor, fmt, ctrf_document())[1] == 0) is (fmt == "ctrf"), fmt
    cut = json.dumps(k6_document()).encode("utf-8")[:-1]
    out, count = execution.redacted_report(redactor, "k6", cut)
    assert (out, count) == redactor.bytes_(cut) and count == 3
    assert redactor.text("passes: %d" % COUNT)[1] == 1   # a stream, or any other text


@pytest.mark.parametrize("path", sorted(p for p in CORPUS.rglob("*") if p.suffix in (".json", ".sarif", ".xml", ".info")
                                        and p.parent.name in ingest.FORMAT_KINDS), ids=lambda p: p.name)
def test_a_real_report_is_stored_as_the_shared_rule_stores_it(redactor, path):
    """The corpus of real reports: none states a count long enough to matter, so keeping counts changes none of them."""
    data = path.read_bytes()
    shared = redactor.json_document(data) if path.suffix in (".json", ".sarif") else None
    assert execution.redacted_report(redactor, path.parent.name, data) == (shared or redactor.bytes_(data))


# --------------------------------------------------------------------------- milestone 6c (Task 4): output that mixes encodings

STAND_IN = "stand" + "-in-7Qk2"   # built at runtime
HAIR_SPACE = "\u200a"   # in UTF-16 its two bytes are a line break and a space, so both readings of the bytes end a value there
KEPT = "[REDACTED:github" + "_token:0123abcd]"   # a marker the input already holds; 32 bytes


@pytest.mark.parametrize("codec", ["utf-16-le", "utf-16-be"])
def test_one_view_never_hides_a_value_from_the_other(redactor, codec):
    """Rule: each reading of the bytes looks at the original, and what either finds is masked (redact.py, ``Redactor.bytes_``).
    Input class: a wide opening followed by single-byte text, with a value in each reading."""
    opening, between = "first line, password=".encode(codec), b"later text password:"
    gap = HAIR_SPACE.encode(codec)
    out, n = redactor.bytes_(opening + between + gap + STAND_IN.encode("ascii") + b"\nend\n")
    wide = redactor.mask("password_assignment", between.decode(codec)).encode(codec)
    narrow = redactor.mask("password_assignment", STAND_IN).encode("ascii")
    assert STAND_IN.encode("ascii") not in out
    assert (out, n) == (opening + wide + gap + narrow + b"\nend\n", 2)


@pytest.mark.parametrize("codec", WIDE)
def test_text_replaced_after_a_mask_is_counted(redactor, codec):
    """Rule: the stored text loses the masked ranges, which the count counts, and nothing else. Text outside them is kept byte
    for byte, also when the wide reading does not decode exactly."""
    later = b"later line, caf\xc3\xa9 \x80\xff end\n"
    opening = "<log>\U0001f600 token %s \U0001f600</log>\n"
    out, n = redactor.bytes_((opening % GH).encode(codec) + later)
    assert (out, n) == ((opening % redactor.mask("github_token", GH)).encode(codec) + later, 1)


@pytest.mark.parametrize("codec", WIDE)
def test_the_same_secret_has_the_same_marker_in_both_encodings(redactor, codec):
    shown = redactor.mask("github_token", GH)
    out, n = redactor.bytes_(("token %s\n" % GH).encode(codec) + b"later %s end\n" % GH.encode("ascii"))
    assert (out, n) == (("token %s\n" % shown).encode(codec) + b"later %s end\n" % shown.encode("ascii"), 2)


@pytest.mark.parametrize("codec", ["utf-16-le", "utf-16-be"])
def test_overlapping_ranges_get_the_marker_of_the_one_that_starts_first(redactor, codec):
    """The marker rule: its kind, digest and encoding are those of the match that starts first, whose text the marker follows;
    at the same start, those of the wide one. One marker and one count for the merged range."""
    gap = HAIR_SPACE.encode(codec)
    # the wide match starts first and holds the narrow one
    opening, run_on = "first line, password=".encode(codec), b"a password=" + STAND_IN.encode("ascii")
    assert len(run_on) % 2 == 0
    out = redactor.bytes_(opening + run_on + gap + b"end\n")
    assert out == (opening + redactor.mask("password_assignment", run_on.decode(codec)).encode(codec) + gap + b"end\n", 1)
    # the narrow match starts first and holds the wide one; it runs up to the line break's own byte
    head = "<log>\n".encode(codec) + b"no password="
    data = head + ("x:password=%s\n" % STAND_IN).encode(codec)
    end = data.rindex(b"\n")
    secret = data[len(head):end].decode("ascii")
    assert redactor.bytes_(data) == (head + redactor.mask("password_assignment", secret).encode("ascii") + data[end:], 1)
    # both start at the same byte
    data = head + (GH + "\n").encode(codec)
    assert redactor.bytes_(data) == (head + redactor.mask("github_token", GH).encode(codec) + data[data.rindex(b"\n"):], 1)


@pytest.mark.parametrize("codec", ["utf-16-le", "utf-16-be"])
def test_a_match_over_half_a_surrogate_pair_is_masked(redactor, codec):
    """Input class: a wide match that runs on into bytes which read as half a surrogate pair. It is masked like any other."""
    opening = "first line, password=".encode(codec)
    out, n = redactor.bytes_(opening + b"abcd" + "\ud800".encode(codec, "surrogatepass") + b"efgh" + (HAIR_SPACE + "end\n").encode(codec))
    assert n == 1 and out.startswith(opening + "[REDACTED:password_assignment:".encode(codec))
    assert out.endswith(("]" + HAIR_SPACE + "end\n").encode(codec)) and b"abcd" not in out and b"efgh" not in out


@pytest.mark.parametrize("half", ["\ud800", "\udbff", "\udfff"])
def test_a_secret_with_half_a_surrogate_pair_is_masked_in_any_text(redactor, half):
    """Rule: ``marker`` takes every secret a rule can find. Input class: text, or an escaped JSON string, with half a pair in it."""
    out, n = redactor.text("password=abcd%s end" % half)
    assert n == 1 and re.fullmatch(r"password=\[REDACTED:password_assignment:[0-9a-f]{8}\] end", out)
    stored, count = redactor.json_document(json.dumps({"note": "password=abcd%s end" % half, "other": half}).encode("ascii"))
    assert count == 1 and json.loads(stored) == {"note": out, "other": half}


@pytest.mark.parametrize("codec, wide_first", [("utf-16-be", True), ("utf-32-be", True), ("utf-16-le", False), ("utf-32-le", False)])
def test_a_value_that_touches_a_wide_mask_is_found(redactor, codec, wide_first):
    """Input class: a single-byte value of a rule with a boundary condition, directly beside a value masked in the wide reading."""
    kind = "github_token" if wide_first else "aws_access_key"
    secret = GH if wide_first else KIND_CASES[kind][1]
    head, shown = "<log>\n".encode(codec), redactor.mask(kind, secret)
    encodings = (codec, "ascii") if wide_first else ("ascii", codec)
    data, expected = (head + b"".join(text.encode(encoding) for encoding in encodings) for text in (secret, shown))
    assert redactor.bytes_(data + b"\n") == (expected + b"\n", 2)


def test_a_value_beside_a_wide_mask_in_one_assignment_is_found():
    """Input class: a single-byte lead-in of the rule with an entropy threshold, then wide text that holds a masked value. The
    match in the text with that mask counts, and becomes one marker with the digest of the original text."""
    codec, own = "utf-16-be", "run-own-" + "value-93"
    redactor = redact.Redactor(b"k" * 32, redact.load_patterns(), {"A_TOKEN": own})
    head = "<log>\n".encode(codec) + b"token:"
    secret = (STAND_IN + own).encode(codec) + b"\0"   # up to the line break itself, the second byte of the wide one
    assert redactor.text((b"token:" + secret).decode("ascii"))[1] == 0   # the original match is below the threshold
    shown = redactor.mask("secret_assignment", secret.decode("ascii")).encode("ascii")
    assert redactor.bytes_(head + secret + b"\n") == (head + shown + b"\n", 1)


@pytest.mark.parametrize("codec", ["utf-16-le", "utf-16-be"])
def test_ranges_that_only_partly_overlap_are_masked_whole(codec):
    """A run's own value that starts inside the other reading's match and ends after it leaves nothing of itself."""
    value = "abc" + HAIR_SPACE.encode(codec).decode("ascii") + "defgh"
    redactor = redact.Redactor(b"k" * 32, redact.load_patterns(), {"A_TOKEN": value})
    opening = "first line, password=".encode(codec)
    out, n = redactor.bytes_(opening + b"later" + value.encode("ascii") + b" end\n")
    assert (out, n) == (opening + redactor.mask("password_assignment", b"laterabc".decode(codec)).encode(codec) + b" end\n", 1)


def test_a_marker_has_the_digest_of_its_whole_match_when_the_range_grows_or_is_cut():
    """The digest is that of the match as it was read, not of the merged range, nor of the piece beside a marker of the input."""
    codec, own = "utf-16-le", "key of-" + "the-run"
    redactor = redact.Redactor(b"k" * 32, redact.load_patterns(), {"A_TOKEN": own})
    head = "<log>\n".encode(codec) + b"no password="
    shown = redactor.mask("password_assignment", "xkey".encode(codec).decode("ascii")).encode("ascii")   # up to the space
    assert redactor.bytes_(head + ("x" + own + "\n").encode(codec)) == (head + shown + "\n".encode(codec), 1)
    before, kept, after = "abcd".encode(codec), KEPT.encode(codec), "efgh".encode(codec)
    shown = redactor.mask("password_assignment", (before + kept + after).decode("ascii")).encode("ascii")
    assert redactor.bytes_(head + before + kept + after + b"\n") == (head + shown + kept + shown + b"\n", 2)


def test_ranges_that_only_touch_keep_a_marker_each():
    redactor = redact.Redactor(b"k" * 32, [], {"A_TOKEN": "first-value", "B_TOKEN": "other-value"})
    first, other = (redactor.mask("env_value", value) for value in ("first-value", "other-value"))
    data = "x first-value".encode("utf-16-le") + b"other-value"
    assert redactor.bytes_(data) == ("x ".encode("utf-16-le") + first.encode("utf-16-le") + other.encode("ascii"), 2)


@pytest.mark.parametrize("codec", WIDE)
def test_a_marker_in_the_input_is_kept_in_either_reading(redactor, codec):
    """Rule: a marker the input holds stays as it is, whichever reading shows it; what a match takes around it is masked."""
    wide = "<log>\n".encode(codec) + b"no password=" + (KEPT + "\n").encode(codec)
    assert redactor.bytes_(wide) == (wide, 0)
    if codec.startswith("utf-16"):
        opening, gap = "first line, password=".encode(codec), HAIR_SPACE.encode(codec) + b"end\n"
        narrow = opening + KEPT.encode("ascii") + gap
        assert redactor.bytes_(narrow) == (narrow, 0)
        out, n = redactor.bytes_(opening + b"abcdef" + KEPT.encode("ascii") + b"ghijkl" + gap)
        shown = redactor.mask("password_assignment", (b"abcdef" + KEPT.encode("ascii") + b"ghijkl").decode(codec)).encode(codec)
        assert (out, n) == (opening + shown + KEPT.encode("ascii") + shown + gap, 2)


def _markers(codec):
    """Matches a marker written as single bytes or in ``codec``."""
    pad = "\0" * (len("x".encode(codec)) - 1)
    unit = (lambda one: one + pad) if codec.endswith("le") else (lambda one: pad + one)
    wide = "%s(?:%s)+%s(?:%s){8}%s" % ("".join(map(unit, map(re.escape, "[REDACTED:"))), unit("[a-z_]"), unit(":"),
                                       unit("[0-9a-f]"), unit(re.escape("]")))
    return re.compile((r"\[REDACTED:[a-z_]+:[0-9a-f]{8}\]|" + wide).encode("ascii"))


def _found(redactor, data, codec):
    """The bytes of every secret that a reading of ``data`` finds: as UTF-8, in ``codec``, and as UTF-8 once the wide secrets are masked."""
    def narrow(b):
        return [secret.encode("utf-8", "surrogateescape") for _kind, secret in redactor._scan(b.decode("utf-8", "surrogateescape"))[2]]

    body = data[:len(data) - len(data) % len("x".encode(codec))]
    try:
        text = body.decode(codec, "surrogatepass")
    except UnicodeDecodeError:   # once masked, such text cannot be written back whole: the two readings of the original only
        return narrow(data) + [s.encode(codec, "surrogatepass") for _kind, s in redactor._scan(body.decode(codec, "replace"))[2]]
    masked, _count, wide = redactor._scan(text)
    return narrow(data) + [s.encode(codec, "surrogatepass") for _kind, s in wide] + narrow(
        masked.encode(codec, "surrogatepass") + data[len(body):])


@pytest.mark.parametrize("codec", WIDE)
def test_every_value_a_reading_finds_is_masked_and_every_other_byte_is_kept(codec):
    """Seeded mixtures of both kinds of text, values, markers and bytes that are neither. Every value is written once, so its
    bytes are in the stored text only if that one was kept: none is that a reading finds, in either encoding. What is stored
    around the markers is the input's own, in its order."""
    rng = random.Random(6)
    own = ["own-%02d-" % i + "value" for i in range(14)]
    redactor = redact.Redactor(b"k" * 32, redact.load_patterns(), {"A_%d_TOKEN" % i: value for i, value in enumerate(own)})
    plain = ["line one\n", "password=", "token:", "token: ", KEPT, " ", "\U0001f600 caf\xe9 ", HAIR_SPACE, "a", "\u4e2d\u6587"]
    makers = [lambda i: own[i], lambda i: GH[:-2] + "%02d" % i, lambda i: KIND_CASES["aws_access_key"][1][:-2] + "%02d" % i,
              lambda i: STAND_IN + "%02d" % i]
    markers, masked = _markers(codec), 0
    for _ in range(1500):
        data, values = "<log>\n".encode(codec), []
        for i in range(rng.randrange(1, 14)):
            text = rng.choice(makers)(i) if rng.random() < 0.5 else rng.choice(plain)
            form = text.encode(rng.choice([codec, "utf-8"])) if rng.random() < 0.9 else rng.choice([b"\xff", b"\x00\xd8", b"\x80\x81\x82"])
            values += [form] if text not in plain else []
            data += form
        out, n = redactor.bytes_(data)
        found = _found(redactor, data, codec)
        for value in values:
            if len(value) > 3 and any(value in secret for secret in found):
                masked += 1
                assert value not in out, (value, data, out)
        place = 0
        for piece in markers.split(out):
            at = data.find(piece, place)
            assert at >= 0, (data, out)
            place = at + len(piece)
        assert n >= len(markers.findall(out)) - len(markers.findall(data)) and (n == 0) is (out == data), (data, out)
    assert masked > 1500


@pytest.mark.parametrize("codec", WIDE)
def test_many_values_in_mixed_output_take_time_in_proportion(redactor, codec):
    """What the command prints must not decide how long the kernel works: 40,000 values, in both encodings, with characters
    of more than one unit between them."""
    line = "\U0001f600 password=%s\n" % STAND_IN
    data = "<log>\n".encode(codec) + line.encode(codec) * 20000 + line.encode("utf-8") * 20000
    out, n = finishes(lambda: redactor.bytes_(data), 60)
    assert n == 40000 and STAND_IN.encode("ascii") not in out and STAND_IN.encode(codec) not in out
