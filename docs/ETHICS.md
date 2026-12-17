# Ethics and legal scope

InstaTrace is a **public-information** tool. Its design follows a simple rule:
if a logged-out browser cannot see it, InstaTrace does not try to see it.

## What InstaTrace does

- Queries public search engines with ordinary search syntax.
- Reads Instagram's public, unauthenticated profile endpoint and public profile
  HTML page.
- Parses the account owner's own downloaded Instagram data export.
- Stores everything locally and produces offline reports.

## What InstaTrace refuses to do

- Log in to Instagram, or accept/use session cookies, tokens or 2FA codes.
- Scrape private profiles, direct messages, or non-public content.
- Bypass CAPTCHAs, rate limits, paywalls, consent walls or other access controls.
- Use rotating proxies, account farms or credential stuffing to evade blocks.
- Retrieve another person's likes or comment history. That data is not public
  and no search-engine dork can expose it. Any tool claiming otherwise is
  misleading you or breaking the law.
- Upload reports, usernames or exports to third-party services. There is no
  telemetry.

## Your responsibilities

1. **Scope.** Only analyze accounts you own or are authorized in writing to
   investigate (e.g. a signed engagement, your own brand, a threat-intel case
   within policy).
2. **Law.** Privacy, data-protection and computer-misuse laws differ by country.
   Public availability does not automatically make processing lawful. GDPR-style
   regimes regulate personal data even when it is public.
3. **Platform terms.** Automated access can violate a search engine's terms. Use
   official APIs (Google, Brave, SerpAPI) where available, respect quotas, and
   keep request rates low.
4. **Proportionality.** Collect the minimum needed. Do not build profiles of
   private individuals, do not deanonymize, do not harass, do not dox.
5. **Handling.** Reports may contain personal data. Store them securely, limit
   access, and delete them when the engagement ends. Do not commit `results/`
   to Git (it is ignored by default). Keep the web dashboard on `127.0.0.1`
   unless remote access is genuinely required; if you expose it, use the
   generated token, a TLS reverse proxy and an access-controlled network.
6. **Accuracy.** Treat `unverified` and `probable` rows as leads. Do not present
   search snippets as verified comments or authorship. Re-verify manually before
   publishing claims.
7. **Minors and vulnerable people.** Do not use InstaTrace to profile minors.

## AI-assisted analysis

The v3 local AI layer is an assistant, not an authority. It reads only results
already saved in your database and every finding keeps the source URL that
InstaTrace recorded; it cannot create new evidence or fetch a page.

- A citation proves that a **record exists**, not that the page is accurate,
  current, lawful to use or about the right person. Open the source yourself.
- Confidence scores are model output. Do not quote them as probabilities or as
  proof of identity. AI verification never overrides URL-path or authorized-import
  provenance.
- Never put private, purchased or unlawfully obtained material into a scan just
  to "see what the model says". The model has no special access rights.
- Treat AI summaries as an index to your evidence. Read the underlying rows
  before you publish, report or act.
- Disable AI processing when a policy, client or jurisdiction prohibits sending
  data to a local model, or when reproducibility requires the deterministic
  scanner output only.
- Prompt injection is a real risk in scraped snippets. InstaTrace fences and
  sanitizes this text and discards model-supplied URLs, but no filter is perfect.
  Report suspicious model behaviour instead of trusting it.


## Handling an accidental discovery

If a scan surfaces sensitive material you did not intend to collect (for example,
health data or a protected attribute in a public bio), delete the affected result
folder and database rows, and exclude it from reports.

## Reporting misuse

InstaTrace is open source and cannot control how others use it. If you believe
someone is using it to harass or expose another person, document the abuse and
report it to the relevant platform or authority. Never retaliate.

## Responsible disclosure of vulnerabilities in InstaTrace

See [`../SECURITY.md`](../SECURITY.md). Do not test the tool against accounts you
do not own.

## Summary

> Public does not mean fair game. Authorization, minimization and accuracy are
> part of the job, not optional extras.
