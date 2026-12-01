import codecs
from dataclasses import dataclass, field
from typing import Literal

from studio.errors import NotText, Unencodable

Encoding = Literal["utf-8", "utf-8-sig", "utf-16-le", "utf-16-be", "cp1252", "latin-1"]
Eol = Literal["lf", "crlf"]


@dataclass
class DecodedText:
    text: str  # always \n line endings
    encoding: Encoding
    eol: Eol
    warnings: list[str] = field(default_factory=list)


def _decode_bytes(data: bytes) -> tuple[str, Encoding]:
    if data.startswith(codecs.BOM_UTF8):
        return data[len(codecs.BOM_UTF8):].decode("utf-8", errors="strict"), "utf-8-sig"
    for bom, enc in ((codecs.BOM_UTF16_LE, "utf-16-le"), (codecs.BOM_UTF16_BE, "utf-16-be")):
        if data.startswith(bom):
            try:
                return data[len(bom):].decode(enc), enc
            except UnicodeDecodeError as exc:
                raise NotText("File is not valid UTF-16 text") from exc
    if b"\x00" in data:
        raise NotText("File contains NUL bytes and is not text")
    for enc in ("utf-8", "cp1252"):
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            pass
    return data.decode("latin-1"), "latin-1"


def decode(data: bytes) -> DecodedText:
    try:
        raw, encoding = _decode_bytes(data)
    except UnicodeDecodeError as exc:  # UTF-8 BOM followed by invalid UTF-8
        raise NotText("File is not valid UTF-8 text") from exc
    if "\x00" in raw:
        raise NotText("File contains NUL characters and is not text")
    warnings: list[str] = []
    if encoding not in ("utf-8", "utf-8-sig"):
        warnings.append("non_utf8")
    crlf = raw.count("\r\n")
    lf = raw.count("\n") - crlf
    if crlf and lf:
        warnings.append("mixed_eol")
    eol: Eol = "crlf" if crlf > lf else "lf"
    return DecodedText(raw.replace("\r\n", "\n"), encoding, eol, warnings)


def encode(text: str, encoding: Encoding, eol: Eol) -> bytes:
    try:
        text.encode(encoding)  # report positions in the LF text
    except UnicodeEncodeError as exc:
        raise Unencodable(
            f"Character at position {exc.start} cannot be encoded as {encoding}",
            {"position": exc.start},
        ) from exc
    out = text.replace("\n", "\r\n") if eol == "crlf" else text
    body = out.encode(encoding)
    if encoding == "utf-16-le":
        return codecs.BOM_UTF16_LE + body
    if encoding == "utf-16-be":
        return codecs.BOM_UTF16_BE + body
    return body
