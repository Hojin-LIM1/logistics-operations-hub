
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.models import User
from apps.expiry.forms import (
    AssessmentReviewForm,
    ExpiryPolicyForm,
    ExpiryUploadForm,
    ManualReferenceForm,
    MfdsSearchForm,
)
from apps.expiry.integrations.mfds import OFFICIAL_INFO_URL, MfdsI1250Client
from apps.expiry.models import (
    ExpiryAssessment,
    ExpiryObservation,
    ExpiryPolicy,
    ShelfLifeReference,
)
from apps.expiry.services import (
    import_expiry_observations,
    reassess_sku,
    review_assessment,
)
from apps.expiry.uploads import parse_expiry_workbook
from common.errors import DomainError
from common.run_history import append_history

EXPIRY_ROLES = {User.Role.WAREHOUSE, User.Role.ADMIN}


def _allowed(user: User) -> bool:
    return user.is_superuser or user.role in EXPIRY_ROLES


def _request_id(request) -> str:
    return getattr(request, "request_id", "") or request.headers.get("X-Request-ID", "")


@login_required
def dashboard(request):
    if not _allowed(request.user):
        return HttpResponseForbidden("재고 담당자 또는 관리자 권한이 필요합니다.")
    assessments = ExpiryAssessment.objects.select_related("observation", "reference", "reviewer")
    query = (request.GET.get("q") or "").strip()
    status = (request.GET.get("status") or "").strip()
    warehouse = (request.GET.get("warehouse") or "").strip()
    if query:
        assessments = assessments.filter(
            Q(observation__sku__icontains=query)
            | Q(observation__product_name__icontains=query)
        )
    if status:
        assessments = assessments.filter(automatic_status=status)
    if warehouse:
        assessments = assessments.filter(observation__warehouse__icontains=warehouse)
    counts = dict(
        ExpiryAssessment.objects.values_list("automatic_status")
        .annotate(total=Count("observation"))
        .order_by()
    )
    urgent_statuses = {
        ExpiryAssessment.Status.URGENT_REFERENCE_EXCEEDED,
        ExpiryAssessment.Status.URGENT_ABNORMAL_LONG,
    }
    review_statuses = {
        ExpiryAssessment.Status.REVIEW_LONG,
        ExpiryAssessment.Status.REVIEW_YEAR_BOUNDARY,
        ExpiryAssessment.Status.REVIEW_INSUFFICIENT,
        ExpiryAssessment.Status.REVIEW_NEAR_EXPIRY,
    }
    context = {
        "assessments": assessments[:500],
        "q": query,
        "status": status,
        "warehouse": warehouse,
        "status_choices": ExpiryAssessment.Status.choices,
        "total_count": sum(counts.values()),
        "urgent_count": sum(counts.get(value, 0) for value in urgent_statuses),
        "review_count": sum(counts.get(value, 0) for value in review_statuses),
        "normal_count": counts.get(ExpiryAssessment.Status.NORMAL, 0),
        "unreviewed_count": ExpiryAssessment.objects.filter(
            review_status=ExpiryAssessment.ReviewStatus.UNREVIEWED
        ).exclude(automatic_status=ExpiryAssessment.Status.NORMAL).count(),
    }
    return render(request, "expiry/dashboard.html", context)


@login_required
def upload_samples(request):
    if not _allowed(request.user):
        return HttpResponseForbidden("재고 담당자 또는 관리자 권한이 필요합니다.")
    form = ExpiryUploadForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        upload = form.cleaned_data["file"]
        try:
            parsed = parse_expiry_workbook(upload)
            result = import_expiry_observations(
                warehouse=form.cleaned_data["warehouse"],
                source_name=upload.name,
                parsed=parsed,
                actor=request.user,
                request_id=_request_id(request),
            )
        except DomainError as exc:
            messages.error(request, f"{exc.code}: {exc.message}")
        else:
            append_history(
                action="IMPORT_EXPIRY_SAMPLES",
                status="SUCCEEDED",
                summary=(
                    f"유통기한 표본 {result.created_count}건 반영, "
                    f"중복 {result.duplicate_count}건, 오류 {result.issue_count}건"
                ),
                request_id=_request_id(request),
                module="expiry",
            )
            if result.issue_count:
                messages.warning(
                    request,
                    f"날짜/필수값 오류 {result.issue_count}행은 제외하고 반영했습니다.",
                )
            messages.success(
                request,
                (
                    f"표본 {result.created_count}건을 반영했습니다. "
                    f"중복 {result.duplicate_count}건은 건너뛰었습니다."
                ),
            )
            return redirect("expiry:dashboard")
    return render(request, "expiry/upload.html", {"form": form})


@login_required
def policy(request):
    if not _allowed(request.user):
        return HttpResponseForbidden("재고 담당자 또는 관리자 권한이 필요합니다.")
    warehouse = (request.GET.get("warehouse") or request.POST.get("warehouse") or "MAIN").strip()
    policy_object, _ = ExpiryPolicy.objects.get_or_create(warehouse=warehouse[:80])
    form = ExpiryPolicyForm(request.POST or None, instance=policy_object)
    if request.method == "POST" and form.is_valid():
        form.save()
        for sku in ExpiryObservation.objects.filter(warehouse=warehouse).values_list(
            "sku", flat=True
        ).distinct():
            reassess_sku(warehouse=warehouse, sku=sku)
        messages.success(request, "판정 정책을 저장하고 기존 표본을 다시 판정했습니다.")
        return redirect("expiry:policy")
    return render(
        request,
        "expiry/policy.html",
        {"form": form, "warehouse": warehouse},
    )


@login_required
def assessment_detail(request, observation_id):
    if not _allowed(request.user):
        return HttpResponseForbidden("재고 담당자 또는 관리자 권한이 필요합니다.")
    assessment = get_object_or_404(
        ExpiryAssessment.objects.select_related("observation", "reference", "reviewer"),
        observation_id=observation_id,
    )
    form = AssessmentReviewForm(
        initial={
            "review_status": assessment.review_status,
            "review_memo": assessment.review_memo,
        }
    )
    return render(
        request,
        "expiry/detail.html",
        {"assessment": assessment, "form": form},
    )


@require_POST
@login_required
def review(request, observation_id):
    if not _allowed(request.user):
        return HttpResponseForbidden("재고 담당자 또는 관리자 권한이 필요합니다.")
    assessment = get_object_or_404(ExpiryAssessment, observation_id=observation_id)
    form = AssessmentReviewForm(request.POST)
    if form.is_valid():
        review_assessment(
            assessment=assessment,
            review_status=form.cleaned_data["review_status"],
            memo=form.cleaned_data["review_memo"],
            actor=request.user,
        )
        messages.success(request, "검토 결과를 저장했습니다.")
    else:
        messages.error(request, "검토 결과를 저장하지 못했습니다.")
    return redirect("expiry:detail", observation_id=observation_id)


@login_required
def reference_lookup(request):
    if not _allowed(request.user):
        return HttpResponseForbidden("재고 담당자 또는 관리자 권한이 필요합니다.")
    initial = {
        "warehouse": request.GET.get("warehouse", "MAIN"),
        "sku": request.GET.get("sku", ""),
        "product_name": request.GET.get("product_name", ""),
    }
    form = MfdsSearchForm(request.POST or None, initial=initial)
    candidates = []
    api_configured = bool(getattr(settings, "MFDS_API_KEY", ""))
    if request.method == "POST" and request.POST.get("action") == "search" and form.is_valid():
        try:
            candidates = MfdsI1250Client(api_key=settings.MFDS_API_KEY).search(
                product_name=form.cleaned_data["product_name"],
                report_no=form.cleaned_data["report_no"],
                manufacturer=form.cleaned_data["manufacturer"],
            )
        except DomainError as exc:
            messages.error(request, f"{exc.code}: {exc.message}")
        else:
            if not candidates:
                messages.info(request, "공식 데이터에서 일치 후보를 찾지 못했습니다.")
    manual_initial = {
        "warehouse": initial["warehouse"],
        "sku": initial["sku"],
        "official_product_name": initial["product_name"],
    }
    manual_form = ManualReferenceForm(prefix="manual", initial=manual_initial)
    references = ShelfLifeReference.objects.filter(
        warehouse=initial["warehouse"], sku=initial["sku"]
    ) if initial["sku"] else ShelfLifeReference.objects.none()
    return render(
        request,
        "expiry/reference_lookup.html",
        {
            "form": form,
            "manual_form": manual_form,
            "candidates": candidates,
            "api_configured": api_configured,
            "references": references,
            "official_info_url": OFFICIAL_INFO_URL,
        },
    )


@require_POST
@login_required
def reference_confirm(request):
    if not _allowed(request.user):
        return HttpResponseForbidden("재고 담당자 또는 관리자 권한이 필요합니다.")
    warehouse = (request.POST.get("warehouse") or "MAIN").strip()[:80]
    sku = (request.POST.get("sku") or "").strip()[:100]
    report_no = (request.POST.get("report_no") or "").strip()[:80]
    if not sku or not report_no:
        messages.error(request, "내부 상품코드와 품목제조보고번호가 필요합니다.")
        return redirect("expiry:reference-lookup")
    try:
        products = MfdsI1250Client(api_key=settings.MFDS_API_KEY).search(report_no=report_no)
    except DomainError as exc:
        messages.error(request, f"{exc.code}: {exc.message}")
    else:
        product = next((item for item in products if item.report_no == report_no), None)
        if product is None:
            messages.error(request, "선택한 품목제조보고번호를 다시 확인하지 못했습니다.")
        else:
            ShelfLifeReference.objects.update_or_create(
                warehouse=warehouse,
                sku=sku,
                provider=ShelfLifeReference.Provider.MFDS_I1250,
                defaults={
                    "report_no": product.report_no,
                    "manufacturer": product.manufacturer,
                    "official_product_name": product.product_name,
                    "declared_text": product.declared_text,
                    "normalized_days": product.normalized_days,
                    "match_method": ShelfLifeReference.MatchMethod.EXACT_REPORT_NO,
                    "verification_status": ShelfLifeReference.VerificationStatus.VERIFIED,
                    "source_url": OFFICIAL_INFO_URL,
                    "payload_sha256": product.payload_sha256,
                    "fetched_at": timezone.now(),
                    "verified_by": request.user,
                },
            )
            reassess_sku(warehouse=warehouse, sku=sku)
            messages.success(
                request,
                "공식 소비기한 기준을 연결하고 해당 상품을 다시 판정했습니다.",
            )
            return redirect("expiry:dashboard")
    return redirect(f"{reverse('expiry:reference-lookup')}?warehouse={warehouse}&sku={sku}")


@require_POST
@login_required
def reference_manual(request):
    if not _allowed(request.user):
        return HttpResponseForbidden("재고 담당자 또는 관리자 권한이 필요합니다.")
    form = ManualReferenceForm(request.POST, prefix="manual")
    if not form.is_valid():
        messages.error(request, "수동 기준값을 확인해 주세요.")
        return redirect("expiry:reference-lookup")
    data = form.cleaned_data
    match_method = (
        ShelfLifeReference.MatchMethod.EXACT_REPORT_NO
        if data.get("report_no")
        else ShelfLifeReference.MatchMethod.EXACT_BARCODE
    )
    ShelfLifeReference.objects.update_or_create(
        warehouse=data["warehouse"].strip(),
        sku=data["sku"].strip(),
        provider=ShelfLifeReference.Provider.MANUAL,
        defaults={
            "official_product_name": data["official_product_name"],
            "manufacturer": data["manufacturer"],
            "report_no": data["report_no"],
            "barcode": data["barcode"],
            "declared_text": data["declared_text"],
            "normalized_days": data["normalized_days"],
            "match_method": match_method,
            "verification_status": ShelfLifeReference.VerificationStatus.VERIFIED,
            "verified_by": request.user,
            "fetched_at": timezone.now(),
        },
    )
    reassess_sku(warehouse=data["warehouse"].strip(), sku=data["sku"].strip())
    messages.success(request, "담당자 확인 기준값을 연결했습니다.")
    return redirect("expiry:dashboard")
