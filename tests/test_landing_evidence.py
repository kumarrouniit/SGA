import httpx
import pytest

from sga.config import Settings
from sga.crawler.service import FetchedPage, WebsiteCrawler
from sga.keyword_audit.landing import extract_primary


def page(html, url="https://playtambola.live/", status=200):
    crawler = WebsiteCrawler(Settings(_env_file=None))
    return crawler._extract(
        FetchedPage(url, url, status, httpx.Headers(), html.encode(), [])
    )[0]


@pytest.mark.parametrize(
    ("html", "wanted"),
    [
        (
            "<main><h1>Plans</h1><table><tr><td>Pro</td><td>₹99 monthly</td></tr></table></main>",
            "Pro ₹99 monthly",
        ),
        (
            '<main><p itemprop="description">Wool <a href="/shop">red scarf</a></p></main>',
            "Wool red scarf",
        ),
        (
            "<main><h1>Repairs</h1><ul><li>Open on Sunday</li></ul></main>",
            "Open on Sunday",
        ),
        (
            "<article><h2>Updates</h2><p>Published today</p></article>",
            "Published today",
        ),
        ("<main><details open><summary>कब?</summary><p>आज</p></details></main>", "आज"),
        ("<main><div><span>€20</span></div></main>", "€20"),
    ],
)
def test_visible(html, wanted):
    p = page(
        '<html lang="hi"><head><meta property="article:published_time" content="2026-01-02"></head><body><nav>Noise</nav>'
        + html
        + "<footer>Noise</footer></body></html>"
    )
    c = p.primary_content
    assert wanted in [s for _, s in c.sections] and "Noise" not in str(c.sections)
    assert c.language == "hi" and c.dates[0][1] == "2026-01-02"
    assert len(c.sections_context) == len(c.sections)


def test_restricted_and_hidden():
    assert (
        page('<main><input type="password"><p>₹20</p></main>').primary_content.sections
        == []
    )
    assert not page(
        "<main><p>Private copy</p></main>", status=403
    ).primary_content.sections
    assert not page("<main><div hidden>₹10</div></main>").primary_content.sections
    assert (
        "possible JS shell"
        in page('<main></main><script src="/app.js"></script>').primary_content.limits
    )


def test_metadata():
    p = page(
        '<title>Shop</title><meta name="description" content="Wool"><nav aria-label="Breadcrumb">Home / Shop</nav><main><h6>Size</h6><p>Details</p><button>Buy now</button><img src="/x.png" alt="Wool"></main>'
    )
    assert p.page_title == "Shop" and p.meta_description == "Wool"
    assert p.primary_content.breadcrumbs == ["Home / Shop"]
    assert p.primary_content.ctas == ["Buy now"]
    assert (
        p.images[0].alt == "Wool" and p.primary_content.sections_context[1][0] == "Size"
    )


@pytest.mark.asyncio
async def test_dom(monkeypatch):
    from sga.keyword_audit import dom

    async def offline(body):
        return "<main><p>Inline rendered</p></main>"

    monkeypatch.setattr(dom, "offline_dom", offline)
    p = page("<main></main><script>load()</script>")
    await dom.supplement(p, b"")
    assert p.primary_content.method == "offline_dom" and p.primary_content.incomplete
    assert p.primary_content.sections == [("p", "Inline rendered")]


@pytest.mark.parametrize(
    ("evidence", "claim", "label"),
    [
        ("Delivery is complimentary", "Shipping is free", "Supported"),
        (
            "Free shipping only after registration",
            "Free shipping",
            "Partially supported",
        ),
        ("Shipping is not free", "Shipping is free", "Contradicted"),
        ("Starter costs ₹99 monthly", "Starter price INR 99 per month", "Supported"),
        ("Starter costs ₹99 monthly", "Starter costs ₹199 monthly", "Contradicted"),
        (
            "Starter costs ₹99 monthly",
            "Starter costs €99 monthly",
            "Partially supported",
        ),
        ("Free trial", "Free parking", "Unsupported"),
        ("Car hire", "Hotel booking", "Unsupported"),
        ("डिलीवरी मुफ्त नहीं है", "डिलीवरी मुफ्त है", "Contradicted"),
        ("Envío gratis", "Envío gratis", "Supported"),
        ("Pro costs USD 30", "Starter costs USD 30", "Unsupported"),
        ("Online play", "Revenue increased", "Insufficient evidence"),
        ("Shipping is free", "Shipping is not free", "Contradicted"),
        ("Starter costs 5%", "Starter costs 50%", "Contradicted"),
    ],
)
def test_semantic(evidence, claim, label):
    from sga.keyword_audit.onpage import verify_statement

    assert (
        verify_statement(page(f"<main><p>{evidence}</p></main>"), 0, claim)[
            "validation"
        ]
        == label
    )


def test_conflicting():
    from sga.keyword_audit.onpage import verify_statement

    p = page("<main><p>Delivery is free</p><p>Delivery is not free</p></main>")
    assert (
        verify_statement(p, 0, "Shipping is free")["validation"]
        == "Insufficient evidence"
    )


def test_action_gate():
    from sga.keyword_audit.onpage import audit_pages

    p = page(
        "<title>Guide</title><title>Guide</title><main><h1>Guide</h1><p>Read this guide.</p></main>"
    )
    item = audit_pages([p], [], {})[str(p.final_url)]
    assert [x["observed"] for x in item["issues"] if x["status"] == "Ready"] == [
        ["Guide", "Guide"]
    ]
    p.primary_content.incomplete = True
    assert all(
        i["status"] != "Ready"
        for i in audit_pages([p], [], {})[str(p.final_url)]["issues"]
    )


def test_amount_scope():
    from sga.keyword_audit.onpage import markup_checks

    p = page(
        '<script type="application/ld+json">{"@type":"Offer","price":"2999","priceCurrency":"INR"}</script><main>₹2,999</main>'
    )
    assert not markup_checks(p, "₹2,999")
    assert markup_checks(p, "€2,999")


def test_expanded_extraction_budget():
    c = extract_primary("<main>" + "<p>Entry</p>" * 120 + "</main>")
    assert not c.incomplete and len(c.sections) == 120


def test_legacy():
    from sga.crawler.schemas import PageEvidence

    p = page("<main><p>Visible copy</p></main>")
    assert (
        PageEvidence.model_validate(
            p.model_dump(exclude={"primary_content"})
        ).primary_content
        is None
    )


@pytest.mark.parametrize(
    ("claim", "quote", "expected"),
    [
        ("report generation", "Generate reports", "Supported"),
        ("ticket generation", "Generate tickets", "Supported"),
        (
            "digital tickets",
            "Only digital tickets after purchase",
            "Partially supported",
        ),
        ("Results offer ways to play chess", "Play chess with friends", "Supported"),
        ("play with friends", "Do not play with friends", "Unsupported"),
    ],
)
def test_scoped_result(claim, quote, expected):
    from sga.keyword_audit.validation import check_claim

    source = {
        "url": "https://example.com",
        "type": "provider SERP title and snippet",
        "timestamp": "2026-01-01",
        "ref": "R1",
        "excerpt": [quote, ""],
    }
    assert check_claim(claim, [source], "result observation")["validation"] == expected


def test_amount_register():
    from sga.keyword_audit.onpage import amount_register

    p = page("<title>Pricing</title><main><h2>Basic</h2><p>₹40 per seat</p></main>")
    assert amount_register(p, 0)[0]["section"] == "Basic"
    p.main_text = "Missing evidence"
    assert not amount_register(p, 0)


def test_adaptive_preserves_whole_claim_and_context():
    settings = Settings(_env_file=None, seo_content_chunk_chars=64)
    copy = "Conditions apply. " * 140 + "Only after enrollment."
    c = extract_primary(
        f"<main><h1>Plans</h1><h2>Teams</h2><p>{copy}</p></main>", settings=settings
    )
    parts = [x for x in c.chunks if x.kind == "section" and x.index == 2]
    assert not c.incomplete and len(parts) > 1
    assert all(
        part.heading == "Plans › Teams" and 0 < part.end - part.start <= 64
        for part in parts
    )
    assert "".join(c.sections[2][1][part.start : part.end] for part in parts) == copy
    assert c.sections[2][1].endswith("Only after enrollment.")


def test_adaptive_long_label_and_many_sections():
    label = "खेलें " * 70 + "अभी"
    c = extract_primary(
        "<main><h1>सदस्यता</h1>"
        + "<p>Entry</p>" * 301
        + f"<a>{label}</a>" * 35
        + "</main>",
        settings=Settings(_env_file=None, seo_content_chunk_chars=128),
    )
    assert len(c.sections) == 302 and c.ctas == [label] * 35 and not c.incomplete
    assert (
        "".join(
            label[x.start : x.end]
            for x in c.chunks
            if x.kind == "cta" and x.index == 34
        )
        == label
    )


@pytest.mark.parametrize(
    "setting", [{"seo_content_max_chars": 256}, {"seo_content_max_blocks": 1}]
)
def test_overflow_is_not_partial_claim(setting):
    c = extract_primary(
        "<main><p>Public terms</p><p>" + "x" * 300 + " unless cancelled</p></main>",
        settings=Settings(_env_file=None, **setting),
    )
    assert c.incomplete and "content resource budget reached" in c.limits
    assert c.sections == [("p", "Public terms")]


def test_nested_list_context():
    c = extract_primary(
        "<main><li><div><h3>Small group</h3><span>Up to five players</span></div><p>Rules apply</p></li></main>"
    )
    assert c.sections == [
        ("h3", "Small group"),
        ("span", "Up to five players"),
        ("p", "Rules apply"),
    ]
    assert c.sections_context[1][0] == "Small group"


def test_postal_address_and_context():
    c = extract_primary(
        "<main><h2>Visit us</h2><address><strong>Office</strong><br>Market square<br>York</address></main>"
    )
    assert c.sections[-1] == ("address", "Office Market square York")
    assert c.sections_context[-1][0] == "Visit us"
    assert not c.incomplete
