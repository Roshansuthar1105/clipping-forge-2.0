import json
from pathlib import Path
import httpx

from clipforge.publishers.youtube import YouTubePublisher
from clipforge.publishers.instagram import InstagramPublisher
from clipforge.publishers.facebook import FacebookPublisher


def test_youtube_resumable_upload_refreshes_token_and_uploads(tmp_path: Path):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"0123456789" * 100)

    seen_requests: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append((request.method, str(request.url)))
        if str(request.url) == "https://oauth2.googleapis.com/token":
            return httpx.Response(200, json={"access_token": "yt-access-123"})
        if "upload/youtube/v3/videos" in str(request.url) and request.method == "POST":
            assert "uploadType=resumable" in str(request.url)
            assert request.headers["Authorization"] == "Bearer yt-access-123"
            return httpx.Response(
                200,
                headers={"Location": "https://upload.youtube.com/session/abc"},
            )
        if str(request.url) == "https://upload.youtube.com/session/abc" and request.method == "PUT":
            assert len(request.content) == video.stat().st_size
            return httpx.Response(200, json={"id": "yt_short_999"})
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    pub = YouTubePublisher(
        client_id="cid",
        client_secret="csec",
        refresh_token="rtok",
        http_client=client,
    )
    url = pub.publish(video, title="My Short", description="Desc #shorts", tags=["shorts"])
    assert url == "https://www.youtube.com/shorts/yt_short_999"
    assert len(seen_requests) == 3


def test_youtube_resumable_upload_resumes_from_308_offset_after_drop(tmp_path: Path):
    video = tmp_path / "big_clip.mp4"
    video.write_bytes(b"A" * 512 + b"B" * 512)
    put_attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal put_attempts
        if str(request.url) == "https://oauth2.googleapis.com/token":
            return httpx.Response(200, json={"access_token": "yt-tok"})
        if "upload/youtube/v3/videos" in str(request.url) and request.method == "POST":
            return httpx.Response(200, headers={"Location": "https://upload.youtube.com/session/res"})
        if str(request.url) == "https://upload.youtube.com/session/res" and request.method == "PUT":
            put_attempts += 1
            content_range = request.headers.get("Content-Range", "")
            if content_range == "bytes */1024":
                return httpx.Response(308, headers={"Range": "bytes=0-511"})
            if put_attempts == 1:
                raise httpx.ReadTimeout("simulated drop after first chunk")
            assert content_range == "bytes 512-1023/1024"
            assert request.content == b"B" * 512
            return httpx.Response(200, json={"id": "yt_resumed_1"})
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    pub = YouTubePublisher(
        client_id="cid",
        client_secret="csec",
        refresh_token="rtok",
        http_client=client,
        chunk_size=512,
    )
    url = pub.publish(video, title="Resumed Short")
    assert url == "https://www.youtube.com/shorts/yt_resumed_1"


def test_instagram_reels_resumable_upload_uses_rupload_no_video_url(tmp_path: Path):
    video = tmp_path / "reel.mp4"
    video.write_bytes(b"ig-video-bytes")

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/ig_user_1/media"):
            body = json.loads(request.content.decode()) if request.content else {}
            assert body.get("upload_type") == "resumable"
            assert body.get("media_type") == "REELS"
            assert "video_url" not in body
            return httpx.Response(200, json={"id": "container_42"})
        if url == "https://rupload.facebook.com/ig-api-upload/container_42":
            assert request.headers["offset"] == "0"
            assert request.headers["file_size"] == str(video.stat().st_size)
            assert request.content == b"ig-video-bytes"
            return httpx.Response(200, json={"success": True})
        if "/ig_user_1/media_publish" in url:
            return httpx.Response(200, json={"id": "ig_media_777"})
        if url.startswith("https://graph.facebook.com/v22.0/ig_media_777"):
            return httpx.Response(200, json={"permalink": "https://www.instagram.com/reel/XYZ/"})
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    pub = InstagramPublisher(
        ig_user_id="ig_user_1",
        access_token="meta-tok",
        api_version="v22.0",
        http_client=client,
    )
    url = pub.publish(video, caption="Hinglish Reel #reels")
    assert url == "https://www.instagram.com/reel/XYZ/"


def test_facebook_reels_resumable_upload_start_rupload_finish(tmp_path: Path):
    video = tmp_path / "fb_reel.mp4"
    video.write_bytes(b"fb-video-bytes")

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if request.url.path.endswith("/page_1/video_reels"):
            payload = dict(request.url.params)
            if not payload and request.content:
                payload = json.loads(request.content.decode())
            phase = payload.get("upload_phase")
            if phase == "start":
                return httpx.Response(
                    200,
                    json={
                        "video_id": "fb_vid_55",
                        "upload_url": "https://rupload.facebook.com/video-upload/fb_vid_55",
                    },
                )
            if phase == "finish":
                return httpx.Response(200, json={"success": True, "post_id": "page_1_55"})
        if url == "https://rupload.facebook.com/video-upload/fb_vid_55":
            assert request.headers["Content-Type"] == "application/octet-stream"
            assert request.headers["offset"] == "0"
            assert request.headers["file_size"] == str(video.stat().st_size)
            assert request.content == b"fb-video-bytes"
            return httpx.Response(200, json={"success": True})
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    pub = FacebookPublisher(
        page_id="page_1",
        access_token="meta-tok",
        api_version="v22.0",
        http_client=client,
    )
    url = pub.publish(video, description="FB Reel #hindi")
    assert "fb_vid_55" in url or "page_1_55" in url
