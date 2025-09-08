import argparse
import logging
import signal
import socket
import sys
import threading
import time
from typing import Optional


def setup_logging(level: int = logging.INFO, log_file: Optional[str] = None):
    handlers = [logging.StreamHandler(sys.stdout)]
    if log_file:
        handlers.append(logging.FileHandler(log_file))
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(threadName)s %(message)s",
        handlers=handlers,
    )


shutdown_event = threading.Event()


def parse_args():
    p = argparse.ArgumentParser(description="Simple Bluetooth RFCOMM client (interactive send/receive)")
    p.add_argument("--host", default="6C:94:66:33:38:8E", help="Server Bluetooth MAC address or adapter to connect to")
    p.add_argument("--port", type=int, default=4, help="RFCOMM channel to connect to")
    p.add_argument("--timeout", type=float, default=1.0, help="Socket timeout in seconds")
    p.add_argument("--log-file", default=None, help="Optional file to write logs to")
    p.add_argument("--debug", action="store_true", help="Enable debug logging")
    return p.parse_args()


def handle_signals(signum, frame):
    logging.info("Signal %s received, initiating shutdown", signum)
    shutdown_event.set()


def create_client_socket(host: str, port: int, timeout: float):
    try:
        s = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
        s.settimeout(timeout)
        print(f"Connecting to Bluetooth {host} channel {port}")
        s.connect((host, port))
        # use blocking recv with timeout set
        s.settimeout(timeout)
        print(f"Connected to {host}:{port}")
        return s
    except Exception:
        logging.exception("Failed to create/connect Bluetooth socket to %s:%s", host, port)
        print(f"Failed to connect to {host}:{port}; check Bluetooth and permissions")
        raise


def receiver(sock: socket.socket):
    try:
        while not shutdown_event.is_set():
            try:
                data = sock.recv(4096)
                if not data:
                    print("Server closed connection")
                    shutdown_event.set()
                    break
                text = data.decode("utf-8", errors="replace")
                # Only print received message
                print(f"From server: {text}")
            except socket.timeout:
                continue
            except ConnectionResetError:
                print("Connection reset by server")
                shutdown_event.set()
                break
    except Exception:
        logging.exception("Receiver thread error")


def sender(sock: socket.socket):
    try:
        while not shutdown_event.is_set():
            try:
                msg = input("To server > ")
                if msg is None:
                    continue
                if msg == "":
                    continue
                sock.sendall(msg.encode("utf-8"))
                print(f"Sent: {msg}")
            except (BrokenPipeError, ConnectionResetError):
                print("Connection lost while sending")
                shutdown_event.set()
                break
            except EOFError:
                print("Input closed, shutting down sender")
                shutdown_event.set()
                break
    except Exception:
        logging.exception("Sender thread error")


def main():
    args = parse_args()
    level = logging.DEBUG if args.debug else logging.WARNING
    setup_logging(level=level, log_file=args.log_file)

    signal.signal(signal.SIGINT, handle_signals)
    try:
        signal.signal(signal.SIGTERM, handle_signals)
    except Exception:
        pass

    try:
        sock = create_client_socket(args.host, args.port, args.timeout)
    except Exception:
        return 2

    recv_t = threading.Thread(target=receiver, args=(sock,), daemon=True, name="receiver")
    send_t = threading.Thread(target=sender, args=(sock,), daemon=True, name="sender")
    recv_t.start()
    send_t.start()

    try:
        while (recv_t.is_alive() or send_t.is_alive()) and not shutdown_event.is_set():
            time.sleep(0.1)
    except KeyboardInterrupt:
        shutdown_event.set()

    try:
        sock.close()
    except Exception:
        pass
    logging.info("Client shutdown complete")
    return 0


if __name__ == "__main__":
    sys.exit(main())
