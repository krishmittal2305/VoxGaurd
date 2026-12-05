import json

import pytest

from voxguard.ingestion import files
from voxguard.ingestion.files import InputError, read_json, read_jsonl


def test_jsonl_yields_incrementally_and_reports_exact_line(tmp_path):
    file = tmp_path / "arbitrary.file"
    file.write_bytes(b'\xef\xbb\xbf{"a":1}\n\n{"b":2}\n{"private": invalid}')
    stream = read_jsonl(file)
    assert next(stream) == {"a":1} and next(stream) == {"b":2}
    with pytest.raises(InputError, match="line 4") as problem:
        next(stream)
    assert "private" not in str(problem.value)


@pytest.mark.parametrize("body",[b"", b"[1]", b"[]", b'{"events":[]}', b'{"events":{}}',
                                 b'{"events":[{}],"trust":true}', b'{"private":NaN}', b'\xff'])
def test_rejects_unsupported_json_batches(tmp_path,body):
    path = tmp_path/"batch.json"
    path.write_bytes(body)
    with pytest.raises(InputError):
        list(read_json(path))


def test_json_size_boundary_and_utf8(tmp_path, monkeypatch):
    path = tmp_path/"batch.json"
    row = {"text":"héllo"}
    body = json.dumps([row], ensure_ascii=False).encode()
    monkeypatch.setattr(files,"MAX_BATCH_FILE",len(body))
    path.write_bytes(body)
    assert list(read_json(path)) == [row]
    path.write_bytes(body+b" ")
    with pytest.raises(InputError, match="exceeds"):
        list(read_json(path))


def test_blank_jsonl_and_exact_line_byte_boundary(tmp_path, monkeypatch):
    path = tmp_path/"stream.jsonl"
    path.write_bytes(b"\n\r\n")
    with pytest.raises(InputError,match="no event"):
        list(read_jsonl(path))
    body = b'{"x":1}\n'
    monkeypatch.setattr(files,"MAX_LINE",len(body))
    path.write_bytes(body+body)
    assert list(read_jsonl(path)) == [{"x":1}]*2
    path.write_bytes(body+b'{"x":22}\n')
    with pytest.raises(InputError,match="line 2"):
        list(read_jsonl(path))
