import pytest

from studio.errors import NotText, Unencodable
from studio.files.textcodec import decode, encode

ROUND_TRIPS = [
    b"a\nb\n", b"a\r\nb\r\n", b"\xef\xbb\xbfa\r\nb", "é\n".encode("utf-8"),
    "é\r\n".encode("cp1252"), b"\xff\xfea\x00\n\x00", b"\xfe\xff\x00a\x00\n",
    b"\x81\x8d\n", b"", b"no newline",
]


@pytest.mark.parametrize("data", ROUND_TRIPS)
def test_round_trip_is_byte_identical(data):
    d = decode(data)
    assert encode(d.text, d.encoding, d.eol) == data


def test_text_is_normalised_to_lf():
    assert decode(b"a\r\nb\r\n").text == "a\nb\n"


@pytest.mark.parametrize("data,enc", [
    (b"a", "utf-8"), (b"\xef\xbb\xbfa", "utf-8-sig"), (b"\xff\xfea\x00", "utf-16-le"),
    (b"\xfe\xff\x00a", "utf-16-be"), ("é".encode("cp1252"), "cp1252"), (b"\x81", "latin-1"),
])
def test_encoding_detection(data, enc):
    assert decode(data).encoding == enc


def test_non_utf8_warns():
    assert "non_utf8" in decode("é".encode("cp1252")).warnings
    assert decode("é".encode("utf-8")).warnings == []


def test_mixed_eol_warns_and_uses_dominant():
    d = decode(b"a\r\nb\r\nc\n")
    assert d.eol == "crlf" and "mixed_eol" in d.warnings


def test_binary_rejected():
    with pytest.raises(NotText):
        decode(b"%PDF-1.5\x00\x01")


def test_utf16_with_nul_rejected():
    with pytest.raises(NotText):
        decode(b"\xff\xfea\x00\x00\x00")


def test_lone_cr_is_kept_in_text():
    d = decode(b"a\rb\r\n")
    assert d.text == "a\rb\n" and d.eol == "crlf"
    assert encode(d.text, d.encoding, d.eol) == b"a\rb\r\n"


def test_unencodable_reports_position():
    with pytest.raises(Unencodable) as e:
        encode("abΩ", "cp1252", "lf")
    assert e.value.detail == {"position": 2}
