# tapo-bridge

FastAPI service that exposes a Tapo RTSP camera stream:
- `GET /snapshot` - one JPEG still (query: `stream=1|2`)
- `GET /stream` - live MJPEG view for browsers
- `GET /` - simple HTML page with the live view

Auth: `X-API-Key` header or `?api_key=` query param (required on all routes).

## Run

```bash
cp .env.example .env   # fill in RTSP_URL and API_KEY
docker build -t tapo-bridge .
docker run -d --name tapo-bridge -p 8081:8080 --env-file .env tapo-bridge
```

Note: enable a camera account first in the Tapo app (Camera Settings -> Advanced Tools -> Camera Account). RTSP URL format: `rtsp://user:pass@CAM_IP:554/stream1`.
