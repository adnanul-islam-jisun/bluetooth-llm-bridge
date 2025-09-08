import argparse
import logging
import signal
import socket
import sys
import threading
import time
from typing import Optional
import json
import urllib.request
import urllib.error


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

# Registry for active clients: id -> (conn, addr)
clients = {}
clients_lock = threading.Lock()
WEBHOOK_URL: Optional[str] = None
WEBHOOK_TIMEOUT: float = 60.0


def create_server_socket(host: str, port: int, backlog: int, timeout: float):
    """Create a Bluetooth RFCOMM server socket and listen.

    This function will only attempt a Bluetooth socket. If Bluetooth is unavailable
    or the operation fails the exception is raised so callers can see the failure.
    """
    try:
        server = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
        logging.debug("Created Bluetooth socket")
        server.bind((host, port))
        server.listen(backlog)
        server.settimeout(timeout)
        logging.debug("Listening on Bluetooth %s channel %s", host, port)
        return server
    except Exception as exc:  # pragma: no cover - depends on platform
        logging.exception("Bluetooth socket unavailable or failed: %s", exc)
        raise


def client_receiver(client_id: str, conn: socket.socket, addr):
    """Thread: Receives messages from client and prints them. Client disconnects only remove the client.

    Important: do NOT set the global shutdown_event when a client disconnects; the server must keep running.
    """
    try:
        while not shutdown_event.is_set():
            try:
                data = conn.recv(4096)
                if not data:
                    print(f"Client {client_id} {addr} disconnected")
                    break
                text = data.decode("utf-8", errors="replace")
                print(f"From {client_id}: {text}")

                # If webhook configured, forward message and send response back to client
                if WEBHOOK_URL:
                    try:
                        payload = {"client_id": client_id, "message": text}
                        resp_text = post_webhook(WEBHOOK_URL, payload, WEBHOOK_TIMEOUT)
                        if resp_text is not None and resp_text != "":
                            try:
                                conn.sendall(resp_text.encode("utf-8"))
                                print(f"Sent to {client_id}: {resp_text}")
                            except Exception:
                                logging.exception("Failed to send webhook response to %s", client_id)
                                break
                    except Exception:
                        logging.exception("Error handling webhook for %s", client_id)

            except socket.timeout:
                continue
            except ConnectionResetError:
                print(f"Connection reset by peer {client_id} {addr}")
                break
            except Exception:
                logging.exception("Receive error for %s", client_id)
                break
    finally:
        # Clean up this client from registry
        try:
            conn.close()
        except Exception:
            pass
        with clients_lock:
            if client_id in clients:
                del clients[client_id]
        print(f"Handler for {client_id} exiting")

def client_handler(conn: socket.socket, addr):
    # Assign a simple client id
    client_id = f"{addr[0]}:{addr[1]}" if isinstance(addr, tuple) else str(addr)
    print(f"Client connected: {client_id}")
    conn.settimeout(1.0)
    with clients_lock:
        clients[client_id] = (conn, addr)

    # Start receiver thread only; operator console will handle sending
    receiver = threading.Thread(target=client_receiver, args=(client_id, conn, addr), daemon=True, name=f"recv-{client_id}")
    receiver.start()
    return client_id


def serve_forever(server_sock: socket.socket, max_clients: int):
    accept_threads = []
    try:
        while not shutdown_event.is_set():
            try:
                conn, addr = server_sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break

            # For resilience, start a lightweight thread to register and launch receiver
            t = threading.Thread(target=client_handler, args=(conn, addr), daemon=True)
            t.start()
            accept_threads.append(t)

            # Trim finished threads list to avoid unbounded growth
            accept_threads = [tt for tt in accept_threads if tt.is_alive()]
            if max_clients and len(accept_threads) >= max_clients:
                logging.info("Reached max client handler threads: %s", max_clients)

    except KeyboardInterrupt:
        logging.info("Keyboard interrupt received, shutting down")

    finally:
        # Do not set shutdown_event here; caller handles shutdown lifecycle.
        logging.info("Stopping accept loop")
        try:
            server_sock.close()
        except Exception:
            pass
        logging.info("Accept loop stopped")


def operator_console():
    """Simple console for operator to list clients, send, broadcast, or quit.

    Commands:
      list                - show connected clients
      send <client_id>    - send a message interactively to a client
      broadcast           - send a message to all clients
      quit                - shut down server
    """
    print("Operator console ready. Commands: list, send <id>, broadcast, quit")
    try:
        while not shutdown_event.is_set():
            try:
                cmd = input("console> ").strip()
            except EOFError:
                shutdown_event.set()
                break
            if not cmd:
                continue
            parts = cmd.split(None, 2)
            action = parts[0].lower()
            if action == "list":
                with clients_lock:
                    if not clients:
                        print("No clients connected")
                    else:
                        for cid, (_, addr) in clients.items():
                            print(f"{cid} -> {addr}")
            elif action == "send":
                # Support: send <client_id> [message]
                if len(parts) < 2:
                    print("Usage: send <client_id> [message]")
                    continue
                cid = parts[1]
                with clients_lock:
                    entry = clients.get(cid)
                if not entry:
                    print(f"Unknown client: {cid}")
                    continue
                # If message provided inline, use it; otherwise prompt
                if len(parts) == 3 and parts[2].strip():
                    msg = parts[2]
                else:
                    msg = input(f"Message to {cid}: ")
                if not msg:
                    continue
                # Attempt to send; on failure remove client so server keeps running
                try:
                    with clients_lock:
                        conn, _ = clients.get(cid, (None, None))
                    if not conn:
                        print(f"Client {cid} no longer connected")
                        continue
                    conn.sendall(msg.encode("utf-8"))
                    print(f"Sent to {cid}: {msg}")
                except Exception:
                    logging.info("Send to %s failed; removing client", cid)
                    logging.debug("Send failure details", exc_info=True)
                    try:
                        with clients_lock:
                            if cid in clients:
                                conn, _ = clients.pop(cid)
                                try:
                                    conn.close()
                                except Exception:
                                    pass
                    except Exception:
                        logging.exception("Failed to remove client %s after send error", cid)
            elif action == "broadcast":
                msg = input("Broadcast message: ")
                if not msg:
                    continue
                with clients_lock:
                    conns = list(clients.items())
                for cid, (conn, _) in conns:
                    try:
                        conn.sendall(msg.encode("utf-8"))
                        print(f"Sent to {cid}: {msg}")
                    except Exception:
                        logging.info("Broadcast send to %s failed; removing client", cid)
                        try:
                            with clients_lock:
                                if cid in clients:
                                    c, _ = clients.pop(cid)
                                    try:
                                        c.close()
                                    except Exception:
                                        pass
                        except Exception:
                            logging.exception("Failed to remove client %s after broadcast error", cid)
            elif action == "quit":
                print("Shutting down server...")
                shutdown_event.set()
                break
            else:
                print(f"Unknown command: {cmd}")
    except Exception:
        logging.exception("Operator console error")


def handle_signals(signum, frame):
    logging.info("Signal %s received, initiating shutdown", signum)
    shutdown_event.set()


def post_webhook(url: str, payload: dict, timeout: float) -> Optional[str]:
    """POST JSON payload to webhook URL and return response text.

    Uses urllib to avoid extra dependencies. Returns response body as text,
    or None on failure.
    """
    try:
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read()
            try:
                return body.decode("utf-8")
            except Exception:
                return None
    except urllib.error.HTTPError as e:
        logging.info("Webhook returned HTTP %s", e.code)
        try:
            return e.read().decode("utf-8")
        except Exception:
            return None
    except Exception:
        logging.exception("Webhook POST failed")
        return None


def parse_args():
    p = argparse.ArgumentParser(description="Simple traceable Bluetooth-only RFCOMM server")
    p.add_argument("--host", default="6C:94:66:33:38:8E", help="Bluetooth adapter MAC address to bind (RFCOMM) or '::' for any adapter")
    p.add_argument("--port", type=int, default=4, help="RFCOMM channel to bind")
    p.add_argument("--backlog", type=int, default=5, help="Listen backlog")
    p.add_argument("--timeout", type=float, default=30.0, help="Accept/recv timeout in seconds")
    p.add_argument("--max-clients", type=int, default=0, help="Max concurrent handler threads (0 = unlimited)")
    p.add_argument("--log-file", default=None, help="Optional file to write logs to")
    p.add_argument("--debug", action="store_true", help="Enable debug logging")
    p.add_argument("--webhook", default="http://localhost:5678/webhook/24608361-3bd8-419e-8324-3b0da7319083", help="Optional webhook URL to POST incoming messages to (default: n8n webhook)")
    p.add_argument("--webhook-timeout", type=float, default=60.0, help="Webhook request timeout in seconds (max wait, in seconds)")
    return p.parse_args()


def main():
    args = parse_args()
    level = logging.DEBUG if args.debug else logging.INFO
    setup_logging(level=level, log_file=args.log_file)

    signal.signal(signal.SIGINT, handle_signals)
    try:
        signal.signal(signal.SIGTERM, handle_signals)
    except Exception:
        # SIGTERM may not exist on Windows - ignore
        pass

    logging.info("Starting Bluetooth-only server host=%s port=%s", args.host, args.port)

    try:
        server_sock = create_server_socket(args.host, args.port, args.backlog, args.timeout)
    except Exception:
        logging.exception("Failed to create server socket")
        return 2

    # Configure webhook if provided
    global WEBHOOK_URL, WEBHOOK_TIMEOUT
    if args.webhook:
        WEBHOOK_URL = args.webhook
        WEBHOOK_TIMEOUT = args.webhook_timeout

    # Start operator console
    console_thread = threading.Thread(target=operator_console, daemon=True, name="operator")
    console_thread.start()

    # Start accept loop (blocking until server_sock closed or shutdown)
    accept_thread = threading.Thread(target=serve_forever, args=(server_sock, args.max_clients), daemon=True, name="accept")
    accept_thread.start()

    # Wait for shutdown_event
    try:
        while not shutdown_event.is_set():
            time.sleep(0.2)
    except KeyboardInterrupt:
        shutdown_event.set()

    # Begin graceful cleanup: close all client connections
    print("Cleaning up clients...")
    with clients_lock:
        for cid, (conn, _) in list(clients.items()):
            try:
                conn.close()
            except Exception:
                pass
        clients.clear()

    # Ensure accept loop stopped
    try:
        server_sock.close()
    except Exception:
        pass

    console_thread.join(timeout=1.0)
    accept_thread.join(timeout=1.0)

    logging.info("Server shutdown complete")
    return 0


if __name__ == "__main__":
    sys.exit(main())