"""Einstieg: python -m cbpm [api|worker|research|paper-once]"""
import os
import sys


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "api"
    if cmd == "api":
        import uvicorn
        uvicorn.run("cbpm.api.app:app", host="0.0.0.0", port=int(os.environ.get("PORT", 8000)), proxy_headers=True, forwarded_allow_ips="*")
    elif cmd == "worker":
        from .paper import loop
        loop(int(os.environ.get("CBPM_INTERVAL_S", 900)))
    elif cmd == "paper-once":
        from .paper import PaperRunner
        print(PaperRunner().run_cycle(force=True))
    elif cmd == "research":
        from pathlib import Path
        from .research import run_all
        print(run_all(Path(__file__).resolve().parents[1] / "reports")["champion"])
    else:
        sys.exit(f"unbekannter Befehl: {cmd}")


if __name__ == "__main__":
    main()
