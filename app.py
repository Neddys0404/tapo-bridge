import os
import subprocess

import cv2
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, Response, StreamingResponse

app = FastAPI(title="Tapo RTSP Bridge")

RTSP_URL = os.environ["RTSP_URL"]
RTSP_URL_SUB = os.environ.get("RTSP_URL_SUB", "")
API_KEY = os.environ["API_KEY"]


async def require_key(request: Request):
    key = request.headers.get("X-API-Key") or request.query_params.get("api_key")
    if key != API_KEY:
        raise HTTPException(401, "Invalid or missing API key")


def _url_for(stream: int) -> str:
    if stream == 2 and RTSP_URL_SUB:
        return RTSP_URL_SUB
    return RTSP_URL


@app.get("/snapshot")
def snapshot(stream: int = 1, _: None = Depends(require_key)):
    """Return one JPEG frame."""
    cap = cv2.VideoCapture(_url_for(stream), cv2.CAP_FFMPEG)
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    ok, frame = cap.read()
    cap.release()
    if not ok or frame is None:
        raise HTTPException(502, "Failed to read frame from RTSP stream")
    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
    if not ok:
        raise HTTPException(500, "JPEG encode failed")
    return Response(content=buf.tobytes(), media_type="image/jpeg")


def _mjpeg_frames(proc: subprocess.Popen):
    """Scan ffmpeg stdout for JPEG SOI/EOI markers and yield whole frames."""
    buf = b""
    while True:
        chunk = proc.stdout.read(65536)
        if not chunk:
            break
        buf += chunk
        while True:
            start = buf.find(b"\xff\xd8")
            end = buf.find(b"\xff\xd9")
            if start == -1 or end == -1 or end < start:
                break
            yield buf[start:end + 2]
            buf = buf[end + 2:]


@app.get("/stream")
def stream(_: None = Depends(require_key)):
    """Live MJPEG stream - renders in any browser via an <img> tag."""
    cmd = ["ffmpeg", "-rtsp_transport", "tcp", "-i", RTSP_URL,
           "-f", "mjpeg", "-r", "10", "-q:v", "6", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, bufsize=0)

    def gen():
        try:
            for frame in _mjpeg_frames(proc):
                yield (b"--frame\r\nContent-Type: image/jpeg\r\n\r\n"
                       + frame + b"\r\n")
        finally:
            proc.kill()

    return StreamingResponse(
        gen(), media_type="multipart/x-mixed-replace; boundary=frame")


@app.get("/", response_class=HTMLResponse)
def index(_: None = Depends(require_key)):
    return (f"<body style='background:#111'>"
            f"<img src='/stream?api_key={API_KEY}' style='max-width:100%'></body>")
