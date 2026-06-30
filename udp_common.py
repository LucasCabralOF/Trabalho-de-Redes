import json
import math
import os
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path


MAGIC = b"RUDP"
VERSION = 1

TYPE_SYN = 1
TYPE_SYN_ACK = 2
TYPE_ACK = 3
TYPE_DATA = 4
TYPE_FIN = 5
TYPE_FIN_ACK = 6

TYPE_NAMES = {
    TYPE_SYN: "SYN",
    TYPE_SYN_ACK: "SYN-ACK",
    TYPE_ACK: "ACK",
    TYPE_DATA: "DATA",
    TYPE_FIN: "FIN",
    TYPE_FIN_ACK: "FIN-ACK",
}

DEFAULT_CHUNK_SIZE = 1024
MAX_CHUNK_SIZE = 4096
MAX_DATAGRAM_SIZE = 65535

# magic, version, type, header_len, conn_id, seq, ack, payload_len, checksum
HEADER_FORMAT = "!4sBBHIIIHI"
HEADER_SIZE = struct.calcsize(HEADER_FORMAT)


class PacketError(Exception):
    pass


@dataclass(frozen=True)
class Packet:
    kind: int
    conn_id: int
    seq: int
    ack: int
    payload: bytes
    checksum_ok: bool


def packet_name(kind: int) -> str:
    return TYPE_NAMES.get(kind, f"TIPO-{kind}")


def _checksum(header_without_checksum: bytes, payload: bytes) -> int:
    return zlib.crc32(header_without_checksum + payload) & 0xFFFFFFFF


def build_packet(kind: int, conn_id: int, seq: int = 0, ack: int = 0, payload: bytes = b"") -> bytes:
    if len(payload) > 0xFFFF:
        raise ValueError("payload maior que o limite do cabecalho")

    header_zero_checksum = struct.pack(
        HEADER_FORMAT,
        MAGIC,
        VERSION,
        kind,
        HEADER_SIZE,
        conn_id,
        seq,
        ack,
        len(payload),
        0,
    )
    checksum = _checksum(header_zero_checksum, payload)
    header = struct.pack(
        HEADER_FORMAT,
        MAGIC,
        VERSION,
        kind,
        HEADER_SIZE,
        conn_id,
        seq,
        ack,
        len(payload),
        checksum,
    )
    return header + payload


def parse_packet(datagram: bytes) -> Packet:
    if len(datagram) < HEADER_SIZE:
        raise PacketError("datagrama menor que o cabecalho")

    header = datagram[:HEADER_SIZE]
    magic, version, kind, header_len, conn_id, seq, ack, payload_len, received_checksum = struct.unpack(
        HEADER_FORMAT, header
    )

    if magic != MAGIC:
        raise PacketError("magic number invalido")
    if version != VERSION:
        raise PacketError("versao de protocolo invalida")
    if header_len != HEADER_SIZE:
        raise PacketError("tamanho de cabecalho invalido")

    expected_size = HEADER_SIZE + payload_len
    if len(datagram) != expected_size:
        raise PacketError("tamanho do datagrama nao bate com o cabecalho")

    payload = datagram[HEADER_SIZE:]
    header_zero_checksum = struct.pack(
        HEADER_FORMAT,
        magic,
        version,
        kind,
        header_len,
        conn_id,
        seq,
        ack,
        payload_len,
        0,
    )
    expected_checksum = _checksum(header_zero_checksum, payload)
    return Packet(
        kind=kind,
        conn_id=conn_id,
        seq=seq,
        ack=ack,
        payload=payload,
        checksum_ok=(expected_checksum == received_checksum),
    )


def make_syn_payload(file_path: Path, file_size: int, chunk_size: int, sha256: str | None) -> bytes:
    metadata = {
        "filename": file_path.name,
        "file_size": file_size,
        "chunk_size": chunk_size,
        "total_chunks": math.ceil(file_size / chunk_size) if chunk_size else 0,
        "sha256": sha256,
    }
    return json.dumps(metadata, separators=(",", ":")).encode("utf-8")


def read_syn_payload(payload: bytes) -> dict:
    try:
        metadata = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PacketError(f"metadados invalidos no SYN: {exc}") from exc

    for key in ("filename", "file_size", "chunk_size", "total_chunks"):
        if key not in metadata:
            raise PacketError(f"metadados sem o campo {key}")

    metadata["filename"] = os.path.basename(str(metadata["filename"])) or "arquivo_recebido.bin"
    metadata["file_size"] = int(metadata["file_size"])
    metadata["chunk_size"] = int(metadata["chunk_size"])
    metadata["total_chunks"] = int(metadata["total_chunks"])
    if metadata.get("sha256") in ("", None):
        metadata["sha256"] = None
    return metadata


def human_bytes(value: int) -> str:
    units = ("B", "KB", "MB", "GB", "TB")
    size = float(value)
    for unit in units:
        if size < 1024 or unit == units[-1]:
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024


def unique_path(directory: Path, filename: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    candidate = directory / os.path.basename(filename)
    if not candidate.exists():
        return candidate

    stem = candidate.stem
    suffix = candidate.suffix
    counter = 1
    while True:
        numbered = directory / f"{stem}_{counter}{suffix}"
        if not numbered.exists():
            return numbered
        counter += 1
