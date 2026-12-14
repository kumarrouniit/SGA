# Guava Trees website change request

**Priority:** Fix the broken mobile app development links.  
**Status:** Verified on production. Implementation and deployment are pending.

## What SGA found

The short service URL returns HTTP `404`. The existing Mobile Application Development page returns `200`, declares itself canonical, and appears in the sitemap. A scan of 196 live HTML pages found three links to the broken URL across two blog posts. The public site does not establish whether the short slug was renamed or entered incorrectly.

- Broken URL: https://guavatrees.com/services/mobile-app-development/
- Live destination: https://guavatrees.com/services/mobile-application-development/
- Sitemap: https://guavatrees.com/sitemap-0.xml

## Changes for the website agent

### Update three links in the blog source

For each link below, replace the destination `/services/mobile-app-development/` with `/services/mobile-application-development/`. Keep the anchor text and surrounding copy.

| Blog post | Anchor text to keep | Links |
| --- | --- | ---: |
| [Healthcare patient tracking app](https://guavatrees.com/blogs/healthcare-patient-tracking-app-real-time-alerts-hipaa-compliance/) | mobile app development | 1 |
| [Innovative mobile apps and brand experience](https://guavatrees.com/blogs/innovative-mobile-apps-elevate-brand-experience/) | innovative mobile applications; mobile app development services | 2 |

### Add a permanent redirect

In the production routing configuration, add this exact-path rule using the hosting platform's native redirect mechanism.

```text
301 /services/mobile-app-development/ → /services/mobile-application-development/
```

Keep the existing destination page. The redirect handles visits to the old URL, and the updated links take blog readers directly to the service page.

## Acceptance checks after deployment

1. Fetch both production blog posts and verify all three anchors point directly to the live destination. Check that neither post contains a link to the old slug.
2. Request the old URL without following redirects. Expect HTTP `301` and a `Location` that resolves directly to the live destination.
3. Follow the redirect. Expect exactly one hop, final HTTP `200`, and the final URL below.

```sh
curl -sS -L --max-redirs 1 -o /dev/null \
  -w 'HTTP %{http_code} | redirects %{num_redirects} | %{url_effective}\n' \
  https://guavatrees.com/services/mobile-app-development/
```

Expected: `HTTP 200 | redirects 1 | https://guavatrees.com/services/mobile-application-development/`

4. Confirm the live destination still declares itself canonical and remains in the sitemap.
