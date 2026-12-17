"""Public profile discovery module (metadata + profile-focused dorks)."""

from __future__ import annotations

from ..context import ModuleOutcome, ScanContext
from ..extract import build_url_record, extract_instagram_urls
from ..models import utcnow
from ..profile import fetch_profile, profile_links
from .base import BaseModule, merge_outcome


class ProfileModule(BaseModule):
    name = "profile"
    label = "Public profile discovery"
    description = (
        "Resolve the public profile (bio, counters, bio links) from Instagram's public "
        "endpoints, then run profile-focused dorks for indexed profile URLs."
    )

    async def run(self, ctx: ScanContext) -> ModuleOutcome:
        outcome = ModuleOutcome(name=self.name)
        profile = None
        try:
            profile = await fetch_profile(
                ctx.client, ctx.username, ctx.config, rate_limiter=ctx.rate_limiter
            )
        except Exception as exc:  # defensive: fetch_profile is designed not to raise
            ctx.log(f"Profile fetch failed: {exc}")
            outcome.note(f"Profile request failed: {exc}")

        records = []
        if profile is not None:
            ctx.db.save_profile(ctx.scan_id, profile)
            status = "available" if profile.status in {"ok", "private"} else "unknown"
            for url in profile_links(profile, ctx.username):
                item = build_url_record(
                    url=url,
                    target=ctx.username,
                    origin="profile",
                    source_type="profile",
                    source_url=profile.url,
                    module=self.name,
                    title=profile.full_name or profile.username,
                    snippet=profile.biography,
                    status=status,
                )
                if item is not None:
                    records.append(item)

            for link in profile.external_links:
                item = build_url_record(
                    url=link,
                    target=ctx.username,
                    origin="profile",
                    source_type="bio-link",
                    source_url=profile.url,
                    module=self.name,
                    title="Bio link",
                    status=status,
                )
                if item is not None:
                    item.verification = "confirmed"
                    item.confidence = 0.95
                    records.append(item)

            for ig_url in extract_instagram_urls(profile.biography):
                item = build_url_record(
                    url=ig_url,
                    target=ctx.username,
                    origin="profile",
                    source_type="bio-mention",
                    source_url=profile.url,
                    module=self.name,
                    snippet=profile.biography,
                    status=status,
                )
                if item is not None:
                    records.append(item)

            outcome.note(f"Profile status: {profile.status}.")
            if profile.notes:
                outcome.note(profile.notes)
            ctx.announce(
                f"Profile @{profile.username}: {profile.status}"
                + (
                    f" · {profile.follower_count:,} followers"
                    if profile.follower_count is not None
                    else ""
                )
            )
        else:
            outcome.note("No profile metadata could be resolved.")

        outcome.discovered += await ctx.add_urls(records, self.name)

        # Profile-focused dorks (indexed profile pages, bios, mentions of the handle).
        dork_outcome = await ctx.run_dorks("profile")
        merge_outcome(outcome, dork_outcome)
        if outcome.discovered == 0 and outcome.status == "ok":
            outcome.note(
                "No public profile URL was confirmed. The account may not exist, may be "
                "private, or may not be indexed by the selected engines."
            )

        # Timestamp is recorded in the log so an operator can see freshness.
        ctx.log(f"Profile module completed at {utcnow().isoformat(timespec='seconds')}")
        return ctx.finish_outcome(outcome)


__all__ = ["ProfileModule"]
