"""Importing inspiration photos from a link: Instagram posts, Pinterest pins, shop pages.

Instagram posts are read through the post's public embed page (the one sites use to
embed a post), which lists the photo(s), the author and the caption without logging in.
Every other page, and Instagram as a fallback, is read through its Open Graph /
Twitter card / schema.org image tags. A link that points straight at an image works too.
"""

import io
import json
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import dataclass, field
from typing import BinaryIO
from urllib.parse import parse_qs, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup
from sqlmodel import Session, select

from wardrobe.models import Inspiration
from wardrobe.pricing import USER_AGENT, first_url, http_client, json_ld_documents, meta, walk
from wardrobe.storage import NotAnImage, delete_media, save_file

# Instagram answers browser user agents with a script-only login shell; an honest
# non-browser agent gets the static embed page with the photo and caption.
APP_USER_AGENT = "wardrobe-helper/0.1 (self-hosted wardrobe app)"
PARALLEL_DOWNLOADS = 4
MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_IMAGES = 20  # Instagram carousels hold up to 20 slides
CAPTION_CHARS = 1500  # brands and models are often named further down the caption
# Carousel slides live in JSON embedded (and escaped once more) inside a script.
SIDECAR = "edge_sidecar_to_children"
SLIDE_URL = re.compile(r'display_url\W+(https:.*?)\\*"')
INSTAGRAM_POST = re.compile(
    r"^(?:www\.)?instagram\.com/(?:[\w.]+/)?(p|reel|reels|tv)/([\w-]+)", re.IGNORECASE
)


class URLImportError(ValueError):
    """The link could not be turned into an inspiration photo."""


class AlreadyImported(URLImportError):
    """The link was imported before; ``source`` is what its looks are stored under."""

    def __init__(self, source: str):
        super().__init__(f"Already imported: {source}")
        self.source = source


@dataclass
class LinkedPost:
    """What a link points at: candidate image URLs plus optional author and caption."""

    url: str = ""
    images: list[str] = field(default_factory=list)
    author: str = ""
    caption: str = ""
    video: str = ""  # the post's video (a reel), to transcribe what is said about the outfit

    @property
    def notes(self) -> str:
        caption = " ".join(self.caption.split())
        if len(caption) > CAPTION_CHARS:
            caption = caption[: CAPTION_CHARS - 1].rstrip() + "…"
        author = f"@{self.author}" if self.author else ""
        return ": ".join(part for part in (author, caption) if part)


def check_url(url: str) -> str:
    url = url.strip()
    if "://" not in url:
        url = f"https://{url}"
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise URLImportError("Enter an http(s) link to a post, pin or page")
    return url


def instagram_post(url: str) -> tuple[str, str] | None:
    """Return (kind, shortcode) for an Instagram post/reel link, else ``None``."""
    parsed = urlparse(url)
    match = INSTAGRAM_POST.match(f"{parsed.hostname or ''}{parsed.path}")
    if not match:
        return None
    kind = match[1].lower()
    return ("reel" if kind == "reels" else kind), match[2]


def unique(urls) -> list[str]:
    return list(dict.fromkeys(u for u in urls if u))


def selected_photo(url: str) -> int:
    """0-based slide picked by Instagram's ``img_index`` (1-based) query parameter."""
    value = parse_qs(urlparse(url).query).get("img_index", ["1"])[0]
    return int(value) - 1 if value.isdigit() and int(value) > 0 else 0


def unescape_json(text: str) -> str:
    """Undo however many layers of JSON string escaping wrap ``text``."""
    while "\\" in text:
        try:
            text = json.loads(f'"{text}"')
        except ValueError:
            break
    return text


def carousel_slides(html: str) -> list[str]:
    start = html.find(SIDECAR)
    if start < 0:
        return []
    return [unescape_json(m[1]) for m in SLIDE_URL.finditer(html, start)]


def largest_from_srcset(srcset: str) -> str:
    """Pick the widest candidate of an ``srcset`` ("url 640w, url 1080w")."""
    best, best_width = "", -1
    for candidate in srcset.split(","):
        parts = candidate.split()
        if not parts:
            continue
        width = int(parts[1][:-1]) if len(parts) > 1 and parts[1][:-1].isdigit() else 0
        if width > best_width:
            best, best_width = parts[0], width
    return best


VIDEO_URL = re.compile(r'video_url\\*":\\*"(.+?)\\*"')


def first_video(html: str) -> str:
    """The first video URL in an Instagram embed page ("" for photo posts)."""
    match = VIDEO_URL.search(html)
    return unescape_json(match[1]) if match else ""


def parse_instagram_embed(html: str) -> LinkedPost:
    soup = BeautifulSoup(html, "html.parser")
    images = carousel_slides(html) or [
        largest_from_srcset(img.get("srcset", "")) or img.get("src", "")
        for img in soup.select("img.EmbeddedMediaImage")
    ]
    author = soup.select_one(".UsernameText") or soup.select_one(".Username")
    caption = soup.select_one(".Caption")
    if caption:
        for tag in caption.select(".CaptionUsername, .CaptionComments"):
            tag.decompose()
    return LinkedPost(
        images=unique(images)[:MAX_IMAGES],
        author=author.get_text(strip=True) if author else "",
        caption=caption.get_text(" ", strip=True) if caption else "",
        video=first_video(html),
    )


def meta_values(soup: BeautifulSoup, *names: str) -> list[str]:
    tags = soup.find_all("meta", attrs={"property": list(names)})
    tags += soup.find_all("meta", attrs={"name": list(names)})
    return [tag.get("content", "") for tag in tags]


def parse_page(html: str, base_url: str) -> LinkedPost:
    """Images a page advertises for link previews, best first."""
    soup = BeautifulSoup(html, "html.parser")
    images = meta_values(soup, "og:image", "og:image:secure_url", "og:image:url")
    images += meta_values(soup, "twitter:image", "twitter:image:src")
    for document in json_ld_documents(soup):
        images += [first_url(node.get("image")) for node in walk(document) if "image" in node]
    return LinkedPost(
        images=unique(urljoin(base_url, u.strip()) for u in images)[:MAX_IMAGES],
        caption=meta(soup, "og:description", "description"),
    )


def read_link(url: str, client: httpx.Client) -> LinkedPost:
    """Find the photo(s) behind a link without downloading them yet."""
    post = instagram_post(url)
    if post:
        kind, shortcode = post
        canonical = f"https://www.instagram.com/{kind}/{shortcode}/"
        try:
            response = client.get(f"{canonical}embed/captioned/")
            response.raise_for_status()
            found = parse_instagram_embed(response.text)
        except httpx.HTTPError:
            found = LinkedPost()
        if found.images:
            found.url = canonical
            return found
        url = canonical
    hint = " (the post may be private or removed)" if post else ""
    response = client.get(url)
    if post and response.is_error:
        raise URLImportError(f"No photo found at {url}{hint}")
    response.raise_for_status()
    if response.headers.get("content-type", "").startswith("image/"):
        return LinkedPost(url=url, images=[str(response.url)])
    found = parse_page(response.text, str(response.url))
    found.url = url
    if not found.images:
        raise URLImportError(f"No photo found at {url}{hint}")
    return found


def download_image(
    url: str,
    client: httpx.Client,
    folder: str = "inspirations",
    save: Callable[[BinaryIO, str], str] = save_file,
) -> str:
    """Download one image, normalise it and store it in ``folder`` of the media directory."""
    with client.stream("GET", url) as response:
        response.raise_for_status()
        if not response.headers.get("content-type", "image/").startswith("image/"):
            raise URLImportError(f"{url} is not an image")
        data = io.BytesIO()
        for chunk in response.iter_bytes():
            if data.write(chunk) and data.tell() > MAX_IMAGE_BYTES:
                raise URLImportError("The image is too large (over 20 MB)")
    data.seek(0)
    try:
        return save(data, folder)
    except NotAnImage as exc:
        raise URLImportError(f"{url} is not a readable image") from exc


def import_from_url(
    session: Session,
    url: str,
    notes: str = "",
    every_photo: bool = False,
    client: httpx.Client | None = None,
) -> list[Inspiration]:
    """Save the photo (or every photo of a carousel) behind a link as inspirations.

    The link is stored as the source and the post's author and caption become the notes
    when none are given, so the AI analysis can use brand tags from the caption.
    Raises ``URLImportError`` when nothing could be imported, ``AlreadyImported`` when
    looks from this link exist already.
    """
    url = check_url(url)
    user_agent = APP_USER_AGENT if instagram_post(url) else USER_AGENT
    with nullcontext(client) if client else http_client(user_agent) as client:
        try:
            post = read_link(url, client)
        except httpx.HTTPError as exc:
            raise URLImportError(f"Could not download {url}: {exc}") from exc
        if session.exec(select(Inspiration.id).where(Inspiration.source == post.url)).first():
            raise AlreadyImported(post.url)
        index = selected_photo(url)
        images = post.images if every_photo else post.images[index : index + 1] or post.images[:1]

        def fetch(image: str) -> str | Exception:
            try:
                return download_image(image, client)
            except (httpx.HTTPError, URLImportError) as exc:
                return exc

        with ThreadPoolExecutor(PARALLEL_DOWNLOADS) as pool:
            results = list(pool.map(fetch, images))
    photos = [result for result in results if isinstance(result, str)]
    if failure := next((r for r in results if isinstance(r, Exception)), None):
        for photo in photos:
            delete_media(photo)
        if isinstance(failure, URLImportError):
            raise failure
        raise URLImportError(f"Could not download {url}: {failure}") from failure
    notes = notes.strip() or post.notes
    inspirations = [
        Inspiration(photo=photo, source=post.url, notes=notes, video_url=post.video)
        for photo in photos
    ]
    session.add_all(inspirations)
    session.commit()
    return inspirations
