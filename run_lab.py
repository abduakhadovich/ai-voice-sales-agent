"""Laboratoriyani ishga tushirish: 3 ta servis bitta buyruq bilan.

    Backend (AI agent)  -> http://127.0.0.1:8000
    Mock amoCRM         -> http://127.0.0.1:8001
    Mock 3CX (ATS)      -> http://127.0.0.1:8002

Ishlatish:  .venv\\Scripts\\python run_lab.py [--open]
"""
from __future__ import annotations

import asyncio
import logging
import sys
import webbrowser

import uvicorn

from app import config

SERVICES = [
    ("app.backend.app:app", config.BACKEND_PORT, "Backend + AI agent"),
    ("app.mock_crm.app:app", config.CRM_PORT, "Mock amoCRM"),
    ("app.mock_pbx.app:app", config.PBX_PORT, "Mock 3CX"),
]


async def main(open_browser: bool) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler(config.VAR_DIR / "lab.log", encoding="utf-8")])
    servers = [uvicorn.Server(uvicorn.Config(target, host=config.BIND_HOST, port=port, log_level="warning"))
               for target, port, _ in SERVICES]
    print("\n=== AI Voice Sales Agent - LABORATORIYA ===")
    for _, port, name in SERVICES:
        print(f"  {name:<20} http://127.0.0.1:{port}")
    print("  To'xtatish: Ctrl+C\n")
    if open_browser:
        asyncio.get_running_loop().call_later(2.5, webbrowser.open, f"http://127.0.0.1:{config.BACKEND_PORT}/")
    await asyncio.gather(*(s.serve() for s in servers))


def _port_busy(port: int) -> bool:
    import socket
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


if __name__ == "__main__":
    busy = [p for _, p, _ in SERVICES if _port_busy(p)]
    if busy:
        print(f"\nLaboratoriya allaqachon ishlayapti (band portlar: {busy}).")
        print("Brauzerda oching: http://127.0.0.1:8000  -  yoki avvalgi oynani yopib, qayta ishga tushiring.")
        if "--open" in sys.argv:
            webbrowser.open(f"http://127.0.0.1:{config.BACKEND_PORT}/")
        sys.exit(0)
    try:
        asyncio.run(main("--open" in sys.argv))
    except KeyboardInterrupt:
        pass
