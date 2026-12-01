# Security policy

## Reporting a vulnerability

Please report security problems **privately**, never in a public issue, pull request or discussion:

- through GitHub's private vulnerability reporting: the **Security** tab of this repository, then
  **Report a vulnerability**; or
- by e-mail to **contact@araval.in**, with "Security" in the subject.

Include what you found, where (a URL, file or component), how to reproduce it and what an attacker could do with it.
We will acknowledge the report, keep you informed while we fix it, and credit you when it is resolved if you would
like that.

## Scope

- The live site, https://kaamchaluhai.in, including its Cloudflare Pages Functions (`app/functions/`: the "Tell us"
  endpoint `/api/tellus` and the middleware).
- The code in this repository: the site (`app/`), the crawler and exporter (`src/infra_tracker/`) and the scripts.

Only the current `master` branch and the live site are supported; fixes are not back-ported.

## Please don't

- run load tests, denial-of-service attempts or bulk automated scans against the live site;
- read, change or delete data that isn't yours (for example "Tell us" reports sent by readers);
- use social engineering or test the hosting provider's own infrastructure.

Wrong or out-of-date facts on the site are not security issues: see "Reporting a data error" in
[CONTRIBUTING.md](CONTRIBUTING.md).
