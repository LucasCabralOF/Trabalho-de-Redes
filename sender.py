import argparse
import hashlib
import os
import random
import socket
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from udp_common import (
    DEFAULT_CHUNK_SIZE,
    MAX_CHUNK_SIZE,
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
    make_syn_payload,
    packet_name,
    parse_packet,
)


class RetransmissionTimer:
    def __init__(self, initial_rto: float, min_rto: float, max_rto: float) -> None:
        self.rto = initial_rto
        self.min_rto = min_rto
        self.max_rto = max_rto
        self.srtt: float | None = None
        self.rttvar: float | None = None

    def update(self, sample: float) -> None:
        sample = max(sample, 0.001)
        if self.srtt is None or self.rttvar is None:
            self.srtt = sample
            self.rttvar = sample / 2
        else:
            alpha = 1 / 8
            beta = 1 / 4
            self.rttvar = (1 - beta) * self.rttvar + beta * abs(self.srtt - sample)
            self.srtt = (1 - alpha) * self.srtt + alpha * sample

        calculated = self.srtt + max(0.010, 4 * self.rttvar)
        self.rto = min(self.max_rto, max(self.min_rto, calculated))

    def backoff(self) -> None:
        self.rto = min(self.max_rto, max(self.min_rto, self.rto * 2))


@dataclass
class SendResult:
    sent_to_socket: bool
    simulated_error: str | None


class ErrorSimulator:
    def __init__(self, drop_rate: float, corrupt_rate: float, interactive: bool) -> None:
        self.drop_rate = drop_rate
        self.corrupt_rate = corrupt_rate
        self.interactive = interactive and sys.stdin.isatty()
        self.drop_next = False
        self.corrupt_next = False

    def maybe_send(self, sock: socket.socket, datagram: bytes, target: tuple[str, int], seq: int) -> SendResult:
        self._poll_keyboard()

        if self.drop_next:
            self.drop_next = False
            print(f"\n[simulacao] DATA seq={seq} perdido de proposito")
            return SendResult(False, "drop")

        if self.corrupt_next:
            self.corrupt_next = False
            print(f"\n[simulacao] DATA seq={seq} enviado com checksum invalido")
            sock.sendto(self._corrupt(datagram), target)
            return SendResult(True, "corrupt")

        if self.drop_rate and random.random() < self.drop_rate:
            print(f"\n[simulacao] DATA seq={seq} perdido aleatoriamente")
            return SendResult(False, "drop")

        if self.corrupt_rate and random.random() < self.corrupt_rate:
            print(f"\n[simulacao] DATA seq={seq} corrompido aleatoriamente")
            sock.sendto(self._corrupt(datagram), target)
            return SendResult(True, "corrupt")

        sock.sendto(datagram, target)
        return SendResult(True, None)

    def _poll_keyboard(self) -> None:
        if not self.interactive:
            return

        if os.name == "nt":
            import msvcrt

            while msvcrt.kbhit():
                char = msvcrt.getwch().lower()
                self._apply_key(char)
        else:
            import select

            while select.select([sys.stdin], [], [], 0)[0]:
                line = sys.stdin.readline().strip().lower()
                for char in line:
                    self._apply_key(char)

    def _apply_key(self, char: str) -> None:
        if char == "p":
            self.drop_next = True
            print("\n[simulacao] tecla p: o proximo DATA sera perdido")
        elif char == "c":
            self.corrupt_next = True
            print("\n[simulacao] tecla c: o proximo DATA sera corrompido")

    @staticmethod
    def _corrupt(datagram: bytes) -> bytes:
        corrupted = bytearray(datagram)
        corrupted[-1] ^= 0xFF
        return bytes(corrupted)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def resolve_target(host: str, port: int) -> tuple[str, int]:
    infos = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_DGRAM)
    if not infos:
        raise RuntimeError(f"nao foi possivel resolver {host}:{port}")
    return infos[0][4]


def wait_for_packet(
    sock: socket.socket,
    target: tuple[str, int],
    conn_id: int,
    expected_kind: int,
    expected_ack: int,
    timeout: float,
) -> tuple[Packet | None, float | None]:
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None, None

        sock.settimeout(remaining)
        try:
            datagram, peer = sock.recvfrom(MAX_DATAGRAM_SIZE)
        except socket.timeout:
            return None, None
        except ConnectionResetError:
            continue

        if peer != target:
            continue

        try:
            packet = parse_packet(datagram)
        except PacketError:
            continue

        if packet.conn_id != conn_id or packet.kind != expected_kind:
            continue
        if not packet.checksum_ok:
            print(f"\n[aviso] {packet_name(packet.kind)} recebido com checksum invalido; ignorando")
            continue
        if packet.ack != expected_ack:
            continue

        return packet, time.monotonic()


def do_handshake(
    sock: socket.socket,
    target: tuple[str, int],
    conn_id: int,
    syn_payload: bytes,
    timer: RetransmissionTimer,
    max_retries: int,
) -> None:
    syn_seq = random.randint(0, 0x7FFFFFFF)
    syn = build_packet(TYPE_SYN, conn_id, seq=syn_seq, payload=syn_payload)

    for attempt in range(1, max_retries + 1):
        sent_at = time.monotonic()
        sock.sendto(syn, target)
        print(f"Handshake: SYN enviado (tentativa {attempt}, RTO={timer.rto:.3f}s)")

        syn_ack, received_at = wait_for_packet(
            sock=sock,
            target=target,
            conn_id=conn_id,
            expected_kind=TYPE_SYN_ACK,
            expected_ack=syn_seq + 1,
            timeout=timer.rto,
        )
        if syn_ack is not None and received_at is not None:
            timer.update(received_at - sent_at)
            final_ack = build_packet(TYPE_ACK, conn_id, seq=syn_seq + 1, ack=syn_ack.seq + 1)
            sock.sendto(final_ack, target)
            print(f"Handshake concluido. RTT medido={received_at - sent_at:.4f}s, RTO={timer.rto:.3f}s")
            return

        timer.backoff()
        print(f"Timeout no SYN; novo RTO={timer.rto:.3f}s")

    raise TimeoutError("handshake falhou apos muitas tentativas")


def send_file(
    sock: socket.socket,
    target: tuple[str, int],
    file_path: Path,
    conn_id: int,
    chunk_size: int,
    timer: RetransmissionTimer,
    simulator: ErrorSimulator,
    max_retries: int,
) -> int:
    total_size = file_path.stat().st_size
    total_chunks = (total_size + chunk_size - 1) // chunk_size if total_size else 0
    sent_bytes = 0
    start = time.monotonic()
    next_report = 0.0

    with file_path.open("rb") as file:
        for seq in range(total_chunks):
            payload = file.read(chunk_size)
            packet = build_packet(TYPE_DATA, conn_id, seq=seq, payload=payload)
            attempt = 1
            retransmitted = False

            while True:
                if attempt > max_retries:
                    raise TimeoutError(f"DATA seq={seq} falhou apos {max_retries} tentativas")

                sent_at = time.monotonic()
                result = simulator.maybe_send(sock, packet, target, seq)
                ack_packet, received_at = wait_for_packet(
                    sock=sock,
                    target=target,
                    conn_id=conn_id,
                    expected_kind=TYPE_ACK,
                    expected_ack=seq + 1,
                    timeout=timer.rto,
                )

                if ack_packet is not None and received_at is not None:
                    if not retransmitted and result.simulated_error is None:
                        timer.update(received_at - sent_at)
                    sent_bytes += len(payload)
                    now = time.monotonic()
                    if now >= next_report or seq + 1 == total_chunks:
                        elapsed = max(now - start, 0.001)
                        pct = (sent_bytes / total_size * 100) if total_size else 100
                        speed = sent_bytes / elapsed
                        print(
                            f"\rDATA {seq + 1}/{total_chunks} "
                            f"({pct:6.2f}%, {human_bytes(sent_bytes)}/{human_bytes(total_size)}, "
                            f"{human_bytes(int(speed))}/s, RTO={timer.rto:.3f}s)",
                            end="",
                            flush=True,
                        )
                        next_report = now + 0.25
                    break

                retransmitted = True
                timer.backoff()
                print(f"\nTimeout no DATA seq={seq}; retransmitindo com RTO={timer.rto:.3f}s")
                attempt += 1

    if total_chunks:
        print()
    return total_chunks


def finish_transfer(
    sock: socket.socket,
    target: tuple[str, int],
    conn_id: int,
    fin_seq: int,
    timer: RetransmissionTimer,
    max_retries: int,
) -> None:
    fin = build_packet(TYPE_FIN, conn_id, seq=fin_seq)

    for attempt in range(1, max_retries + 1):
        sock.sendto(fin, target)
        fin_ack, _ = wait_for_packet(
            sock=sock,
            target=target,
            conn_id=conn_id,
            expected_kind=TYPE_FIN_ACK,
            expected_ack=fin_seq + 1,
            timeout=timer.rto,
        )
        if fin_ack is not None:
            print("FIN confirmado pelo receptor.")
            return

        timer.backoff()
        print(f"Timeout no FIN; retransmitindo (tentativa {attempt + 1}, RTO={timer.rto:.3f}s)")

    raise TimeoutError("FIN nao foi confirmado")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Transmissor UDP com confiabilidade implementada na aplicacao.")
    parser.add_argument("arquivo", type=Path, help="arquivo que sera transmitido")
    parser.add_argument("host", help="IP ou nome do receptor")
    parser.add_argument("--port", type=int, default=9000, help="porta UDP do receptor (padrao: 9000)")
    parser.add_argument("--chunk-size", type=int, default=DEFAULT_CHUNK_SIZE, help="payload de cada DATA em bytes")
    parser.add_argument("--drop-rate", type=float, default=0.0, help="probabilidade de perder cada DATA enviado")
    parser.add_argument("--corrupt-rate", type=float, default=0.0, help="probabilidade de corromper cada DATA enviado")
    parser.add_argument("--interactive-errors", action="store_true", help="habilita teclas: p perde, c corrompe")
    parser.add_argument("--initial-timeout", type=float, default=1.0, help="RTO inicial em segundos")
    parser.add_argument("--min-timeout", type=float, default=0.05, help="menor RTO dinamico permitido")
    parser.add_argument("--max-timeout", type=float, default=5.0, help="maior RTO dinamico permitido")
    parser.add_argument("--max-retries", type=int, default=50, help="tentativas maximas por pacote")
    parser.add_argument("--no-hash", action="store_true", help="nao calcula SHA-256 do arquivo inteiro")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    file_path = args.arquivo

    if not file_path.is_file():
        print(f"Arquivo nao encontrado: {file_path}", file=sys.stderr)
        return 2
    if not 1 <= args.chunk_size <= MAX_CHUNK_SIZE:
        print(f"chunk-size deve ficar entre 1 e {MAX_CHUNK_SIZE}", file=sys.stderr)
        return 2
    if not 0 <= args.drop_rate <= 1 or not 0 <= args.corrupt_rate <= 1:
        print("drop-rate e corrupt-rate devem ficar entre 0 e 1", file=sys.stderr)
        return 2

    target = resolve_target(args.host, args.port)
    conn_id = random.getrandbits(32)
    total_size = file_path.stat().st_size

    print(f"Arquivo: {file_path} ({human_bytes(total_size)})")
    print(f"Destino: {target[0]}:{target[1]}")
    print(f"Payload DATA: {args.chunk_size} bytes")
    if args.interactive_errors:
        print("Teclas de simulacao ativas: p perde o proximo DATA, c corrompe o proximo DATA.")

    file_hash = None
    if not args.no_hash:
        print("Calculando SHA-256 do arquivo...")
        file_hash = sha256_file(file_path)
        print(f"SHA-256: {file_hash}")

    timer = RetransmissionTimer(args.initial_timeout, args.min_timeout, args.max_timeout)
    simulator = ErrorSimulator(args.drop_rate, args.corrupt_rate, args.interactive_errors)
    syn_payload = make_syn_payload(file_path, total_size, args.chunk_size, file_hash)

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        do_handshake(sock, target, conn_id, syn_payload, timer, args.max_retries)
        total_chunks = send_file(sock, target, file_path, conn_id, args.chunk_size, timer, simulator, args.max_retries)
        finish_transfer(sock, target, conn_id, total_chunks, timer, args.max_retries)

    print("Transferencia encerrada com sucesso.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
