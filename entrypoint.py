import signal
import sys
import uvicorn

def _handle_sigterm(signum, frame):
    print("[AID] Shutting down cleanly...", flush=True)
    sys.exit(0)

if __name__ == "__main__":
    signal.signal(signal.SIGTERM, _handle_sigterm)
    signal.signal(signal.SIGINT, _handle_sigterm)
    print("[AID] Ready on port 8480", flush=True)
    uvicorn.run("aid.web:app", host="0.0.0.0", port=8480, log_level="warning")
