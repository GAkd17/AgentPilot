"""Host-only clients. Discovery metadata never becomes solver-visible evidence."""

from datetime import UTC, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

from gnews import GNews
from gnews.exceptions import GNewsException
from googlenewsdecoder import gnewsdecoder
from httpx import HTTPError
from mediacloud.api import SearchApi
from mediacloud.error import MCException
from trafilatura import bare_extraction
from wayback import WaybackClient, WaybackSession
from wayback.exceptions import (
    BlockedByRobotsError,
    BlockedSiteError,
    MementoPlaybackError,
    NoMementoError,
    WaybackException,
)

SOURCE_ERRORS = (
    GNewsException,
    MCException,
    WaybackException,
    HTTPError,
    OSError,
    ValueError,
    RuntimeError,
)


def gnews_candidates(query, start, cutoff, limit):
    client = GNews(
        language="en",
        country="US",
        max_results=limit,
        max_retries=1,
        start_date=start.timetuple()[:3],
        # GNews translates end_date into an exclusive before:YYYY-MM-DD.
        # Include the cutoff day, then enforce the exact UTC instant below.
        end_date=(cutoff.date() + timedelta(days=1)).timetuple()[:3],
    )
    for item in client.get_news(query):
        try:
            published = parsedate_to_datetime(item["published date"])
        except (KeyError, TypeError, ValueError):
            continue
        if (
            published.utcoffset() is not None
            and start <= published.astimezone(UTC).date()
            and published <= cutoff
        ):
            yield item["url"]


def mediacloud_candidates(key, collections):
    client = SearchApi(key)

    def discover(query, start, cutoff, limit):
        rows, _ = client.story_list(
            query, start, cutoff.date(), collection_ids=collections, page_size=limit
        )
        for row in rows:
            if (
                row.get("publish_date")
                and start <= row["publish_date"] <= cutoff.date()
            ):
                yield row["url"]

    return discover


def publisher_url(url):
    if urlsplit(url).hostname == "news.google.com":
        result = gnewsdecoder(url)
        if not result.get("success"):
            raise RuntimeError("could not resolve Google News URL")
        url = result["decoded_url"]
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or parsed.hostname in {
        None,
        "news.google.com",
    }:
        raise ValueError("invalid publisher URL")
    return url


def archive_client():
    return WaybackClient(WaybackSession(retries=1, timeout=12))


def archived_article(client, url, start, cutoff):
    try:
        records = sorted(
            client.search(
                url,
                match_type="exact",
                from_date=start,
                to_date=cutoff,
                filter_field="statuscode:200",
            ),
            key=lambda r: r.timestamp,
            reverse=True,
        )
        playback_failure = None
        for record in records:
            if record.timestamp.date() < start or record.timestamp > cutoff:
                continue
            try:
                page = client.get_memento(record, exact=True, follow_redirects=False)
            except NoMementoError:
                continue
            except MementoPlaybackError as exc:
                playback_failure = exc
                continue
            if page.status_code != 200 or page.timestamp != record.timestamp:
                continue
            doc = bare_extraction(
                page.content,
                url=record.original,
                with_metadata=True,
                include_comments=False,
            )
            if doc and doc.text:
                return {
                    "url": record.original,
                    "title": doc.title or "",
                    "body": doc.text,
                    "archive_url": page.memento_url,
                    "captured_at": page.timestamp.isoformat(),
                }
        if playback_failure is not None:
            raise playback_failure
    except (BlockedByRobotsError, BlockedSiteError, NoMementoError):
        return None
    return None
