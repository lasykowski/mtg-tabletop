"""
MTG Tabletop – Standalone Server Launcher

Run this from the project root to start the WebSocket server:
    python run_server.py
    python run_server.py --host 0.0.0.0 --port 5000

Clients connect via WebSocket at ws://<host>:<port>/ws
"""

import argparse
import logging
import sys


def main() -> None:
    parser = argparse.ArgumentParser(
        description="MTG Tabletop – Multiplayer Server",
    )
    parser.add_argument(
        "--host", default="0.0.0.0",
        help="Bind address (default: 0.0.0.0)",
    )
    parser.add_argument(
        "--port", type=int, default=5001,
        help="Port number (default: 5000)",
    )
    parser.add_argument(
        "--log-level", default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging level (default: INFO)",
    )
    args = parser.parse_args()

    # Configure logging
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        datefmt="%H:%M:%S",
    )

    try:
        import uvicorn
    except ImportError:
        print(
            "ERROR: uvicorn is not installed.\n"
            "Install it with: pip install uvicorn[standard]",
            file=sys.stderr,
        )
        sys.exit(1)

    print(
        f"\n"
        f"  ╔══════════════════════════════════════════╗\n"
        f"  ║   MTG Tabletop – Multiplayer Server      ║\n"
        f"  ╠══════════════════════════════════════════╣\n"
        f"  ║   Host:  {args.host:<32}║\n"
        f"  ║   Port:  {args.port:<32}║\n"
        f"  ║   WS:    ws://{args.host}:{args.port}/ws     ║\n"
        f"  ╚══════════════════════════════════════════╝\n"
    )

    uvicorn.run(
        "server.ws_server:app",
        host=args.host,
        port=args.port,
        log_level=args.log_level.lower(),
    )


if __name__ == "__main__":
    main()
