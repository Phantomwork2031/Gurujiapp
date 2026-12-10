"""
Posting reels with Meta's official Graph API (no bots, no browser clicking).

Facebook Page:  /{page-id}/video_reels  (start → upload bytes → finish), then
                the chat link as the first comment (links work in FB comments).
Instagram:      /{ig-user-id}/media (REELS, resumable upload) → wait until
                processed → /media_publish. Links are not clickable on
                Instagram, so the video and caption say "link in profile".

Needs: META_PAGE_ID, META_PAGE_ACCESS_TOKEN (a long-lived Page token) and,
for Instagram, META_IG_USER_ID. All are secrets — never printed.
"""

from __future__ import annotations

import time

import httpx

GRAPH = "https://graph.facebook.com"
RUPLOAD = "https://rupload.facebook.com"


class PublishError(Exception):
    def __init__(self, message: str, auth: bool = False):
        super().__init__(message)
        self.auth = auth                 # the Facebook connection itself is broken (expired / reset token)


class Meta:
    def __init__(self, page_id: str, token: str, ig_user_id: str | None = None, version: str = "v26.0",
                 client: httpx.Client | None = None, sleep=time.sleep):
        self.page_id, self.token, self.ig_user_id, self.v = page_id, token, ig_user_id, version
        self.http = client or httpx.Client(timeout=120)
        self.sleep = sleep

    # ------------------------------------------------------------ helpers
    def _check(self, r: httpx.Response, what: str) -> dict:
        try:
            data = r.json()
        except ValueError:
            data = {}
        if r.status_code >= 400 or "error" in data:
            err = data.get("error") or {}
            msg = err.get("error_user_msg") or err.get("message") or r.text[:200]
            auth = err.get("code") in (102, 190) or "access token" in str(err.get("message", "")).lower()
            raise PublishError(f"{what}: {msg}".replace(self.token, "***"), auth=auth)
        return data

    def _post(self, path: str, what: str, **params) -> dict:
        r = self.http.post(f"{GRAPH}/{self.v}/{path}", data={**params, "access_token": self.token})
        return self._check(r, what)

    def _get(self, path: str, what: str, **params) -> dict:
        r = self.http.get(f"{GRAPH}/{self.v}/{path}", params={**params, "access_token": self.token})
        return self._check(r, what)

    def _upload(self, url: str, video: bytes, what: str) -> None:
        r = self.http.post(url, content=video, headers={
            "Authorization": f"OAuth {self.token}", "offset": "0", "file_size": str(len(video))})
        self._check(r, what)

    # ------------------------------------------------------------ Facebook
    def post_facebook(self, video: bytes, caption: str, comment: str | None = None) -> str:
        start = self._post(f"{self.page_id}/video_reels", "Facebook start", upload_phase="start")
        video_id = start["video_id"]
        self._upload(start.get("upload_url") or f"{RUPLOAD}/video-upload/{self.v}/{video_id}", video,
                     "Facebook upload")
        done = self._post(f"{self.page_id}/video_reels", "Facebook publish", upload_phase="finish",
                          video_id=video_id, video_state="PUBLISHED", description=caption)
        if comment:
            target = done.get("post_id") or video_id
            for _ in range(12):              # the reel may still be processing for a minute
                try:
                    self._post(f"{target}/comments", "Facebook comment", message=comment)
                    break
                except PublishError:
                    self.sleep(10)
        return str(video_id)

    # ------------------------------------------------------------ Instagram
    def post_instagram(self, video: bytes, caption: str) -> str:
        if not self.ig_user_id:
            raise PublishError("META_IG_USER_ID is not set")
        box = self._post(f"{self.ig_user_id}/media", "Instagram start", media_type="REELS",
                         upload_type="resumable", caption=caption, share_to_feed="true")
        cid = box["id"]
        self._upload(box.get("uri") or f"{RUPLOAD}/ig-api-upload/{self.v}/{cid}", video, "Instagram upload")
        for _ in range(60):                  # up to ~5 minutes of processing
            st = self._get(cid, "Instagram status", fields="status_code,status")
            code = st.get("status_code")
            if code == "FINISHED":
                break
            if code in ("ERROR", "EXPIRED"):
                raise PublishError(f"Instagram processing failed: {st.get('status') or code}")
            self.sleep(5)
        else:
            raise PublishError("Instagram took too long to process the video")
        pub = self._post(f"{self.ig_user_id}/media_publish", "Instagram publish", creation_id=cid)
        return str(pub["id"])
