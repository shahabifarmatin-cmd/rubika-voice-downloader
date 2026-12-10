import argparse
import base64
import os
import re
import time
from pathlib import Path
from playwright.sync_api import sync_playwright


def sanitize_filename(name: str) -> str:
    """Remove characters that are invalid in Windows/Linux filenames."""
    name = re.sub(r'[\\/*?:"<>|]', "_", name).strip()
    return name or "voice_message.m4a"


def scroll_to_load_all(page, max_scrolls: int = 30):
    """Scroll up in the chat container to load older messages."""
    scrollable = page.locator("div.bubbles div.scrollable.scrollable-y").first
    if scrollable.count() == 0:
        return

    prev_height = 0
    for _ in range(max_scrolls):
        curr_height = scrollable.evaluate("el => el.scrollHeight")
        scrollable.evaluate("el => { el.scrollTop = 0; }")
        time.sleep(1.0)
        new_height = scrollable.evaluate("el => el.scrollHeight")
        if new_height == prev_height and new_height == curr_height:
            break
        prev_height = new_height


def download_via_stream(page, stream_url: str, total_size: int, out_path: Path):
    """Download a file from Rubika's Service Worker /stream/ endpoint in 512KB chunks."""
    chunk_size = 524288  # 512 KB (matches Rubika's native chunk size)
    downloaded = 0

    with open(out_path, "wb") as f:
        while downloaded < total_size:
            end = min(downloaded + chunk_size - 1, total_size - 1)
            b64_chunk = None
            last_err = None
            for attempt in range(3):
                try:
                    b64_chunk = page.evaluate(
                        """async ({ url, start, end }) => {
                            const res = await fetch(url, {
                                headers: { 'Range': `bytes=${start}-${end}` }
                            });
                            if (!res.ok && res.status !== 206) {
                                throw new Error(`HTTP ${res.status}`);
                            }
                            const buf = await res.arrayBuffer();
                            const bytes = new Uint8Array(buf);
                            let binary = '';
                            const step = 8192;
                            for (let i = 0; i < bytes.length; i += step) {
                                binary += String.fromCharCode(...bytes.subarray(i, i + step));
                            }
                            return btoa(binary);
                        }""",
                        {"url": stream_url, "start": downloaded, "end": end},
                    )
                    break
                except Exception as e:
                    last_err = e
                    time.sleep(1.5)
            if b64_chunk is None:
                raise last_err
            raw = base64.b64decode(b64_chunk)
            if not raw:
                break
            f.write(raw)
            downloaded += len(raw)
            pct = (downloaded / total_size) * 100
            print(f"\r   Progress: {downloaded}/{total_size} bytes ({pct:.1f}%)", end="", flush=True)
    print()


def main():
    default_out = str(Path.home() / "Desktop" / "rubika")
    default_profile = str(Path.home() / ".rubika_downloader_profile")

    parser = argparse.ArgumentParser(description="Download all voice/audio messages from a Rubika Web chat.")
    parser.add_argument("url", nargs="?", help="Rubika chat URL (e.g. https://web.rubika.ir/#c=...)")
    parser.add_argument("-o", "--output", default=default_out, help=f"Output folder (default: {default_out})")
    parser.add_argument("--profile", default=default_profile, help="Browser profile folder to save login")
    args = parser.parse_args()

    if not args.url:
        args.url = input("Enter Rubika chat URL: ").strip()
    if not args.url:
        print("Error: No URL provided.")
        return

    out_dir = Path(args.output)
    out_dir.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=args.profile,
            headless=False,
            viewport={"width": 1280, "height": 800},
        )
        page = context.pages[0] if context.pages else context.new_page()

        captured_streams = {}

        def on_request(req):
            if "/stream/" in req.url and "fileSize=" in req.url:
                # Extract msg_id from /stream/<chat_id>/<msg_id>?fileSize=...
                m = re.search(r"/stream/[^/]+/(\d+)\?fileSize=(\d+)", req.url)
                if m:
                    msg_id, file_size = m.group(1), int(m.group(2))
                    captured_streams[msg_id] = (req.url, file_size)

        page.on("request", on_request)

        print(f"Opening {args.url} ...")
        page.goto(args.url, wait_until="domcontentloaded")

        # Wait for chat bubbles to appear (user may need to log in on first run)
        print("Waiting for chat messages to load (if not logged in, please log in now)...")
        page.wait_for_selector("div.bubbles-inner", timeout=180000)
        time.sleep(2)

        print("Scrolling up to load all messages...")
        scroll_to_load_all(page)

        # Find all audio/voice message groups
        audio_groups = page.locator("div.bubbles-group:has(rb-message-audio-player)")
        count = audio_groups.count()
        print(f"Found {count} audio/voice message(s).")

        for i in range(count):
            group = audio_groups.nth(i)
            msg_id = group.get_attribute("data-msg-id") or f"unknown_{i}"
            title_el = group.locator("div.audio-title div[data-font-weight='500']").first
            raw_name = title_el.inner_text().strip() if title_el.count() > 0 else f"voice_{msg_id}.m4a"
            filename = sanitize_filename(raw_name)
            if "." not in filename:
                filename += ".m4a"

            out_path = out_dir / filename
            if out_path.exists() and out_path.stat().st_size > 0:
                print(f"[{i+1}/{count}] Skipping (already exists): {filename}")
                continue

            print(f"[{i+1}/{count}] Triggering stream for: {filename} (msg_id={msg_id})")
            play_btn = group.locator("div.audio-toggle.audio-ico").first
            play_btn.scroll_into_view_if_needed()
            time.sleep(0.3)
            play_btn.click()

            # Wait up to 15s for the /stream/ request to be captured; retry click once if needed
            for attempt in range(30):
                if msg_id in captured_streams:
                    break
                if attempt == 10:
                    play_btn.click()
                time.sleep(0.5)

            if msg_id not in captured_streams:
                print(f"   [!] Could not capture stream URL for {filename}, skipping.")
                continue

            stream_url, file_size = captured_streams[msg_id]
            print(f"   Downloading {file_size / (1024*1024):.2f} MB -> {out_path}")
            try:
                download_via_stream(page, stream_url, file_size, out_path)
            except Exception as e:
                print(f"\n   [!] Failed downloading {filename}: {e}")
                if out_path.exists():
                    out_path.unlink()

            # Pause/close playback after download finishes
            close_btn = page.locator("button.pinned-audio-close").first
            if close_btn.count() > 0:
                close_btn.click()
                time.sleep(1.0)

        print("Done!")
        context.close()


if __name__ == "__main__":
    main()
