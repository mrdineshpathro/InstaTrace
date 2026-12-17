"""URL extraction / validation module (offline by default)."""

from __future__ import annotations

import httpx

from ..context import ModuleOutcome, ScanContext
from ..extract import build_url_record, classify_instagram_url
from ..http import HttpError, RateLimiter, request_with_retry
from .base import BaseModule


async def check_public_url(
    client: httpx.AsyncClient,
    url: str,
    retries: int = 1,
    rate_limiter: RateLimiter | None = None,
) -> tuple[str, int | None]:
    """Probe a public Instagram URL without authenticating.

    Returns ``(status, http_status)`` where status is one of
    ``available``, ``unavailable``, ``restricted``, ``login_wall``, ``error``.
    """
    try:
        response = await request_with_retry(
            client,
            "GET",
            url,
            retries=retries,
            rate_limiter=rate_limiter,
            headers={"Accept": "text/html,application/xhtml+xml"},
        )
    except HttpError as exc:
        code = exc.status_code
        if code in {404, 410}:
            return "unavailable", code
        if code in {401, 403}:
            return "restricted", code
        return "error", code

    final_url = str(response.url)
    if "/accounts/login" in final_url or "/challenge/" in final_url:
        return "login_wall", response.status_code
    if response.status_code == 200:
        head = response.text[:8000].lower()
        if "sorry, this page isn't available" in head:
            return "unavailable", response.status_code
        return "available", response.status_code
    return "unknown", response.status_code


class UrlValidationModule(BaseModule):
    name = "urls"
    label = "Extract and validate URLs"
    description = (
        "Re-validate every stored URL locally (structure, category, duplicates) and, "
        "when enabled, check public reachability without authentication."
    )

    async def run(self, ctx: ScanContext) -> ModuleOutcome:
        outcome = ModuleOutcome(name=self.name)
        rows = ctx.db.urls_for_scan(ctx.scan_id, ctx.username)
        if not rows:
            previous = ctx.db.previous_scan(ctx.username, ctx.scan_id)
            if previous is not None:
                previous_id = int(previous["id"])
                carried = []
                for row in ctx.db.urls_for_scan(previous_id, ctx.username):
                    item = build_url_record(
                        url=str(row["normalized_url"]),
                        target=ctx.username,
                        origin=str(row.get("origin") or "search"),
                        source_type=str(row.get("source_type") or "carried-over"),
                        source_url=row.get("source_url"),
                        query=row.get("query"),
                        engine=row.get("engine"),
                        title=row.get("title"),
                        snippet=row.get("snippet"),
                        module=str(row.get("module") or self.name),
                        status=str(row.get("status") or "unknown"),
                    )
                    if item is not None:
                        carried.append(item)
                if carried:
                    await ctx.add_urls(carried, self.name)
                    rows = ctx.db.urls_for_scan(ctx.scan_id, ctx.username)
                    outcome.note(
                        f"No URLs in this scan yet; carried {len(carried)} URLs forward from "
                        f"scan #{previous_id} for validation."
                    )
        reclassified = 0
        checked = 0
        unavailable = 0

        for row in rows:
            info = classify_instagram_url(str(row["normalized_url"]))
            if info:
                category = info["category"] or row["category"]
                if (
                    category != row["category"]
                    or info["shortcode"] != row["shortcode"]
                    or info["owner_username"] != row["owner_username"]
                ):
                    ctx.db.update_url_classification(
                        int(row["id"]),
                        category=category,
                        shortcode=info["shortcode"],
                        owner_username=info["owner_username"],
                    )
                    reclassified += 1

            if not ctx.options.validate_network:
                continue
            if str(row["category"]) not in {"profile", "post", "reel", "igtv", "story", "hashtag"}:
                continue
            status, http_status = await check_public_url(
                ctx.client,
                str(row["normalized_url"]),
                retries=min(1, ctx.config.max_retries),
                rate_limiter=ctx.rate_limiter,
            )
            ctx.db.set_url_status(int(row["id"]), status, http_status)
            checked += 1
            if status == "unavailable":
                unavailable += 1
            ctx.emit(
                "query",
                f"checked {row['normalized_url']} → {status}",
                {"url": row["normalized_url"], "status": status},
            )

        outcome.discovered = reclassified
        if rows:
            outcome.note(f"Validated {len(rows)} stored URLs; {reclassified} reclassified.")
        else:
            outcome.status = "skipped"
            outcome.note("No URLs are stored for this scan yet.")
        if ctx.options.validate_network:
            outcome.note(
                f"Network check: {checked} public URLs probed, {unavailable} unavailable."
            )
        else:
            outcome.note(
                "Network checks are off by default. Re-run with --check-links to probe "
                "public reachability."
            )
        ctx.log(
            f"URL module: {len(rows)} rows, {reclassified} reclassified, "
            f"{checked} network checks, {unavailable} unavailable"
        )
        return ctx.finish_outcome(outcome)


__all__ = ["UrlValidationModule", "check_public_url"]
