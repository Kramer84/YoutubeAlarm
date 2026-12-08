#!/usr/bin/env python3
"""
yt_batch_audio.py — Download audio from a list of YouTube links.

Usage:
  python yt_batch_audio.py --list links.txt
  python yt_batch_audio.py --list https://example.com/links.txt --outdir ./Music
  python yt_batch_audio.py --list links.txt --jobs 4

Requirements:
  - yt-dlp
  - ffmpeg (in PATH)
"""

from __future__ import annotations
import argparse
import os
import sys
import concurrent.futures as cf
import urllib.request
import urllib.error
from pathlib import Path
from typing import Iterable, List

try:
    import yt_dlp  # type: ignore
except ImportError:
    print("Error: yt-dlp is not installed. Install with: pip install yt-dlp", file=sys.stderr)
    sys.exit(1)


def read_lines(source: str) -> List[str]:
    """Return non-empty, non-comment lines from a local file or an HTTP(S) URL."""
    def _clean(lines: Iterable[str]) -> List[str]:
        return [ln.strip() for ln in lines if ln.strip() and not ln.strip().startswith("#")]

    if source.startswith(("http://", "https://")):
        try:
            with urllib.request.urlopen(source) as r:
                charset = r.headers.get_content_charset() or "utf-8"
                return _clean(r.read().decode(charset).splitlines())
        except urllib.error.URLError as e:
            print(f"Failed to fetch URL list: {e}", file=sys.stderr)
            sys.exit(2)
    else:
        p = Path(source).expanduser()
        if not p.is_file():
            print(f"List file not found: {p}", file=sys.stderr)
            sys.exit(2)
        return _clean(p.read_text(encoding="utf-8", errors="ignore").splitlines())


def download_one(url: str, outdir: Path, quiet: bool = False, cookiefile=None, cookies_from_browser=None, browser_profile=None
) -> tuple[str, bool, str]:
    """
    Download a single URL as MP3 into outdir.

    Returns
    -------
    (url, success, message)
    """
    # Filename pattern: <title>_<id>.mp3 with safe chars
    outtmpl = str(outdir / "%(title).80s_%(id)s.%(ext)s")

    ydl_opts = {
        # Robust audio format selection with fallbacks
        "format": "bestaudio[ext=webm]/bestaudio[ext=m4a]/bestaudio/best",

        "outtmpl": outtmpl,
        "noplaylist": True,
        "ignoreerrors": True,
        "continuedl": True,
        "restrictfilenames": True,
        "nooverwrites": True,
        "quiet": quiet,
        "no_warnings": quiet,

        # Extract and transcode to mp3
        "postprocessors": [
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}
        ],

        # Be resilient without doing anything exotic
        "retries": 10,
        "fragment_retries": 10,
        "extractor_retries": 5,
        "sleep_interval_requests": 1,
        "max_sleep_interval_requests": 3,
        "http_headers": {"User-Agent": "Mozilla/5.0"},
        "geo_bypass": True,
        # If you previously added this, **remove** the player_client override for now:
        # "extractor_args": {"youtube": {"player_client": ["android", "web"]}},
    }
    # Cookie source: choose one
    if cookiefile:
        ydl_opts["cookiefile"] = cookiefile
    elif cookies_from_browser:
        ydl_opts["cookiesfrombrowser"] = (cookies_from_browser, browser_profile, None)

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
        if not info:
            return (url, False, "No info (possibly removed/invalid)")
        return (url, True, "ok")
    except yt_dlp.utils.DownloadError as e:
        return (url, False, f"DownloadError: {e}")
    except Exception as e:  # noqa: BLE001
        return (url, False, f"Error: {e}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Download audio (MP3) from a list of YouTube links."
    )
    parser.add_argument(
        "--list",
        required=True,
        help="Path or URL to a text file containing one YouTube link per line.",
    )
    parser.add_argument(
        "--outdir",
        default=".",
        help="Output directory (default: current directory). Will be created if missing.",
    )
    parser.add_argument(
        "--jobs",
        type=int,
        default=2,
        help="Parallel downloads (default: 2). Use 1 to disable concurrency.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Print yt-dlp output.",
    )

    # --- argparse additions ---
    parser.add_argument("--cookies-from-browser",
                        choices=["firefox", "chrome", "chromium", "brave", "edge"],
                        help="Import cookies from the given browser.")
    parser.add_argument("--browser-profile",
                        help="Browser profile name (e.g., default-release for Firefox).")
    parser.add_argument("--cookiefile",
                        help="Path to a cookies.txt file.")

    args = parser.parse_args()

    # ... after parsing:
    cookies_from_browser = args.cookies_from_browser
    browser_profile = args.browser_profile
    cookiefile = args.cookiefile


    urls = read_lines(args.list)
    if not urls:
        print("No URLs found in the list.", file=sys.stderr)
        sys.exit(3)

    outdir = Path(args.outdir).expanduser().resolve()
    outdir.mkdir(parents=True, exist_ok=True)

    print(f"Found {len(urls)} URLs. Output: {outdir}")
    successes = 0
    failures = 0

    if args.jobs <= 1:
        for i, u in enumerate(urls, 1):
            print(f"[{i}/{len(urls)}] {u}")
            url, ok, msg = download_one(u, outdir, quiet=not args.verbose, cookiefile=cookiefile, cookies_from_browser=cookies_from_browser, browser_profile=browser_profile)
            if ok:
                successes += 1
            else:
                failures += 1
                print(f"  -> {msg}", file=sys.stderr)
    else:
        with cf.ThreadPoolExecutor(max_workers=args.jobs) as ex:
            futures = {ex.submit(download_one, u, outdir, not args.verbose, cookiefile, cookies_from_browser, browser_profile): u for u in urls}
            total = len(futures)
            for i, fut in enumerate(cf.as_completed(futures), 1):
                u = futures[fut]
                try:
                    url, ok, msg = fut.result()
                except Exception as e:  # noqa: BLE001
                    ok, msg = False, f"Executor error: {e}"
                prefix = f"[{i}/{total}]"
                if ok:
                    successes += 1
                    print(f"{prefix} {u}  -> ok")
                else:
                    failures += 1
                    print(f"{prefix} {u}  -> {msg}", file=sys.stderr)

    print(f"Done. Success: {successes}, Failed: {failures}")
    sys.exit(0 if failures == 0 else 4)


if __name__ == "__main__":
    main()
