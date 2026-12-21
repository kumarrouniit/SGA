"""Read-only local provenance verification. Never mount recovery images or publish paths."""

import hashlib
import json
from pathlib import Path

from runner import BASE, ROOT, fingerprint, require

FROZEN = [
    "093e7604d35216a25ffcaf7bca738816c7adb4f6494065b93b78eb493b4d1cbb",
    "1c6d2a8e4ceb8297e0d2b82594eb7167f531f4611da0601ee4822e298cc45d77",
    "276b56d7e7726fd49b6591c37039d653bb4535463491f8041d77c184668441d9",
    "47f214f58a4b17133739789bd237fad53f163eea628e79fac6679103283c3e20",
    "4e5ef01e1ea7d81bb9f4721c7964b150a55dd90f6ff752cc47bfd9c639ef6082",
    "55ce7920db6161faf0462351f63b07843f005d3e6caf6f21c2eda5bfb195c18e",
    "55e5bb09999eef41a1f3146a55810abe21def24d1200f9580888c9ebc7bd1b6b",
    "7859a62443a5b6964421fd4723c06d197cda5fb49f988717acc430208f4f2a21",
    "88cac884cd53551a78c4db3ba2fe7e5fbd7a294dd4dfec598d524e8b885a8a66",
    "a3c48e23118efc10e6ebdf7c26953f476f2178adc97a8e075ce89dd20379cdef",
    "b01d6342208281af6f8c9ce28284a733a3236483b35b8f330398e8374118b472",
    "b3d68c802a0ff8e70c80211d3e4e56ce5d36081e7bdb24688bc5e23c57a469e7",
    "d9c821e9c5fbfcbda8ddbd6c934f9c22e5dd9c9a4d24e9e038d5974505bc49e7",
    "df7c6ef4abab8a9221cc736a4a5b374cd2ae07e904fba432b58ef50496a1b221",
    "e088c41fe62a52d7bd925167cc2268ebd109ea2034f720b969c181007725e8b6",
    "e5f36c4b13251409932c349761d4294146917c418bd588ca6891b822a8d63f3d",
    "eeb6d4afecf46c401452a81c8a58e234488a8f7d5a53d49ae20bc5f2477e3cbc",
    "ef4384346285125d07f3b23214b0828048dbbfb8985e6d1598604f4cd86d79e2",
]


def verify():
    original = json.loads(
        (ROOT / "docs/architecture/SGA_SEO_V1_P3/regression.json").read_text()
    )
    require(
        original["rows"] == BASE["rows"] and original["final"] == BASE["fingerprint"],
        "Phase 3 provenance mismatch",
    )
    manifests = list((Path.home() / "SGA-Preservation").glob("*-Evidence/SHA256SUMS"))
    entries = 0
    digests = []
    for manifest in manifests:
        require(manifest.resolve() == manifest, "linked manifest")
        digests.append(fingerprint(manifest))
        for line in manifest.read_text().splitlines():
            digest, name = line.split(None, 1)
            p = manifest.parent / name
            require(
                p.resolve() == p
                and p.is_relative_to(manifest.parent)
                and fingerprint(p) == digest,
                "archive entry mismatch",
            )
            entries += 1
    require(len(manifests) >= 18 and entries >= 1401, "archive missing")
    require(
        all(digests.count(d) >= FROZEN.count(d) for d in FROZEN),
        "changed historical manifest",
    )
    aggregate = hashlib.sha256("".join(sorted(digests)).encode()).hexdigest()
    print(
        json.dumps(
            {
                "archives": len(manifests),
                "entries": entries,
                "manifest_hash": aggregate,
                "identities": len(original["rows"]),
            }
        )
    )


if __name__ == "__main__":
    verify()
