class CrawlError(Exception):
    """Base class for controlled crawler failures."""


class UrlRejected(CrawlError):
    """A requested or redirected URL violates the crawl URL policy."""


class DnsRejected(CrawlError):
    """DNS returned an address that cannot safely be used."""


class CrawlRequestError(CrawlError):
    """A page could not be safely fetched or parsed."""
