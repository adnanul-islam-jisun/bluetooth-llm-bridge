# Bluetooth LLM Bridge

This project provides a simple and extensible Bluetooth RFCOMM server and client in Python. It acts as a bridge, allowing Bluetooth devices to connect and exchange messages. The server can forward incoming messages to a webhook, enabling integration with other services like local LLMs or workflow automation tools (e.g., n8n).

## Overview

The project consists of two main components:

1.  **`server.py`**: A multi-client Bluetooth RFCOMM server that listens for incoming connections. It features an interactive operator console for managing clients and broadcasting messages. It can also act as a bridge to a web service by forwarding all messages from clients to a specified webhook URL.
2.  **`client.py`**: A simple interactive client that can connect to the server to send and receive messages.

This setup is ideal for scenarios where you need to connect low-power or legacy Bluetooth devices to modern web services or language models.

## Features

-   **Multi-Client Server**: The server can handle multiple client connections simultaneously.
-   **Interactive Operator Console**: The server provides a command-line interface to:
    -   `list`: List all connected clients.
    -   `send <client_id>`: Send a message to a specific client.
    -   `broadcast`: Send a message to all connected clients.
    -   `quit`: Shut down the server gracefully.
-   **Webhook Integration**: Forward messages from any client to a configurable webhook URL. This allows for easy integration with services like n8n, Node-RED, or custom LLM endpoints.
-   **Graceful Shutdown**: The server and client are designed to shut down cleanly on `Ctrl+C` or `quit` command.
-   **Cross-Platform (with limitations)**: Built using Python's standard libraries. Note that Bluetooth RFCOMM support in Python's `socket` module is primarily available on **Linux**. On macOS and Windows, this will not work out of the box and may require additional setup or different libraries.

## Requirements

-   Python 3.6+
-   A Linux-based OS with BlueZ installed for full Bluetooth functionality. (Or a system where Python's `socket` module has `AF_BLUETOOTH` support).

## Setup

1.  **Clone the repository:**
    ```bash
    git clone <repository-url>
    cd bluetooth-llm-bridge
    ```

2.  **Create and activate a virtual environment (recommended):**
    ```bash
    python3 -m venv .venv
    source .venv/bin/activate
    ```

    No external Python packages are required for this project.

3.  **Find your Bluetooth adapter's MAC address (on Linux):**
    You will need the MAC address of your Bluetooth adapter to run the server. You can find it using the `hcitool` or `bluetoothctl` commands.
    ```bash
    hcitool dev
    ```
    The output will list your devices, including the MAC address (e.g., `6C:94:66:33:38:8E`).

## Usage

### Running the Server

The server script listens for incoming Bluetooth connections.

1.  **Start the server:**
    Replace `--host` with your server's Bluetooth MAC address.
    ```bash
    python server.py --host YOUR_BLUETOOTH_MAC_ADDRESS
    ```

2.  **Server Options:**
    -   `--host`: (Required) The MAC address of the Bluetooth adapter to bind to.
    -   `--port`: The RFCOMM channel to use (default: `4`).
    -   `--webhook`: An optional URL to POST incoming messages to.
    -   `--debug`: Enable verbose logging.

    Example with a webhook:
    ```bash
    python server.py --host 6C:94:66:33:38:8E --webhook "http://localhost:5678/webhook/my-workflow"
    ```

### Using the Operator Console

Once the server is running, you can use the console in the same terminal:
-   `list`: Shows connected clients.
-   `send <client_id> message`: Sends "message" to the specified client.
-   `broadcast`: Prompts for a message to send to all clients.
-   `quit`: Shuts down the server.

### Running the Client

The client script connects to the server. You'll need to run this from a different device or terminal that can connect to the server via Bluetooth.

1.  **Start the client:**
    Replace `--host` with the server's Bluetooth MAC address.
    ```bash
    python client.py --host SERVER_BLUETOOTH_MAC_ADDRESS
    ```

2.  **Client Options:**
    -   `--host`: (Required) The MAC address of the server to connect to.
    -   `--port`: The RFCOMM channel to connect to (default: `4`).

    Once connected, you can type messages and press Enter to send them to the server. Messages from the server will be displayed in the client's terminal.

## Webhook Integration

When the server is started with the `--webhook` argument, it sends a `POST` request for every message it receives from a client.

-   **URL**: The URL provided via the `--webhook` argument.
-   **Method**: `POST`
-   **Content-Type**: `application/json`
-   **Payload Format**:
    ```json
    {
      "client_id": "CLIENT_MAC_ADDRESS:PORT",
      "message": "The message from the client."
    }
    ```

The server will send any non-empty response from the webhook back to the original client. This allows for a two-way communication flow, enabling remote services to "reply" to the Bluetooth device.
