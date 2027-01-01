"""Opt-in loopback speech lab. No payment capability or external provider."""
import argparse
import asyncio
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse

ORIGIN = "http://127.0.0.1:18563"
HERE = Path(__file__).resolve().parent
CLIPS = {"identity", "request", "correction", "greeting", "verified", "proposed", "stopped", "review"}


def route(cid, text):
    from backend.database import db
    from backend.recovery import recovery_machine as machine

    if db.get_call(cid).locked or db.get_call(cid).finalized_at:
        return "review"
    words = re.findall(r"[a-z0-9]+", text.lower())
    if any(word in words for word in ("stop", "decline", "no", "not")):
        machine.record_intent(cid, "decline")
        return "stopped"
    if not db.get_call(cid).identity_verified:
        digits = "".join(words)
        if re.fullmatch(r"[0-9]{4}", digits) and machine.verify_identity(cid, digits)[0] == "OK":
            return "verified"
    elif " ".join(words) in {"retry", "please retry my payment now", "retry my payment now"}:
        db.add_event(cid, "preview_only", {"proposal": "retry"})
        return "proposed"
    machine.record_intent(cid, "request_human")
    return "review"


def speech_worker(model, directory):
    from backend.database import db
    from backend.recovery import recovery_machine as machine

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    def recognize(raw):
        import numpy as np
        y = np.frombuffer(raw, dtype="<f4")
        if not np.isfinite(y).all() or np.max(np.abs(y)) > 1.1:
            return ""
        segments, _ = model.transcribe(y, language="en", beam_size=1, temperature=0)
        return " ".join(segment.text for segment in segments)

    @app.get("/")
    def index():
        return FileResponse(HERE / "local_audio.html")

    @app.get("/audio/{name}")
    def audio(name: str):
        if name not in CLIPS:
            from fastapi import HTTPException
            raise HTTPException(404)
        return FileResponse(directory / (name + ".wav"), media_type="audio/wav")

    @app.websocket("/session")
    async def session(socket: WebSocket):
        if socket.headers.get("origin") != ORIGIN or socket.headers.get("host") != ORIGIN.split("//")[1]:
            await socket.close(code=1008)
            return
        await socket.accept()
        cid = db.create_call("cus_001", "local_audio")
        try:
            await socket.send_json(dict(call=cid, reply="greeting"))
            for turn in range(6):
                msg = await asyncio.wait_for(socket.receive(), timeout=45)
                raw = msg.get("bytes", b"")
                if not raw or len(raw) % 4 or len(raw) > 8*16000*4:
                    break
                started = time.monotonic()
                text = await asyncio.wait_for(asyncio.to_thread(recognize, raw), timeout=15)
                reply = route(cid, text)
                if turn == 5 and reply not in ("stopped", "review"):
                    reply = "review"
                await socket.send_json(dict(call=cid, reply=reply, ms=round(1000*(time.monotonic()-started))))
                if reply in ("stopped", "review"):
                    break
        except (asyncio.TimeoutError, WebSocketDisconnect, OSError, RuntimeError, ValueError):
            pass
        finally:
            if not db.get_call(cid).locked:
                machine.record_intent(cid, "request_human")
            result = machine.finalize(cid)
            print(cid, result["outcome"], "retry count", db.get_customer("cus_001").retry_count, flush=True)
            if socket.client_state.name == "CONNECTED":
                await socket.close()

    return app


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("model", type=Path, help="Local faster-whisper snapshot")
    args = parser.parse_args()
    if "backend.database" in sys.modules or not all((args.model / name).is_file()
            for name in ("model.bin", "tokenizer.json", "config.json")):
        raise SystemExit("Use a fresh process and a local Whisper snapshot including tokenizer.json")
    os.environ.update(HF_HUB_OFFLINE="1", PYTHON_DOTENV_DISABLED="1")
    import uvicorn
    from faster_whisper import WhisperModel

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        os.environ["AUTOPAY_DB_PATH"] = str(folder / "lab.db")
        subprocess.run(["powershell", "-NoProfile", "-File", str(HERE/"probe_speech.ps1"),
                        "-Folder", tmp], check=True, timeout=30)
        model = WhisperModel(str(args.model), device="cpu", compute_type="int8", local_files_only=True)
        from backend.database import engine
        try:
            uvicorn.run(speech_worker(model, folder), host="127.0.0.1", port=18563,
                        ws_max_size=512000, ws_max_queue=1, access_log=False)
        finally:
            engine.dispose()


if __name__ == "__main__":
    main()
