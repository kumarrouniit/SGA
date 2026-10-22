import hashlib

from sga.performance.schemas import (
    DeviceStrategy,
    EvidenceReference,
    FoldFindingCategory,
    FoldFindingSeverity,
    FoldFindingStatus,
    FoldPageEvidence,
    FoldPerformanceFinding,
    FoldResourceEvidence,
    PerformanceAuditRequest,
    PerformanceEvidenceSource,
    PerformanceFinding,
)

_RESOURCE_COUNT_REVIEW_THRESHOLD = 30

_CATEGORY_DETAILS: dict[
    FoldFindingCategory,
    tuple[str, str, str, str],
] = {
    "viewport": (
        "Rendered viewport dimensions and fold boundary were supplied.",
        "Viewport geometry is descriptive and is not a performance score.",
        "Compare the same page at explicitly measured mobile and desktop viewport sizes.",
        "Capture rendered viewport dimensions, device configuration, and fold boundary for each target device.",
    ),
    "hero_primary_loading": (
        "Hero and primary-content visibility were evaluated from explicit rendered evidence.",
        "Rendered visibility and resource loading signals are supplied evidence; source order does not establish visibility.",
        "Capture a browser rendering at the target viewport and verify hero and primary content visibility.",
        "Review hero and primary-content placement and loading in the recorded viewport; verify any change with a repeat render.",
    ),
    "lcp_discovery_priority": (
        "The explicitly identified LCP resource and its discovery/priority evidence were evaluated.",
        "A supplied LCP identity or loading priority is not independently authenticated and does not prove causality.",
        "Capture the browser performance trace and confirm LCP resource discovery and priority for the same viewport.",
        "Inspect the recorded LCP resource's discovery time and priority; validate any change with a comparable browser trace.",
    ),
    "render_blocking_resources": (
        "Explicit CSS and JavaScript render-blocking attributes were evaluated.",
        "A resource marked blocking is an observation, not proof that it caused a page-level metric.",
        "Re-run a browser trace and verify blocking behavior while preserving required rendering dependencies.",
        "Review the specifically recorded blocking CSS/scripts and verify critical dependencies before changing load behavior.",
    ),
    "critical_image_dimensions": (
        "Critical image dimensions and declared formats were evaluated.",
        "No universal image format is inferred to be optimal; dimensions and format are caller-supplied.",
        "Verify intrinsic dimensions and rendered aspect ratio for the same critical image at the target viewport.",
        "Review only the recorded critical images; confirm dimensions and format with a repeat capture before changing delivery.",
    ),
    "critical_font_loading": (
        "Explicit critical-font loading and timing evidence was evaluated.",
        "Font timing alone does not establish a layout shift or rendering cause.",
        "Capture font request and render timings together with layout-shift trace data for the same device.",
        "Review the recorded critical-font timing and verify visual rendering and shifts before changing font behavior.",
    ),
    "layout_shift_evidence": (
        "Rendered layout-shift trace entries were evaluated and kept separate from field CLS.",
        "Trace entries do not establish that a particular resource or component caused field CLS.",
        "Compare browser shift attribution with page-level field CLS p75 over a comparable collection window.",
        "Review the supplied shift trace and attribution; repeat a comparable field measurement before claiming improvement.",
    ),
    "below_fold_image_loading": (
        "Only explicitly below-fold, noncritical images were evaluated for loading and delivery evidence.",
        "Lazy loading is not recommended for images identified as critical or as the LCP resource.",
        "Confirm the image remains below the fold, is not an LCP/critical asset, and has verified dimensions and format before testing loading or delivery changes.",
        "For recorded below-fold noncritical images only, verify dimensions, format, and loading behavior; test any reviewed change for LCP and visual-completeness regressions.",
    ),
    "deferred_noncritical_resources": (
        "Explicitly noncritical scripts and their loading behavior were evaluated.",
        "The analysis does not infer script dependencies or recommend deferral for critical scripts.",
        "Use a browser trace and dependency review to verify execution order and page functionality after a reviewed change.",
        "Review each recorded noncritical script's dependencies before testing defer/async behavior and functional acceptance.",
    ),
    "early_noncritical_downloads": (
        "Explicitly noncritical resource requests were compared with the supplied above-fold paint time.",
        "Earlier request timing is a temporal observation and does not prove that a download delayed rendering.",
        "Repeat a browser network trace and confirm request timing relative to above-fold paint at the same viewport.",
        "Review recorded explicitly noncritical requests that start before above-fold paint; test any scheduling change and verify no user-visible regression.",
    ),
    "resource_volume": (
        "The complete supplied resource inventory was evaluated using a documented screening threshold.",
        "More than 30 resources is a local review heuristic, not a web standard or proof of excess.",
        "Confirm inventory completeness and identify resource criticality before reducing or combining requests.",
        "Review the complete resource inventory and measure transfer and rendering effects before proposing consolidation.",
    ),
    "critical_lcp_lazy_loading": (
        "The explicit LCP resource's lazy/eager loading behavior was evaluated.",
        "The LCP identity and loading behavior are caller-supplied; no causal improvement is guaranteed.",
        "Confirm the LCP element and its request in a rendered browser trace before changing loading behavior.",
        "For the identified LCP resource, compare eager versus current loading behavior with a same-device trace and field CWV.",
    ),
}


def analyze_fold_performance(
    request: PerformanceAuditRequest,
    findings: list[PerformanceFinding],
    evidence_references: list[EvidenceReference],
    provenance_conflicts: set[str],
) -> tuple[list[FoldPerformanceFinding], set[str], set[str]]:
    fold_sources = [
        source
        for source in request.evidence_sources
        if source.rendered_page_evidence is not None
    ]
    contradictions: set[str] = set()
    limitations: set[str] = set()
    results: list[FoldPerformanceFinding] = []
    audited_urls_by_source = {
        reference.source_id: reference.audited_url for reference in evidence_references
    }

    for device in request.device_strategies:
        sources = [
            source for source in fold_sources if source.device_strategy == device
        ]
        complete_sources = [
            source for source in sources if source.completeness == "complete"
        ]
        pages = [
            (source, source.rendered_page_evidence)
            for source in complete_sources
            if source.rendered_page_evidence is not None
        ]
        for source in sources:
            if source.completeness != "complete":
                limitations.add(
                    f"Rendered fold source {source.source_id} is {source.completeness}; it cannot support a positive assessment."
                )

        audited_urls = {audited_urls_by_source[source.source_id] for source in sources}
        unprovable_sources = [
            source
            for source in sources
            if source.source_id in provenance_conflicts
            or audited_urls_by_source[source.source_id] is None
        ]
        if unprovable_sources:
            contradictions.add(
                f"Rendered fold sources lack a consistent page-level URL association for {device}; fold findings were not confirmed."
            )
            limitations.add(
                f"Rendered fold evidence for {device} has unknown, origin-only, or conflicting page provenance."
            )
            source_refs = sorted(source.evidence_ref for source in sources)
            for category in _CATEGORY_DETAILS:
                results.append(
                    _finding(
                        category,
                        device,
                        "insufficient_evidence",
                        source_refs,
                        [],
                        [],
                        "Rendered sources do not establish one consistent audited page.",
                        "Unknown, origin-only, or conflicting page provenance prevents a fold assessment.",
                    )
                )
            continue
        if len(audited_urls) > 1:
            contradictions.add(
                f"Rendered fold sources identify different audited pages for {device}; fold findings were not combined."
            )
            limitations.add(
                f"Rendered fold evidence for {device} spans multiple audited pages and was not combined."
            )
            source_refs = sorted(source.evidence_ref for source in sources)
            for category in _CATEGORY_DETAILS:
                results.append(
                    _finding(
                        category,
                        device,
                        "insufficient_evidence",
                        source_refs,
                        [],
                        [],
                        "Rendered sources identify different audited pages; evidence was kept separate.",
                        "Cross-page provenance conflicts prevent a combined fold assessment.",
                    )
                )
            continue

        lcp_identities: dict[tuple[int, int], set[str]] = {}
        for _, page in pages:
            if page.lcp_resource_id is not None:
                lcp_identities.setdefault(
                    (page.viewport_width_px, page.viewport_height_px),
                    set(),
                ).add(page.lcp_resource_id)
        contradictory_lcp_viewports = {
            viewport
            for viewport, identities in lcp_identities.items()
            if len(identities) > 1
        }
        for viewport in sorted(contradictory_lcp_viewports):
            contradictions.add(
                f"Rendered sources disagree about the LCP resource for {device} viewport {viewport[0]}x{viewport[1]}."
            )

        pages_by_viewport: dict[
            tuple[int, int],
            list[FoldPageEvidence],
        ] = {}
        for _, page in pages:
            pages_by_viewport.setdefault(
                (page.viewport_width_px, page.viewport_height_px),
                [],
            ).append(page)
        for viewport, viewport_pages in sorted(pages_by_viewport.items()):
            if len({page.fold_boundary_y_px for page in viewport_pages}) > 1:
                contradictions.add(
                    f"Rendered sources disagree about the fold boundary for {device} viewport {viewport[0]}x{viewport[1]}."
                )
            if _visibility_conflict(viewport_pages):
                contradictions.add(
                    f"Rendered sources disagree about hero or primary-content visibility for {device} viewport {viewport[0]}x{viewport[1]}."
                )
            for category in (
                "lcp_discovery_priority",
                "render_blocking_resources",
                "critical_image_dimensions",
                "critical_font_loading",
                "below_fold_image_loading",
                "deferred_noncritical_resources",
                "critical_lcp_lazy_loading",
                "resource_volume",
            ):
                if _resource_evidence_conflict(category, viewport_pages):
                    contradictions.add(
                        f"Rendered sources disagree about {category} for {device} viewport {viewport[0]}x{viewport[1]}."
                    )

        for category in _CATEGORY_DETAILS:
            result = _assess_category(
                category,
                device,
                sources,
                pages,
                contradictory_lcp_viewports,
                findings,
            )
            results.append(result)

    return (
        sorted(
            results,
            key=lambda item: (item.device_strategy, item.category, item.finding_id),
        ),
        contradictions,
        limitations,
    )


def _assess_category(
    category: FoldFindingCategory,
    device: DeviceStrategy,
    all_sources: list[PerformanceEvidenceSource],
    pages: list[tuple[PerformanceEvidenceSource, FoldPageEvidence]],
    contradictory_lcp_viewports: set[tuple[int, int]],
    findings: list[PerformanceFinding],
) -> FoldPerformanceFinding:
    if category in {"lcp_discovery_priority", "critical_lcp_lazy_loading"}:
        conflicted_pages = [
            (source, page)
            for source, page in pages
            if (page.viewport_width_px, page.viewport_height_px)
            in contradictory_lcp_viewports
        ]
        if conflicted_pages:
            return _finding(
                category,
                device,
                "insufficient_evidence",
                [source.evidence_ref for source, _ in conflicted_pages],
                [],
                [],
                "Complete rendered sources disagree about LCP identity for the same viewport.",
                "Contradictory LCP identity evidence prevents a loading assessment.",
            )
    relevant = [
        (source, page)
        for source, page in pages
        if category not in {"lcp_discovery_priority", "critical_lcp_lazy_loading"}
        or (page.viewport_width_px, page.viewport_height_px)
        not in contradictory_lcp_viewports
    ]
    all_fold_sources = [
        source for source in all_sources if source.rendered_page_evidence is not None
    ]
    if not all_fold_sources:
        return _finding(
            category,
            device,
            "not_assessed",
            [],
            [],
            [],
            "No rendered viewport or fold evidence was supplied.",
            "No severity is assigned because the capability was not assessed.",
        )
    if not relevant:
        return _finding(
            category,
            device,
            "insufficient_evidence",
            [source.evidence_ref for source in all_fold_sources],
            [],
            [],
            "Rendered evidence is incomplete or contradictory for this capability.",
            "No severity is assigned because supplied evidence cannot support a determination.",
        )

    selected_sources = [source for source, _ in relevant]
    selected_pages = [page for _, page in relevant]
    refs = sorted({source.evidence_ref for source in selected_sources})
    resources = [
        (source, page, resource)
        for source, page in relevant
        for resource in page.resources
    ]
    resource_ids = sorted({resource.resource_id for _, _, resource in resources})
    if category == "hero_primary_loading" and _visibility_conflict(selected_pages):
        return _finding(
            category,
            device,
            "insufficient_evidence",
            refs,
            resource_ids,
            [],
            "Complete rendered sources disagree about hero or primary-content visibility for the same viewport.",
            "Contradictory rendered visibility evidence prevents a classification.",
        )
    if (
        category == "viewport"
        and len({page.fold_boundary_y_px for page in selected_pages}) > 1
    ):
        return _finding(
            category,
            device,
            "insufficient_evidence",
            refs,
            resource_ids,
            [],
            "Complete rendered sources disagree about the fold boundary for the same viewport.",
            "Contradictory viewport evidence prevents a fold-boundary observation.",
        )
    if _resource_evidence_conflict(category, selected_pages):
        return _finding(
            category,
            device,
            "insufficient_evidence",
            refs,
            resource_ids,
            [],
            "Complete rendered sources disagree about a resource attribute for the same viewport.",
            "Contradictory resource evidence prevents a classification.",
        )
    status: FoldFindingStatus
    severity: FoldFindingSeverity = "informational"
    observations: list[str] = []

    if category == "viewport":
        status = "observed"
        observations = [
            f"{page.viewport_width_px}x{page.viewport_height_px}px at DPR {page.device_pixel_ratio:g}; fold boundary {page.fold_boundary_y_px:g}px"
            for page in selected_pages
        ]
    elif category == "hero_primary_loading":
        hero_values = [
            page.hero_visible
            for page in selected_pages
            if page.hero_visible is not None
        ]
        primary_values = [
            page.primary_content_visible
            for page in selected_pages
            if page.primary_content_visible is not None
        ]
        if not hero_values or not primary_values:
            status = "insufficient_evidence"
            observations = [
                "Explicit visibility evidence for both hero and primary content was not supplied."
            ]
        elif any(value is False for value in hero_values + primary_values) or any(
            resource.element_role in {"hero", "primary_content"}
            and (
                resource.rendered_position == "below_fold"
                or resource.loading_behavior == "lazy"
                or (
                    page.above_fold_paint_at_ms is not None
                    and resource.request_start_ms is not None
                    and resource.request_start_ms > page.above_fold_paint_at_ms
                )
            )
            for page in selected_pages
            for resource in page.resources
        ):
            status = "candidate"
            severity = "medium"
            observations = [
                "Explicit rendered evidence places hero or primary content outside the initial viewport."
            ]
        else:
            status = "observed"
            observations = [
                "Explicit rendered evidence records hero/primary visibility in the initial viewport."
            ]
    elif category == "lcp_discovery_priority":
        lcp_resources = [
            (page, _resource(page, page.lcp_resource_id))
            for page in selected_pages
            if page.lcp_resource_id is not None
        ]
        if not lcp_resources:
            status = "insufficient_evidence"
            observations = ["No explicit LCP resource identity was supplied."]
        elif any(resource is None for _, resource in lcp_resources):
            status = "insufficient_evidence"
            observations = [
                "The LCP resource lacks matching discovery or priority evidence."
            ]
        elif any(
            resource is not None
            and (
                resource.fetch_priority == "low"
                or (
                    page.above_fold_paint_at_ms is not None
                    and resource.discovered_at_ms is not None
                    and resource.discovered_at_ms > page.above_fold_paint_at_ms
                )
            )
            for page, resource in lcp_resources
        ):
            status = "candidate"
            severity = "medium"
            observations = [
                "Supplied LCP evidence records low priority or discovery after above-fold paint."
            ]
        elif all(
            resource is not None
            and resource.fetch_priority != "unknown"
            and resource.discovered_at_ms is not None
            for _, resource in lcp_resources
        ):
            status = "observed"
            observations = [
                "LCP resource identity, priority, and discovery timing were supplied."
            ]
        else:
            status = "insufficient_evidence"
            observations = ["LCP discovery or priority evidence is incomplete."]
    elif category == "render_blocking_resources":
        blocking = [
            resource
            for _, _, resource in resources
            if resource.resource_type in {"stylesheet", "script"}
        ]
        if any(resource.render_blocking is True for resource in blocking):
            status = "candidate"
            severity = "medium"
            observations = [
                "At least one supplied CSS or JavaScript resource is explicitly marked render-blocking."
            ]
        elif blocking and all(
            resource.render_blocking is not None for resource in blocking
        ):
            status = "observed"
            observations = [
                "Supplied CSS and JavaScript resources are explicitly marked non-blocking."
            ]
        elif (
            all(_inventory_is_complete(page) for page in selected_pages)
            and not blocking
        ):
            status = "observed"
            observations = [
                "The complete supplied inventory contains no CSS or JavaScript resources."
            ]
        else:
            status = "insufficient_evidence"
            observations = ["Render-blocking status is missing for relevant resources."]
    elif category == "critical_image_dimensions":
        images = [
            (page, resource)
            for _, page, resource in resources
            if resource.resource_type == "image"
            and (
                resource.critical is True
                or page.lcp_resource_id == resource.resource_id
            )
        ]
        if not images:
            status = (
                "observed"
                if all(
                    _inventory_is_complete(page)
                    and all(
                        resource.resource_type != "image" or resource.critical is False
                        for resource in page.resources
                    )
                    for page in selected_pages
                )
                else "insufficient_evidence"
            )
            observations = [
                "No critical images were identified in the supplied inventory."
            ]
        elif any(resource.width_px is None for _, resource in images):
            status = "candidate"
            severity = "low"
            observations = [
                "At least one identified critical image has no supplied intrinsic dimensions."
            ]
        elif any(resource.image_format == "unknown" for _, resource in images):
            status = "insufficient_evidence"
            observations = [
                "Critical image dimensions are present, but format evidence is incomplete."
            ]
        else:
            status = "observed"
            observations = [
                "Dimensions and declared formats were supplied for identified critical images."
            ]
    elif category == "critical_font_loading":
        fonts = [
            (page, resource)
            for _, page, resource in resources
            if resource.resource_type == "font" and resource.critical is True
        ]
        if not fonts:
            status = (
                "observed"
                if all(
                    _inventory_is_complete(page)
                    and all(
                        resource.resource_type != "font" or resource.critical is False
                        for resource in page.resources
                    )
                    for page in selected_pages
                )
                else "insufficient_evidence"
            )
            observations = [
                "No critical fonts were identified in the supplied inventory."
            ]
        elif any(
            resource.loading_behavior == "lazy"
            or (
                page.above_fold_paint_at_ms is not None
                and resource.loaded_at_ms is not None
                and resource.loaded_at_ms > page.above_fold_paint_at_ms
            )
            for page, resource in fonts
        ):
            status = "candidate"
            severity = "low"
            observations = [
                "A recorded critical font is lazy-loaded or completes after above-fold paint."
            ]
        elif all(
            resource.loading_behavior != "unknown" or resource.loaded_at_ms is not None
            for _, resource in fonts
        ):
            status = "observed"
            observations = [
                "Critical font loading behavior or completion timing was supplied."
            ]
        else:
            status = "insufficient_evidence"
            observations = ["Critical font loading details are incomplete."]
    elif category == "layout_shift_evidence":
        shifts = [
            (source, shift) for source, page in relevant for shift in page.layout_shifts
        ]
        related_cls = [
            finding
            for finding in findings
            if finding.metric_name == "cls"
            and finding.scope == "page"
            and finding.measurement_type == "field"
            and finding.device_strategy == device
        ]
        if shifts:
            cls_needs_review = any(
                finding.status in {"poor", "needs_improvement"}
                for finding in related_cls
            )
            unattributed = any(
                shift.attributed_element_id is None for _, shift in shifts
            )
            if cls_needs_review and unattributed:
                status = "candidate"
                severity = "medium"
                observations = [
                    "Shift events and non-good page field CLS coexist; supplied evidence does not establish a cause."
                ]
            else:
                status = "observed"
                observations = [
                    f"{len(shifts)} rendered layout-shift event(s) were supplied."
                ]
        elif all(page.layout_shift_trace_complete for page in selected_pages):
            status = "observed"
            observations = [
                "Complete supplied shift traces recorded no layout-shift events."
            ]
        else:
            status = "insufficient_evidence"
            observations = [
                "No layout-shift events or complete shift trace were supplied."
            ]
    elif category == "below_fold_image_loading":
        images = [
            resource
            for _, _, resource in resources
            if resource.resource_type == "image"
            and resource.rendered_position == "below_fold"
            and resource.critical is False
        ]
        if not images:
            status = (
                "observed"
                if all(
                    _inventory_is_complete(page)
                    and all(
                        resource.resource_type != "image"
                        or (
                            resource.rendered_position != "unknown"
                            and resource.critical is not None
                        )
                        for resource in page.resources
                    )
                    for page in selected_pages
                )
                else "insufficient_evidence"
            )
            observations = [
                "No explicitly below-fold noncritical images were identified."
            ]
        else:
            issues: list[str] = []
            if any(resource.loading_behavior == "eager" for resource in images):
                issues.append(
                    "An explicitly below-fold noncritical image is eagerly loaded."
                )
            if any(resource.width_px is None for resource in images):
                issues.append(
                    "At least one explicitly below-fold noncritical image lacks dimensions."
                )
            if any(resource.image_format == "unknown" for resource in images):
                issues.append(
                    "Format evidence is incomplete for at least one below-fold image."
                )
            if any(
                resource.loading_behavior == "lazy"
                and (resource.width_px is None or resource.image_format == "unknown")
                for resource in images
            ):
                issues.append(
                    "Lazy loading is observed, but image delivery evidence is incomplete."
                )
            if any(
                resource.loading_behavior == "eager" or resource.width_px is None
                for resource in images
            ):
                status = "candidate"
                severity = "low"
                observations = issues
            elif any(resource.image_format == "unknown" for resource in images):
                status = "insufficient_evidence"
                observations = issues
            elif all(resource.loading_behavior == "lazy" for resource in images):
                status = "observed"
                observations = [
                    "Identified below-fold noncritical images use lazy loading and include dimensions and format."
                ]
            else:
                status = "insufficient_evidence"
                observations = [
                    "Loading behavior is incomplete for below-fold noncritical images."
                ]
    elif category == "deferred_noncritical_resources":
        scripts = [
            resource
            for _, _, resource in resources
            if resource.resource_type == "script" and resource.critical is False
        ]
        if not scripts:
            status = (
                "observed"
                if all(
                    _inventory_is_complete(page)
                    and all(
                        resource.resource_type != "script" or resource.critical is True
                        for resource in page.resources
                    )
                    for page in selected_pages
                )
                else "insufficient_evidence"
            )
            observations = ["No explicitly noncritical scripts were identified."]
        elif any(
            resource.loading_behavior in {"eager", "none"}
            or resource.render_blocking is True
            for resource in scripts
        ):
            status = "candidate"
            severity = "low"
            observations = [
                "A supplied noncritical script is eager or explicitly render-blocking."
            ]
        elif all(
            resource.loading_behavior in {"defer", "async"}
            and resource.render_blocking is False
            for resource in scripts
        ):
            status = "observed"
            observations = [
                "Identified noncritical scripts are deferred/asynchronous and marked non-blocking."
            ]
        else:
            status = "insufficient_evidence"
            observations = [
                "Script criticality, scheduling, or blocking evidence is incomplete."
            ]
    elif category == "early_noncritical_downloads":
        early = [
            (page, resource)
            for _, page, resource in resources
            if resource.critical is False
            and resource.request_start_ms is not None
            and page.above_fold_paint_at_ms is not None
            and resource.request_start_ms < page.above_fold_paint_at_ms
        ]
        eligible_pages = [
            page for page in selected_pages if page.above_fold_paint_at_ms is not None
        ]
        if early:
            status = "candidate"
            severity = "low"
            observations = [
                f"{len(early)} explicitly noncritical request(s) started before above-fold paint."
            ]
        elif eligible_pages and all(
            _inventory_is_complete(page)
            and all(
                resource.critical is not None
                and (resource.critical is True or resource.request_start_ms is not None)
                for resource in page.resources
            )
            for page in eligible_pages
        ):
            status = "observed"
            observations = [
                "No supplied explicitly noncritical requests started before above-fold paint."
            ]
        else:
            status = "insufficient_evidence"
            observations = [
                "Paint timing, request timing, or complete resource inventory is missing."
            ]
    elif category == "resource_volume":
        complete_pages = [
            page
            for page in selected_pages
            if page.resource_inventory_complete
            and page.total_resource_count is not None
        ]
        if not complete_pages:
            status = "insufficient_evidence"
            observations = [
                "A complete resource inventory and total count were not supplied."
            ]
        elif any(
            page.total_resource_count is not None
            and page.total_resource_count > _RESOURCE_COUNT_REVIEW_THRESHOLD
            for page in complete_pages
        ):
            status = "candidate"
            severity = "low"
            observations = [
                f"A complete inventory reports more than {_RESOURCE_COUNT_REVIEW_THRESHOLD} resources; this is a screening heuristic only."
            ]
        else:
            status = "observed"
            observations = [
                f"Complete inventory reports at most {_RESOURCE_COUNT_REVIEW_THRESHOLD} resources."
            ]
    else:
        lcp_resources = [
            (page, _resource(page, page.lcp_resource_id))
            for page in selected_pages
            if page.lcp_resource_id is not None
        ]
        if not lcp_resources or any(resource is None for _, resource in lcp_resources):
            status = "insufficient_evidence"
            observations = ["LCP identity or its loading behavior was not supplied."]
        elif any(
            resource.loading_behavior == "lazy"
            for _, resource in lcp_resources
            if resource is not None
        ):
            status = "candidate"
            severity = "medium"
            observations = ["The explicitly identified LCP resource is lazy-loaded."]
        elif all(
            resource.loading_behavior != "unknown"
            for _, resource in lcp_resources
            if resource is not None
        ):
            status = "observed"
            observations = [
                "The explicitly identified LCP resource is not marked lazy."
            ]
        else:
            status = "insufficient_evidence"
            observations = ["LCP loading behavior is incomplete."]

    related_cwv = (
        sorted(
            finding.finding_id
            for finding in findings
            if finding.metric_name == "cls"
            and finding.scope == "page"
            and finding.measurement_type == "field"
            and finding.device_strategy == device
        )
        if category == "layout_shift_evidence"
        else []
    )
    observation = " ".join(observations)
    if status == "candidate":
        rationale = (
            f"Candidate severity {severity} reflects only the explicit supplied signal; "
            "it is not a causal attribution or a verified performance impact."
        )
    elif status == "observed":
        rationale = "The status describes supplied evidence and is not a guarantee of good performance."
    else:
        rationale = (
            "Insufficient or absent evidence prevents a performance classification."
        )
    return _finding(
        category,
        device,
        status,
        refs,
        resource_ids,
        related_cwv,
        observation,
        rationale,
        severity=severity,
    )


def _resource(
    page: FoldPageEvidence,
    resource_id: str | None,
) -> FoldResourceEvidence | None:
    if resource_id is None:
        return None
    return next(
        (item for item in page.resources if item.resource_id == resource_id),
        None,
    )


def _inventory_is_complete(page: FoldPageEvidence) -> bool:
    return page.resource_inventory_complete and page.total_resource_count == len(
        page.resources
    )


def _visibility_conflict(pages: list[FoldPageEvidence]) -> bool:
    values: dict[tuple[int, int, str], set[bool]] = {}
    for page in pages:
        viewport = (page.viewport_width_px, page.viewport_height_px)
        for name, value in (
            ("hero", page.hero_visible),
            ("primary", page.primary_content_visible),
        ):
            if value is not None:
                values.setdefault((*viewport, name), set()).add(value)
    return any(len(observations) > 1 for observations in values.values())


def _resource_evidence_conflict(
    category: FoldFindingCategory,
    pages: list[FoldPageEvidence],
) -> bool:
    if category == "resource_volume":
        counts = {
            page.total_resource_count
            for page in pages
            if page.resource_inventory_complete
            and page.total_resource_count is not None
        }
        return len(counts) > 1
    if category == "render_blocking_resources":
        resource_types = {"script", "stylesheet"}
        fields = ("render_blocking",)
    elif category == "lcp_discovery_priority":
        resource_types = {"image", "script", "stylesheet", "font", "other"}
        fields = ("fetch_priority",)
    elif category == "critical_image_dimensions":
        resource_types = {"image"}
        fields = ("width_px", "height_px", "image_format")
    elif category == "critical_font_loading":
        resource_types = {"font"}
        fields = ("loading_behavior",)
    elif category == "below_fold_image_loading":
        resource_types = {"image"}
        fields = ("loading_behavior",)
    elif category == "deferred_noncritical_resources":
        resource_types = {"script"}
        fields = ("loading_behavior", "render_blocking")
    elif category == "critical_lcp_lazy_loading":
        resource_types = {"image", "script", "stylesheet", "font", "other"}
        fields = ("loading_behavior",)
    else:
        return False

    observations: dict[
        tuple[int, int, str, str],
        set[object],
    ] = {}
    for page in pages:
        viewport = (page.viewport_width_px, page.viewport_height_px)
        for resource in page.resources:
            if resource.resource_type not in resource_types:
                continue
            if category == "critical_image_dimensions" and not (
                resource.critical is True
                or page.lcp_resource_id == resource.resource_id
            ):
                continue
            if category == "critical_font_loading" and resource.critical is not True:
                continue
            if category == "below_fold_image_loading" and not (
                resource.rendered_position == "below_fold"
                and resource.critical is False
            ):
                continue
            if (
                category == "deferred_noncritical_resources"
                and resource.critical is not False
            ):
                continue
            if category == "critical_lcp_lazy_loading" and (
                page.lcp_resource_id != resource.resource_id
            ):
                continue
            if category == "lcp_discovery_priority" and (
                page.lcp_resource_id != resource.resource_id
            ):
                continue
            for field in fields:
                value = getattr(resource, field)
                if value is None or value == "unknown":
                    continue
                observations.setdefault(
                    (*viewport, resource.resource_id, field),
                    set(),
                ).add(value)
    return any(len(values) > 1 for values in observations.values())


def _finding(
    category: FoldFindingCategory,
    device: DeviceStrategy,
    status: FoldFindingStatus,
    evidence_refs: list[str],
    resource_ids: list[str],
    related_cwv_finding_ids: list[str],
    observation: str,
    rationale: str,
    *,
    severity: FoldFindingSeverity | None = None,
) -> FoldPerformanceFinding:
    _, limitation, acceptance_test, proposed_action = _CATEGORY_DETAILS[category]
    selected_severity = severity or "informational"
    digest = hashlib.sha256(
        "\0".join(
            (
                category,
                device,
                status,
                *sorted(evidence_refs),
                *sorted(resource_ids),
                observation,
            )
        ).encode("utf-8")
    ).hexdigest()[:16]
    return FoldPerformanceFinding(
        finding_id=f"PERF-FOLD-{digest}",
        category=category,
        status=status,
        device_strategy=device,
        evidence_refs=sorted(set(evidence_refs)),
        resource_ids=sorted(set(resource_ids)),
        related_cwv_finding_ids=related_cwv_finding_ids,
        severity=selected_severity,
        observation=observation,
        severity_rationale=rationale,
        limitations=[limitation],
        proposed_action=proposed_action,
        suggested_acceptance_test=acceptance_test,
    )
