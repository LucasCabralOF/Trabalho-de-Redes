import argparse
import hashlib
import random
import socket
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from udp_common import (
    DEFAULT_CHUNK_SIZE,
    MAX_DATAGRAM_SIZE,
    TYPE_ACK,
    TYPE_DATA,
    TYPE_FIN,
    TYPE_FIN_ACK,
    TYPE_SYN,
    TYPE_SYN_ACK,
    Packet,
    PacketError,
    build_packet,
    human_bytes,
    packet_name,
    parse_packet,
    read_syn_payload,
    unique_path,
)


@dataclass
class Session:
    conn_id: int
    peer: tuple[str, int]
    metadata: dict
    syn_ack: bytes
    output_path: Path


def wait_for_handshake(sock: socket.socket, output_dir: Path) -> tuple[Session, Packet | None]:
    print("Aguardando SYN do transmissor...")

    while True:
        datagram, peer = sock.recvfrom(MAX_DATAGRAM_SIZE)
        try:
            packet = parse_packet(datagram)
        except PacketError as exc:
            print(f"Pacote descartado antes do handshake: {exc}")
            continue

        if packet.kind != TYPE_SYN:
            continue
        if not packet.checksum_ok:
            print("SYN com checksum invalido; descartado")
            continue

        try:
            metadata = read_syn_payload(packet.payload)
        except PacketError as exc:
            print(f"SYN com metadados invalidos: {exc}")
            continue

        output_path = unique_path(output_dir, metadata["filename"])
        syn_ack_seq = random.randint(0, 0x7FFFFFFF)
        syn_ack = build_packet(TYPE_SYN_ACK, packet.conn_id, seq=syn_ack_seq, ack=packet.seq + 1)
        session = Session(packet.conn_id, peer, metadata, syn_ack, output_path)

        sock.sendto(syn_ack, peer)
        print(f"SYN recebido de {peer[0]}:{peer[1]}; SYN-ACK enviado.")
        print(
            f"Arquivo esperado: {metadata['filename']} "
            f"({human_bytes(metadata['file_size'])}, {metadata['total_chunks']} DATA)"
        )

        while True:
            sock.settimeout(1.0)
            try:
                next_datagram, next_peer = sock.recvfrom(MAX_DATAGRAM_SIZE)
            except socket.timeout:
                sock.sendto(syn_ack, peer)
                print("Reenviando SYN-ACK; ACK final ainda nao chegou.")
                continue

            if next_peer != peer:
                continue

            try:
                next_packet = parse_packet(next_datagram)
            except PacketError:
                continue

            if next_packet.conn_id != packet.conn_id:
                continue
            if not next_packet.checksum_ok:
                print(f"{packet_name(next_packet.kind)} com checksum invalido durante handshake; descartado")
                continue

            if next_packet.kind == TYPE_SYN:
                sock.sendto(syn_ack, peer)
                print("SYN duplicado recebido; SYN-ACK reenviado.")
                continue

            if next_packet.kind == TYPE_ACK and next_packet.ack == syn_ack_seq + 1:
                sock.settimeout(None)
                print("Handshake concluido.")
                return session, None

            if next_packet.kind == TYPE_DATA:
                sock.settimeout(None)
                print("DATA recebido antes do ACK final; considerando handshake concluido.")
                return session, next_packet


def send_ack(sock: socket.socket, session: Session, next_expected_seq: int) -> None:
    ack = build_packet(TYPE_ACK, session.conn_id, ack=next_expected_seq)
    sock.sendto(ack, session.peer)


def send_fin_ack(sock: socket.socket, session: Session, fin_seq: int) -> bytes:
    fin_ack = build_packet(TYPE_FIN_ACK, session.conn_id, ack=fin_seq + 1)
    sock.sendto(fin_ack, session.peer)
    return fin_ack


def receive_file(sock: socket.socket, session: Session, first_packet: Packet | None) -> tuple[int, str]:
    metadata = session.metadata
    expected_seq = 0
    received_bytes = 0
    digest = hashlib.sha256()
    next_report = 0.0
    start = time.monotonic()
    pending_packet = first_packet
    last_fin_ack: bytes | None = None

    with session.output_path.open("wb") as output:
        while True:
            if pending_packet is not None:
                packet = pending_packet
                peer = session.peer
                pending_packet = None
            else:
                datagram, peer = sock.recvfrom(MAX_DATAGRAM_SIZE)
                try:
                    packet = parse_packet(datagram)
                except PacketError as exc:
                    print(f"Datagrama descartado: {exc}")
                    continue

            if peer != session.peer:
                continue
            if packet.conn_id != session.conn_id:
                continue

            if not packet.checksum_ok:
                print(
                    f"Checksum invalido em {packet_name(packet.kind)} seq={packet.seq}; "
                    "descartando sem ACK para provocar timeout."
                )
                continue

            if packet.kind == TYPE_DATA:
                if packet.seq == expected_seq:
                    output.write(packet.payload)
                    digest.update(packet.payload)
                    received_bytes += len(packet.payload)
                    expected_seq += 1
                    send_ack(sock, session, expected_seq)
                elif packet.seq < expected_seq:
                    send_ack(sock, session, expected_seq)
                    print(f"DATA duplicado seq={packet.seq}; ACK {expected_seq} reenviado.")
                else:
                    send_ack(sock, session, expected_seq)
                    print(f"DATA fora de ordem seq={packet.seq}; aguardando seq={expected_seq}.")

                now = time.monotonic()
                if now >= next_report or expected_seq == metadata["total_chunks"]:
                    elapsed = max(now - start, 0.001)
                    pct = (received_bytes / metadata["file_size"] * 100) if metadata["file_size"] else 100
                    speed = received_bytes / elapsed
                    print(
                        f"\rRecebido {expected_seq}/{metadata['total_chunks']} "
                        f"({pct:6.2f}%, {human_bytes(received_bytes)}/{human_bytes(metadata['file_size'])}, "
                        f"{human_bytes(int(speed))}/s)",
                        end="",
                        flush=True,
                    )
                    next_report = now + 0.25

            elif packet.kind == TYPE_FIN:
                if packet.seq == expected_seq:
                    last_fin_ack = send_fin_ack(sock, session, packet.seq)
                    print("\nFIN recebido; FIN-ACK enviado.")
                    break

                send_ack(sock, session, expected_seq)
                print(f"\nFIN fora de ordem seq={packet.seq}; ainda aguardando DATA seq={expected_seq}.")

    if last_fin_ack is not None:
        linger_for_duplicate_fin(sock, session, expected_seq, last_fin_ack)

    return received_bytes, digest.hexdigest()


def linger_for_duplicate_fin(sock: socket.socket, session: Session, fin_seq: int, fin_ack: bytes) -> None:
    deadline = time.monotonic() + 2.0
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            sock.settimeout(None)
            return

        sock.settimeout(remaining)
        try:
            datagram, peer = sock.recvfrom(MAX_DATAGRAM_SIZE)
        except socket.timeout:
            sock.settimeout(None)
            return

        if peer != session.peer:
            continue
        try:
            packet = parse_packet(datagram)
        except PacketError:
            continue
        if packet.conn_id == session.conn_id and packet.kind == TYPE_FIN and packet.seq == fin_seq and packet.checksum_ok:
            sock.sendto(fin_ack, session.peer)
            print("FIN duplicado recebido; FIN-ACK reenviado.")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Receptor UDP com ACKs e validacao de checksum.")
    parser.add_argument("--bind", default="0.0.0.0", help="interface local para escutar (padrao: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=9000, help="porta UDP local (padrao: 9000)")
    parser.add_argument("--output-dir", type=Path, default=Path("received"), help="pasta onde salvar os arquivos")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind((args.bind, args.port))
        print(f"Receptor escutando UDP em {args.bind}:{args.port}")
        session, first_packet = wait_for_handshake(sock, args.output_dir)
        received_bytes, received_hash = receive_file(sock, session, first_packet)

    expected_size = session.metadata["file_size"]
    expected_hash = session.metadata.get("sha256")
    print(f"Arquivo salvo em: {session.output_path}")
    print(f"Bytes recebidos: {received_bytes} de {expected_size}")
    print(f"SHA-256 recebido: {received_hash}")

    if received_bytes != expected_size:
        print("Aviso: tamanho final diferente do tamanho anunciado no SYN.", file=sys.stderr)
        return 1
    if expected_hash and received_hash != expected_hash:
        print(f"Aviso: SHA-256 esperado era {expected_hash}.", file=sys.stderr)
        return 1

    print("Integridade final confirmada.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
