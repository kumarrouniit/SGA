"""Public copy only. A CTA is a label, never proof of functionality."""

import re

from selectolax.lexbor import LexborHTMLParser

from sga.crawler.schemas import ContentChunk, PrimaryContent
from sga.keyword_audit.validation import INJECTION

PRICE = re.compile(
    r"(?:[$€£₹¥]|\b(?:USD|EUR|GBP|INR|AED|SAR|CAD|AUD|JPY|Rs\.?))\s*\d|\d\s*(?:[$€£₹¥]|USD|EUR|INR|GBP|रुपये)",
    re.IGNORECASE,
)


def clean(node):
    return " ".join(node.text(separator=" ").split())


def boundaries(text, width):
    """Prefer sentence or word boundaries, including the delimiter in the left slice."""
    start = 0
    while start < len(text):
        end = min(start + width, len(text))
        if end < len(text):
            lower = start + width // 2
            for stop in (". ", "।", "。", " "):
                pos = text.rfind(stop, lower, end)
                if pos != -1:
                    end = pos + len(stop)
                    break
        yield start, end
        start = end


def extract_primary(
    html,
    *,
    document=None,
    has_scripts=False,
    restricted=False,
    headers=None,
    method="static",
    settings=None,
):
    tree = LexborHTMLParser(html)
    doc = document or tree
    root = doc.css_first("html")
    language = (root.attributes.get("lang") if root else None) or (headers or {}).get(
        "content-language"
    )
    limits = []
    if restricted or doc.css_first("input[type=password]"):
        return PrimaryContent(
            method=method,
            language=language,
            sections=[],
            ctas=[],
            incomplete=True,
            limits=["restricted"],
        )
    dates = []
    for n in doc.css(
        "meta,time[datetime],[itemprop=datePublished],[itemprop=dateModified]"
    ):
        attr = n.attributes
        name = attr.get("itemprop") or attr.get("property") or attr.get("name") or n.tag
        val = attr.get("datetime") or attr.get("content") or ""
        if re.search("publish|modifi|^date$|^time$", name, re.IGNORECASE) and val:
            dates.append((name[:80], val[:100]))
    if (headers or {}).get("last-modified"):
        dates.append(("HTTP Last-Modified", headers["last-modified"][:100]))
    crumb = '.breadcrumb,.breadcrumbs,[aria-label*="breadcrumb" i],[itemtype$="/BreadcrumbList"]'
    crumbs = list(dict.fromkeys(clean(n)[:500] for n in doc.css(crumb) if clean(n)))
    if len(dates) > 20 or len(crumbs) > 30:
        limits.append("metadata capped")
    if tree.css_first("[aria-busy=true]"):
        limits.append("busy")
    for n in reversed(
        tree.css(
            crumb
            + ",nav,footer,aside,body > header,form,script,style,template,[role=navigation],[role=contentinfo],[role=banner],.cookie-banner,.menu,[hidden],[aria-hidden=true],noscript"
        )
    ):
        n.decompose()
    sections = []
    context = []
    heads = {}
    ctas = []
    budget = getattr(settings, "seo_content_max_chars", 160000)
    max_blocks = getattr(settings, "seo_content_max_blocks", 1200)
    width = getattr(settings, "seo_content_chunk_chars", 2000)
    resources = {"characters": budget, "blocks": max_blocks, "chunk_characters": width}
    chunks = []

    def reserve(kind, index, text, heading):
        nonlocal budget
        if len(text) > budget or len(sections) + len(ctas) >= max_blocks:
            limits.append("content resource budget reached")
            return False
        spans = []
        for start, end in boundaries(text, width):
            if len(chunks) + len(spans) >= 8192:
                limits.append("chunk budget reached")
                return False
            spans.append(
                ContentChunk(
                    kind=kind, index=index, start=start, end=end, heading=heading
                )
            )
        chunks.extend(spans)
        budget -= len(text)
        return True

    for n in tree.css("h1,h2,h3,h4,h5,h6,a,button,[role=button]"):
        if re.fullmatch("h[1-6]", n.tag):
            level = int(n.tag[1])
            heads = {k: v for k, v in heads.items() if k < level}
            if not INJECTION.search(clean(n)):
                heads[level] = clean(n)[:150]
            continue
        label = clean(n)
        if not label:
            continue
        if INJECTION.search(label):
            limits.append("instruction-like action excluded")
        elif reserve("cta", len(ctas), label, " › ".join(heads.values())):
            ctas.append(label)
        else:
            break
    heads.clear()
    for n in reversed(tree.css("button,[role=button]")):
        n.decompose()
    tags = "h1,h2,h3,h4,h5,h6,p,li,tr,dt,dd,summary,blockquote,figcaption,caption,address,div,span,section,article,strong,[itemprop=description],[itemprop=price]"
    selector = "p,li,tr,dt,dd,summary,blockquote,figcaption,caption,address"
    containers = {
        n.mem_id for n in tree.css("li") if n.css_first("p,ul,ol,h1,h2,h3,h4,h5,h6")
    }
    for n in tree.css(tags):
        if n.tag in {"div", "span", "section", "article", "strong"}:
            parent = n.parent
            while parent is not None and parent.tag not in selector.split(",") + [
                "a",
                "th",
                "td",
                "h1",
                "h2",
                "h3",
                "h4",
                "h5",
                "h6",
            ]:
                parent = parent.parent
            if parent is not None and parent.mem_id not in containers:
                continue
            if any(child.mem_id != n.mem_id for child in n.css(tags)):
                text = " ".join(n.text(deep=False, separator=" ").split())
                if not text:
                    continue
            else:
                text = clean(n)
        else:
            text = clean(n)
        if n.mem_id in containers:
            text = " ".join(n.text(deep=False, separator=" ").split())
        if n.tag == "p" and n.parent.tag in {"td", "th"}:
            continue
        if not text:
            continue
        if INJECTION.search(text):
            limits.append("instruction-like copy excluded")
            continue
        role = "copy"
        if re.fullmatch("h[1-6]", n.tag):
            level = int(n.tag[1])
            heads = {k: v for k, v in heads.items() if k < level}
            heads[level] = text[:150]
            role = "heading"
        if n.tag == "summary" or text.endswith(("?", "？", "؟")):
            role = "question"
        elif n.parent.tag == "details":
            role = "answer"
        elif n.tag == "tr":
            role = "table row"
        elif n.attributes.get("itemprop") == "description":
            role = "description"
        if PRICE.search(text):
            role = "public amount"
        if not reserve("section", len(sections), text, " › ".join(heads.values())):
            break
        sections.append((n.tag, text))
        context.append((" › ".join(heads.values()), role))
    if not any(
        tag
        in {
            "p",
            "li",
            "tr",
            "dd",
            "address",
            "blockquote",
            "div",
            "span",
            "section",
            "article",
        }
        and not re.fullmatch(r"loading[. …]*", t, re.IGNORECASE)
        for tag, t in sections
    ):
        limits.append(
            "possible JS shell" if has_scripts else "no substantive blocks detected"
        )
    return PrimaryContent(
        method=method,
        language=language,
        dates=dates[:20],
        breadcrumbs=crumbs[:30],
        chunks=chunks,
        resource_limits=resources,
        sections=sections,
        sections_context=context,
        ctas=ctas,
        incomplete=bool(limits),
        limits=list(dict.fromkeys(limits)),
    )


def assess(page, brands, index, repeated=frozenset()):
    from sga.keyword_audit.purpose import profile

    c = page.primary_content
    return {
        **profile(page, index, repeated),
        "ref": f"crawl.pages[{index}].primary_content",
        "timestamp": page.fetched_at.isoformat(),
        "content": c.model_dump() if c else None,
    }
