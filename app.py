import os
import subprocess
import time

import cv2
from onvif import ONVIFCamera
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, Response, StreamingResponse

app = FastAPI(title="Tapo RTSP Bridge")

RTSP_URL = os.environ["RTSP_URL"]
RTSP_URL_SUB = os.environ.get("RTSP_URL_SUB", "")
API_KEY = os.environ["API_KEY"]
CAM_HOST = os.environ["CAM_HOST"]
CAM_USER = os.environ["CAM_USER"]
CAM_PASS = os.environ["CAM_PASS"]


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


def _ptz_client():
    cam = ONVIFCamera(CAM_HOST, 2020, CAM_USER, CAM_PASS)
    ptz = cam.create_ptz_service()
    media = cam.create_media_service()
    token = media.GetProfiles()[0].token
    return ptz, token


_PTZ_DIRS = {
    "up":    {"x": 0.0, "y": 0.5},
    "down":  {"x": 0.0, "y": -0.5},
    "left":  {"x": -0.5, "y": 0.0},
    "right": {"x": 0.5, "y": 0.0},
}


@app.post("/ptz")
def ptz(direction: str, duration: float = 1.0, _: None = Depends(require_key)):
    """Move the camera. direction: up|down|left|right. duration in seconds."""
    if direction not in _PTZ_DIRS:
        raise HTTPException(400, f"direction must be one of {list(_PTZ_DIRS)}")
    ptz_svc, token = _ptz_client()

    move = ptz_svc.create_type("ContinuousMove")
    move.ProfileToken = token
    move.Velocity = {"PanTilt": _PTZ_DIRS[direction], "Zoom": {"x": 0.0}}
    ptz_svc.ContinuousMove(move)

    time.sleep(duration)

    stop = ptz_svc.create_type("Stop")
    stop.ProfileToken = token
    stop.PanTilt = True
    ptz_svc.Stop(stop)
    return {"status": "ok", "direction": direction, "duration": duration}


@app.get("/", response_class=HTMLResponse)
def index(_: None = Depends(require_key)):
    return (f"<body style='background:#111'>"
            f"<img src='/stream?api_key={API_KEY}' style='max-width:100%'></body>")
