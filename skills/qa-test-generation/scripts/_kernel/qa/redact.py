from __future__ import annotations

import fnmatch
import hashlib
import hmac
import json
import math
import os
import re
from bisect import bisect_left, bisect_right
from collections import Counter, namedtuple
from operator import itemgetter
from typing import Any, Callable, Dict, FrozenSet, Iterable, Iterator, List, Mapping, Optional, Tuple

from . import resource_dir, schema, vocab
from .canonical import loads
from .errors import QaError
from .workspace import Workspace, read_config, read_limited

# QaError codes raised here: redaction_policy_invalid, redaction_key_invalid, plus
# invalid_json / schema_invalid from reading and validating the policy and config.

RedactionPattern = namedtuple("RedactionPattern", "kind regex group min_len min_entropy")

ENV_NAME_GLOBS = ("*_TOKEN", "*_SECRET", "*_KEY", "*PASSWORD*")
MIN_ENV_VALUE_LEN = 8
KEY_BYTES = 32
_MAX_KEY_READ = 4096  # past the key's size, so a wrong key still reports its length
_CLOSED_WORDS: Optional[FrozenSet[str]] = None

_MARKER_RE = re.compile(r"\[REDACTED:[a-z_]+:[0-9a-f]{8}\]")
_PATTERNS: Optional[List[RedactionPattern]] = None
_COMPILED: Dict[str, "re.Pattern[str]"] = {}

# A text is a list of (chunk, mask), its chunks as they were: joined, they are the text. ``mask`` is None for what may still
# be scanned, ``_KEPT`` for a marker the text already held (or a span the caller keeps), or the kind of a secret to mask.
_Parts = List[Tuple[str, Optional[str]]]
_KEPT = ""
# What one reading of some bytes masks: (start, rank of the reading, end, kind, secret), where start and end count bytes. The
# secret of the UTF-8 reading, rank 1, is None while it is what the bytes hold in that range: output can have very many of them.
_Mask = Tuple[int, int, int, str, Optional[str]]
# Where a report format writes its own counts: given the parsed document, the path of each (keys and list indexes).
CountPaths = Callable[[Any], Iterable[Tuple]]
_COUNT_KIND = "password_assignment"  # the one rule that the names of these counts can meet ("passes", "passed")


def shannon_entropy(s: str) -> float:
    """Bits per character."""
    if not s:
        return 0.0
    n = len(s)
    return -sum(c / n * math.log2(c / n) for c in Counter(s).values())


_WIDE_MARKS = ((b"\xff\xfe\x00\x00", "utf-32-le"), (b"\x00\x00\xfe\xff", "utf-32-be"), (b"\xff\xfe", "utf-16-le"),
               (b"\xfe\xff", "utf-16-be"))


def _zero_pattern(b: bytes) -> Optional[str]:
    """The wide codec whose first ASCII character puts its zero bytes where ``b``'s first four bytes have them, as the XML
    and JSON readers detect an encoding with no byte-order mark."""
    zeros = tuple(byte == 0 for byte in b[:4]) if len(b) >= 4 else ()
    return {(True, True, True, False): "utf-32-be", (False, True, True, True): "utf-32-le",
            (True, False, True, False): "utf-16-be", (False, True, False, True): "utf-16-le"}.get(zeros)


def _wide_codec(b: bytes) -> Optional[str]:
    """The UTF-16 or UTF-32 codec ``b`` is written in, or None. A byte-order mark counts only when the text after it has
    the zero bytes of that encoding (bytes that merely start like a mark stay UTF-8, kept as they were)."""
    for mark, codec in _WIDE_MARKS:
        if b.startswith(mark):
            body = b[len(mark):]
            sample = body[:256]
            return codec if _zero_pattern(body) == codec or (sample and sample.count(0) * 8 >= len(sample)) else None
    return _zero_pattern(b)


def marker(kind: str, secret: str, key: bytes) -> str:
    try:
        data = secret.encode("utf-8", "surrogateescape")
    except UnicodeEncodeError:  # half a surrogate pair, which stands for no byte: every half as its three bytes instead
        data = secret.encode("utf-8", "surrogatepass")
    digest = hmac.new(key, data, hashlib.sha256).hexdigest()
    return "[REDACTED:%s:%s]" % (kind, digest[:8])


def has_marker(text: str) -> bool:
    """Whether ``text`` holds a marker ``marker`` writes: the stored text is then not the text that was there."""
    return _MARKER_RE.search(text) is not None


def load_patterns() -> List[RedactionPattern]:
    """Patterns of ``redaction.json`` in file order; validated and compiled once."""
    global _PATTERNS
    if _PATTERNS is not None:
        return _PATTERNS
    doc = loads((resource_dir("policies") / "redaction.json").read_bytes())
    schema.validate(doc, "redaction-policy.schema.json")
    patterns = []
    compiled = {}
    for item in doc["patterns"]:
        p = RedactionPattern(item["kind"], item["regex"], item["group"],
                             item["min_len"], item["min_entropy"])
        try:
            rx = re.compile(p.regex)
        except re.error as exc:
            raise QaError("redaction_policy_invalid", "pattern does not compile",
                          kind=p.kind, error=str(exc))
        if p.group > rx.groups:
            raise QaError("redaction_policy_invalid", "pattern group out of range",
                          kind=p.kind, group=p.group, groups=rx.groups)
        compiled[p.regex] = rx
        patterns.append(p)
    _COMPILED.update(compiled)
    _PATTERNS = patterns
    return patterns


def _compile(regex: str) -> "re.Pattern[str]":
    rx = _COMPILED.get(regex)
    if rx is None:
        rx = _COMPILED[regex] = re.compile(regex)
    return rx


class Redactor:
    def __init__(self, key: bytes, patterns: List[RedactionPattern], env_values: Dict[str, str]) -> None:
        self._key = key
        self._patterns = list(patterns)
        # Longest first, so a value that contains another is replaced whole.
        self._env = sorted({v for v in env_values.values() if v}, key=lambda v: (-len(v), v))

    def mask(self, kind: str, secret: str) -> str:
        """The marker for a value the caller knows is secret, whatever it looks like."""
        return marker(kind, secret, self._key)

    def text(self, s: str) -> Tuple[str, int]:
        out, count, _found = self._scan(s)
        return out, count

    def _scan(self, s: str, literals: List[Tuple[str, str]] = (),
              skip: List[Tuple[int, int]] = ()) -> Tuple[str, int, List[Tuple[str, str]]]:
        """``s`` redacted, the number of replacements, and each ``(kind, secret)`` replaced, in order.

        ``literals`` are further ``(kind, value)`` pairs replaced wherever they are still in the clear, after the patterns.
        ``skip`` are spans of ``s`` outside any marker that are kept as they are and never scanned."""
        parts, found = self._parts(s, literals, skip)
        return "".join(marker(mask, chunk, self._key) if mask else chunk for chunk, mask in parts), len(found), found

    def _parts(self, s: str, literals: List[Tuple[str, str]] = (),
               skip: List[Tuple[int, int]] = ()) -> Tuple[_Parts, List[Tuple[str, str]]]:
        """What ``_scan`` replaces, before it is replaced: the parts of ``s``, and each ``(kind, secret)`` in the order found."""
        parts: _Parts = []
        last = 0
        for start, end in sorted([m.span() for m in _MARKER_RE.finditer(s)] + list(skip)):
            if start > last:
                parts.append((s[last:start], None))
            parts.append((s[start:end], _KEPT))
            last = end
        if last < len(s):
            parts.append((s[last:], None))
        found: List[Tuple[str, str]] = []
        for value in self._env:
            parts = self._replace_literal(parts, value, "env_value", found)
        for p in self._patterns:
            parts = self._replace_pattern(parts, p, found)
        for kind, value in literals:
            parts = self._replace_literal(parts, value, kind, found)
        return parts, found

    def bytes_(self, b: bytes) -> Tuple[bytes, int]:
        """``b`` redacted, and the number of ranges replaced. Read as UTF-8 (bytes it cannot decode kept as they were) and,
        when its first bytes say so, also in one of the wide encodings the report parsers accept (FND-051).

        Both readings look at ``b`` itself, so neither hides a value from the other. The UTF-8 reading is then repeated with the
        wide masks written, because a rule can find a value only once the wide one beside it is gone. All that is found is
        masked: ranges that overlap are merged, and each merged range becomes one marker, with the kind, the digest and the
        encoding of the match that starts first, because it follows the text that match was read in; at the same start, those of
        the wide one. A marker that ``b`` already holds, in either reading, is kept, and splits a match that runs across it into
        ranges of their own.

        The count is of ranges, not of bytes or of values. A match can run on over later text, up to the next delimiter its
        reading can see, and that text goes with it as part of the one range. Every byte outside the ranges is kept as it was,
        also where the wide reading does not decode."""
        codec = _wide_codec(b)
        if codec is None:
            return self._narrow(b)
        masks, kept = self._read(b[:len(b) - len(b) % (4 if codec.startswith("utf-32") else 2)], codec, 0)
        narrow, more = self._read(b, "utf-8", 1)
        kept += more
        if masks:
            narrow += self._read_again(b, masks, narrow, codec)
        out, places = self._write(b, _merged(b, _outside(b, masks + narrow, kept)), codec)
        return out, len(places)

    def _read(self, b: bytes, codec: str, rank: int) -> Tuple[List[_Mask], List[Tuple[int, int]]]:
        """What the reading of ``b`` in ``codec`` finds, and where it shows a marker, both in order."""
        errors = "surrogateescape" if codec == "utf-8" else "surrogatepass"
        try:
            text = b.decode(codec, errors)
        except UnicodeDecodeError:  # not all text in that encoding: each unit it cannot read is one U+FFFD, a unit wide too
            text = b.decode(codec, "replace")
        masks: List[_Mask] = []
        kept: List[Tuple[int, int]] = []
        end = 0
        for chunk, mask in self._parts(text)[0]:
            start, end = end, end + len(chunk.encode(codec, errors))  # each chunk once, so in proportion to ``b``
            if mask:
                masks.append((start, rank, end, mask, None if rank else chunk))
            elif mask is not None:
                kept.append((start, end))
        return masks, kept

    def _read_again(self, b: bytes, wide: List[_Mask], narrow: List[_Mask], codec: str) -> List[_Mask]:
        """What the UTF-8 reading finds once the ``wide`` masks are written, as ranges of ``b``, without those in ``narrow``. A
        place inside a written marker stands for the whole range that marker replaced."""
        once, places = self._write(b, wide, codec)
        starts = [start for start, _end in places]
        out: List[_Mask] = []
        for start, rank, end, kind, secret in self._read(once, "utf-8", 1)[0]:
            i, j = bisect_right(starts, start) - 1, bisect_left(starts, end) - 1  # the last marker that starts before each
            if i >= 0:
                start = wide[i][0] if start < places[i][1] else wide[i][2] + start - places[i][1]
            if j >= 0:
                end = wide[j][2] + max(end - places[j][1], 0)
            mask = (start, rank, end, kind, secret)
            same = bisect_left(narrow, mask)
            if same == len(narrow) or narrow[same] != mask:
                out.append(mask)
        return out

    def _write(self, b: bytes, masks: List[_Mask], codec: str) -> Tuple[bytes, List[Tuple[int, int]]]:
        """``b`` with a marker for each of ``masks``, which are in order and apart, and where each marker is in the result."""
        out: List[bytes] = []
        places: List[Tuple[int, int]] = []
        last = size = 0
        for start, rank, end, kind, secret in masks:
            shown = marker(kind, _secret(b, start, end, secret), self._key).encode("utf-8" if rank else codec)
            size += start - last
            places.append((size, size + len(shown)))
            size += len(shown)
            out += (b[last:start], shown)
            last = end
        out.append(b[last:])
        return b"".join(out), places

    def _narrow(self, b: bytes) -> Tuple[bytes, int]:
        out, n = self.text(b.decode("utf-8", "surrogateescape"))
        return out.encode("utf-8", "surrogateescape"), n

    def obj(self, o: Any) -> Tuple[Any, int]:
        if isinstance(o, str):
            return self.text(o)
        if isinstance(o, dict):
            total = 0
            result = {}
            for k, v in o.items():
                result[k], n = self.obj(v)
                total += n
            return result, total
        if isinstance(o, (list, tuple)):
            items = [self.obj(v) for v in o]
            return type(o)(i for i, _ in items), sum(n for _, n in items)
        return o, 0

    def _replace_literal(self, parts: _Parts, value: str, kind: str, found: List[Tuple[str, str]]) -> _Parts:
        out: _Parts = []
        for chunk, mask in parts:
            if mask is not None or value not in chunk:
                out.append((chunk, mask))
                continue
            pieces = chunk.split(value)
            for i, piece in enumerate(pieces):
                if i:
                    out.append((value, kind))
                    found.append((kind, value))
                if piece:
                    out.append((piece, None))
        return out

    def _replace_pattern(self, parts: _Parts, p: RedactionPattern, found: List[Tuple[str, str]]) -> _Parts:
        rx = _compile(p.regex)
        out: _Parts = []
        for chunk, mask in parts:
            if mask is not None:
                out.append((chunk, mask))
                continue
            last = 0
            for m in rx.finditer(chunk):
                secret = m.group(p.group)
                if secret is None or len(secret) < p.min_len:
                    continue
                if p.min_entropy is not None and shannon_entropy(secret) < p.min_entropy:
                    continue
                start, end = m.span(p.group)
                if start > last:
                    out.append((chunk[last:start], None))
                out.append((secret, p.kind))
                found.append((p.kind, secret))
                last = end
            if last < len(chunk):
                out.append((chunk[last:], None))
        return out

    def json_document(self, data: bytes, counts: Optional[CountPaths] = None) -> Optional[Tuple[bytes, int]]:
        """A JSON document redacted value by value and serialised again, with the number of replacements; ``None`` when
        ``data`` is not one JSON document, or when the result could not be shown to hold back all the byte-level pass
        holds back (the caller then redacts the bytes as before).

        The byte-level pass reads the serialised text, so a match can run through a closing quote and leave a document
        that no longer parses. Here every key and string is redacted as text, with the same patterns, and every value the
        byte-level pass finds in the serialised text is also replaced wherever it occurs: in a key, in a string, or as the
        text of a number, ``true``, ``false`` or ``null`` (which becomes the marker string). A document with nothing to
        redact is returned byte for byte.

        ``counts`` names the integers the report's own format defines as counts. The shared rule can take one for a password,
        because of its name; such a match alone is dropped (``_without_counts``), and every other one stands."""
        try:
            return self._json_document(data, counts)
        except RecursionError:  # nested past the interpreter's budget: the caller takes the byte-level route
            return None

    def _json_document(self, data: bytes, counts: Optional[CountPaths]) -> Optional[Tuple[bytes, int]]:
        try:
            doc = loads(data)
        except QaError:
            return None
        source = data.decode("utf-8")
        byte_found = self._scan(source)[2]
        if byte_found and counts is not None:
            byte_found = self._without_counts(source, doc, byte_found, counts)
        literals = _literal_forms(byte_found)
        if not _all_located(doc, byte_found, literals):
            return None
        state = {"count": 0}
        redacted = self._tree(doc, literals, state)
        if redacted is _COLLISION:
            return None
        if state["count"] == 0 and not byte_found:
            return data, 0
        try:
            text = json.dumps(redacted, ensure_ascii=False, allow_nan=False).encode("utf-8")
        except UnicodeEncodeError:  # a lone surrogate the source escaped stays escaped
            text = json.dumps(redacted, ensure_ascii=True, allow_nan=False).encode("utf-8")
        return text, state["count"]

    def _without_counts(self, source: str, doc: Any, found: List[Tuple[str, str]], counts: CountPaths) -> List[Tuple[str, str]]:
        """``found`` without the matches whose value is one of the format's own counts, read where that count stands.

        The text is scanned again with those numbers left out. The two scans may differ only by matches of the password rule on
        such a number (with the closing brackets a match takes along); any other difference keeps ``found`` whole, so a value
        that an environment value, another rule or another place makes a secret is masked as if there were no counts."""
        numbers = {path: _scalar_text(_at(doc, path)) for path in counts(doc)}

        def of_a_count(kind: str, secret: str) -> bool:
            return kind == _COUNT_KIND and secret.rstrip(_JSON_CLOSERS) in shown

        shown = set(numbers.values())
        if not any(of_a_count(kind, secret) for kind, secret in found):
            return found
        rest = self._scan(source, skip=_value_spans(source, numbers))[2]
        before, after = Counter(found), Counter(rest)
        if after - before or not all(of_a_count(kind, secret) for kind, secret in before - after):
            return found
        return rest

    def _tree(self, node: Any, literals: List[Tuple[str, str]], state: dict) -> Any:
        if isinstance(node, str):
            out, n, _found = self._scan(node, literals)
            state["count"] += n
            return out
        if isinstance(node, dict):
            result = {}
            for key, value in node.items():
                new_key = self._tree(key, literals, state)
                if new_key in result:  # two keys redacted to one: keep the byte-level route rather than lose a value
                    return _COLLISION
                result[new_key] = self._tree(value, literals, state)
                if result[new_key] is _COLLISION:
                    return _COLLISION
            return result
        if isinstance(node, list):
            items = [self._tree(item, literals, state) for item in node]
            return _COLLISION if any(item is _COLLISION for item in items) else items
        shown = _scalar_text(node)
        for kind, value in literals:
            if shown == value:
                state["count"] += 1
                return marker(kind, value, self._key)
        return node


def _secret(b: bytes, start: int, end: int, secret: Optional[str]) -> str:
    """The secret of a ``_Mask``. Take it before a change to the range: the digest is that of the whole match."""
    return b[start:end].decode("utf-8", "surrogateescape") if secret is None else secret


def _outside(b: bytes, masks: List[_Mask], kept: List[Tuple[int, int]]) -> Iterator[_Mask]:
    """``masks`` without the ranges in ``kept``, which cut a mask in pieces. Two readings never show one marker in the same bytes,
    so ``kept`` does not overlap. A piece of zero bytes alone is the rest of a wide character, not of a value: it is left."""
    kept.sort()
    starts = [start for start, _end in kept]
    for start, rank, end, kind, secret in masks:
        i = max(bisect_right(starts, start) - 1, 0)
        cut = False
        while i < len(kept) and kept[i][0] < end:
            stop, resume = kept[i]
            i += 1
            if resume <= start:
                continue
            cut, secret = True, _secret(b, start, end, secret)
            if stop > start and b[start:stop].strip(b"\0"):
                yield start, rank, stop, kind, secret
            start = resume
        if start < end and not (cut and not b[start:end].strip(b"\0")):
            yield start, rank, end, kind, secret


def _merged(b: bytes, masks: Iterable[_Mask]) -> List[_Mask]:
    """``masks`` in order, those that overlap made one with the kind, secret and reading of the first (at the same start, of
    the wide reading, whose rank is lower, and then of the shorter match). Masks that only touch stay apart."""
    out: List[_Mask] = []
    for mask in sorted(masks, key=itemgetter(0, 1, 2)):
        if out and mask[0] < out[-1][2]:
            start, rank, end, kind, secret = out[-1]
            if mask[2] > end:
                out[-1] = (start, rank, mask[2], kind, _secret(b, start, end, secret))
        else:
            out.append(mask)
    return out


_COLLISION = object()
_JSON_EDGES = "{}[],:"
_JSON_CLOSERS = "]}"
_JSON_TOKEN = re.compile(r'"|[\[\]{},:]|[^\s\[\]{},:"]+')   # of a string, its opening quote only (``_string_end``)


def _scalar_text(node: Any) -> str:
    return json.dumps(node, allow_nan=False)


def _at(doc: Any, path: Tuple) -> Any:
    for step in path:
        doc = doc[step]
    return doc


def _string_end(source: str, start: int) -> int:
    """The end of the JSON string whose opening quote is at ``start``: after the first quote that no backslash escapes. Not a
    pattern, because the regex engine keeps state for each repetition of a group, and the project decides how long a string is."""
    end = start
    while True:
        end = source.index('"', end + 1)
        first = end
        while source[first - 1] == "\\":
            first -= 1
        if (end - first) % 2 == 0:
            return end + 1


def _value_spans(source: str, paths: Iterable[Tuple]) -> List[Tuple[int, int]]:
    """Where ``source``, one valid JSON document, writes the scalar value at each of ``paths``."""
    wanted = set(paths)
    depths = {len(path) for path in wanted}
    spans: List[Tuple[int, int]] = []
    place: List[Any] = []  # the path of what is read next: an index in a list; a key, or None before one, in an object
    token = _JSON_TOKEN.search(source)
    while token is not None:
        start, end, shown = token.start(), token.end(), token.group()
        if shown == '"':
            end = _string_end(source, start)
        token = _JSON_TOKEN.search(source, end)
        if shown in "{[":
            place.append(None if shown == "{" else 0)
        elif shown in "}]":
            place.pop()
        elif shown == ",":
            place[-1] = place[-1] + 1 if isinstance(place[-1], int) else None
        elif shown == ":":
            continue
        elif place and place[-1] is None:
            place[-1] = json.loads(source[start:end])
        elif len(place) in depths and tuple(place) in wanted:
            spans.append((start, end))
    return spans


def _literal_forms(found: List[Tuple[str, str]]) -> List[Tuple[str, str]]:
    """Each secret the byte-level pass found, as written in the serialised text, without the structural characters a
    match may take along, and decoded from JSON's string escapes; longest first, so a value that contains another goes whole."""
    forms: Dict[Tuple[str, str], None] = {}
    for kind, secret in found:
        for form in _forms(secret):
            forms[(kind, form)] = None
    return sorted(forms, key=lambda item: (-len(item[1]), item))


def _forms(secret: str) -> List[str]:
    """A match in the serialised text can end on the backslash that escapes a quote: that backslash is the document's,
    not the value's, so a form without it is tried too. A form with no letter or digit is dropped: it would match
    punctuation and spaces all over the document."""
    out = [secret, secret.strip(_JSON_EDGES)]
    for text in list(out):
        trailing = len(text) - len(text.rstrip("\\"))
        candidates = [text] + ([text[:-1]] if trailing % 2 else [])
        for candidate in candidates:
            try:
                decoded = json.loads('"%s"' % candidate)
            except ValueError:
                continue
            if isinstance(decoded, str):
                out.append(decoded)
    return [form for form in dict.fromkeys(out) if any(ch.isalnum() for ch in form)]


def _all_located(doc: Any, found: List[Tuple[str, str]], literals: List[Tuple[str, str]]) -> bool:
    """Whether every secret the byte-level pass found shows up, in one of its forms, in a key, a string or a scalar's text."""
    strings: List[str] = []
    scalars = set()

    def walk(node: Any) -> None:
        if isinstance(node, str):
            strings.append(node)
        elif isinstance(node, dict):
            for key, value in node.items():
                strings.append(key)
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)
        else:
            scalars.add(_scalar_text(node))

    walk(doc)
    for kind, secret in found:
        forms = _forms(secret)
        if not any(form in scalars or any(form in text for text in strings) for form in forms):
            return False
    return True


def _strings_in(value: object) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _strings_in(key)
            yield from _strings_in(item)
    elif isinstance(value, (list, tuple, set, frozenset)):
        for item in value:
            yield from _strings_in(item)


def _enums_in(node: object) -> Iterator[str]:
    if isinstance(node, dict):
        if "enum" in node:
            yield from (item for item in node["enum"] if isinstance(item, str))
        if isinstance(node.get("const"), str):
            yield node["const"]
        for item in node.values():
            yield from _enums_in(item)
    elif isinstance(node, list):
        for item in node:
            yield from _enums_in(item)


def _closed_vocabulary() -> FrozenSet[str]:
    """Every word a closed field can hold: what the schemas enumerate, and what ``vocab`` names."""
    global _CLOSED_WORDS
    if _CLOSED_WORDS is None:
        words = {word for name in dir(vocab) if name.isupper() for word in _strings_in(getattr(vocab, name))}
        for path in sorted(resource_dir("schemas").rglob("*.json")):
            words.update(_enums_in(loads(path.read_bytes())))
        _CLOSED_WORDS = frozenset(words)
    return _CLOSED_WORDS


def _env_values(environ: Mapping[str, str], extra_names: List[str]) -> Dict[str, str]:
    """The values to mask. One that is part of a closed-vocabulary word stays out: masking it would make the event
    invalid against its own schema, and it names nothing a reader of the event could not already read in the schema.
    """
    closed = _closed_vocabulary()
    values = {}
    for name, value in environ.items():
        listed = name in extra_names
        by_name = any(fnmatch.fnmatchcase(name.upper(), g) for g in ENV_NAME_GLOBS)
        if (listed or by_name) and len(value) >= MIN_ENV_VALUE_LEN and not any(value in word for word in closed):
            values[name] = value
    return values


def load_redactor(ws: Workspace, environ: Optional[Mapping[str, str]] = None) -> Redactor:
    try:
        key = read_limited(ws.path("redaction.key"), _MAX_KEY_READ)
    except OSError as exc:
        raise QaError("redaction_key_invalid", "cannot read .qa/redaction.key", error=str(exc))
    if len(key) != KEY_BYTES:
        raise QaError("redaction_key_invalid", "redaction key must be exactly 32 bytes",
                      length=len(key))
    cfg = loads(read_config(ws))
    schema.validate(cfg, "config.schema.json")
    extra = cfg["redaction"]["extra_env_names"]
    env = os.environ if environ is None else environ
    return Redactor(key, load_patterns(), _env_values(env, extra))
