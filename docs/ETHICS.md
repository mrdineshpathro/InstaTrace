# Ethics and legal scope

InstaTrace is a **public-information URL discovery** tool. It queries public search indexes and reads exports that the account owner has authorized.

## Refuses to

- Log in to Instagram or use a session cookie, token or 2FA code.
- Scrape private profiles, direct messages or non-public content.
- Bypass CAPTCHAs, rate limits, consent walls or access controls.
- Rotate proxies/accounts to evade a block.
- Retrieve another person's private likes or full comment history.
- Upload results, usernames or exports to a third-party service.

## Your responsibilities

1. **Authorization.** Only process accounts you own or are explicitly authorized to investigate.
2. **Law.** Public availability does not automatically make processing lawful. Privacy and data-protection rules may still apply.
3. **Provider terms.** Respect search-engine terms and rate limits. Do not raise concurrency to evade throttling.
4. **Minimization.** InstaTrace already stores only URLs. Do not add PII to result files.
5. **Accuracy.** `unverified_links.txt` is a lead, not a finding. Manually verify before publishing claims.
6. **Handling.** Treat `results/` as sensitive. Keep it out of Git (ignored by default), restrict access and delete it when the engagement ends.
7. **Minors and vulnerable people.** Do not use InstaTrace to profile or target them.

## Accidental sensitive discovery

If a result unexpectedly exposes sensitive material, delete the affected line/file and do not include it in any report. InstaTrace never stores bios, comment text, emails, phone numbers or media by design.
